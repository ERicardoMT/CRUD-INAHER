from decimal import Decimal
from django.core.validators import MinValueValidator
from django.conf import settings
from django.db import models
from django.db.models import F

from . import redondear, TAREA_ESPECIAL, MADRE_EMPAQUETAR, material_de_operacion, campo_tarifa


class Operario(models.Model):
    nombre = models.CharField(max_length=100, unique=True, verbose_name="Nombre")
    # Para «Mi lista de hoy»: con este usuario entra al celular y ve solo sus tareas
    usuario = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="operario",
        verbose_name="Usuario para entrar",
        help_text="Con este usuario la persona ve «Mi lista de hoy» en su celular.",
    )
    activo = models.BooleanField(default=True, verbose_name="Activo")
    orden = models.PositiveIntegerField(default=0, verbose_name="Orden de visualización")
    tarifa_hora = campo_tarifa()

    class Meta:
        ordering = ["orden", "nombre"]
        verbose_name = "Operario"
        verbose_name_plural = "Operarios"

    def __str__(self):
        return self.nombre


class Maquina(models.Model):
    nombre = models.CharField(max_length=120, unique=True, verbose_name="Nombre de máquina")
    tipo = models.CharField(max_length=100, blank=True, verbose_name="Tipo de máquina")
    activa = models.BooleanField(default=True, verbose_name="Activa")
    tarifa_hora = campo_tarifa()

    class Meta:
        ordering = ["nombre"]
        verbose_name = "Máquina"
        verbose_name_plural = "Máquinas"

    def __str__(self):
        return self.nombre
    
    @property
    def es_manual(self):
        """Tipo "Manual" (ej. "Manual (mesa)"): no es una máquina, la hacen varias personas. No lleva minutos libres."""
        return self.tipo.strip().lower() == "manual"


class OperacionMadre(models.Model):
    nombre = models.CharField(max_length=150, unique=True, verbose_name="Operación madre")
    # Máquinas posibles en orden, «A / B / C»: la primera es la preferida (Control 02-dic, 26)
    tipo_maquina = models.CharField(max_length=300, blank=True, verbose_name="Máquinas posibles (en orden)")
    activa = models.BooleanField(default=True, verbose_name="Activa")

    class Meta:
        ordering = ["nombre"]
        verbose_name = "Operación madre"
        verbose_name_plural = "Operaciones madre"

    def __str__(self):
        return self.nombre

    @property
    def tipos(self):
        """Tipos de máquina (o máquinas concretas) en orden de preferencia: "Torno CNC / Torno convencional"."""
        return [t.strip() for t in (self.tipo_maquina or "").split("/") if t.strip()]

    def opciones_maquina(self, maquinas=None):
        """
        Máquinas válidas para esta operación, en orden de preferencia (regla 3).
        Un token puede ser una máquina concreta o un tipo. Sin tipos capturados: todas las activas.
        """
        maquinas = list(maquinas if maquinas is not None else Maquina.objects.filter(activa=True))
        tipos = self.tipos
        if not tipos:
            return maquinas
        por_nombre = {m.nombre.lower(): m for m in maquinas}
        opciones = []
        for token in tipos:
            clave = token.lower()
            candidatas = [por_nombre[clave]] if clave in por_nombre else [m for m in maquinas if m.tipo.strip().lower() == clave]
            for m in candidatas:
                if m not in opciones:
                    opciones.append(m)
        return opciones

    def maquina_sola(self, maquinas=None):
        """La primera preferencia si es una máquina concreta o un tipo con una sola máquina; si no, None."""
        tipos = self.tipos
        maquinas = list(maquinas if maquinas is not None else Maquina.objects.filter(activa=True))
        if not tipos:
            return maquinas[0] if len(maquinas) == 1 else None
        primero = tipos[0].lower()
        concreta = [m for m in maquinas if m.nombre.lower() == primero]
        if concreta:
            return concreta[0]
        del_tipo = [m for m in maquinas if m.tipo.strip().lower() == primero]
        return del_tipo[0] if len(del_tipo) == 1 else None


class OperacionDetallada(models.Model):
    madre = models.ForeignKey(
        OperacionMadre,
        on_delete=models.CASCADE,
        related_name="detalles",
        verbose_name="Operación madre",
    )
    nombre = models.CharField(max_length=200, verbose_name="Operación detallada")
    maquina_sugerida = models.ForeignKey(
        Maquina,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="operaciones",
        verbose_name="Máquina sugerida",
    )
    # Mediana de las mediciones válidas del Estudio de tiempos (se calcula sola).
    # 4 decimales: se usa completa, sin recortarle decimales (2.025, no 2.03), como la hoja
    minutos_estandar = models.DecimalField(
        max_digits=10,
        decimal_places=4,
        default=0.0,
        verbose_name="Mediana del estudio (min/pz)",
    )
    # Aprobado por Marcos (Estudio de tiempos, regla 6): manda sobre el tiempo fijo y la mediana
    minutos_aprobado = models.DecimalField(
        max_digits=10, decimal_places=4, null=True, blank=True,
        validators=[MinValueValidator(Decimal("0.0001"))], verbose_name="Min aprobado",
    )
    aprobado_motivo = models.CharField(max_length=200, blank=True, default="", verbose_name="Motivo")
    aprobado_por = models.CharField(max_length=150, blank=True, default="", verbose_name="Aprobó")
    aprobado_en = models.DateTimeField(null=True, blank=True, verbose_name="Aprobado el")
    activa = models.BooleanField(default=True, verbose_name="Activa")

    class Meta:
        ordering = ["madre__nombre", "nombre"]
        unique_together = ("madre", "nombre")
        verbose_name = "Operación detallada"
        verbose_name_plural = "Operaciones detalladas"

    def __str__(self):
        return f"{self.madre.nombre} › {self.nombre}"
    
    def save(self, *args, **kwargs):
        """Si cambia el nombre, el viejo se guarda: al importar el libro, ese nombre entra en esta operación."""
        if self.pk:
            antes = OperacionDetallada.objects.filter(pk=self.pk).values_list("nombre", flat=True).first()
            if antes and antes != self.nombre:
                NombreAnterior.objects.get_or_create(operacion=self, nombre=antes)
        super().save(*args, **kwargs)
    
    @property
    def usa_hoy_origen(self):
        """De dónde sale el tiempo (Estudio de tiempos, regla 5): aprobado › tiempo fijo (o escalones) › mediana."""
        if self.minutos_aprobado:
            return "aprobado"
        if getattr(self, "tiempo_fijo", None) or self.escalones.all():
            return "tiempo fijo"
        return "mediana" if self.minutos_estandar else ""

    @property
    def usa_hoy(self):
        """Min por pieza (o por pedido) que manda hoy. None sin tiempo o por escalones (dependen de las piezas)."""
        origen = self.usa_hoy_origen
        if origen == "aprobado":
            return self.minutos_aprobado
        if origen == "tiempo fijo":
            fijo = getattr(self, "tiempo_fijo", None)
            return fijo.minutos if fijo else None
        return self.minutos_estandar or None

    def minutos_escalon(self, cantidad):
        """Contar y revisar: minutos por pedido según sus piezas. None si la operación no va por escalones."""
        for escalon in self.escalones.all():  # ordenados por "hasta"; el último sin tope = "más de"
            if escalon.hasta is None or cantidad <= escalon.hasta:
                return escalon.minutos
        return None

    def minutos_exactos(self, cantidad):
        """Min de una tarea sin redondear: Usa HOY × piezas; por pedido, sin multiplicar. Sin tiempo: 0."""
        unidad = self.usa_hoy
        if unidad is None:
            return Decimal(self.minutos_escalon(cantidad) or 0)
        return Decimal(unidad if self.es_por_pedido else unidad * cantidad)

    def minutos_para(self, cantidad):
        """El Min que se ve en Designación: los exactos redondeados como la hoja."""
        return redondear(self.minutos_exactos(cantidad))

    @property
    def es_tarea_especial(self):
        return (self.madre.nombre, self.nombre) == TAREA_ESPECIAL

    @property
    def sin_tiempo(self):
        """Ni aprobado, ni tiempo fijo, ni escalones, ni mediana: se muestra una raya y suma cero."""
        return self.usa_hoy is None and not self.escalones.all() and not self.es_tarea_especial

    @property
    def material(self):
        return material_de_operacion(self.nombre)

    @property
    def es_por_pedido(self):
        """Madre Empaquetar (incluye Contar y revisar) o tiempo fijo por pedido: sin piezas por hora."""
        fijo = getattr(self, "tiempo_fijo", None)
        return (self.madre.nombre == MADRE_EMPAQUETAR or bool(fijo and fijo.por_pedido)
                or bool(self.escalones.all()))


class NombreAnterior(models.Model):
    """Estudio de tiempos 12g: si el libro trae el nombre viejo, la medición entra en la operación de hoy."""

    operacion = models.ForeignKey(
        OperacionDetallada, on_delete=models.CASCADE, related_name="nombres_anteriores", verbose_name="Operación",
    )
    nombre = models.CharField(max_length=200, verbose_name="Nombre anterior")
    cambiado_en = models.DateTimeField(auto_now_add=True, verbose_name="Cambió el")

    class Meta:
        unique_together = ("operacion", "nombre")
        verbose_name = "Nombre anterior de operación"
        verbose_name_plural = "Nombres anteriores de operaciones"

    def __str__(self):
        return f"{self.nombre} → {self.operacion}"    


class TiempoFijo(models.Model):
    """Tiempo fijo del catálogo; manda sobre el Estudio de tiempos (ej. Empaquetar pedido chico = 3 min por pedido)."""

    operacion = models.OneToOneField(
        OperacionDetallada, on_delete=models.CASCADE, related_name="tiempo_fijo", verbose_name="Operación detallada",
    )
    minutos = models.DecimalField(
        max_digits=7, decimal_places=2, validators=[MinValueValidator(Decimal("0.01"))], verbose_name="Minutos",
    )
    por_pedido = models.BooleanField(default=True, verbose_name="Por pedido (no se multiplica por la cantidad)")

    class Meta:
        ordering = ["operacion__nombre"]
        verbose_name = "Tiempo fijo"
        verbose_name_plural = "Tiempos fijos"

    def __str__(self):
        return f"{self.operacion.nombre} · {self.minutos} min {'por pedido' if self.por_pedido else 'por pieza'}"


class Escalon(models.Model):
    """Minutos por pedido según la cantidad (ej. Contar y revisar: hasta 999 → 3 · hasta 5,000 → 6 …)."""

    operacion = models.ForeignKey(
        OperacionDetallada, on_delete=models.CASCADE, related_name="escalones", verbose_name="Operación detallada",
    )
    hasta = models.PositiveIntegerField(
        null=True, blank=True, verbose_name="Hasta (piezas)", help_text="Vacío = más de lo anterior.",
    )
    minutos = models.DecimalField(
        max_digits=7, decimal_places=2, validators=[MinValueValidator(Decimal("0.01"))], verbose_name="Minutos por pedido",
    )

    class Meta:
        ordering = ["operacion__nombre", F("hasta").asc(nulls_last=True)]
        verbose_name = "Escalón de tiempo"
        verbose_name_plural = "Escalones de tiempo"

    def __str__(self):
        tope = f"hasta {self.hasta:,}" if self.hasta is not None else "más"
        return f"{self.operacion.nombre} · {tope} → {self.minutos} min"
