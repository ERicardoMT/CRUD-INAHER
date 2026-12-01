"""Pantalla móvil para preparar envíos con permiso individual «Puede enviar»."""
from django.contrib import messages
from django.contrib.auth.decorators import login_required, permission_required
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.http import FileResponse, HttpResponseForbidden
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_http_methods

from pedidos.models import Pedido

from .evidencias import guardar_evidencias, preparar_firma, preparar_fotos
from .forms import EnvioForm
from .models import Envio, EvidenciaEnvio, MovimientoEnvio


puede_enviar = permission_required("envios.puede_enviar", raise_exception=True)


def _movimiento(envio, accion, usuario, detalle=""):
    MovimientoEnvio.objects.create(
        envio=envio, accion=accion, usuario=usuario, detalle=detalle[:255],
    )


def _contexto(envio):
    """La evidencia más reciente de cada tipo; los archivos anteriores no se pierden."""
    ultimas = {}
    if envio and envio.pk:
        for evidencia in envio.evidencias.select_related("capturada_por").all():
            ultimas.setdefault(evidencia.tipo, evidencia)
    return {
        "producto": ultimas.get(EvidenciaEnvio.Tipo.PRODUCTO),
        "caja": ultimas.get(EvidenciaEnvio.Tipo.CAJA),
        "firma": ultimas.get(EvidenciaEnvio.Tipo.FIRMA),
    }


@login_required
@puede_enviar
def lista(request):
    destino = request.GET.get("tipo", Envio.Tipo.FORANEO)
    if destino not in Envio.Tipo.values:
        destino = Envio.Tipo.FORANEO
    hoy = timezone.localdate()
    activos = (
        Envio.objects.exclude(estado__in=Envio.FINALES)
        .filter(tipo=destino)
        .select_related("pedido", "creado_por")
        .order_by("fecha_programada", "pedido_numero", "pk")
    )
    ocupados = Envio.objects.exclude(estado__in=Envio.FINALES).values("pedido_id")
    pedidos = (
        Pedido.objects.activos()
        .filter(Q(fecha_salida__lte=hoy) | Q(fecha_salida__isnull=True))
        .exclude(pk__in=ocupados)
        .select_related("cliente")
        .order_by("fecha_salida", "numero")[:100]
    )
    return render(request, "envios/lista.html", {
        "destino": destino, "hoy": hoy, "activos": activos, "pedidos": pedidos,
        "cantidad_pendiente": activos.count(),
    })


@login_required
@puede_enviar
@require_http_methods(["GET", "POST"])
def nuevo(request, pk):
    pedido = get_object_or_404(Pedido.objects.activos(), pk=pk)
    existente = Envio.objects.filter(pedido=pedido).exclude(estado__in=Envio.FINALES).first()
    if existente:
        return redirect("envios:editar", pk=existente.pk)

    destino = request.GET.get("tipo", Envio.Tipo.FORANEO)
    if destino not in Envio.Tipo.values:
        destino = Envio.Tipo.FORANEO
    form = EnvioForm(request.POST if request.method == "POST" else None, initial={
        "tipo": destino, "fecha_programada": pedido.fecha_salida or timezone.localdate(),
        "cantidad": pedido.cantidad_por_entregar or pedido.cantidad or 1,
    })
    if request.method == "POST" and form.is_valid():
        envio = form.save(commit=False)
        envio.pedido, envio.creado_por = pedido, request.user
        envio.pedido_numero = pedido.numero
        envio.cliente_nombre = pedido.cliente.nombre if pedido.cliente_id else ""
        try:
            with transaction.atomic():
                envio.full_clean()
                envio.save()
                _movimiento(envio, "CREADO", request.user, "Registro de envío creado.")
        except (ValidationError, IntegrityError):
            # Los duplicados de un envío pendiente se comprueban en la BD.
            messages.error(request, "No se pudo crear el envío. Comprueba que no exista otro pendiente.")
        else:
            messages.success(request, "Envío creado. Completa los datos y adjunta las evidencias.")
            return redirect("envios:editar", pk=envio.pk)
    return render(request, "envios/editar.html", {
        "form": form, "pedido": pedido, "envio": None, "evidencias": {},
    })


@login_required
@puede_enviar
@require_http_methods(["GET", "POST"])
def editar(request, pk):
    envio = get_object_or_404(
        Envio.objects.select_related("pedido", "creado_por", "enviado_por"), pk=pk,
    )
    cerrado = envio.estado in Envio.FINALES
    if request.method == "POST" and cerrado:
        return HttpResponseForbidden("Un envío finalizado es de solo lectura.")

    form = EnvioForm(request.POST if request.method == "POST" else None, instance=envio)
    if request.method == "POST":
        accion = request.POST.get("accion")
        if accion not in ("guardar", "listo", "finalizar"):
            messages.error(request, "Acción desconocida.")
        elif form.is_valid():
            try:
                fotos = preparar_fotos(request.FILES)
                firma = preparar_firma(request.POST.get("firma_data", ""))
                with transaction.atomic():
                    envio = form.save()
                    guardar_evidencias(envio, request.user, fotos, firma)
                    if accion == "listo":
                        envio.marcar_listo()
                        _movimiento(envio, "LISTO", request.user, "Empaque listo para salir.")
                    elif accion == "finalizar":
                        envio.marcar_finalizado(request.user)
                        _movimiento(envio, "FINALIZADO", request.user, envio.get_estado_display())
                    else:
                        _movimiento(envio, "GUARDADO", request.user, "Información y evidencias actualizadas.")
            except ValidationError as exc:
                messages.error(request, "; ".join(exc.messages))
            else:
                messages.success(request, "Envío actualizado correctamente.")
                return redirect("envios:editar", pk=envio.pk)

    return render(request, "envios/editar.html", {
        "form": form, "envio": envio, "pedido": envio.pedido,
        "evidencias": _contexto(envio), "cerrado": cerrado,
        "movimientos": envio.movimientos.select_related("usuario")[:12],
    })


@login_required
@puede_enviar
def historial(request):
    buscar = request.GET.get("q", "").strip()[:80]
    registros = Envio.objects.filter(estado__in=Envio.FINALES).select_related("enviado_por")
    if buscar:
        registros = registros.filter(
            Q(pedido_numero__icontains=buscar) |
            Q(cliente_nombre__icontains=buscar) |
            Q(guia__icontains=buscar)
        )
    return render(request, "envios/historial.html", {
        "envios": registros.order_by("-enviado_en", "-pk")[:200], "buscar": buscar,
    })


@login_required
@puede_enviar
def evidencia(request, pk):
    """Acceso autenticado a fotografías y firmas; nunca se enlaza el MEDIA_URL."""
    archivo = get_object_or_404(EvidenciaEnvio, pk=pk)
    nombre = archivo.archivo.name.lower()
    tipo = "image/png" if nombre.endswith(".png") else "image/jpeg"
    return FileResponse(archivo.archivo.open("rb"), content_type=tipo)
