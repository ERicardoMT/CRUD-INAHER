from django.core.validators import FileExtensionValidator, MinValueValidator
from django.db import models
from django.utils import timezone
from urllib.parse import quote

from . import texto_seguro, solo_guia, max_5mb
from .pedido import Pedido
from .partidas import PartidaPedido
from .bitacora import MovimientoPedido


class Entrega(models.Model):
    """Entrega a cliente. Admite parciales: el pedido se cierra al completar la cantidad."""

    class Paqueteria(models.TextChoices):
        ESTAFETA = "ESTAFETA", "Estafeta"
        DHL = "DHL", "DHL"
        FEDEX = "FEDEX", "FedEx"
        PAQUETEXPRESS = "PAQUETEXPRESS", "Paquetexpress"
        MERCADO_LIBRE = "MERCADO_LIBRE", "Mercado Libre"
        CASTORES = "CASTORES", "Castores"
        TRES_GUERRAS = "TRES_GUERRAS", "Tres Guerras"
        FLETE_PROPIO = "FLETE_PROPIO", "Flete propio"
        CLIENTE_RECOGE = "CLIENTE_RECOGE", "Cliente recoge"
        OTRA = "OTRA", "Otra"

    SIN_GUIA = {Paqueteria.FLETE_PROPIO, Paqueteria.CLIENTE_RECOGE}
    RASTREO = {
        Paqueteria.ESTAFETA: "https://rastreositecorecms.azurewebsites.net/Tracking/searchByGet/?wayBillType=1&wayBill={}",
        Paqueteria.DHL: "https://www.dhl.com/mx-es/home/rastreo.html?tracking-id={}&submit=1",
        Paqueteria.FEDEX: "https://www.fedex.com/fedextrack/?trknbr={}",
        Paqueteria.PAQUETEXPRESS: "https://www.paquetexpress.com.mx/rastreo/{}",
    }

    pedido = models.ForeignKey(Pedido, on_delete=models.CASCADE, related_name="entregas")
    fecha = models.DateField(default=timezone.localdate, verbose_name="Fecha de entrega")
    cantidad = models.PositiveIntegerField(
        validators=[MinValueValidator(1, "La cantidad debe ser mayor a 0.")],
        verbose_name="Cantidad entregada",
    )
    nota = models.CharField(max_length=200, blank=True, default="", validators=[texto_seguro], verbose_name="Nota")
    recibe = models.CharField(max_length=80, blank=True, default="", validators=[texto_seguro], verbose_name="Quién recibe")
    paqueteria = models.CharField(max_length=20, choices=Paqueteria.choices, blank=True, default="", verbose_name="Paquetería")
    paqueteria_otra = models.CharField(max_length=60, blank=True, default="", validators=[texto_seguro], verbose_name="¿Cuál paquetería?")
    guia = models.CharField(max_length=40, blank=True, default="", validators=[solo_guia], verbose_name="Número de guía", db_index= True,)
    acuse = models.ImageField(
        upload_to="acuses/%Y/%m/", blank=True,
        validators=[FileExtensionValidator(["jpg", "jpeg", "png", "webp"]), max_5mb],
        verbose_name="Foto / acuse",
    )
    registrada_por = models.CharField(max_length=150, blank=True, default="", verbose_name="Registró")
    registrada_en = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["fecha", "id"]
        verbose_name = "Entrega"
        verbose_name_plural = "Entregas"

    def __str__(self):
        return f"{self.cantidad} pzas · {self.pedido.numero} · {self.fecha:%d/%m/%Y}"
    
    @property
    def paqueteria_nombre(self):
        """Nombre a mostrar: si es "Otra", lo que escribió el usuario."""
        if self.paqueteria == self.Paqueteria.OTRA and self.paqueteria_otra:
            return self.paqueteria_otra
        return self.get_paqueteria_display()
    
    @property
    def rastreo_url(self):
        plantilla = self.RASTREO.get(self.paqueteria)
        return plantilla.format(quote(self.guia)) if plantilla and self.guia else ""

    def quitar(self, quien, detalle=""):
        """Borra la entrega (capturada por error o un envío que se regresó) y el pedido se recalcula."""
        pedido = self.pedido
        MovimientoPedido.registrar(pedido, MovimientoPedido.Accion.ENTREGA_QUITADA, quien, detalle or self)
        self.acuse.delete(save=False)
        self.delete()
        pedido.actualizar_por_entregas()


class EntregaPartida(models.Model):
    """Cuánto de cada partida se fue en una entrega."""
    entrega = models.ForeignKey(Entrega, on_delete=models.CASCADE, related_name="partidas")
    partida = models.ForeignKey(PartidaPedido, on_delete=models.CASCADE, related_name="entregas")
    cantidad = models.PositiveIntegerField(verbose_name="Entregado")

    class Meta:
        verbose_name = "Partida entregada"
        verbose_name_plural = "Partidas entregadas"
