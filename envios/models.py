"""Evidencia logística independiente de las entregas y de las tareas de planta.

Un pedido puede salir en varias expediciones; sus fotos y bitácora no se borran
al completar la entrega ni al archivar el pedido.
"""
from decimal import Decimal

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import FileExtensionValidator, MinValueValidator
from django.db import models
from django.db.models import Q
from django.utils import timezone

from pedidos.models import Entrega, Pedido, Q_ITEM_VIGENTE, max_5mb, solo_guia, texto_seguro


class Envio(models.Model):
    class Tipo(models.TextChoices):
        FORANEO = "FORANEO", "Foráneo"
        LOCAL = "LOCAL", "Local"

    class Estado(models.TextChoices):
        POR_EMPACAR = "POR_EMPACAR", "Por empacar"
        EMPACADO = "EMPACADO", "Empacado"
        LISTO = "LISTO", "Listo para salir"
        ENVIADO = "ENVIADO", "Enviado"
        ENTREGADO = "ENTREGADO", "Entregado"

    class MedioLocal(models.TextChoices):
        RECOGE = "RECOGE", "Recoge en planta"
        FLETE = "FLETE", "Flete"
        PAQUETERIA = "PAQUETERIA", "Paquetería"

    PAQUETERIAS = [*Entrega.Paqueteria.choices, ("MERCADO_LIBRE", "Mercado Libre")]
    FINALES = (Estado.ENVIADO, Estado.ENTREGADO)

    pedido = models.ForeignKey(
        Pedido, on_delete=models.SET_NULL, null=True, blank=True, related_name="envios",
        verbose_name="Pedido",
    )
    pedido_numero = models.CharField(max_length=30, db_index=True, verbose_name="Número de pedido")
    cliente_nombre = models.CharField(max_length=150, blank=True, default="", verbose_name="Cliente")
    tipo = models.CharField(max_length=10, choices=Tipo.choices, verbose_name="Destino")
    estado = models.CharField(
        max_length=15, choices=Estado.choices, default=Estado.POR_EMPACAR, verbose_name="Estado",
    )
    fecha_programada = models.DateField(default=timezone.localdate, verbose_name="Fecha programada")
    cantidad = models.PositiveIntegerField(null=True, blank=True, verbose_name="Piezas que salen")
    cajas = models.PositiveSmallIntegerField(default=1, validators=[MinValueValidator(1)], verbose_name="Cajas")
    peso_kg = models.DecimalField(
        max_digits=8, decimal_places=2, null=True, blank=True,
        validators=[MinValueValidator(Decimal("0.01"))], verbose_name="Peso (kg)",
    )
    paqueteria = models.CharField(max_length=20, blank=True, default="", choices=PAQUETERIAS)
    paqueteria_otra = models.CharField(max_length=60, blank=True, default="", validators=[texto_seguro])
    guia = models.CharField(max_length=40, blank=True, default="", validators=[solo_guia], db_index=True)
    medio_local = models.CharField(max_length=15, blank=True, default="", choices=MedioLocal.choices)
    recibe = models.CharField(max_length=100, blank=True, default="", validators=[texto_seguro])
    notas = models.TextField(blank=True, default="")
    creado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="envios_creados",
    )
    enviado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="envios_finalizados",
    )
    creado_en = models.DateTimeField(auto_now_add=True)
    actualizado_en = models.DateTimeField(auto_now=True)
    enviado_en = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-creado_en", "-pk"]
        permissions = [("puede_enviar", "Puede enviar")]
        constraints = [
            models.UniqueConstraint(
                fields=["pedido"],
                condition=~Q(estado__in=["ENVIADO", "ENTREGADO"]),
                name="envio_un_pendiente_por_pedido",
            ),
        ]
        verbose_name = "Envío"
        verbose_name_plural = "Envíos"

    def __str__(self):
        return f"{self.pedido_numero} · {self.get_tipo_display()} · {self.get_estado_display()}"

    def save(self, *args, **kwargs):
        # Copia de los identificadores: las evidencias sobreviven si se elimina el Pedido.
        if self.pedido_id and not self.pedido_numero:
            self.pedido_numero = self.pedido.numero
            if self.pedido.cliente_id:
                self.cliente_nombre = self.pedido.cliente.nombre
        super().save(*args, **kwargs)

    @property
    def estado_visible(self):
        """Empacado se calcula de las ✓ de Designación, sin duplicar su estado."""
        if self.estado == self.Estado.POR_EMPACAR and self.esta_empacado:
            return self.Estado.EMPACADO
        return self.estado

    @property
    def esta_empacado(self):
        if not self.pedido_id:
            return False
        tareas = self.pedido.items_designacion.filter(Q_ITEM_VIGENTE).filter(
            Q(operacion_madre__nombre__iexact="Empaquetar") |
            Q(operacion_madre__nombre__iexact="Empacar")
        )
        return tareas.exists() and not tareas.filter(hecho=False).exists()

    @property
    def paqueteria_nombre(self):
        return self.paqueteria_otra if self.paqueteria == "OTRA" else self.get_paqueteria_display()

    def validar_finalizacion(self):
        """Regla de negocio central: ninguna salida sin evidencia ni autorización de datos."""
        faltan = []
        if not self.esta_empacado:
            faltan.append("la tarea Empaquetar completada")
        if not self.cajas or self.cajas < 1:
            faltan.append("el número de cajas")
        if self.cantidad is None or self.cantidad < 1:
            faltan.append("las piezas que salen")

        if self.tipo == self.Tipo.FORANEO:
            if not self.paqueteria:
                faltan.append("la paquetería")
            if not self.guia:
                faltan.append("el número de guía")
            if not self.peso_kg or self.peso_kg <= 0:
                faltan.append("el peso en kg")
        elif self.tipo == self.Tipo.LOCAL:
            if not self.medio_local:
                faltan.append("cómo se entrega en local")
            if not self.recibe.strip():
                faltan.append("el nombre de quien recibe")
            if self.medio_local == self.MedioLocal.PAQUETERIA and not self.paqueteria:
                faltan.append("la paquetería")
        else:
            faltan.append("el tipo de envío")

        if self.paqueteria == "OTRA" and not self.paqueteria_otra.strip():
            faltan.append("el nombre de la otra paquetería")

        fotos = set(self.evidencias.values_list("tipo", flat=True)) if self.pk else set()
        for tipo, etiqueta in (
            (EvidenciaEnvio.Tipo.PRODUCTO, "la foto del producto dentro de la caja"),
            (EvidenciaEnvio.Tipo.CAJA, "la foto de la caja cerrada"),
        ):
            if tipo not in fotos:
                faltan.append(etiqueta)
        if self.tipo == self.Tipo.LOCAL and EvidenciaEnvio.Tipo.FIRMA not in fotos:
            faltan.append("la firma de recepción")

        if faltan:
            raise ValidationError("Falta registrar: " + ", ".join(faltan) + ".")

    def marcar_finalizado(self, usuario):
        """Cerrar el envío con el estado propio de su destino, tras validar fotos."""
        if self.estado in self.FINALES:
            raise ValidationError("Este envío ya fue finalizado y no se puede reenviar.")
        if self.estado != self.Estado.LISTO:
            raise ValidationError("Primero marca el envío como Listo para salir.")
        self.validar_finalizacion()
        self.estado = self.Estado.ENVIADO if self.tipo == self.Tipo.FORANEO else self.Estado.ENTREGADO
        self.enviado_por = usuario
        self.enviado_en = timezone.now()
        self.save(update_fields=["estado", "enviado_por", "enviado_en", "actualizado_en"])

    def marcar_listo(self):
        if self.estado in self.FINALES:
            raise ValidationError("El envío ya está finalizado.")
        if not self.esta_empacado:
            raise ValidationError("Primero debe quedar completada la tarea Empaquetar.")
        self.estado = self.Estado.LISTO
        self.save(update_fields=["estado", "actualizado_en"])


class EvidenciaEnvio(models.Model):
    class Tipo(models.TextChoices):
        PRODUCTO = "PRODUCTO", "Producto dentro de la caja"
        CAJA = "CAJA", "Caja cerrada y guía"
        FIRMA = "FIRMA", "Firma de quien recibe"

    envio = models.ForeignKey(Envio, on_delete=models.CASCADE, related_name="evidencias")
    tipo = models.CharField(max_length=10, choices=Tipo.choices)
    archivo = models.ImageField(
        upload_to="envios/%Y/%m/",
        validators=[FileExtensionValidator(["jpg", "jpeg", "png", "webp"]), max_5mb],
    )
    capturada_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="evidencias_envio",
    )
    capturada_en = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-capturada_en", "-pk"]
        verbose_name = "Evidencia de envío"
        verbose_name_plural = "Evidencias de envío"


class MovimientoEnvio(models.Model):
    envio = models.ForeignKey(Envio, on_delete=models.CASCADE, related_name="movimientos")
    accion = models.CharField(max_length=40)
    detalle = models.CharField(max_length=255, blank=True, default="")
    usuario = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)
    registrado_en = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-registrado_en", "-pk"]
        verbose_name = "Movimiento de envío"
        verbose_name_plural = "Bitácora de envíos"
