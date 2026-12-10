"""Ficha del pedido: ver, imprimir, notas y adjuntos."""
from pathlib import Path
from django.contrib import messages
from django.db import transaction
from django.db.models import Q
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render

from django.urls import reverse
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST
from django.views.generic import (
    DetailView,
)

from ..forms import AdjuntoForm
from ..models import MovimientoPedido, Pedido, AdjuntoPedido
from core.permisos import BORRAR_PEDIDOS, CAPTURAR_PEDIDOS, requiere_permiso
from core.roles import ADMIN_RUTAS, puede, quien_hace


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


def imprimir_ficha(request, pk):
    pedido = get_object_or_404(
        Pedido.objects.con_minutos().select_related("cliente").prefetch_related("partidas", "entregas", "pagos"), pk=pk
    )
    return render(request, "pedidos/imprimir_ficha.html", {
        "pedido": pedido,
        "ahora": timezone.localtime(),
    })


NOTAS_MAX = 1000


@requiere_permiso(CAPTURAR_PEDIDOS)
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


@requiere_permiso(CAPTURAR_PEDIDOS)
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


@requiere_permiso(BORRAR_PEDIDOS)
@require_POST
def quitar_adjunto(request, pk):
    adjunto = get_object_or_404(AdjuntoPedido.objects.select_related("pedido"), pk=pk)
    with transaction.atomic():
        MovimientoPedido.registrar(adjunto.pedido, MovimientoPedido.Accion.ADJUNTO_QUITADO, quien_hace(request), adjunto.nombre)
        adjunto.archivo.delete(save=False)
        adjunto.delete()
    messages.info(request, f"Se quitó «{adjunto.nombre}».")
    return redirect("pedidos:detalle", pk=adjunto.pedido_id)
