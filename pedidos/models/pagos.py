from django.core.validators import MinValueValidator
from decimal import Decimal
from django.db import models
from django.utils import timezone

from . import texto_seguro
from .pedido import Pedido


class Pago(models.Model):
    """Pagos del pedido. Anticipo y Abono llevan cantidad en pesos; la cobranza completa sigue en el SAE."""

    class Tipo(models.TextChoices):
        LIQUIDACION = "LIQUIDACION", "Liquidación (pago total)"
        ANTICIPO = "ANTICIPO", "Anticipo"
        ABONO = "ABONO", "Abono"

    class Forma(models.TextChoices):
        TRANSFERENCIA = "TRANSFERENCIA", "Transferencia"
        EFECTIVO = "EFECTIVO", "Efectivo"
        TARJETA = "TARJETA", "Tarjeta"
        MERCADO_PAGO = "MERCADO_PAGO", "Mercado Pago"
        CREDITO = "CREDITO", "Crédito (por cobrar)"

    pedido = models.ForeignKey(Pedido, on_delete=models.CASCADE, related_name="pagos")
    fecha = models.DateField(default=timezone.localdate, verbose_name="Fecha de pago")
    tipo = models.CharField(max_length=15, choices=Tipo.choices, default=Tipo.LIQUIDACION, verbose_name="Tipo")
    monto = models.DecimalField(
        max_digits=12, decimal_places=2, null=True, blank=True,
        validators=[MinValueValidator(Decimal("0.01"))], verbose_name="Cantidad ($)",
    )
    forma = models.CharField(max_length=15, choices=Forma.choices, default=Forma.TRANSFERENCIA, verbose_name="Forma de pago")
    nota = models.CharField(max_length=200, blank=True, default="", validators=[texto_seguro], verbose_name="Nota")
    registrado_por = models.CharField(max_length=150, blank=True, default="", verbose_name="Registró")
    registrado_en = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["fecha", "id"]
        verbose_name = "Pago"
        verbose_name_plural = "Pagos"

    def __str__(self):
        return f"{self.get_tipo_display()} · {self.pedido.numero} · {self.fecha:%d/%m/%Y}"
    @property
    def texto(self):
        """Anticipo $1,500.00 · 24/11/2026 · Transferencia (ventana, bitácora y Excel)."""
        monto = f" ${self.monto:,.2f}" if self.monto else ""
        return f"{self.get_tipo_display()}{monto} · {self.fecha:%d/%m/%Y} · {self.get_forma_display()}"
