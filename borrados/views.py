from django.contrib import messages
from django.contrib.auth.decorators import permission_required
from django.db import IntegrityError
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from core.roles import nombre_de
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
    try:
        pedido = servicios.restaurar(borrado)
    except (ValueError, IntegrityError) as exc:
        messages.error(request, f"No se restauró el pedido #{borrado.numero}. {exc}")
        return redirect("borrados:lista")
    MovimientoPedido.registrar(pedido, MovimientoPedido.Accion.EDITADO, nombre_de(request.user), "Restaurado desde Borrados")
    messages.success(request, f"El pedido #{pedido.numero} regresó con sus {borrado.tareas} tarea(s).")
    return redirect("pedidos:detalle", pk=pedido.pk)


@require_POST
@permission_required(PERMISO, raise_exception=True)
def borrar(request, pk):
    borrado = get_object_or_404(PedidoBorrado, pk=pk)
    servicios.borrar_para_siempre(borrado)
    messages.success(request, f"El pedido #{borrado.numero} se borró para siempre.")
    return redirect("borrados:lista")
