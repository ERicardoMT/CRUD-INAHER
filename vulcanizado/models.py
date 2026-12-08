"""
Módulo Vulcanizado (Corrección 24 · 1-dic-2026).

- Marcos (administrador) elige 2 modelos por día. Pronóstico: una sola prensa y los dos se alternan,
  así que los dos reciben las mismas tandadas: 420 min ÷ (vulcanizado A + vulcanizado B), sin decimales.
  Objetivo = tandadas × piezas por tandada. Si falta un tiempo, Marcos escribe el objetivo a mano.
- Ernesto (quien vulcaniza) ve solo los 2 modelos y su «Más info», nunca el objetivo.
  Captura tandadas, buenas, merma, 2 fotos por modelo y la observación del molde, y envía.
- Día sin reporte: queda en rojo y no puede capturar el siguiente hasta enviarlo («Enviado tarde»).
  Ya enviado, solo Marcos corrige, y queda anotado.
"""
from datetime import timedelta

from django.core.validators import FileExtensionValidator
from django.db import models
from django.utils import timezone

from pedidos.models import max_5mb

MINUTOS_PRENSA = 420
# Tope de dígitos al capturar un molde (en el gramaje, sin contar el decimal)
DIGITOS = {"num_moldes": 4, "tandadas": 3, "piezas_tandada": 3, "gramaje_g": 5}


def cabe(campo, valor):
    """¿El valor respeta el tope de dígitos del campo?"""
    return valor is None or campo not in DIGITOS or valor < 10 ** DIGITOS[campo]
FOTO = dict(validators=[FileExtensionValidator(["jpg", "jpeg", "png", "webp"]), max_5mb], blank=True)


class Observacion(models.TextChoices):
    FALTAN_PERNOS = "FALTAN_PERNOS", "Faltan pernos"
    FALTA_PULIR = "FALTA_PULIR", "Falta pulir"
    CORTE_REBABA = "CORTE_REBABA", "Corte de rebaba"
    OTRO = "OTRO", "Otro"


class Molde(models.Model):
    """Catálogo de moldes (Excel «Moldes de Neopreno»)."""

    class Condicion(models.TextChoices):
        NUEVO = "NUEVO", "Nuevo"
        OK = "OK", "Ok"
        VIEJO = "VIEJO", "Viejo"
        DANADO = "DANADO", "Dañado"

    # El «#» del Excel reconoce a cada molde al volver a importar. El modelo se puede repetir:
    # 15 modelos tienen juego viejo y nuevo (M-338, IVH-3, NS-1…) (Control 02-dic, 24b)
    numero = models.PositiveIntegerField(unique=True, null=True, blank=True, verbose_name="Número de molde (#)")
    modelo = models.CharField(max_length=60, verbose_name="Modelo")
    condicion = models.CharField(max_length=10, choices=Condicion.choices, default=Condicion.NUEVO, verbose_name="Condición")
    num_moldes = models.PositiveSmallIntegerField(null=True, blank=True, verbose_name="Número de moldes")
    piezas_tandada = models.PositiveSmallIntegerField(null=True, blank=True, verbose_name="Piezas por tandada")
    # Tandadas del día para este molde (columna «Tandadas» del Excel de Marcos): si está, el
    # pronóstico la usa en lugar de la cuenta de la prensa
    tandadas = models.PositiveSmallIntegerField(null=True, blank=True, verbose_name="Tandadas")
    tiempo_min = models.DecimalField(max_digits=5, decimal_places=1, null=True, blank=True,
                                     verbose_name="Tiempo de vulcanizado (min)")
    gramaje_g = models.DecimalField(max_digits=7, decimal_places=1, null=True, blank=True, verbose_name="Gramaje (g)")
    notas = models.TextField(blank=True, default="", verbose_name="Notas")
    # Privadas del administrador (próximas correcciones, pendientes): quien vulcaniza nunca las ve
    mis_notas = models.TextField(blank=True, default="", verbose_name="Mis notas (quien vulcaniza no las ve)")
    foto_molde = models.ImageField(upload_to="vulcanizado/moldes/", verbose_name="Foto del molde", **FOTO)
    foto_individual = models.ImageField(upload_to="vulcanizado/moldes/", verbose_name="Foto del molde individual", **FOTO)
    foto_pieza = models.ImageField(upload_to="vulcanizado/piezas/", verbose_name="Foto de la pieza final", **FOTO)
    # Última observación que marcó quien vulcaniza (queda en el catálogo)
    observacion = models.CharField(max_length=15, choices=Observacion.choices, blank=True, default="")
    observacion_texto = models.CharField(max_length=120, blank=True, default="")
    observacion_en = models.DateTimeField(null=True, blank=True)
    activo = models.BooleanField(default=True, verbose_name="Activo")

    class Meta:
        ordering = ["modelo"]
        verbose_name = "Molde"
        verbose_name_plural = "Moldes"

    def __str__(self):
        return self.modelo

    def save(self, *args, **kwargs):
        if self.numero is None:  # el siguiente número libre
            self.numero = (Molde.objects.aggregate(n=models.Max("numero"))["n"] or 0) + 1
        super().save(*args, **kwargs)

    @property
    def tiempo_entero(self):
        return int(self.tiempo_min) if self.tiempo_min is not None and self.tiempo_min == int(self.tiempo_min) else self.tiempo_min

    @property
    def faltante(self):
        """Etiqueta del catálogo: «Falta todo», «Falta tiempo», «Falta gramaje» o nada."""
        sin_tiempo = self.tiempo_min is None
        if not self.piezas_tandada and sin_tiempo:
            return "Falta todo"
        if sin_tiempo:
            return "Falta tiempo"
        if not self.piezas_tandada:
            return "Faltan piezas"
        if self.gramaje_g is None:
            return "Falta gramaje"
        return ""

    @property
    def resumen(self):
        partes = []
        if self.piezas_tandada:
            partes.append(f"{self.piezas_tandada} pz por tandada")
        if self.tandadas:
            partes.append(f"{self.tandadas} tandada{'s' if self.tandadas != 1 else ''}")
        if self.tiempo_min is not None:
            partes.append(f"vulcaniza en {self.tiempo_entero} min")
        return " · ".join(partes) or "Sin datos de tandada ni tiempo"

    @property
    def observacion_nombre(self):
        if self.observacion == Observacion.OTRO and self.observacion_texto:
            return self.observacion_texto
        return self.get_observacion_display()


def pronostico(molde_a, molde_b, minutos=MINUTOS_PRENSA):
    """
    Tandadas de cada molde: las de su catálogo (campo «Tandadas»). Si el molde no las tiene, las de la
    prensa: una prensa y los dos se alternan, ciclo del par = vulcanizado A + vulcanizado B, y
    tandadas = minutos de prensa ÷ ciclo (sin decimales). Objetivo = tandadas × piezas por tandada.
    Devuelve None en lo que no se puede calcular (Marcos lo escribe a mano).
    """
    calculo = {"ciclo": None, "tandadas": None, "manda": None}
    if molde_a and molde_b and molde_a.tiempo_min is not None and molde_b.tiempo_min is not None:
        ciclo = molde_a.tiempo_min + molde_b.tiempo_min
        calculo.update(ciclo=ciclo, tandadas=int(minutos // ciclo) if ciclo else 0,
                       manda=molde_a if molde_a.tiempo_min >= molde_b.tiempo_min else molde_b)
    for letra, molde in (("a", molde_a), ("b", molde_b)):
        del_catalogo = bool(molde and molde.tandadas)
        tandadas = molde.tandadas if del_catalogo else calculo["tandadas"]
        calculo[f"tandadas_{letra}"] = tandadas
        calculo[f"catalogo_{letra}"] = del_catalogo
        calculo[letra] = tandadas * molde.piezas_tandada if tandadas is not None and molde.piezas_tandada else None
    return calculo


class PlanDia(models.Model):
    """Los 2 modelos del día, su objetivo y el reporte de quien vulcaniza."""

    class Paso(models.TextChoices):
        FALTO_MATERIAL = "FALTO_MATERIAL", "Faltó material"
        FALLA_PRENSA = "FALLA_PRENSA", "Falla de prensa"
        MOLDE_DANADO = "MOLDE_DANADO", "Molde dañado"
        EMPECE_TARDE = "EMPECE_TARDE", "Empecé tarde"
        OTRO = "OTRO", "Otro"

    fecha = models.DateField(unique=True, default=timezone.localdate, verbose_name="Fecha")
    tandadas = models.PositiveSmallIntegerField(null=True, blank=True, verbose_name="Tandadas de cada uno")
    creado_por = models.CharField(max_length=150, blank=True, default="")
    mandado_en = models.DateTimeField(null=True, blank=True, verbose_name="Mandado a quien vulcaniza")
    mandado_por = models.CharField(max_length=150, blank=True, default="")

    # Reporte
    enviado_en = models.DateTimeField(null=True, blank=True, verbose_name="Reporte enviado")
    enviado_por = models.CharField(max_length=150, blank=True, default="")
    paso_algo = models.CharField(max_length=120, blank=True, default="", verbose_name="¿Pasó algo hoy?")
    nota = models.CharField(max_length=200, blank=True, default="", verbose_name="Nota")
    correcciones = models.TextField(blank=True, default="", verbose_name="Correcciones del administrador")

    # Hoja impresa (se anota a mano y se firma cada día)
    hoja_firmada_en = models.DateTimeField(null=True, blank=True)
    hoja_firmada_por = models.CharField(max_length=150, blank=True, default="")

    class Meta:
        ordering = ["-fecha"]
        verbose_name = "Plan de vulcanizado"
        verbose_name_plural = "Planes de vulcanizado"
        permissions = [
            ("administrar_vulcanizado", "Administra vulcanizado (plan, objetivo, bitácora y moldes)"),
            ("capturar_vulcanizado", "Vulcaniza: captura el reporte del día"),
        ]

    def __str__(self):
        return f"Vulcanizado {self.fecha:%d/%m/%Y}"

    @property
    def mandado(self):
        return self.mandado_en is not None

    @property
    def enviado(self):
        return self.enviado_en is not None

    @property
    def tarde(self):
        return self.enviado and timezone.localtime(self.enviado_en).date() > self.fecha

    @property
    def sin_reporte(self):
        return self.mandado and not self.enviado and self.fecha < timezone.localdate()

    @property
    def estado(self):
        if self.enviado:
            return "tarde" if self.tarde else "enviado"
        if self.sin_reporte:
            return "sin_reporte"
        if self.mandado and self.fecha > timezone.localdate():
            return "programado"  # se mandó por adelantado: todavía no es ese día
        return "pendiente" if self.mandado else "borrador"

    def lineas_ordenadas(self):
        return sorted(self.lineas.all(), key=lambda l: l.orden)

    @property
    def objetivo_total(self):
        return sum(l.objetivo or 0 for l in self.lineas.all())

    @property
    def buenas_total(self):
        return sum(l.buenas for l in self.lineas.all())

    @property
    def cumplio(self):
        """% de piezas buenas contra el pronóstico."""
        objetivo = self.objetivo_total
        return round(self.buenas_total * 100 / objetivo) if objetivo and self.enviado else None

    @property
    def pasos_algo(self):
        claves = [c for c in self.paso_algo.split(",") if c]
        return [self.Paso(c).label for c in claves if c in self.Paso.values]

    def anotar(self, quien, texto):
        ahora = timezone.localtime().strftime("%d/%m/%Y %H:%M")
        self.correcciones = (self.correcciones + f"\n{ahora} · {quien}: {texto}").strip()


class LineaPlan(models.Model):
    """Un modelo del día: lo planeado y lo que capturó quien vulcaniza."""

    plan = models.ForeignKey(PlanDia, on_delete=models.CASCADE, related_name="lineas")
    orden = models.PositiveSmallIntegerField(default=1)
    molde = models.ForeignKey(Molde, on_delete=models.PROTECT, related_name="lineas")
    objetivo = models.PositiveIntegerField(null=True, blank=True, verbose_name="Objetivo (pz)")
    objetivo_a_mano = models.BooleanField(default=False)
    tandadas_plan = models.PositiveSmallIntegerField(null=True, blank=True)

    tandadas = models.PositiveSmallIntegerField(default=0)
    buenas = models.PositiveIntegerField(default=0)
    merma = models.PositiveIntegerField(default=0)
    observacion = models.CharField(max_length=15, choices=Observacion.choices, blank=True, default="")
    observacion_texto = models.CharField(max_length=120, blank=True, default="")
    foto_moldes = models.ImageField(upload_to="vulcanizado/reportes/%Y/%m/", **FOTO)
    foto_moldes_en = models.DateTimeField(null=True, blank=True)
    foto_moldes_por = models.CharField(max_length=150, blank=True, default="")
    foto_pieza = models.ImageField(upload_to="vulcanizado/reportes/%Y/%m/", **FOTO)
    foto_pieza_en = models.DateTimeField(null=True, blank=True)
    foto_pieza_por = models.CharField(max_length=150, blank=True, default="")

    class Meta:
        ordering = ["plan", "orden"]
        constraints = [models.UniqueConstraint(fields=["plan", "orden"], name="un_modelo_por_lugar")]

    def __str__(self):
        return f"{self.molde} · {self.plan.fecha:%d/%m}"

    @property
    def letra(self):
        return "A" if self.orden == 1 else "B"

    @property
    def merma_pct(self):
        total = self.buenas + self.merma
        return round(self.merma * 100 / total, 1) if total else 0

    @property
    def faltaron(self):
        return max((self.objetivo or 0) - self.buenas, 0)

    @property
    def cumplio(self):
        return round(self.buenas * 100 / self.objetivo) if self.objetivo else None

    @property
    def fotos_faltan(self):
        return int(not self.foto_moldes) + int(not self.foto_pieza)

    @property
    def observacion_nombre(self):
        if self.observacion == Observacion.OTRO and self.observacion_texto:
            return self.observacion_texto
        return self.get_observacion_display()


def lunes_de(fecha):
    return fecha - timedelta(days=fecha.weekday())
