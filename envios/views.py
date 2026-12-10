"""Módulo Envíos · pantallas 1 a 5 (la 6, permisos, está en Configuración › Usuarios)."""
from datetime import timedelta
from functools import wraps

from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import permission_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from core.acceso import ENVIAR, es_de_piso, tipos_de_envio
from core.paginas import paginar
from core.roles import ADMIN_RUTAS, nombre_de, puede
from pedidos.models import Pedido, max_5mb, normalizar

from . import servicios
from .models import Envio, FotoEnvio

puede_enviar = permission_required(ENVIAR, raise_exception=True)
PLURAL = {Envio.Tipo.FORANEO: "foráneos", Envio.Tipo.LOCAL: "locales"}


def tipo_negado(request, tipo):
    """Cada quien hace solo los envíos que tiene prendidos (foráneo, local o los dos · 10-dic)."""
    if tipo in tipos_de_envio(request.user):
        return False
    messages.error(request, f"No tienes permiso de envíos {PLURAL.get(tipo, 'de ese tipo')}. Pídeselo al administrador.")
    return True


def es_admin(user):
    """Rol Administrador (o superusuario): corrige, regresa o elimina envíos ya cerrados."""
    return puede(user, ADMIN_RUTAS)


def solo_admin(vista):
    @wraps(vista)
    def envuelta(request, *args, **kwargs):
        if not es_admin(request.user):
            raise PermissionDenied
        return vista(request, *args, **kwargs)
    return envuelta


class EnvioForm(forms.ModelForm):
    class Meta:
        model = Envio
        fields = ["paqueteria", "paqueteria_otra", "guia", "cajas", "kg", "recoge", "nota"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for campo in self.fields.values():
            campo.required = False
        if self.instance.tipo == Envio.Tipo.LOCAL:
            for nombre in ["paqueteria", "paqueteria_otra", "guia", "cajas", "kg"]:
                del self.fields[nombre]
        else:
            del self.fields["recoge"]

    def clean(self):
        datos = super().clean()
        if "paqueteria" in self.fields and datos.get("paqueteria") != Envio.Paqueteria.OTRA:
            datos["paqueteria_otra"] = ""
        return datos


def _fotos(envio):
    """Las casillas de foto de la ficha, en orden, con la foto si ya se tomó."""
    tomadas = envio.fotos_por_tipo()
    nombres = {
        FotoEnvio.Tipo.PRODUCTO: ("bi-box-seam", "Producto dentro", "Foto del producto dentro de la caja abierta"),
        FotoEnvio.Tipo.CAJA: ("bi-camera", "Caja cerrada", "Foto de la caja cerrada con guía" if envio.tipo == Envio.Tipo.FORANEO else "Foto de la caja cerrada"),
        FotoEnvio.Tipo.COMPROBANTE: ("bi-person-vcard", "Comprobante", "Foto del comprobante de quien recoge"),
    }
    return [{"tipo": t, "icono": nombres[t][0], "corto": nombres[t][1], "largo": nombres[t][2],
             "foto": tomadas.get(t), "opcional": t not in envio.fotos_requeridas} for t in envio.fotos_casillas]


# ---------------------------------------------------------------- 1 · Por enviar hoy

@puede_enviar
def hoy(request):
    """Los cuadros de arriba (por salir · ya salieron · sin foto) filtran la lista; otro toque la muestra completa."""
    tipos = tipos_de_envio(request.user)
    # Los envíos ya empezados de un tipo que no hace, no le aparecen
    pendientes = [f for f in servicios.pendientes_de_hoy() if not f["envio"] or f["envio"].tipo in tipos]
    salieron = [servicios.fila_historial(e) for e in servicios.de_los_tipos(servicios.salieron_hoy(), tipos)]
    sin_foto = ([f for f in pendientes if f["fotos_faltan"]], [f for f in salieron if not f["fotos"]])
    listas = {
        "": (pendientes, salieron),
        "por_salir": (pendientes, []),
        "salieron": ([], salieron),
        "sin_foto": sin_foto,
    }
    ver = request.GET.get("ver", "")
    ver = ver if ver in listas else ""
    n_sin_foto = len(sin_foto[0]) + len(sin_foto[1])
    kpis = [
        {"clave": "por_salir", "valor": len(pendientes), "texto": "por salir", "tono": "",
         "vacio": "No hay pedidos por salir."},
        {"clave": "salieron", "valor": len(salieron), "texto": "ya salieron", "tono": "es-verde",
         "vacio": "Hoy todavía no sale ningún pedido."},
        {"clave": "sin_foto", "valor": n_sin_foto, "texto": "sin foto", "tono": "es-rojo" if n_sin_foto else "",
         "vacio": "Todos los envíos de hoy tienen foto."},
    ]
    mostrar_pendientes, mostrar_salieron = listas[ver]
    ya, despues = servicios.separar_por_salida(mostrar_pendientes)
    return render(request, "envios/hoy.html", {
        "hoy": timezone.localdate(),
        "cortes": servicios.horas_de_corte(),
        "pendientes": mostrar_pendientes,
        "grupos": [g for g in [("Hoy y atrasados", ya), ("Los que siguen", despues)] if g[1]],
        "salieron": mostrar_salieron,
        "kpis": kpis,
        "ver": ver,
        "filtro": next((k for k in kpis if k["clave"] == ver), None),
        "tipos": tipos,
    })


# ---------------------------------------------------------------- 2 · ¿Foráneo o local?

@puede_enviar
def elegir(request, pk):
    """Sin JavaScript (o desde un enlace): la misma pregunta en su propia pantalla."""
    pedido = get_object_or_404(Pedido, pk=pk)
    abierto = pedido.envios.filter(cerrado_en__isnull=True).first()
    if abierto:
        return redirect("envios:ficha", pk=abierto.pk)
    return render(request, "envios/elegir.html", {"pedido": pedido, "tipos": tipos_de_envio(request.user)})


@require_POST
@puede_enviar
def tipo(request, pk):
    pedido = get_object_or_404(Pedido, pk=pk)
    nuevo = request.POST.get("tipo")
    if nuevo not in Envio.Tipo.values:
        messages.error(request, "Elige foráneo o local.")
        return redirect("envios:hoy")
    if tipo_negado(request, nuevo):
        return redirect("envios:hoy")
    with transaction.atomic():
        # Candado sobre el pedido: dos toques al mismo tiempo no abren dos envíos
        # (MySQL no aplica la restricción «un envío abierto por pedido»)
        Pedido.objects.select_for_update().filter(pk=pedido.pk).first()
        envio = pedido.envios.filter(cerrado_en__isnull=True).first()
        if envio and tipo_negado(request, envio.tipo):  # no cambia el de otro tipo
            return redirect("envios:hoy")
        if envio:
            envio.tipo = nuevo
            envio.save(update_fields=["tipo"])
        else:
            envio = Envio.objects.create(pedido=pedido, tipo=nuevo, creado_por=nombre_de(request.user))
    return redirect("envios:ficha", pk=envio.pk)


# ---------------------------------------------------------------- 3 y 4 · Ficha foráneo / local

@puede_enviar
def ficha(request, pk):
    envio = Envio.objects.select_related("pedido__cliente", "entrega").filter(pk=pk).first()
    if not envio:  # p. ej. un enlace o pestaña vieja de un envío que el administrador eliminó
        messages.info(request, "Ese envío ya no existe (se eliminó o se volvió a crear). Toca el pedido otra vez aquí.")
        return redirect("envios:hoy")
    if tipo_negado(request, envio.tipo):
        return redirect("envios:hoy")
    pedido = Pedido.objects.prefetch_related(
        "partidas", "items_designacion__operacion_madre", "items_designacion__quien", "items_designacion__designacion",
    ).get(pk=envio.pedido_id)
    if not envio.cerrado:
        envio.traer_guia_del_pedido()
    datos = None
    if request.method == "POST":
        datos = request.POST.copy()
        datos["guia"] = (datos.get("guia") or "").replace(" ", "").upper()  # «PX 7741 0093» → «PX77410093»
    form = EnvioForm(datos, instance=envio)
    empaque = servicios.empaque_de(pedido)
    quien = nombre_de(request.user)
    admin = es_admin(request.user)
    editable = not envio.cerrado or admin  # ya enviado: solo el administrador corrige datos y fotos

    if request.method == "POST" and editable:
        error_foto = False
        for t in envio.fotos_casillas:
            archivo = request.FILES.get(f"foto_{t}")
            if archivo:
                try:
                    max_5mb(archivo)
                    servicios.guardar_foto(envio, t, archivo, quien)
                except (ValidationError, OSError, ValueError) as e:
                    error_foto = True
                    messages.error(request, f"No se pudo guardar la foto: {getattr(e, 'messages', [e])[0]}")
        if form.is_valid() and envio.cerrado:
            faltan = envio.datos_faltan()  # con lo que se acaba de escribir
            if faltan:  # se queda en la ficha con lo que escribió
                messages.error(request, f"No se guardó: falta {', '.join(faltan)}.")
            else:
                form.save()
                envio.pasar_guia_a_la_entrega()  # la corrección también se ve en la ficha del pedido
                messages.success(request, "Cambios guardados.")
                return redirect("envios:ficha", pk=envio.pk)
        elif form.is_valid():
            form.save()
            if request.POST.get("accion") == "enviar" and not error_foto:
                envio.refresh_from_db()
                faltan = envio.datos_faltan()
                if faltan or envio.fotos_faltan:
                    partes = ([f"falta {', '.join(faltan)}"] if faltan else []) + (
                        [f"faltan {len(envio.fotos_faltan)} foto(s)"] if envio.fotos_faltan else [])
                    messages.error(request, "No se puede marcar: " + " y ".join(partes) + ".")
                else:
                    servicios.cerrar(envio, quien)
                    hecho = "enviado" if envio.tipo == Envio.Tipo.FORANEO else "entregado"
                    messages.success(request, f"Pedido {pedido.numero} {hecho}.")
                    return redirect("envios:hoy")
            elif not error_foto:
                messages.success(request, "Guardado.")  # «Guardar sin enviar» y cada foto avisan (A11, 09-dic)
            return redirect("envios:ficha", pk=envio.pk)

    faltan_fotos = len(envio.fotos_faltan)
    faltan_datos = envio.faltantes()
    paso = servicios.paso_de(envio, empaque)
    orden = [p for p, _ in servicios.PASOS]
    return render(request, "envios/ficha.html", {
        "envio": envio,
        "pedido": pedido,
        "form": form,
        "fotos": _fotos(envio),
        "es_admin": admin,
        "editable": editable,
        "cambia_tipo": len(tipos_de_envio(request.user)) > 1,  # solo si hace los dos
        "faltan_fotos": faltan_fotos,
        "faltan_datos": faltan_datos,
        "puede_cerrar": not faltan_fotos and not faltan_datos,
        "pasos": [{"clave": c, "nombre": ("Entregado" if c == servicios.ENVIADO and envio.tipo == Envio.Tipo.LOCAL else n),
                   "hecho": orden.index(c) <= orden.index(paso), "actual": c == paso} for c, n in servicios.PASOS],
        "paqueterias": Envio.Paqueteria.choices,
        "resumen": " · ".join(f"{p.cantidad} · {p.descripcion}" for p in pedido.partidas.all()[:2]),
    })


@require_POST
@puede_enviar
def quitar_foto(request, pk, tipo):
    """Eliminar una foto mal tomada: quien puede enviar, mientras el envío siga abierto; ya enviado, solo el administrador."""
    envio = get_object_or_404(Envio, pk=pk)
    if tipo_negado(request, envio.tipo):
        return redirect("envios:hoy")
    if envio.cerrado and not es_admin(request.user):
        messages.error(request, "El envío ya se cerró: sus fotos solo las corrige el administrador.")
    elif servicios.quitar_foto(envio, tipo):
        hacer = "entregar" if envio.tipo == Envio.Tipo.LOCAL else "enviar"
        messages.info(request, "Foto eliminada." if envio.cerrado else f"Foto eliminada. Tómala otra vez para poder {hacer}.")
    return redirect("envios:ficha", pk=envio.pk)


def _pedido_archivado(request, envio):
    if envio.pedido.archivado:
        messages.error(request, f"El pedido {envio.pedido.numero} ya está archivado: desarchívalo primero.")
        return True
    return False


@require_POST
@puede_enviar
@solo_admin
def regresar(request, pk):
    """Administrador: el envío ya cerrado vuelve a «Por enviar hoy» (se quita su entrega)."""
    envio = get_object_or_404(Envio.objects.select_related("pedido"), pk=pk)
    if not envio.cerrado or _pedido_archivado(request, envio):
        return redirect("envios:ficha", pk=envio.pk)
    if envio.pedido.envios.filter(cerrado_en__isnull=True).exists():
        messages.error(request, f"El pedido {envio.pedido.numero} ya tiene otro envío abierto: termina o elimina ese primero.")
        return redirect("envios:ficha", pk=envio.pk)
    servicios.regresar(envio, nombre_de(request.user))
    messages.success(request, f"Pedido {envio.pedido.numero} regresado a «Por enviar». Sus datos y fotos se conservan.")
    return redirect("envios:ficha", pk=envio.pk)


@require_POST
@puede_enviar
@solo_admin
def eliminar(request, pk):
    """Administrador: borra el envío y sus fotos; si ya había salido, el pedido vuelve a quedar sin entregar."""
    envio = get_object_or_404(Envio.objects.select_related("pedido"), pk=pk)
    if envio.cerrado and _pedido_archivado(request, envio):
        return redirect("envios:ficha", pk=envio.pk)
    numero = envio.pedido.numero
    servicios.eliminar(envio, nombre_de(request.user))
    messages.success(request, f"Envío del pedido {numero} eliminado.")
    return redirect("envios:hoy")


# ---------------------------------------------------------------- 5 · Historial

@puede_enviar
def historial(request):
    q = (request.GET.get("q") or "").strip()
    suyas = servicios.de_los_tipos(servicios.historial(), tipos_de_envio(request.user))
    entregas = suyas
    if q:
        clave = normalizar(q)
        entregas = entregas.filter(
            Q(pedido__numero__icontains=q) | Q(pedido__cliente__nombre__icontains=q)
            | Q(guia__icontains=clave.upper()) | Q(pedido__busqueda__icontains=clave)
        )
    pagina, _ = paginar(request, entregas)
    filas = [servicios.fila_historial(e) for e in pagina]

    hoy = timezone.localdate()
    inicio = hoy - timedelta(days=hoy.weekday())
    semana = [servicios.fila_historial(e) for e in suyas.filter(fecha__gte=inicio)]
    return render(request, "envios/historial.html", {
        "q": q,
        "filas": filas,
        "pagina": pagina,
        "hoy": hoy,
        "ayer": hoy - timedelta(days=1),
        "semana": {
            "foraneos": sum(1 for f in semana if not f["local"]),
            "locales": sum(1 for f in semana if f["local"]),
            "sin_foto": sum(1 for f in semana if not f["fotos"]),
        },
    })


@puede_enviar
def ver_entrega(request, pk):
    """Del historial: el envío con sus fotos (o la ficha del pedido si se registró allá)."""
    envio = Envio.objects.filter(entrega_id=pk).first()
    if envio:
        return redirect("envios:ficha", pk=envio.pk)
    from pedidos.models import Entrega

    entrega = get_object_or_404(Entrega, pk=pk)
    if es_de_piso(request.user):
        messages.info(request, f"El envío del pedido {entrega.pedido.numero} se registró en la ficha del pedido, sin fotos.")
        return redirect("envios:historial")
    return redirect("pedidos:detalle", pk=entrega.pedido_id)
