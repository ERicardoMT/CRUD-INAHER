from django.core.validators import MinValueValidator
from django.db import models

from . import detectar_modelo
from .pedido import Pedido


class PartidaPedido(models.Model):
    pedido = models.ForeignKey(
        Pedido,
        on_delete=models.CASCADE,
        related_name="partidas",
    )
    cantidad = models.PositiveIntegerField(
        default=1,
        validators=[MinValueValidator(1, "La cantidad debe ser mayor a 0.")],
        verbose_name="Cant",
    )
    descripcion = models.CharField(
        max_length=255,
        verbose_name="Descripción",
    )
    modelo = models.CharField(
        max_length=40, blank=True, 
        default="", 
        db_index=True, 
        editable=False, 
        verbose_name="Modelo"
    )
    class Meta:
        ordering = ["id"]
        verbose_name = "Partida"
        verbose_name_plural = "Partidas"

    def __str__(self):
        return f"{self.cantidad} {self.descripcion}"
    
    def save(self, *args, **kwargs):
        self.modelo = detectar_modelo(self.descripcion)
        super().save(*args, **kwargs)

    @property
    def entregado(self):
        return sum(e.cantidad for e in self.entregas.all())

    @property
    def faltan(self):
        return max(self.cantidad - self.entregado, 0)
