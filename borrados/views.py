from django.contrib import messages
from django.contrib.auth.decorators import permission_required
from django.db import IntegrityError
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from core.roles import nombre_de
from designaciones.servicios import sincronizar_pedidos
from pedidos.models import MovimientoPedido

from . import servicios
from .models import PedidoBorrado

PERMISO = "borrados.administrar_borrados"


@permission_required(PERMISO, raise_exception=True)
def lista(request):
    borrados = PedidoBorrado.objects.defer("datos")
    return render(request, "borrados/lista.html", {"borrados": borrados})


@require_POST
@permission_required(PERMISO, raise_exception=True)
def restaurar(request, pk):
    borrado = get_object_or_404(PedidoBorrado, pk=pk)
    que = f"las tareas de #{borrado.numero}" if borrado.es_de_tareas else f"el pedido #{borrado.numero}"
    try:
        pedidos = servicios.restaurar(borrado)
    except (ValueError, IntegrityError) as exc:
        messages.error(request, f"No se restauró {que}. {exc}")
        return redirect("borrados:lista")
    quien = nombre_de(request.user)
    if borrado.es_de_tareas:
        sincronizar_pedidos(*pedidos)
        for pedido in pedidos:
            MovimientoPedido.registrar(pedido, MovimientoPedido.Accion.RUTA, quien, "Tareas restauradas desde Borrados")
        messages.success(request, f"Regresaron {borrado.tareas} tarea(s) a Designación de HOY.")
        return redirect("designaciones:hoy")
    pedido = pedidos[0]
    MovimientoPedido.registrar(pedido, MovimientoPedido.Accion.EDITADO, quien, "Restaurado desde Borrados")
    messages.success(request, f"El pedido #{pedido.numero} regresó con sus {borrado.tareas} tarea(s).")
    return redirect("pedidos:detalle", pk=pedido.pk)


@require_POST
@permission_required(PERMISO, raise_exception=True)
def borrar(request, pk):
    borrado = get_object_or_404(PedidoBorrado, pk=pk)
    servicios.borrar_para_siempre(borrado)
    messages.success(request, f"Se borró para siempre: {borrado.get_tipo_display().lower()} #{borrado.numero}.")
    return redirect("borrados:lista")
