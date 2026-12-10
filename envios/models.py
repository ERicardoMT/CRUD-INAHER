"""
Módulo Envíos (Corrección 25 · 1-dic-2026).

Por empacar → Empacado → Enviado (foráneo) o Entregado (local).
- Empacar sigue siendo una tarea de la Designación: al palomearla, el pedido sale Empacado aquí.
- Solo quien tiene el permiso «Puede enviar» elige foráneo o local, toma las fotos y cierra el envío.
  Cada quien ve y hace solo los tipos que tiene prendidos (foráneo, local o los dos · 10-dic).
- Sin las fotos obligatorias no se puede marcar Enviado ni Entregado (local: solo la de la entrega, S12 9-dic).
- La guía es el mismo dato que «Enviado» en la ficha del pedido (la Entrega).
"""
from django.core.validators import FileExtensionValidator, MinValueValidator
from django.db import models
from django.db.models import Q
from django.utils import timezone

from pedidos.models import Entrega, Pedido, max_5mb, solo_guia, texto_seguro


class Envio(models.Model):

    class Tipo(models.TextChoices):
        FORANEO = "FORANEO", "Foráneo"
        LOCAL = "LOCAL", "Local"

    class Paqueteria(models.TextChoices):
        PAQUETEXPRESS = "PAQUETEXPRESS", "Paquetexpress"
        ESTAFETA = "ESTAFETA", "Estafeta"
        MERCADO_LIBRE = "MERCADO_LIBRE", "Mercado Libre"
        OTRA = "OTRA", "Otra"

    pedido = models.ForeignKey(Pedido, on_delete=models.CASCADE, related_name="envios")
    tipo = models.CharField(max_length=10, choices=Tipo.choices, verbose_name="Foráneo o local")
    paqueteria = models.CharField(max_length=20, choices=Paqueteria.choices, blank=True, default="",
                                  verbose_name="Paquetería")
    paqueteria_otra = models.CharField(max_length=60, blank=True, default="", validators=[texto_seguro],
                                       verbose_name="¿Cuál paquetería?")
    guia = models.CharField(max_length=40, blank=True, default="", validators=[solo_guia], db_index=True,
                            verbose_name="Núm. de guía")
    cajas = models.PositiveSmallIntegerField(null=True, blank=True, validators=[MinValueValidator(1)],
                                             verbose_name="Cajas")
    kg = models.DecimalField(max_digits=7, decimal_places=2, null=True, blank=True, verbose_name="Kg")
    recoge = models.CharField(max_length=80, blank=True, default="", validators=[texto_seguro],
                              verbose_name="Quién recoge")
    nota = models.CharField(max_length=200, blank=True, default="", validators=[texto_seguro],
                            verbose_name="Nota")

    creado_por = models.CharField(max_length=150, blank=True, default="")
    creado_en = models.DateTimeField(auto_now_add=True)
    cerrado_por = models.CharField(max_length=150, blank=True, default="")
    cerrado_en = models.DateTimeField(null=True, blank=True, db_index=True)
    # La entrega que se registró al cerrar (la misma de «Enviado» en la ficha del pedido)
    entrega = models.ForeignKey(Entrega, on_delete=models.SET_NULL, null=True, blank=True, related_name="envios")

    class Meta:
        ordering = ["-creado_en", "-id"]
        verbose_name = "Envío"
        verbose_name_plural = "Envíos"
        permissions = [
            ("puede_enviar", "Puede enviar"),
            ("enviar_foraneo", "Hace envíos foráneos"),
            ("enviar_local", "Hace envíos locales"),
        ]
        constraints = [
            models.UniqueConstraint(fields=["pedido"], condition=Q(cerrado_en__isnull=True), name="un_envio_abierto_por_pedido"),
        ]

    def __str__(self):
        return f"Envío {self.pedido.numero} · {self.get_tipo_display()}"

    # ----- fotos -----
    @property
    def fotos_casillas(self):
        """Las fotos que se pueden tomar, en el orden de la ficha."""
        return FotoEnvio.CASILLAS[self.tipo]

    @property
    def fotos_requeridas(self):
        return FotoEnvio.REQUERIDAS[self.tipo]

    def fotos_por_tipo(self):
        return {f.tipo: f for f in self.fotos.all()}

    @property
    def fotos_faltan(self):
        tiene = set(self.fotos_por_tipo())
        return [t for t in self.fotos_requeridas if t not in tiene]

    # ----- datos -----
    @property
    def paqueteria_nombre(self):
        if self.paqueteria == self.Paqueteria.OTRA:
            return self.paqueteria_otra or "Otra"
        return self.get_paqueteria_display()

    @property
    def cerrado(self):
        return self.cerrado_en is not None

    def faltantes(self):
        """Lo que falta capturar (sin contar fotos) para poder cerrar: (campo del formulario, texto)."""
        faltan = []
        if self.tipo == self.Tipo.FORANEO:
            if not self.paqueteria:
                faltan.append(("paqueteria", "la paquetería"))
            elif self.paqueteria == self.Paqueteria.OTRA and not self.paqueteria_otra:
                faltan.append(("paqueteria_otra", "el nombre de la paquetería"))
            if not self.guia:
                faltan.append(("guia", "el número de guía"))
        elif not self.recoge:
            faltan.append(("recoge", "el nombre de quien recoge"))
        return faltan

    def datos_faltan(self):
        return [texto for _, texto in self.faltantes()]

    def traer_guia_del_pedido(self):
        """La guía es una sola: si ya se capturó en «Enviado» de la ficha del pedido, aparece aquí."""
        if self.tipo != self.Tipo.FORANEO or self.guia:
            return
        entrega = (self.pedido.entregas.exclude(guia="").filter(envios__isnull=True)
                   .order_by("-registrada_en", "-id").first())
        if entrega:
            self.guia = entrega.guia
            if not self.paqueteria and entrega.paqueteria in self.Paqueteria.values:
                self.paqueteria = entrega.paqueteria
                self.paqueteria_otra = entrega.paqueteria_otra
            self.save(update_fields=["guia", "paqueteria", "paqueteria_otra"])

    def pasar_guia_a_la_entrega(self):
        """Y al revés: lo que se corrige aquí se ve en la ficha del pedido."""
        if not self.entrega_id:
            return
        e = self.entrega
        nueva = {
            "guia": self.guia if self.tipo == self.Tipo.FORANEO else e.guia,
            "paqueteria": self.paqueteria if self.tipo == self.Tipo.FORANEO else Entrega.Paqueteria.CLIENTE_RECOGE,
            "paqueteria_otra": self.paqueteria_otra if self.paqueteria == self.Paqueteria.OTRA else "",
            "recibe": self.recoge if self.tipo == self.Tipo.LOCAL else e.recibe,
        }
        if any(getattr(e, k) != v for k, v in nueva.items()):
            for k, v in nueva.items():
                setattr(e, k, v)
            e.save(update_fields=list(nueva))
            e.pedido.actualizar_busqueda()


class FotoEnvio(models.Model):
    """Cada foto guarda quién la tomó, fecha y hora."""

    class Tipo(models.TextChoices):
        PRODUCTO = "PRODUCTO", "Producto dentro"
        CAJA = "CAJA", "Caja cerrada"
        COMPROBANTE = "COMPROBANTE", "Comprobante de quien recoge"

    CASILLAS = {
        Envio.Tipo.FORANEO: [Tipo.PRODUCTO, Tipo.CAJA],
        Envio.Tipo.LOCAL: [Tipo.COMPROBANTE, Tipo.PRODUCTO, Tipo.CAJA],
    }
    # El pedido local no se empaca: solo la foto de la entrega es obligatoria; las de caja, opcionales (S12, 09-dic)
    REQUERIDAS = {
        Envio.Tipo.FORANEO: [Tipo.PRODUCTO, Tipo.CAJA],
        Envio.Tipo.LOCAL: [Tipo.COMPROBANTE],
    }

    envio = models.ForeignKey(Envio, on_delete=models.CASCADE, related_name="fotos")
    tipo = models.CharField(max_length=12, choices=Tipo.choices)
    imagen = models.ImageField(
        upload_to="envios/%Y/%m/",
        validators=[FileExtensionValidator(["jpg", "jpeg", "png", "webp"]), max_5mb],
    )
    tomada_por = models.CharField(max_length=150, blank=True, default="")
    tomada_en = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["tomada_en", "id"]
        constraints = [models.UniqueConstraint(fields=["envio", "tipo"], name="una_foto_por_tipo")]
        verbose_name = "Foto de envío"
        verbose_name_plural = "Fotos de envío"

    def __str__(self):
        return f"{self.get_tipo_display()} · {self.envio}"
