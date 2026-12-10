"""Lo que comparten las vistas de Designación: datos de la pantalla, respuestas y Deshacer."""
from datetime import timedelta

from django.contrib import messages
from django.http import JsonResponse
from django.shortcuts import redirect
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils import timezone

from core.permisos import es_ajax
from core.roles import nombre_de, permisos_de
from pedidos.models import Pedido

from .. import reglas, servicios
from ..models import Maquina, Operario

DESHACER_SEGUNDOS = 10
BORRAR_SIN_ESCRIBIR = 10  # más tareas, o de más de un pedido, piden escribir BORRAR (N4, 09-dic)


def orden_de(request):
    orden = request.GET.get("orden") or request.POST.get("orden") or "urgencia"
    return orden if orden in reglas.ORDENES else "urgencia"


def a_la_pantalla(request):
    return redirect(f"{reverse('designaciones:hoy')}?orden={orden_de(request)}")


def datos_pantalla(request):
    """Lo que necesitan la pantalla y los fragmentos que se recargan al editar un renglón."""
    orden = orden_de(request)
    maquinas = list(Maquina.objects.filter(activa=True))
    tareas = reglas.preparar(reglas.tareas_activas(), maquinas)
    turno = reglas.turno_minutos()
    ordenadas = reglas.ordenar(tareas, orden)
    return {
        "tareas": ordenadas,
        "grupos": reglas.agrupar(ordenadas, orden),
        "por_pedido": orden == "urgencia",
        "tarjetas": reglas.tarjetas(tareas),
        "carga": reglas.carga_por_persona(tareas, turno),
        "turno": turno,
        "orden": orden,
        "ordenes": reglas.ORDENES,
        "operarios": Operario.objects.filter(activo=True).order_by("orden", "nombre"),
        "maquinas": maquinas,
        "permisos": permisos_de(request.user),
        "resumen_dia": reglas.resumen_nuevo_dia(tareas),
        "manana": list(reglas.tareas_activas(con_las_de_manana=True).filter(para_manana=True)),
    }


def fragmentos(request):
    """Tabla, tarjetas y los dos paneles de carga ya calculados, para reemplazarlos sin recargar la página."""
    datos = datos_pantalla(request)
    return {
        "ok": True,
        # Firma: si no cambió, la pantalla no vuelve a dibujar la tabla en el refresco automático
        "firma": reglas.firma(),
        "tabla": render_to_string("designaciones/_filas.html", datos, request=request),
        "tarjetas": render_to_string("designaciones/_tarjetas.html", datos, request=request),
        "carga": render_to_string("designaciones/_carga.html", {**datos, "vista": "asignada"}, request=request),
        "avance": render_to_string("designaciones/_carga.html", {**datos, "vista": "avance"}, request=request),
    }


def respuesta(request, mensaje=None):
    if es_ajax(request) and request.POST.get("ligero"):  # p. ej. desde la ficha del pedido: no necesita la tabla
        return JsonResponse({"ok": True})
    if es_ajax(request):
        datos = fragmentos(request)
        if mensaje:
            datos["mensaje"] = mensaje
        return JsonResponse(datos)
    if mensaje:
        messages.success(request, mensaje)
    return a_la_pantalla(request)


def error(request, texto):
    if es_ajax(request):
        return JsonResponse({"ok": False, "error": texto}, status=400)
    messages.error(request, texto)
    return a_la_pantalla(request)


def ids_marcados(request):
    return [i for i in request.POST.getlist("item_ids") if i.isdigit()]


# ---------------------------------------------------------------- Borrar con Deshacer (10 s)

def deshacer_vigente(request):
    copia = request.session.get("designacion_deshacer")
    if not copia:
        return None
    restan = copia["vence"] - timezone.now().timestamp()
    if restan <= 0:
        request.session.pop("designacion_deshacer", None)
        return None
    return {"cuantas": copia["cuantas"], "segundos": int(restan) + 1}


def quitar_con_deshacer(request, tareas):
    """Manda las tareas a Borrados y deja Deshacer en la sesión. Regresa cuántas se quitaron."""
    borrado = servicios.quitar_tareas(tareas, nombre_de(request.user))
    if not borrado:
        return 0
    request.session["designacion_deshacer"] = {
        "borrado": borrado.pk,
        "cuantas": borrado.tareas,
        "vence": (timezone.now() + timedelta(seconds=DESHACER_SEGUNDOS)).timestamp(),
    }
    return borrado.tareas


def pedidos_para_ruta():
    """Pedidos activos: primero los que no tienen tareas vivas («ya tiene ruta» solo con tareas vivas), por fecha de salida."""
    pedidos = list(Pedido.objects.carga_planta().con_ruta())
    lejana = timezone.localdate().replace(year=9999)
    pedidos.sort(key=lambda p: (p.tiene_ruta, p.fecha_salida or lejana, p.numero))
    return pedidos
