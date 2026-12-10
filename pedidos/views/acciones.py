"""Eliminar, archivar, desarchivar, cambiar estatus y detener."""
from django.contrib import messages
from django.db import transaction
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from urllib.parse import quote
from django.core.exceptions import ValidationError

from django.urls import reverse
from django.views.decorators.http import require_POST, require_http_methods

from borrados.servicios import mandar_a_borrados
from ..forms import DetenerForm
from ..models import MovimientoPedido, Pedido, texto_seguro
from django.contrib.auth.decorators import permission_required
from core.permisos import BORRAR_PEDIDOS, CAPTURAR_PEDIDOS, requiere_permiso
from core.roles import quien_hace
from .comun import ids_seleccionados, volver


@requiere_permiso(BORRAR_PEDIDOS)
def eliminar_pedidos(request, pk=None):
    """
    Eliminar = sale de todos lados (Pedidos, Designación, Eficiencia, Archivo, Envíos), con todas sus tareas,
    y pasa a Borrados, de donde se puede restaurar. Pide confirmar y deja en la bitácora quién lo eliminó.
    """
    ids = [pk] if pk else ids_seleccionados(request)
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


@requiere_permiso(BORRAR_PEDIDOS)
@require_POST
def archivar_pedidos(request):
    """
    Archivar = mandar al Archivo (sale de Activos, de la carga de planta y de Designación).
    Si no está terminado o tiene tareas sin ✓ pregunta: Ya se terminó / No se terminó (con motivo).
    """
    pedidos = list(Pedido.objects.filter(pk__in=ids_seleccionados(request), archivado=False))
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
    pedidos = list(Pedido.objects.filter(pk__in=ids_seleccionados(request), archivado=True))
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


@requiere_permiso(CAPTURAR_PEDIDOS)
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


@requiere_permiso(CAPTURAR_PEDIDOS)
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
