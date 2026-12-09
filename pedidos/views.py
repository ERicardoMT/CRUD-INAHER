from datetime import date
from pathlib import Path
from django.contrib import messages
from django.db import transaction
from django.db.models import F, Q
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from urllib.parse import quote
from django.core.exceptions import ValidationError

from django.urls import reverse, reverse_lazy
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_GET, require_POST, require_http_methods
from django.views.generic import (
    ListView,
    DetailView,
    CreateView,
    UpdateView,
)
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from .catalogo import modelos_catalogo
from borrados.servicios import mandar_a_borrados
from eficiencia.calculos import COLUMNAS_COSTO, VER_COSTOS, costos_de, poner_costos
from .forms import EntregaForm, PartidaFormSet, PedidoForm, mensaje_numero_ocupado, AdjuntoForm, DetenerForm
from .models import Cliente, Entrega, EntregaPartida, MovimientoPedido, Pedido, porcentaje, texto_seguro, AdjuntoPedido
from django.contrib.auth.decorators import permission_required
from core.paginas import con_parametros, paginar
from core.roles import ADMIN_RUTAS, EDITAR, puede


# Tarjetas de arriba del listado: al hacer clic filtran la tabla.
TARJETAS = [
    {"clave": "activos", "titulo": "Activos", "icono": "bi-clipboard-check",
     "tono": "blue", "texto": "Sin entregar"},
    {"clave": "atrasados", "titulo": "Atrasados", "icono": "bi-exclamation-circle",
     "tono": "red", "texto": "Fecha vencida"},
    {"clave": "sale_hoy", "titulo": "Salen hoy", "icono": "bi-calendar-event",
     "tono": "amber", "texto": "Compromiso del día"},
    {"clave": "detenidos", "titulo": "Detenidos", "icono": "bi-pause-circle",
     "tono": "gray", "texto": "Requieren atención"},
    {"clave": "entregados", "titulo": "Enviados", "icono": "bi-truck",
     "tono": "green", "texto": "Ya salieron"},
]

# Selector "Mostrar" del listado
MOSTRAR = {
    "activos": "Activos",
    "en_proceso": "En proceso",
    "terminados": "Terminados",
    "entregados": "Entregados",
    "todos": "Todos",
    "historico": "Histórico (archivados)",
    "completo": "Todos los pedidos (con archivados)",
}

# "⋮ Opciones" → Ordenar por
ORDENES = {
    "fecha_salida": "fecha de salida",
    "fecha_captura": "fecha de captura",
    "estado": "estado",
    "estatus": "estatus",
}

# Orden de urgencia para "Ordenar por estado"
RANGO_ESTADO = {"ATRASADO": 0, "SALE HOY": 1, "URGENTE": 2, "EN TIEMPO": 3, "SIN FECHA": 4, "LISTO": 5, "ENTREGADO": 6}
RANGO_ESTATUS = {valor: i for i, valor in enumerate(Pedido.Estado.values)}

FILTROS = {**{t["clave"]: t["titulo"] for t in TARJETAS}, **MOSTRAR}
PAGINADOS = {"completo", "historico"}  # incluyen archivados: se muestran por páginas


def _fecha_orden(fecha):
    return fecha or date.max


def listado_pedidos(request):
    """
    Lo que se ve en pantalla (filtro + orden). Lo comparten el listado,
    la impresión y la exportación a Excel para que siempre coincidan.
    """
    filtro = request.GET.get("ver", "activos")
    filtro = filtro if filtro in FILTROS else "activos"
    orden = request.GET.get("orden", "fecha_salida")
    orden = orden if orden in ORDENES else "fecha_salida"

    # Con búsqueda: todos los vigentes; con «Todos los pedidos», también los archivados
    q = request.GET.get("q", "").strip()[:60]
    if q:
        base = Pedido.objects.por_filtro("completo" if filtro == "completo" else "todos").buscar(q)
    else:
        base = Pedido.objects.por_filtro(filtro)
    pedidos = list(
        base
        .con_minutos()
        .con_ruta()
        .select_related("cliente")
        .prefetch_related("partidas", "entregas")
    )

    if orden == "fecha_captura":
        pedidos.sort(key=lambda p: (p.fecha_captura, p.pk), reverse=True)
    elif orden == "estado":
        pedidos.sort(key=lambda p: (RANGO_ESTADO.get(p.alerta_estado["texto"], 9), _fecha_orden(p.fecha_salida), p.numero))
    elif orden == "estatus":
        pedidos.sort(key=lambda p: (RANGO_ESTATUS.get(p.estado, 9), _fecha_orden(p.fecha_salida), p.numero))
    else:
        pedidos.sort(key=lambda p: (_fecha_orden(p.fecha_salida), p.numero))

    return pedidos, filtro, orden


def quien_hace(request):
    """Nombre para la bitácora: el usuario con sesión o el que escribieron en el formulario."""
    if request.user.is_authenticated:
        return request.user.get_full_name() or request.user.get_username()
    return request.POST.get("quien", "").strip()[:150]


def volver(request, por_defecto="pedidos:lista"):
    siguiente = request.POST.get("next") or request.GET.get("next") or ""
    if url_has_allowed_host_and_scheme(siguiente, allowed_hosts={request.get_host()}):
        return redirect(siguiente)
    return redirect(por_defecto)


def minutos_a_horas(minutos):
    return round(minutos / 60, 1)


class PedidoListView(ListView):
    model = Pedido
    template_name = "pedidos/pedido_list.html"
    context_object_name = "pedidos"

    def get_queryset(self):
        self.pedidos, self.filtro, self.orden = listado_pedidos(self.request)
        return self.pedidos

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        pedidos = self.pedidos
        filtro = self.filtro

        # Las vistas con archivados pueden ser miles: de 50 en 50, como el Archivo (B5, 08-dic)
        filas, pagina, paginas = pedidos, None, None
        if filtro in PAGINADOS:
            pagina, paginas = paginar(self.request, pedidos)
            filas = pagina.object_list
        for p in filas:  # solo los renglones que se pintan
            p.avance_por_partida = p.avance_partidas() if len(p.partidas.all()) > 1 else []
        if self.request.user.has_perm(VER_COSTOS):
            poner_costos(filas)

        min_total = sum(p.min_total for p in pedidos)
        min_restante = sum(p.min_restante for p in pedidos)

        context.update({
            "pedidos": pedidos,
            "filas": filas,
            "pagina": pagina,
            "paginas": paginas,
            "consulta_pagina": con_parametros(self.request),
            "filtro": filtro,
            "filtro_nombre": FILTROS[filtro],
            "es_historico": filtro == "historico",
            "orden": self.orden,
            "orden_nombre": ORDENES[self.orden],
            "consulta": self.request.GET.urlencode(),
            "mostrar": MOSTRAR,
            "estados": Pedido.Estado.choices,
            "tarjetas": [
                {**t, "valor": Pedido.objects.por_filtro(t["clave"]).count()}
                for t in TARJETAS
            ],
            "avance": {
                "min_total": min_total,
                "min_hechos": min_total - min_restante,
                "min_restante": min_restante,
                "horas_total": minutos_a_horas(min_total),
                "horas_restante": minutos_a_horas(min_restante),
                "pct": porcentaje(min_total - min_restante, min_total),
                "sin_ruta": [p.numero for p in pedidos if p.falta_ruta],
            },
        })
        return context


def imprimir_listado(request):
    pedidos, filtro, orden = listado_pedidos(request)
    return render(request, "pedidos/imprimir_listado.html", {
        "pedidos": pedidos,
        "filtro_nombre": FILTROS[filtro],
        "orden_nombre": ORDENES[orden],
        "titulo": "Histórico de pedidos" if filtro == "historico" else f"Pedidos {FILTROS[filtro].lower()}",
        "ahora": timezone.localtime(),
    })


def imprimir_ficha(request, pk):
    pedido = get_object_or_404(
        Pedido.objects.con_minutos().select_related("cliente").prefetch_related("partidas", "entregas", "pagos"), pk=pk
    )
    return render(request, "pedidos/imprimir_ficha.html", {
        "pedido": pedido,
        "ahora": timezone.localtime(),
    })


def exportar_excel(request):
    """Exporta lo que se ve en pantalla (mismo filtro y orden)."""
    pedidos, filtro, orden = listado_pedidos(request)
    ver_costos = request.user.has_perm(VER_COSTOS)
    if ver_costos:
        poner_costos(pedidos)
    ahora = timezone.localtime()

    wb = Workbook()
    ws = wb.active
    ws.title = "Pedidos"
    negrita = Font(bold=True)

    ws.append([f"INAHER · Pedidos · {FILTROS[filtro]}"])
    ws["A1"].font = Font(bold=True, size=14)
    ws.append([f"Exportado: {ahora:%d/%m/%Y %H:%M} · orden: {ORDENES[orden]} · {len(pedidos)} pedido(s)"])
    ws.append(["Días y Estado calculados con la fecha de exportación"])
    ws.append([])

    encabezados = [
        "# Pedido", "Cliente", "Cant", "Descripción", "Fecha captura", "Fecha salida",
        "Días", "Estado", "Estatus", "Entregado", "Detenido por", "Min total", "Min restante", "% avance", "Notas",
    ] + (COLUMNAS_COSTO if ver_costos else [])
    ws.append(encabezados)
    fila_encabezado = ws.max_row
    relleno = PatternFill("solid", fgColor="E8EEF6")
    for celda in ws[fila_encabezado]:
        celda.font = negrita
        celda.fill = relleno

    for p in pedidos:
        partidas = list(p.partidas.all())
        estatus = p.get_estado_display()
        if p.archivado:
            estatus += " · archivado" + (" sin terminar" if p.archivado_sin_terminar else "")
        ws.append([
            p.numero,
            str(p.cliente or ""),
            p.cantidad,
            "\n".join(f"{x.cantidad} {x.descripcion}" for x in partidas) or p.descripcion,
            p.fecha_captura,
            p.fecha_salida,
            p.dias_restantes,
            p.alerta_estado["texto"],
            estatus,
            f"{p.cantidad_entregada} de {p.cantidad}" if p.cantidad_entregada else "",
            p.detenido_por if p.detenido else "",
            p.min_total,
            p.min_restante,
            p.pct_avance / 100,
        ] + [p.notas] + (costos_de(p) if ver_costos else []))

    for fila in ws.iter_rows(min_row=fila_encabezado + 1):
        fila[3].alignment = Alignment(wrap_text=True, vertical="top")
        fila[4].number_format = fila[5].number_format = "DD/MM/YYYY"
        fila[13].number_format = "0%"
        for celda in fila[15:18]:
            celda.number_format = '"$"#,##0.00'

    anchos = [11, 22, 7, 42, 13, 13, 7, 12, 22, 12, 28, 10, 12, 10, 40] + ([14, 14, 16] if ver_costos else [])
    for i, ancho in enumerate(anchos, start=1):
        ws.column_dimensions[get_column_letter(i)].width = ancho
    ws.freeze_panes = ws.cell(row=fila_encabezado + 1, column=1)
    ws.auto_filter.ref = f"A{fila_encabezado}:{get_column_letter(len(encabezados))}{ws.max_row}"

    respuesta = HttpResponse(
        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )
    respuesta["Content-Disposition"] = f'attachment; filename="pedidos_{filtro}_{ahora:%Y%m%d_%H%M}.xlsx"'
    wb.save(respuesta)
    return respuesta


class PedidoDetailView(DetailView):
    model = Pedido
    template_name = "pedidos/pedido_detail.html"
    context_object_name = "pedido"

    def get_queryset(self):
        return (
            Pedido.objects.con_minutos()
            .select_related("cliente")
            .prefetch_related("partidas__entregas", "entregas", "pagos", "adjuntos")
        )

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        pedido = self.object

        context["puede_administrar_rutas"] = puede(self.request.user, ADMIN_RUTAS)
        context["avance_partidas"] = pedido.avance_partidas()
        context["estados"] = Pedido.Estado.choices
        siguiente = self.request.GET.get("next", "")
        es_segura = url_has_allowed_host_and_scheme(siguiente, allowed_hosts={self.request.get_host()})
        context["volver"] = siguiente if es_segura else reverse("pedidos:lista")

        # Tareas vigentes: aquí se palomean y se asigna Quién (lo mismo que en Designación diaria)
        if self.request.user.has_perm("designaciones.editar_designacion"):
            from designaciones.models import Operario
            context["operarios"] = Operario.objects.filter(activo=True).order_by("orden", "nombre")
        context["tareas_designacion"] = (
            pedido.items_designacion
            .filter(
                Q(hecho=True) |
                Q(designacion__cerrada=False)
            )
            .select_related(
                "designacion",
                "partida",
                "quien",
                "operacion_madre",
                "operacion_detallada",
                "maquina",
            )
            .order_by(
                "designacion__fecha",
                "paso",
                "orden",
                "id",
            )
        )

        # Movimientos disponibles en la bitácora actual.
        context["movimientos"] = (
            MovimientoPedido.objects
            .filter(pedido_numero=pedido.numero)
            .order_by("-fecha", "-id")[:15]
        )
        context["form_adjunto"] = AdjuntoForm()
        return context

class PedidoFormMixin:
    """Formulario del pedido + sus partidas (lo comparten Registrar y Editar)."""
    model = Pedido
    form_class = PedidoForm
    template_name = "pedidos/pedido_form.html"
    success_url = reverse_lazy("pedidos:lista")

    def get_partidas(self):
        datos = self.request.POST if self.request.method == "POST" else None
        return PartidaFormSet(datos, instance=self.object, prefix="partidas")

    def ofrece_ruta(self):
        """«Guardar y cargar ruta» al registrar, para quien puede cargar rutas (A10/P1, 09-dic)."""
        return self.object is None and puede(self.request.user, EDITAR)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        partidas = kwargs.get("partidas") or self.get_partidas()
        form = context["form"]

        errores = 0
        if form.is_bound:
            errores = (
                len(form.errors)
                + sum(1 for e in partidas.errors if e)
                + (1 if partidas.non_form_errors() else 0)
            )

        context.update({
            "partidas": partidas,
            "errores": errores,
            "clientes": Cliente.objects.values_list("nombre", flat=True),
            "modelos": modelos_catalogo(),
            "ofrece_ruta": self.ofrece_ruta(),
        })
        return context

    def form_valid(self, form):
        es_nuevo = self.object is None
        cargar_ruta = self.request.POST.get("despues") == "ruta" and self.ofrece_ruta()
        partidas = self.get_partidas()
        if not partidas.is_valid():
            return self.render_to_response(self.get_context_data(form=form, partidas=partidas))

        cantidad_antes = 0 if es_nuevo else self.object.cantidad
        with transaction.atomic():
            self.object = form.save()
            partidas.instance = self.object
            partidas.save()
            reabiertas = self.object.actualizar_resumen()
            if "estado" in form.changed_data:
                self.object.establecer_estado(self.object.estado)
            elif reabiertas:
                self.object.sincronizar_estatus()  # un TERMINADO regresa a EN PROCESO
            self.object.sincronizar_detenido()
            cambios = [str(form.fields[c].label or c) for c in form.changed_data]
            cambios += ["partidas"] if partidas.has_changed() else []
            if not es_nuevo and cantidad_antes != self.object.cantidad:
                cambios.append(f"Cant {cantidad_antes} → {self.object.cantidad}")  # el antes y el después (A4)
            if es_nuevo or cambios:
                MovimientoPedido.registrar(
                    self.object, MovimientoPedido.Accion.CAPTURADO if es_nuevo else MovimientoPedido.Accion.EDITADO,
                    quien_hace(self.request), "" if es_nuevo else "Cambió: " + ", ".join(cambios),
                )

        messages.success(self.request, f"Pedido {self.object.numero} guardado.")
        if reabiertas:
            messages.warning(
                self.request,
                f"Subió la cantidad ({cantidad_antes} → {self.object.cantidad}): {reabiertas} tarea(s) que ya tenían ✓ "
                "regresaron a «En proceso» en Designación con las piezas que llevaban.",
            )
        if cargar_ruta:  # Designación abre «Cargar ruta» con este pedido ya elegido
            return redirect(f"{reverse('designaciones:hoy')}?ruta={self.object.pk}")
        return redirect(self.get_success_url())


class PedidoCreateView(PedidoFormMixin, CreateView):
    extra_context = {
        "titulo": "Registrar pedido",
        "subtitulo": "Ingresa la información del pedido.",
        "texto_boton": "Guardar pedido",
        "nota_salida": "sugerida · cámbiala si hace falta",
    }


class PedidoUpdateView(PedidoFormMixin, UpdateView):
    extra_context = {
        "titulo": "Editar pedido",
        "subtitulo": "Actualiza los datos del pedido.",
        "texto_boton": "Guardar cambios",
    }


def _ids_seleccionados(request):
    return [i for i in request.POST.getlist("pedido_ids") if str(i).isdigit()]


def eliminar_pedidos(request, pk=None):
    """
    Eliminar = sale de todos lados (Pedidos, Designación, Eficiencia, Archivo, Envíos), con todas sus tareas,
    y pasa a Borrados, de donde se puede restaurar. Pide confirmar y deja en la bitácora quién lo eliminó.
    """
    ids = [pk] if pk else _ids_seleccionados(request)
    pedidos = list(Pedido.objects.filter(pk__in=ids).select_related("cliente").prefetch_related("partidas"))
    if not pedidos:
        messages.warning(request, "No seleccionaste ningún pedido.")
        return volver(request)

    if request.method == "POST" and request.POST.get("confirmar") == "1":
        quien = quien_hace(request)
        if not quien:
            messages.error(request, "Escribe quién elimina el pedido (queda en la bitácora).")
        else:
            with transaction.atomic():
                for p in pedidos:
                    MovimientoPedido.objects.create(
                        accion=MovimientoPedido.Accion.ELIMINADO,
                        pedido_numero=p.numero,
                        detalle=f"{p.cliente or 'Sin cliente'} · {p.descripcion}"[:255],
                        usuario=quien,
                    )
                    mandar_a_borrados(p, quien)
            numeros = ", ".join(p.numero for p in pedidos)
            messages.success(request, f"Se mandó a Borrados {len(pedidos)} pedido(s): {numeros}.")
            return redirect("pedidos:lista")

    return render(request, "pedidos/pedido_confirm_delete.html", {
        "pedidos": pedidos,
        "con_avance": [p for p in pedidos if p.tiene_avance()],
        "total": len(pedidos),
        "next": request.POST.get("next") or request.GET.get("next") or "",
        "quien_sesion": quien_hace(request) if request.user.is_authenticated else "",
    })


@require_POST
def archivar_pedidos(request):
    """
    Archivar = mandar al Archivo (sale de Activos, de la carga de planta y de Designación).
    Si no está terminado o tiene tareas sin ✓ pregunta: Ya se terminó / No se terminó (con motivo).
    """
    pedidos = list(Pedido.objects.filter(pk__in=_ids_seleccionados(request), archivado=False))
    if not pedidos:
        messages.warning(request, "No seleccionaste ningún pedido para archivar.")
        return volver(request)

    por_confirmar = [p for p in pedidos if p.archivar_es_sin_terminar()]
    quien = quien_hace(request)
    confirmado = request.POST.get("confirmar") == "1"
    terminado = request.POST.get("terminado", "si")
    motivo = request.POST.get("motivo", "")
    motivo_otro = request.POST.get("motivo_otro", "").strip()[:120]

    error = ""
    if por_confirmar and confirmado:
        if not quien:
            error = "Escribe quién archiva (queda en la bitácora)."
        elif terminado == "no" and motivo not in Pedido.MotivoNoTerminado.values:
            error = "Elige el motivo por el que no se terminó."
        elif terminado == "no" and motivo == Pedido.MotivoNoTerminado.OTRO and not motivo_otro:
            error = "Escribe el otro motivo."
        else:
            try:
                texto_seguro(motivo_otro)
            except ValidationError as e:
                error = e.messages[0]

    if por_confirmar and (not confirmado or error):
        for p in por_confirmar:
            p.pendientes = p.tareas_sin_palomear()
        return render(request, "pedidos/pedido_confirm_archivar.html", {
            "pedidos": pedidos,
            "por_confirmar": por_confirmar,
            "normales": len(pedidos) - len(por_confirmar),
            "motivos": Pedido.MotivoNoTerminado.choices,
            "terminado": terminado,
            "motivo": motivo,
            "motivo_otro": motivo_otro,
            "error": error,
            "quien": quien or request.POST.get("quien", ""),
            "next": request.POST.get("next", ""),
        })

    with transaction.atomic():
        for p in pedidos:
            sin_terminar = terminado == "no" and p in por_confirmar
            p.archivar(
                no_terminado=sin_terminar,
                motivo=motivo if sin_terminar else "",
                motivo_otro=motivo_otro if sin_terminar and motivo == Pedido.MotivoNoTerminado.OTRO else "",
            )
            MovimientoPedido.objects.create(
                accion=(MovimientoPedido.Accion.ARCHIVADO_SIN_TERMINAR if sin_terminar
                        else MovimientoPedido.Accion.ARCHIVADO),
                pedido_numero=p.numero,
                detalle=p.situacion_archivo[:255],
                usuario=quien or "Sin nombre",
            )

    messages.success(request, f"Se archivó {len(pedidos)} pedido(s): {', '.join(p.numero for p in pedidos)}.")
    return volver(request)

@permission_required("pedidos.desarchivar_pedido", raise_exception=True)
@require_POST
def desarchivar_pedidos(request):
    """Regresa a Activos con su estatus. Facturado y pagado se conservan."""
    pedidos = list(Pedido.objects.filter(pk__in=_ids_seleccionados(request), archivado=True))
    if not pedidos:
        messages.warning(request, "No seleccionaste ningún pedido del Archivo.")
        return volver(request)

    with transaction.atomic():
        for p in pedidos:
            p.desarchivar()
            MovimientoPedido.objects.create(
                accion=MovimientoPedido.Accion.DESARCHIVADO,
                pedido_numero=p.numero,
                usuario=quien_hace(request) or "Sin nombre",
            )

    messages.success(request, f"Regresó a Pedidos: {', '.join(p.numero for p in pedidos)}.")
    return volver(request)


@require_POST
def imprimir_fichas(request):
    """Fichas de los pedidos seleccionados, una por hoja."""
    pedidos = (
        Pedido.objects.filter(pk__in=_ids_seleccionados(request))
        .con_minutos().select_related("cliente").prefetch_related("partidas", "entregas", "pagos")
    )
    return render(request, "pedidos/imprimir_fichas.html", {"pedidos": pedidos, "ahora": timezone.localtime()})


def bitacora(request):
    return render(request, "pedidos/bitacora.html", {
        "movimientos": MovimientoPedido.objects.all()[:300],
    })


@require_POST
def cambiar_estado(request, pk):
    """
    Cambia el estatus a mano desde la lista (el sistema lo respeta).
    ENTREGADO es la excepción: se registra con fecha y cantidad.
    """
    pedido = get_object_or_404(Pedido, pk=pk)
    nuevo = request.POST.get("estado", "")

    if nuevo == Pedido.Estado.ENTREGADO and pedido.estado != nuevo:
        url = reverse("pedidos:registrar_entrega", args=[pedido.pk])
        siguiente = request.POST.get("next", "")
        return redirect(f"{url}?next={quote(siguiente)}" if siguiente else url)

    if nuevo not in Pedido.Estado.values:
        messages.error(request, "Estatus no válido.")
    elif nuevo != pedido.estado:
        anterior = pedido.get_estado_display()
        pedido.establecer_estado(nuevo, usuario=quien_hace(request))
        messages.success(request, f"Pedido {pedido.numero}: {anterior} → {pedido.get_estado_display()}.")

    return volver(request)

@require_http_methods(["GET", "POST"])
def detener(request, pk):
    """⛔ Detener o quitar. Conserva su estatus; queda puesto a mano (Control 25-nov, punto 16)."""
    pedido = get_object_or_404(Pedido, pk=pk)
    if request.method == "POST" and request.POST.get("accion") == "quitar":
        pedido.detenido, pedido.detenido_por, pedido.detenido_fecha_esperada = False, "", None
        detalle = "Ya no está detenido"
    else:
        form = DetenerForm(request.POST or None, instance=pedido)
        if request.method == "GET" or not form.is_valid():
            return render(request, "pedidos/ventana_detener.html", {"pedido": pedido, "form": form},
                          status=200 if request.method == "GET" else 400)
        pedido = form.save(commit=False)
        pedido.detenido = True
        fecha = pedido.detenido_fecha_esperada
        detalle = f"Detenido · {pedido.detenido_por}" + (f" · llega {fecha:%d/%m/%Y}" if fecha else "")
    pedido.detenido_manual = pedido.detenido
    pedido.save(update_fields=["detenido", "detenido_por", "detenido_fecha_esperada", "detenido_manual", "fecha_actualizacion"])
    MovimientoPedido.registrar(pedido, MovimientoPedido.Accion.EDITADO, quien_hace(request), detalle)
    return HttpResponse(status=204)


def registrar_entrega(request, pk):
    """ENTREGADO: solo a mano, con fecha y cantidad. Admite entregas parciales."""
    pedido = get_object_or_404(
        Pedido.objects.prefetch_related("entregas__partidas__partida", "partidas__entregas"), pk=pk
    )
    siguiente = request.POST.get("next") or request.GET.get("next") or ""

    if request.method == "POST":
        form = EntregaForm(request.POST, request.FILES, pedido=pedido)
        if form.is_valid():
            with transaction.atomic():
                entrega = form.save(commit=False)
                entrega.pedido = pedido
                entrega.registrada_por = quien_hace(request)
                entrega.save()
                EntregaPartida.objects.bulk_create(
                    EntregaPartida(entrega=entrega, partida=p, cantidad=c)
                    for p, c in form.cantidades.items() if c
                )

                pedido.actualizar_por_entregas()
                MovimientoPedido.registrar(pedido, MovimientoPedido.Accion.ENTREGA, entrega.registrada_por, entrega)
                # La guía es una sola con Envíos: aparece sola en el envío abierto del pedido
                from envios.servicios import guia_desde_la_ficha
                guia_desde_la_ficha(entrega)

            pedido = Pedido.objects.prefetch_related("entregas").get(pk=pedido.pk)
            if pedido.estado == Pedido.Estado.ENTREGADO:
                messages.success(request, f"Pedido {pedido.numero} entregado completo ({pedido.cantidad} pzas). Sale de Activos.")
            else:
                messages.success(
                    request,
                    f"Entrega parcial del pedido {pedido.numero}: entregado {pedido.cantidad_entregada} de {pedido.cantidad}.",
                )
            return volver(request, por_defecto=reverse("pedidos:detalle", args=[pedido.pk]))
    else:
        form = EntregaForm(pedido=pedido)

    return render(request, "pedidos/registrar_entrega.html", {
        "pedido": pedido,
        "form": form,
        "next": siguiente,
    })


@require_POST
def eliminar_entrega(request, pk):
    """Corrige una entrega capturada por error."""
    entrega = get_object_or_404(Entrega.objects.select_related("pedido"), pk=pk)
    pedido = entrega.pedido
    with transaction.atomic():
        entrega.quitar(quien_hace(request))
    messages.info(request, f"Se quitó la entrega de {entrega.cantidad} pzas del pedido {pedido.numero}.")
    return redirect("pedidos:registrar_entrega", pk=pedido.pk)


@require_GET
def numero_disponible(request):
    """Verificación en vivo del # de pedido en el formulario."""
    pedidos = Pedido.objects.numero(request.GET.get("numero")).select_related("cliente")
    excluir = request.GET.get("excluir", "")
    if excluir.isdigit():
        pedidos = pedidos.exclude(pk=excluir)
    existente = pedidos.first()
    if existente:
        return JsonResponse({"disponible": False, "mensaje": mensaje_numero_ocupado(existente)})
    return JsonResponse({"disponible": True})

NOTAS_MAX = 1000

@require_POST
def guardar_notas(request, pk):
    """Notas sin entrar a editar el pedido (lista y ficha). Se guardan al salir de la casilla y quedan en la bitácora."""
    pedido = get_object_or_404(Pedido, pk=pk)
    notas = request.POST.get("notas", "").strip()
    if len(notas) > NOTAS_MAX:
        return JsonResponse({"ok": False, "error": f"Máximo {NOTAS_MAX} caracteres."}, status=400)
    if notas != pedido.notas:
        anterior = pedido.notas
        pedido.notas = notas
        pedido.save(update_fields=["notas", "fecha_actualizacion"])
        MovimientoPedido.registrar(pedido, MovimientoPedido.Accion.NOTAS, quien_hace(request),
                                   f"«{anterior[:100]}» → «{notas[:100]}»")
    return JsonResponse({"ok": True})

@require_POST
def adjuntar(request, pk):
    """Notas y fotos: una foto (se comprime) o un PDF, 5 MB máximo."""
    pedido = get_object_or_404(Pedido, pk=pk)
    form = AdjuntoForm(request.POST, request.FILES)
    if form.is_valid():
        adjunto = form.save(commit=False)
        adjunto.pedido = pedido
        adjunto.nombre = Path(request.FILES["archivo"].name).name[:150]
        adjunto.subido_por = quien_hace(request)
        adjunto.save()
        MovimientoPedido.registrar(pedido, MovimientoPedido.Accion.ADJUNTO, adjunto.subido_por, adjunto.nombre)
        messages.success(request, f"Se adjuntó «{adjunto.nombre}».")
    else:
        messages.error(request, " ".join(form.errors.get("archivo", ["No se pudo adjuntar el archivo."])))
    return redirect("pedidos:detalle", pk=pedido.pk)


@require_POST
def quitar_adjunto(request, pk):
    adjunto = get_object_or_404(AdjuntoPedido.objects.select_related("pedido"), pk=pk)
    with transaction.atomic():
        MovimientoPedido.registrar(adjunto.pedido, MovimientoPedido.Accion.ADJUNTO_QUITADO, quien_hace(request), adjunto.nombre)
        adjunto.archivo.delete(save=False)
        adjunto.delete()
    messages.info(request, f"Se quitó «{adjunto.nombre}».")
    return redirect("pedidos:detalle", pk=adjunto.pedido_id)
