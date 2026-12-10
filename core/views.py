from datetime import timedelta

from django.utils import timezone
from django.contrib import messages
from django.contrib.auth.decorators import permission_required
from django.http import Http404, HttpResponse, JsonResponse
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme
from django.shortcuts import render, redirect, get_object_or_404
from django.views.decorators.http import require_http_methods, require_POST

from pedidos.models import Pedido
from designaciones.models import Operario, Maquina, OperacionMadre, OperacionDetallada
from .permisos import CATALOGOS, CONFIGURACION, requiere_permiso
from .roles import quien_hace
from tiempos.calculos import guardar_tiempo_fijo, resumen_operaciones
from .forms import ConfiguracionForm, MaquinaForm, OperacionMadreForm, OperacionDetalladaForm
from .models import Configuracion, DiaInhabil
from django.db.models import ProtectedError


MODULOS = [
    {
        "slug": "designacion-diaria",
        "titulo": "Designación diaria",
        "descripcion": "Organiza las tareas, personas, operaciones y máquinas de cada jornada.",
        "icono": "bi-calendar2-check",
    },
    {
        "slug": "eficiencia",
        "titulo": "Eficiencia",
        "descripcion": "Consulta la captura de producción y los indicadores de desempeño.",
        "icono": "bi-speedometer2",
    },
    {
        "slug": "estudio-de-tiempos",
        "titulo": "Estudio de tiempos",
        "descripcion": "Organiza las mediciones y los tiempos estándar de las operaciones.",
        "icono": "bi-stopwatch",
    },
    {
        "slug": "por-operacion",
        "titulo": "Por operación",
        "descripcion": "Lista de trabajo de hoy por operación, máquina o persona, para imprimir.",
        "icono": "bi-list-check",
    },
    {
        "slug": "catalogos",
        "titulo": "Catálogos / Config",
        "descripcion": "Administra personas, máquinas, operaciones y tiempos estándar.",
        "icono": "bi-sliders",
    },
    {
        "slug": "historico-reportes",
        "titulo": "Archivo",
        "descripcion": "Pedidos archivados, seguimiento comercial y tareas cerradas.",
        "icono": "bi-archive",
    },
]

TARJETAS_INICIO = [
    {"clave": "todos", "titulo": "Pedidos registrados", "texto": "Todos los pedidos vigentes",
     "icono": "bi-clipboard-data", "color": "icon-blue"},
    {"clave": "en_proceso", "titulo": "En proceso", "texto": "Pedidos con estado en proceso",
     "icono": "bi-arrow-repeat", "color": "icon-teal"},
    {"clave": "terminados", "titulo": "Terminados", "texto": "Pedidos marcados como terminados",
     "icono": "bi-check2-circle", "color": "icon-green"},
]

def inicio(request):
    # El trabajador que solo tiene su lista entra directo a «Mi lista de hoy»
    from designaciones.mi_lista import entrada
    directo = entrada(request)
    if directo:
        return directo
    tarjetas = [{**t, "valor": Pedido.objects.por_filtro(t["clave"]).count()} for t in TARJETAS_INICIO]
    return render(request, "core/inicio.html", {"tarjetas": tarjetas, "modulos": MODULOS})

def modulo_pendiente(request, slug):
    if slug == "catalogos":
        return redirect("core:catalogos")
    if slug == "historico-reportes":
        return redirect("archivo:pedidos")
    if slug == "eficiencia":
        return redirect("eficiencia:tareas")
    if slug == "por-operacion":
        return redirect("lista_trabajo:lista")

    modulo = next((item for item in MODULOS if item["slug"] == slug), None)
    if modulo is None:
        raise Http404("El módulo solicitado no existe.")
    return render(request, "core/modulo_pendiente.html", {"modulo": modulo})

def catalogos_config(request):
    operarios = Operario.objects.select_related("usuario").order_by("-activo", "orden", "nombre")
    maquinas = Maquina.objects.all().order_by("tipo", "nombre")
    madres = OperacionMadre.objects.all().order_by("nombre")
    detalladas = (
        OperacionDetallada.objects.select_related("madre", "maquina_sugerida", "tiempo_fijo")
        .prefetch_related("escalones").order_by("madre__nombre", "nombre")
    )
    # Usa HOY y de dónde sale: lo mismo que Estudio de tiempos (regla 10)
    fuentes = {fila["operacion"].pk: fila for fila in resumen_operaciones()}

    contexto = {
        "operarios": operarios,
        "maquinas": maquinas,
        "madres": madres,
        "detalladas": [{"objeto": op, "fila": fuentes.get(op.pk)} for op in detalladas],
        "kpis": {
            "total_operarios": operarios.count(),
            "total_maquinas": maquinas.count(),
            "total_madres": madres.count(),
            "total_detalladas": detalladas.count(),
            "confiables": sum(1 for fila in fuentes.values() if fila["validas"] >= 3),
        },
        "form_maquina": MaquinaForm(),
        "form_detallada": OperacionDetalladaForm(),
        "form_config": ConfiguracionForm(instance=Configuracion.actual()),
        "tarifas_operarios": operarios.filter(activo=True),
        "tarifas_maquinas": maquinas.filter(activa=True),
        "dias_inhabiles": DiaInhabil.objects.filter(fecha__gte=timezone.localdate() - timedelta(days=60)),
    }
    return render(request, "core/catalogos.html", contexto)

@require_POST
@requiere_permiso(CATALOGOS)
def guardar_catalogo(request, tipo):
    if tipo == "operario":
        # Las personas se dan de alta en Configuración › Usuarios (la persona se crea con su usuario)
        messages.info(request, "Las personas se dan de alta en Configuración › Usuarios.")
        return redirect("core:usuarios")
    if tipo == "maquina":
        form = MaquinaForm(request.POST)
    elif tipo == "detallada":
        form = OperacionDetalladaForm(request.POST)
    else:
        raise Http404()

    if form.is_valid():
        objeto = form.save()
        minutos = form.cleaned_data.get("min_estimado")
        if tipo == "detallada" and minutos:  # queda como tiempo fijo (Estudio de tiempos, regla 7)
            guardar_tiempo_fijo(objeto, minutos, objeto.es_por_pedido, quien_hace(request))
        messages.success(request, "Registro guardado correctamente.")
    else:
        messages.error(request, "Hubo un error al guardar. Revisa que el nombre no esté duplicado.")
    return redirect("core:catalogos")

@permission_required("designaciones.change_pasoruta", raise_exception=True)
@require_http_methods(["GET", "POST"])
def madre(request, pk=None):
    """Nueva o Editar operación madre con sus máquinas posibles en orden (Control 02-dic, 26)."""
    instancia = get_object_or_404(OperacionMadre, pk=pk) if pk else None
    form = OperacionMadreForm(request.POST or None, instance=instancia)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, f"«{form.instance.nombre}» guardada: {form.instance.tipo_maquina or 'sin máquinas'}.")
        return HttpResponse(status=204)
    return render(request, "core/ventana_madre.html", {"form": form},
                  status=400 if request.method == "POST" else 200)

@require_POST
@requiere_permiso(CATALOGOS)
def eliminar_catalogo(request, tipo, pk):
    if tipo == "operario":
        messages.info(request, "Las personas se dan de baja en Configuración › Usuarios.")
        return redirect("core:usuarios")
    modelos = {
        "maquina": Maquina,
        "madre": OperacionMadre,
        "detallada": OperacionDetallada,
    }
    modelo = modelos.get(tipo)
    if not modelo:
        raise Http404()
    item = get_object_or_404(modelo, pk=pk)
    try:
        item.delete()
        messages.info(request, f"{tipo.capitalize()} eliminado correctamente.")
    except ProtectedError:
        # Tiene historial: no se borra, se da de baja (sigue saliendo en el Archivo marcado "baja")
        campo = "activo" if hasattr(item, "activo") else "activa"
        setattr(item, campo, False)
        item.save(update_fields=[campo])
        messages.info(request, f"“{item}” tiene historial: se dio de baja en lugar de borrarse.")
    return redirect("core:catalogos")

@require_POST
@requiere_permiso(CONFIGURACION)
def guardar_configuracion(request):
    form = ConfiguracionForm(request.POST, instance=Configuracion.actual())
    if form.is_valid():
        form.save()
        messages.success(request, f"Turno y eficiencia guardados: turno de {form.instance.turno_minutos} minutos.")
    else:
        errores = " ".join(e for lista in form.errors.values() for e in lista)
        messages.error(request, f"No se guardó: {errores}")
    return redirect("core:catalogos")

def csrf_vencido(request, reason=""):
    """En vez del 403 de Django: la página llevaba mucho abierta o se entró en otra pestaña."""
    mensaje = "La página había caducado. Vuelve a intentarlo."
    if request.headers.get("x-requested-with"):
        return JsonResponse({"ok": False, "error": mensaje}, status=403)
    messages.warning(request, mensaje)
    volver = request.META.get("HTTP_REFERER", "")
    if not url_has_allowed_host_and_scheme(volver, allowed_hosts={request.get_host()}):
        volver = reverse("core:inicio")
    return redirect(volver)