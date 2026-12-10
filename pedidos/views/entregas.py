"""Registrar y quitar entregas."""
from django.contrib import messages
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect, render

from django.urls import reverse
from django.views.decorators.http import require_POST

from ..forms import EntregaForm
from ..models import Entrega, EntregaPartida, MovimientoPedido, Pedido
from core.permisos import BORRAR_PEDIDOS, CAPTURAR_PEDIDOS, requiere_permiso
from core.roles import quien_hace
from .comun import volver


@requiere_permiso(CAPTURAR_PEDIDOS)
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


@requiere_permiso(BORRAR_PEDIDOS)
@require_POST
def eliminar_entrega(request, pk):
    """Corrige una entrega capturada por error."""
    entrega = get_object_or_404(Entrega.objects.select_related("pedido"), pk=pk)
    pedido = entrega.pedido
    with transaction.atomic():
        entrega.quitar(quien_hace(request))
    messages.info(request, f"Se quitó la entrega de {entrega.cantidad} pzas del pedido {pedido.numero}.")
    return redirect("pedidos:registrar_entrega", pk=pedido.pk)
