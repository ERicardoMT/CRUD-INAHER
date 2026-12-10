from django.core.validators import FileExtensionValidator
from django.db import models

from . import max_5mb
from .pedido import Pedido


class AdjuntoPedido(models.Model):
    """Notas y fotos: fotos (se comprimen) o PDF, 5 MB máximo cada uno."""

    pedido = models.ForeignKey(Pedido, on_delete=models.CASCADE, related_name="adjuntos")
    archivo = models.FileField(
        upload_to="pedidos/adjuntos/%Y/%m/",
        validators=[FileExtensionValidator(["jpg", "jpeg", "png", "webp", "pdf"]), max_5mb],
        verbose_name="Archivo",
    )
    nombre = models.CharField(max_length=150, verbose_name="Nombre")
    subido_por = models.CharField(max_length=150, blank=True, default="", verbose_name="Subió")
    subido_en = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-subido_en", "-id"]
        verbose_name = "Adjunto del pedido"
        verbose_name_plural = "Adjuntos del pedido"

    def __str__(self):
        return f"{self.nombre} · {self.pedido.numero}"

    @property
    def es_pdf(self):
        return self.archivo.name.lower().endswith(".pdf")
