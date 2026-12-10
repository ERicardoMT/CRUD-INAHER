"""Listado de pedidos: filtros, orden, imprimir, exportar, fichas seleccionadas y bitácora."""
from datetime import date
from django.http import HttpResponse
from django.shortcuts import render

from django.utils import timezone
from django.views.decorators.http import require_POST
from django.views.generic import (
    ListView,
)
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from eficiencia.calculos import COLUMNAS_COSTO, VER_COSTOS, costos_de, poner_costos
from ..models import MovimientoPedido, Pedido, porcentaje
from core.excel import fila_segura, guardar
from core.paginas import con_parametros, paginar
from .comun import ids_seleccionados, minutos_a_horas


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
        # Solo los renglones que se pintan, y con una sola consulta para todos
        varias = [p for p in filas if len(p.partidas.all()) > 1]
        minutos = Pedido.minutos_por_partida(varias) if varias else {}
        for p in filas:
            p.avance_por_partida = p.avance_partidas(minutos) if p in varias else []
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
        ws.append(fila_segura([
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
        ] + [p.notas] + (costos_de(p) if ver_costos else [])))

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
    guardar(wb, respuesta)
    return respuesta


@require_POST
def imprimir_fichas(request):
    """Fichas de los pedidos seleccionados, una por hoja."""
    pedidos = (
        Pedido.objects.filter(pk__in=ids_seleccionados(request))
        .con_minutos().select_related("cliente").prefetch_related("partidas", "entregas", "pagos")
    )
    return render(request, "pedidos/imprimir_fichas.html", {"pedidos": pedidos, "ahora": timezone.localtime()})


def bitacora(request):
    return render(request, "pedidos/bitacora.html", {
        "movimientos": MovimientoPedido.objects.all()[:300],
    })
