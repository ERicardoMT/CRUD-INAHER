"""Registrar y Editar pedido (con sus partidas)."""
from django.contrib import messages
from django.db import transaction
from django.http import JsonResponse
from django.shortcuts import redirect

from django.urls import reverse, reverse_lazy
from django.utils.decorators import method_decorator
from django.views.decorators.http import require_GET
from django.views.generic import (
    CreateView,
    UpdateView,
)

from ..catalogo import modelos_catalogo
from ..forms import PartidaFormSet, PedidoForm, mensaje_numero_ocupado
from ..models import Cliente, MovimientoPedido, Pedido
from core.permisos import CAPTURAR_PEDIDOS, requiere_permiso
from core.roles import EDITAR, puede, quien_hace


class PedidoFormMixin:
    """Formulario del pedido + sus partidas (lo comparten Registrar y Editar)."""
    model = Pedido
    form_class = PedidoForm
    template_name = "pedidos/pedido_form.html"
    success_url = reverse_lazy("pedidos:lista")

    @method_decorator(requiere_permiso(CAPTURAR_PEDIDOS))
    def dispatch(self, request, *args, **kwargs):
        return super().dispatch(request, *args, **kwargs)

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
