"""Catálogos para los formularios y Cargar ruta de pedido (regla 7)."""
import json

from django.contrib import messages
from django.db.models import Count
from django.http import JsonResponse
from django.shortcuts import get_object_or_404
from django.urls import reverse
from django.views.decorators.http import require_GET, require_POST

from core.roles import EDITAR, nombre_de, requiere
from pedidos.models import MovimientoPedido, Pedido

from .. import reglas, servicios
from ..models import ItemDesignacion, OperacionDetallada, OperacionMadre


@require_GET
def api_operaciones_detalladas(request):
    """Detalladas de esa madre y máquinas de sus tipos (en orden de preferencia)."""
    madre_id = request.GET.get("madre_id") or ""
    madre = OperacionMadre.objects.filter(pk=madre_id).first() if madre_id.isdigit() else None
    if not madre:
        return JsonResponse({"detalles": [], "maquinas": []})
    detalles = [
        {"id": d.pk, "nombre": d.nombre, "minutos_estandar": float(d.minutos_estandar),
         "usa_hoy": float(d.usa_hoy) if d.usa_hoy else None, "origen": d.usa_hoy_origen,
         "maquina_sugerida_id": d.maquina_sugerida_id, "especial": d.es_tarea_especial}
        for d in madre.detalles.filter(activa=True).select_related("madre", "tiempo_fijo").prefetch_related("escalones")
    ]
    sola = madre.maquina_sola()
    return JsonResponse({
        "detalles": detalles,
        "maquinas": [{"id": m.pk, "nombre": m.nombre} for m in madre.opciones_maquina()],
        "maquina_sola": sola.pk if sola else None,
    })


@require_GET
def api_pedido_info(request):
    pedido_id = request.GET.get("pedido_id") or ""
    pedido = Pedido.objects.filter(pk=pedido_id).prefetch_related("partidas").first() if pedido_id.isdigit() else None
    if not pedido:
        return JsonResponse({"error": "No existe"}, status=404)
    pasos = reglas.pasos_siguientes(pedido.pk)
    return JsonResponse({
        "descripcion": pedido.descripcion,
        "cantidad": pedido.cantidad,
        "fecha_salida": pedido.fecha_salida.strftime("%Y-%m-%d") if pedido.fecha_salida else "",
        "paso": pasos[None],
        "partidas": [
            {"id": x.pk, "cantidad": x.cantidad, "descripcion": x.descripcion, "paso": pasos.get(x.pk, 1)}
            for x in pedido.partidas.all()
        ],
    })


@require_GET
def api_ruta_pedido(request):
    """Partidas del pedido tal como se capturaron, y cuántas tareas vivas tiene ya cada una en Designación."""
    pedido_id = request.GET.get("pedido_id") or ""
    pedido = get_object_or_404(Pedido.objects.prefetch_related("partidas"), pk=pedido_id if pedido_id.isdigit() else 0)
    cargadas = dict(
        ItemDesignacion.objects.filter(reglas.Q_ACTIVA, pedido=pedido, partida__isnull=False)
        .values_list("partida").annotate(n=Count("pk"))
    )
    alerta = pedido.alerta_estado
    return JsonResponse({
        "id": pedido.pk,
        "numero": pedido.numero,
        "cantidad": pedido.cantidad,
        "estatus": pedido.get_estado_display(),
        "fecha_salida": pedido.fecha_salida.strftime("%d/%m/%y") if pedido.fecha_salida else "",
        "alerta": alerta["texto"],
        "alerta_clase": alerta["clase"],
        "partidas": [
            {"id": p.pk, "cantidad": p.cantidad, "descripcion": p.descripcion, "tareas": cargadas.get(p.pk, 0)}
            for p in pedido.partidas.all()
        ],
    })


def _leer_json(request):
    try:
        return json.loads(request.body or "null")
    except (json.JSONDecodeError, UnicodeDecodeError):
        return None


@require_POST
@requiere(EDITAR)
def api_minutos_ruta(request):
    """Min de cada paso de la vista previa, con los tiempos vigentes del catálogo (null = sin tiempo)."""
    pasos = _leer_json(request)
    if not isinstance(pasos, list):
        return JsonResponse({"ok": False, "error": "Datos inválidos."}, status=400)
    resultado = []
    for paso in pasos[:300]:
        paso = paso if isinstance(paso, dict) else {}
        detallada = (
            OperacionDetallada.objects.filter(madre__nombre=paso.get("madre", ""), nombre=paso.get("detallada", ""))
            .select_related("madre", "tiempo_fijo").prefetch_related("escalones").first()
        )
        try:
            cantidad = max(int(paso.get("cantidad") or 0), 0)
        except (TypeError, ValueError):
            cantidad = 0
        resultado.append(None if not detallada or detallada.sin_tiempo else detallada.minutos_para(cantidad))
    return JsonResponse({"ok": True, "minutos": resultado})


@require_POST
@requiere(EDITAR)
def cargar_ruta(request):
    """Crea las tareas de la vista previa (servicios.crear_tareas_de_ruta). Pide confirmar si ya hay tareas vivas."""
    datos = _leer_json(request)
    if not isinstance(datos, dict):
        return JsonResponse({"ok": False, "error": "Datos inválidos."}, status=400)

    pedido_id = str(datos.get("pedido_id") or "")
    pedido = Pedido.objects.carga_planta().filter(pk=pedido_id).first() if pedido_id.isdigit() else None
    if not pedido:
        return JsonResponse({"ok": False, "error": "El pedido no está activo."}, status=400)
    partidas = {p.pk: p for p in pedido.partidas.all()}
    grupos = [g for g in (datos.get("partidas") or []) if isinstance(g, dict)]
    empaquetar = datos.get("empaquetar") if isinstance(datos.get("empaquetar"), dict) else None
    if not any(g.get("pasos") for g in grupos) and not empaquetar:
        return JsonResponse({"ok": False, "error": "No hay pasos que cargar."}, status=400)
    if any(g.get("partida_id") not in partidas for g in grupos):
        return JsonResponse({"ok": False, "error": "Una partida no es de este pedido."}, status=400)

    # Con tareas vivas: pide confirmar antes de cargarla otra vez (lo borrado o ya archivado no cuenta, A1)
    repetidas = [partidas[g["partida_id"]].descripcion for g in grupos
                 if partidas[g["partida_id"]].items_designacion.filter(reglas.Q_ACTIVA).exists()]
    if repetidas and not datos.get("confirmar"):
        return JsonResponse({"ok": False, "confirmar": True, "repetidas": repetidas})

    creadas = servicios.crear_tareas_de_ruta(pedido, partidas, grupos, empaquetar)
    total = sum(t.minutos for t in creadas)
    sin_tiempo = sum(1 for t in creadas if t.sin_tiempo)
    MovimientoPedido.registrar(pedido, MovimientoPedido.Accion.RUTA, nombre_de(request.user),
                               f"{len(creadas)} tareas · {total} min · {sin_tiempo} sin tiempo")
    messages.success(
        request,
        f"Se agregaron {len(creadas)} tareas del pedido {pedido.numero}: {total} min · {sin_tiempo} sin tiempo · nacen sin persona.",
    )
    return JsonResponse({"ok": True, "creadas": len(creadas), "url": reverse("designaciones:hoy")})
