"""Módulo Vulcanizado · pantallas 1 a 6."""
from datetime import date, timedelta

from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import permission_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Q
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from core.acceso import VULCANIZAR
from core.roles import nombre_de
from pedidos.fotos import comprimir_foto
from pedidos.models import max_5mb

from .excel import exportar_moldes, importar_fotos_zip, importar_moldes
from .models import DIGITOS, LineaPlan, Molde, Observacion, PlanDia, cabe, lunes_de, pronostico

ADMINISTRAR = "vulcanizado.administrar_vulcanizado"
administra = permission_required(ADMINISTRAR, raise_exception=True)
BAJO = 100  # «Bajo pronóstico»: cumplió menos de esto (%)


def _fecha(texto, por_defecto):
    try:
        return date.fromisoformat(texto)
    except (TypeError, ValueError):
        return por_defecto


def _foto(archivo, quien=""):
    max_5mb(archivo)
    return comprimir_foto(archivo)


def _moldes_json():
    moldes = list(Molde.objects.filter(activo=True).order_by("modelo", "numero"))
    veces = {}
    for m in moldes:
        veces[m.modelo] = veces.get(m.modelo, 0) + 1
    # Juego viejo y nuevo del mismo modelo: se distinguen por su # y su condición
    return [{"id": m.pk, "resumen": m.resumen,
             "modelo": m.modelo if veces[m.modelo] == 1 else f"{m.modelo} · #{m.numero} {m.get_condicion_display().lower()}"}
            for m in moldes]


# ---------------------------------------------------------------- 1 · Plan del día

@administra
def plan(request):
    hoy = timezone.localdate()
    fecha = _fecha(request.GET.get("fecha") or request.POST.get("fecha"), hoy)
    plan_dia = PlanDia.objects.filter(fecha=fecha).prefetch_related("lineas__molde").first()
    if plan_dia and plan_dia.enviado:
        messages.info(request, "Ese día ya se envió el reporte: aquí puedes verlo y corregirlo.")
        return redirect("vulcanizado:reporte", fecha=fecha.isoformat())

    lineas = plan_dia.lineas_ordenadas() if plan_dia else []
    elegidos = {l.orden: l.molde for l in lineas}
    manuales = {l.orden: l.objetivo for l in lineas if l.objetivo_a_mano}

    if request.method == "POST":
        for orden, campo in ((1, "molde_a"), (2, "molde_b")):
            valor = request.POST.get(campo, "")
            if valor.isdigit():
                elegidos[orden] = Molde.objects.filter(pk=valor, activo=True).first() or elegidos.get(orden)
            texto = (request.POST.get(f"objetivo_{orden}") or "").strip()
            if texto.isdigit():
                manuales[orden] = int(texto)
            elif f"objetivo_{orden}" in request.POST:
                manuales.pop(orden, None)

    a, b = elegidos.get(1), elegidos.get(2)
    calculo = pronostico(a, b)
    objetivos = {1: calculo["a"], 2: calculo["b"]}
    for orden in (1, 2):
        if objetivos[orden] is None and orden in manuales:
            objetivos[orden] = manuales[orden]

    if request.method == "POST":
        accion = request.POST.get("accion", "elegir")
        if a and b and a == b:
            messages.error(request, "Elige dos modelos distintos.")
        elif a or b:
            with transaction.atomic():
                plan_dia = plan_dia or PlanDia.objects.create(fecha=fecha, creado_por=nombre_de(request.user))
                plan_dia.tandadas = calculo["tandadas"]
                for orden, molde in ((1, a), (2, b)):
                    if not molde:
                        plan_dia.lineas.filter(orden=orden).delete()
                        continue
                    linea, _ = LineaPlan.objects.get_or_create(plan=plan_dia, orden=orden, defaults={"molde": molde})
                    linea.molde = molde
                    linea.objetivo = objetivos[orden]
                    linea.objetivo_a_mano = calculo["a" if orden == 1 else "b"] is None and objetivos[orden] is not None
                    linea.tandadas_plan = calculo["tandadas"]
                    linea.save()
                if accion == "mandar":
                    if not (a and b):
                        messages.error(request, "Faltan los 2 modelos.")
                    elif objetivos[1] is None or objetivos[2] is None:
                        messages.error(request, "Escribe el objetivo a mano: a un molde le faltan sus tandadas "
                                                "o sus piezas por tandada en el catálogo.")
                    else:
                        plan_dia.mandado_en = timezone.now()
                        plan_dia.mandado_por = nombre_de(request.user)
                        messages.success(request, f"Mandaste {a} y {b} para el {fecha:%d/%m}.")
                plan_dia.save()
        return redirect(f"{reverse('vulcanizado:plan')}?fecha={fecha.isoformat()}")

    return render(request, "vulcanizado/plan.html", {
        "fecha": fecha, "hoy": hoy,
        "dia_anterior": fecha - timedelta(days=1), "dia_siguiente": fecha + timedelta(days=1),
        "plan": plan_dia, "a": a, "b": b, "calculo": calculo, "objetivos": objetivos,
        "manual": {1: bool(a) and calculo["a"] is None, 2: bool(b) and calculo["b"] is None},
        "moldes_json": _moldes_json(),
        "tab": "plan",
        # Lo que hoy no le deja ver este plan a quien vulcaniza
        "bloquean": list(_sin_reporte()) if fecha >= hoy else [],
    })


# ---------------------------------------------------------------- 2 · Captura y fotos (quien vulcaniza)

def _sin_reporte():
    """Días pasados que se mandaron y no tienen reporte. El más viejo bloquea la captura de hoy."""
    return PlanDia.objects.filter(mandado_en__isnull=False, enviado_en__isnull=True,
                                  fecha__lt=timezone.localdate()).order_by("fecha")


def _plan_de_hoy():
    return PlanDia.objects.filter(fecha=timezone.localdate(), mandado_en__isnull=False).first()


def _plan_por_capturar():
    """Primero el día que quedó sin reporte; si no hay, el de hoy."""
    return _sin_reporte().first() or _plan_de_hoy()


@require_POST
@administra
def cancelar_dia(request, fecha):
    """
    Un día pasado que ya no va a tener reporte (no se vulcanizó, era de prueba…): deja de bloquear
    a quien vulcaniza y ya no cuenta como «sin reporte». Queda anotado; se puede volver a mandar.
    """
    plan_dia = get_object_or_404(_sin_reporte(), fecha=_fecha(fecha, None))
    plan_dia.mandado_en, plan_dia.mandado_por = None, ""
    plan_dia.anotar(nombre_de(request.user), "Se canceló: quedó sin reporte y ya no se va a capturar.")
    plan_dia.save(update_fields=["mandado_en", "mandado_por", "correcciones"])
    messages.success(request, f"Se canceló el {plan_dia.fecha:%d/%m}: ya no bloquea la captura de hoy.")
    return redirect("vulcanizado:plan")


def _firma(plan_dia):
    """Lo que ve quien vulcaniza. Si cambia (le mandan o le cambian los moldes), su pantalla se actualiza."""
    if not plan_dia:
        return "sin-plan"
    lineas = ",".join(f"{l.pk}:{l.molde_id}" for l in plan_dia.lineas.order_by("orden"))
    return f"{plan_dia.pk}|{plan_dia.mandado_en}|{bool(plan_dia.enviado_en)}|{lineas}"


def _puede_capturar(user):
    if not (user.has_perm(VULCANIZAR) or user.has_perm(ADMINISTRAR)):
        raise PermissionDenied


def captura_estado(request):
    """La pantalla de captura lo pregunta cada rato para enterarse de moldes nuevos sin recargar."""
    _puede_capturar(request.user)
    return JsonResponse({"firma": _firma(_plan_por_capturar())})


def captura(request):
    revisando = request.user.has_perm(ADMINISTRAR) and not request.user.has_perm(VULCANIZAR) or "revisar" in request.GET
    _puede_capturar(request.user)
    if revisando and request.GET.get("fecha"):
        plan_dia = PlanDia.objects.filter(fecha=_fecha(request.GET["fecha"], None)).first()
    else:
        plan_dia = _plan_por_capturar()
    lineas = plan_dia.lineas_ordenadas() if plan_dia else []
    quien = nombre_de(request.user)
    firma = _firma(plan_dia)

    if request.method == "POST" and plan_dia and not revisando:
        if request.POST.get("firma", firma) != firma:
            # Lo capturado era para otros moldes: no se guarda en los nuevos
            messages.warning(request, "Te cambiaron los modelos mientras capturabas. Revisa los nuevos y vuelve a capturar.")
            return redirect("vulcanizado:captura")
        if plan_dia.enviado:
            messages.error(request, "Este reporte ya se envió: solo el administrador lo corrige.")
            return redirect("vulcanizado:captura")
        try:
            with transaction.atomic():
                for l in lineas:
                    for campo in ("tandadas", "buenas", "merma"):
                        valor = (request.POST.get(f"{campo}_{l.pk}") or "0").strip()
                        setattr(l, campo, int(valor) if valor.isdigit() else 0)
                    obs = request.POST.get(f"obs_{l.pk}", "")
                    l.observacion = obs if obs in Observacion.values else ""
                    l.observacion_texto = (request.POST.get(f"obs_texto_{l.pk}") or "").strip()[:120] if obs == Observacion.OTRO else ""
                    for campo in ("foto_moldes", "foto_pieza"):
                        archivo = request.FILES.get(f"{campo}_{l.pk}")
                        if archivo:
                            getattr(l, campo).delete(save=False)
                            setattr(l, campo, _foto(archivo))
                            setattr(l, f"{campo}_en", timezone.now())
                            setattr(l, f"{campo}_por", quien)
                    l.save()
                pasos = [p for p in request.POST.getlist("paso_algo") if p in PlanDia.Paso.values]
                plan_dia.paso_algo = ",".join(pasos)
                plan_dia.nota = (request.POST.get("nota") or "").strip()[:200]
                plan_dia.save(update_fields=["paso_algo", "nota"])
        except (ValidationError, OSError, ValueError) as e:
            messages.error(request, f"No se pudo guardar la foto: {getattr(e, 'messages', [e])[0]}")
            return redirect("vulcanizado:captura")

        if request.POST.get("accion") == "enviar":
            faltan = sum(l.fotos_faltan for l in lineas)
            if faltan:
                messages.error(request, f"Falta{'n' if faltan > 1 else ''} {faltan} foto{'s' if faltan > 1 else ''} para poder enviar.")
            else:
                with transaction.atomic():
                    plan_dia.enviado_en = timezone.now()
                    plan_dia.enviado_por = quien
                    plan_dia.save(update_fields=["enviado_en", "enviado_por"])
                    for l in lineas:  # la observación queda en el catálogo
                        if l.observacion:
                            Molde.objects.filter(pk=l.molde_id).update(
                                observacion=l.observacion, observacion_texto=l.observacion_texto,
                                observacion_en=timezone.now(),
                            )
                messages.success(request, "Reporte enviado. ¡Gracias!")
        return redirect("vulcanizado:captura")

    return render(request, "vulcanizado/captura.html", {
        "plan": plan_dia, "lineas": lineas, "hoy": timezone.localdate(), "revisando": revisando, "firma": firma,
        "faltan_fotos": sum(l.fotos_faltan for l in lineas),
        "observaciones": Observacion.choices, "pasos": PlanDia.Paso.choices,
        "pasos_marcados": plan_dia.paso_algo.split(",") if plan_dia else [],
        "atrasado": plan_dia is not None and plan_dia.fecha < timezone.localdate(),
        "de_hoy": _plan_de_hoy() if plan_dia and plan_dia.fecha < timezone.localdate() else None,
    })


# ---------------------------------------------------------------- 3 · Reporte del día

@administra
def reporte(request, fecha):
    plan_dia = get_object_or_404(PlanDia.objects.prefetch_related("lineas__molde"), fecha=_fecha(fecha, None))
    lineas = plan_dia.lineas_ordenadas()
    if request.method == "POST":
        cambios = []
        for l in lineas:
            for campo in ("tandadas", "buenas", "merma", "objetivo"):
                texto = (request.POST.get(f"{campo}_{l.pk}") or "").strip()
                if not texto.isdigit():
                    continue
                anterior = getattr(l, campo)
                if int(texto) != (anterior or 0):
                    setattr(l, campo, int(texto))
                    cambios.append(f"{l.molde} {campo} {anterior if anterior is not None else '—'} → {texto}")
                    if campo == "objetivo":
                        l.objetivo_a_mano = True
            l.save()
        if cambios:
            plan_dia.anotar(nombre_de(request.user), "; ".join(cambios))
            plan_dia.save(update_fields=["correcciones"])
            messages.success(request, "Corrección guardada y anotada.")
        return redirect("vulcanizado:reporte", fecha=plan_dia.fecha.isoformat())
    return render(request, "vulcanizado/reporte.html", {
        "plan": plan_dia, "lineas": lineas, "tab": "bitacora",
        "corregir": "corregir" in request.GET,
    })


# ---------------------------------------------------------------- 4 · Bitácora · 5 · Resumen

def _semana(request):
    hoy = timezone.localdate()
    lunes = lunes_de(_fecha(request.GET.get("semana") or request.POST.get("semana"), hoy))
    sabado = lunes + timedelta(days=5)
    planes = list(PlanDia.objects.filter(fecha__range=(lunes, lunes + timedelta(days=6)))
                  .prefetch_related("lineas__molde").order_by("-fecha"))
    return lunes, sabado, planes


@administra
def bitacora(request):
    lunes, sabado, planes = _semana(request)
    filtro = request.GET.get("filtro", "todos")
    visibles = planes
    if filtro == "sin_reporte":
        visibles = [p for p in planes if p.sin_reporte]
    elif filtro == "bajo":
        visibles = [p for p in planes if p.cumplio is not None and p.cumplio < BAJO]
    sin_reporte = list(_sin_reporte())
    return render(request, "vulcanizado/bitacora.html", {
        "lunes": lunes, "sabado": sabado, "planes": visibles, "filtro": filtro, "tab": "bitacora",
        "sin_reporte": sin_reporte, "bajo": BAJO,
        "anterior": lunes - timedelta(days=7), "siguiente": lunes + timedelta(days=7),
        "es_esta_semana": lunes == lunes_de(timezone.localdate()),
        "hoja_firmada": bool(planes) and all(p.hoja_firmada_en for p in planes if p.enviado),
        "hay_enviados": any(p.enviado for p in planes),
    })


@administra
def hoja(request):
    """Hoja de la semana con el objetivo: se anota a mano y se firma cada día."""
    lunes, sabado, planes = _semana(request)
    por_dia = {p.fecha: p for p in planes}
    dias = [{"fecha": lunes + timedelta(days=i), "plan": por_dia.get(lunes + timedelta(days=i))} for i in range(6)]
    return render(request, "vulcanizado/hoja.html", {"lunes": lunes, "sabado": sabado, "dias": dias})


@require_POST
@administra
def firmar(request):
    lunes, sabado, planes = _semana(request)
    quien = nombre_de(request.user)
    n = 0
    for p in planes:
        if p.enviado and not p.hoja_firmada_en:
            p.hoja_firmada_en, p.hoja_firmada_por = timezone.now(), quien
            p.save(update_fields=["hoja_firmada_en", "hoja_firmada_por"])
            n += 1
    messages.success(request, f"Hoja marcada como anotada y firmada ({n} día{'s' if n != 1 else ''})." if n
                     else "No hay días enviados por marcar en esa semana.")
    return redirect(f"{reverse('vulcanizado:bitacora')}?semana={lunes.isoformat()}")


def _periodo(request):
    """Semana (lunes a domingo) o mes que contiene la fecha pedida."""
    hoy = timezone.localdate()
    periodo = "mes" if request.GET.get("periodo") == "mes" else "semana"
    ref = _fecha(request.GET.get("fecha") or request.GET.get("semana"), hoy)
    if periodo == "mes":
        inicio = ref.replace(day=1)
        fin = (inicio + timedelta(days=32)).replace(day=1) - timedelta(days=1)
        anterior, siguiente = inicio - timedelta(days=1), fin + timedelta(days=1)
    else:
        inicio = lunes_de(ref)
        fin = inicio + timedelta(days=6)
        anterior, siguiente = inicio - timedelta(days=7), inicio + timedelta(days=7)
    return periodo, inicio, fin, anterior, siguiente


DIAS = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"]
CERCA = 90  # «cerca»: de 90 a 99 %; «abajo»: menos de 90 %


def _unir(nombres):
    return " y ".join([", ".join(nombres[:-1]), nombres[-1]]) if len(nombres) > 1 else "".join(nombres)


def categoria_pendiente(molde):
    """Pernos / rebaba / pulir / otra, por la observación de quien vulcaniza o por las notas del Excel."""
    if molde.observacion:
        return {"FALTAN_PERNOS": "pernos", "FALTA_PULIR": "pulir", "CORTE_REBABA": "rebaba"}.get(molde.observacion, "otra")
    notas = (molde.notas or "").lower()
    for clave, palabra in (("pernos", "perno"), ("rebaba", "rebaba"), ("pulir", "pul")):
        if palabra in notas:
            return clave
    return None


@administra
def estadisticas(request):
    """Por semana o por mes: cómo le fue a quien vulcaniza y cómo se usaron los moldes."""
    periodo, inicio, fin, anterior, siguiente = _periodo(request)
    planes = list(PlanDia.objects.filter(fecha__range=(inicio, fin), mandado_en__isnull=False)
                  .prefetch_related("lineas__molde").order_by("fecha"))
    enviados = [p for p in planes if p.enviado]
    con_objetivo = [p for p in enviados if p.cumplio is not None]
    cumplio = [p for p in con_objetivo if p.cumplio >= 100]
    cerca = [p for p in con_objetivo if CERCA <= p.cumplio < 100]
    abajo = [p for p in con_objetivo if p.cumplio < CERCA]
    dias = len(con_objetivo)

    buenas = sum(p.buenas_total for p in enviados)
    objetivo = sum(p.objetivo_total for p in enviados)
    merma = sum(l.merma for p in enviados for l in p.lineas.all())
    debidos = [p for p in planes if p.enviado or p.sin_reporte]  # días que ya debían tener reporte

    por_molde = {}
    for p in enviados:
        for l in p.lineas.all():
            f = por_molde.setdefault(l.molde_id, {"molde": l.molde, "veces": 0, "buenas": 0, "objetivo": 0, "merma": 0})
            f["veces"] += 1
            f["buenas"] += l.buenas
            f["objetivo"] += l.objetivo or 0
            f["merma"] += l.merma
    maximo = max([f["veces"] for f in por_molde.values()] or [1])
    moldes = []
    for f in por_molde.values():
        total = f["buenas"] + f["merma"]
        f["pct"] = round(f["buenas"] * 100 / f["objetivo"]) if f["objetivo"] else None
        f["merma_pct"] = round(f["merma"] * 100 / total, 1) if total else 0
        f["ancho"] = round(f["veces"] * 100 / maximo)
        moldes.append(f)
    moldes.sort(key=lambda f: (-f["veces"], f["molde"].modelo))

    # «También»
    notas = {}
    for p in enviados:
        for paso in p.pasos_algo:
            notas[paso] = notas.get(paso, 0) + 1
    nota_top = max(notas.items(), key=lambda x: x[1]) if notas else None
    mejor = peor = None
    if con_objetivo:
        alto = max(p.cumplio for p in con_objetivo)
        bajo = min(p.cumplio for p in con_objetivo)
        mejor = {"dias": _unir([DIAS[p.fecha.weekday()] if periodo == "semana" else f"{p.fecha:%d/%m}" for p in con_objetivo if p.cumplio == alto]), "pct": alto}
        if bajo < alto:
            peor = {"dias": _unir([DIAS[p.fecha.weekday()] if periodo == "semana" else f"{p.fecha:%d/%m}" for p in con_objetivo if p.cumplio == bajo]), "pct": bajo}
    pendientes = {"pernos": 0, "rebaba": 0, "pulir": 0, "otra": 0}
    for m in Molde.objects.filter(activo=True):
        cat = categoria_pendiente(m)
        if cat:
            pendientes[cat] += 1

    quien = next((p.enviado_por for p in enviados if p.enviado_por), "")
    return render(request, "vulcanizado/estadisticas.html", {
        "periodo": periodo, "inicio": inicio, "fin": fin, "anterior": anterior, "siguiente": siguiente,
        "es_actual": inicio <= timezone.localdate() <= fin, "quien": quien, "tab": "estadisticas",
        "dias": dias, "cumplio": len(cumplio), "cerca": len(cerca), "abajo": len(abajo),
        "ancho": {k: round(n * 100 / dias) if dias else 0 for k, n in (("cumplio", len(cumplio)), ("cerca", len(cerca)), ("abajo", len(abajo)))},
        "buenas": buenas, "objetivo": objetivo, "pct": round(buenas * 100 / objetivo) if objetivo else None,
        "merma": merma, "merma_pct": round(merma * 100 / (buenas + merma), 1) if buenas + merma else 0,
        "a_tiempo": sum(1 for p in enviados if not p.tarde), "debidos": len(debidos),
        "tarde": sum(1 for p in enviados if p.tarde), "sin_reporte": sum(1 for p in planes if p.sin_reporte),
        "moldes": moldes, "total_moldes": Molde.objects.filter(activo=True).count(),
        "nota_top": nota_top, "mejor": mejor, "peor": peor,
        "pendientes": pendientes, "total_pendientes": sum(pendientes.values()),
        "falta_firma": any(p.enviado and not p.hoja_firmada_en for p in planes),
    })


# ---------------------------------------------------------------- 6 · Catálogo de moldes

class MoldeForm(forms.ModelForm):
    class Meta:
        model = Molde
        fields = ["numero", "modelo", "condicion", "num_moldes", "piezas_tandada", "tandadas", "tiempo_min", "gramaje_g", "notas",
                  "mis_notas", "foto_molde", "foto_individual", "foto_pieza", "observacion", "observacion_texto", "activo"]
        widgets = {"notas": forms.Textarea(attrs={"rows": 3}), "mis_notas": forms.Textarea(attrs={"rows": 3})}
        labels = {"observacion": "Observación del molde", "observacion_texto": "¿Cuál? (si es «Otro»)"}
        help_texts = {"numero": "Vacío: se pone el siguiente."}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for nombre, campo in self.fields.items():
            if isinstance(campo.widget, forms.CheckboxInput):
                campo.widget.attrs["class"] = "form-check-input"
            elif isinstance(campo.widget, forms.ClearableFileInput):
                campo.widget = forms.FileInput(attrs={"class": "px-input", "accept": "image/*"})
            else:
                campo.widget.attrs["class"] = "px-input"
        for nombre, digitos in DIGITOS.items():  # formularios.js no deja escribir más dígitos
            self.fields[nombre].widget.attrs.update({"data-digitos": digitos, "min": 0})

    def clean(self):
        datos = super().clean()
        for nombre, digitos in DIGITOS.items():
            if not cabe(nombre, datos.get(nombre)):
                self.add_error(nombre, f"Máximo {digitos} dígitos.")
        return datos

    def _foto(self, nombre):
        archivo = self.cleaned_data.get(nombre)
        if archivo and hasattr(archivo, "content_type"):
            return _foto(archivo)
        return archivo

    def clean_foto_molde(self):
        return self._foto("foto_molde")

    def clean_foto_individual(self):
        return self._foto("foto_individual")

    def clean_foto_pieza(self):
        return self._foto("foto_pieza")


@administra
def moldes(request):
    q = (request.GET.get("q") or "").strip()
    todos = Molde.objects.all()
    lista = todos.filter(Q(modelo__icontains=q) | Q(notas__icontains=q) | Q(mis_notas__icontains=q) | Q(observacion_texto__icontains=q)
                         | Q(observacion__icontains=q.upper().replace(" ", "_"))) if q else todos
    lista = list(lista.order_by("-activo", "modelo"))
    activos = [m for m in todos if m.activo]

    def cuenta(*palabras):
        return sum(1 for m in activos if any(p in (m.notas or "").lower() for p in palabras))

    return render(request, "vulcanizado/moldes.html", {
        "moldes": lista, "q": q, "tab": "moldes",
        "total": len(activos),
        "con_piezas": sum(1 for m in activos if m.piezas_tandada),
        "con_tiempo": sum(1 for m in activos if m.tiempo_min is not None),
        "notas": {"pernos": cuenta("perno"), "rebaba": cuenta("rebaba"), "pulir": cuenta("pulir")},
    })


@administra
def molde(request, pk=None):
    instancia = get_object_or_404(Molde, pk=pk) if pk else None
    form = MoldeForm(request.POST or None, request.FILES or None, instance=instancia)
    if request.method == "POST" and form.is_valid():
        guardado = form.save()
        messages.success(request, f"Molde {guardado.modelo} guardado.")
        return redirect(f"{reverse('vulcanizado:moldes')}?q={guardado.modelo}")
    return render(request, "vulcanizado/molde.html", {"form": form, "molde": instancia, "tab": "moldes"})


@require_POST
@administra
def importar(request):
    archivo = request.FILES.get("archivo")
    if not archivo:
        messages.error(request, "Elige el archivo de Excel.")
        return redirect("vulcanizado:moldes")
    try:
        r = importar_moldes(archivo)
    except ValueError as e:
        messages.error(request, str(e))
        return redirect("vulcanizado:moldes")
    partes = [f"{r['corregidos']} corregido{'s' if r['corregidos'] != 1 else ''}",
              f"{r['nuevos']} nuevo{'s' if r['nuevos'] != 1 else ''}", f"{r['sin_cambio']} sin cambio"]
    if r["fotos"]:
        partes.append(f"{r['fotos']} foto{'s' if r['fotos'] != 1 else ''}")
    if r["omitidos"]:
        partes.append(f"{r['omitidos']} renglones sin modelo omitidos")
    messages.success(request, "Excel importado: " + " · ".join(partes) + ".")
    return redirect("vulcanizado:moldes")


@require_POST
@administra
def importar_fotos(request):
    """Fotos en un ZIP, nombradas con el # del molde (Control 02-dic, 24b, opción b)."""
    archivo = request.FILES.get("fotos")
    if not archivo:
        messages.error(request, "Elige el archivo .zip con las fotos.")
        return redirect("vulcanizado:moldes")
    try:
        r = importar_fotos_zip(archivo)
    except ValueError as e:
        messages.error(request, str(e))
        return redirect("vulcanizado:moldes")
    partes = [f"{r['fotos']} foto{'s' if r['fotos'] != 1 else ''} puesta{'s' if r['fotos'] != 1 else ''}"]
    if r["sin_molde"]:
        numeros = ", ".join(f"#{n}" for n in r["sin_molde"][:10]) + ("…" if len(r["sin_molde"]) > 10 else "")
        partes.append(f"sin molde con ese número: {numeros}")
    if r["no_reconocidas"]:
        partes.append(f"{r['no_reconocidas']} sin número de molde en el nombre o dañadas")
    (messages.success if r["fotos"] else messages.warning)(request, "Fotos del ZIP: " + " · ".join(partes) + ".")
    return redirect("vulcanizado:moldes")


@administra
def exportar(request):
    """El catálogo completo con las columnas que lee Importar; vacío, baja la plantilla (Control 02-dic, 24b)."""
    libro = exportar_moldes()
    nombre = ("Plantilla_moldes_de_neopreno.xlsx" if libro.active.max_row == 1
              else f"Moldes_de_Neopreno_{timezone.localdate():%Y-%m-%d}.xlsx")
    respuesta = HttpResponse(content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    respuesta["Content-Disposition"] = f'attachment; filename="{nombre}"'
    libro.save(respuesta)
    return respuesta

