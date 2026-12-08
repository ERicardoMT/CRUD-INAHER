from django.db import models


class PedidoBorrado(models.Model):
    """
    Un pedido eliminado con todo lo suyo (partidas, tareas activas y archivadas, entregas, pagos, adjuntos y envíos).
    Sale de todos lados al momento; aquí queda la copia para regresarlo tal cual o borrarlo para siempre.
    """

    numero = models.CharField(max_length=30, verbose_name="# Pedido")
    cliente = models.CharField(max_length=150, blank=True, default="", verbose_name="Cliente")
    descripcion = models.CharField(max_length=255, blank=True, default="", verbose_name="Descripción")
    tareas = models.PositiveIntegerField(default=0, verbose_name="Tareas")
    con_avance = models.BooleanField(default=False, verbose_name="Tenía ✓ o avance")
    borrado_por = models.CharField(max_length=150, verbose_name="Quién lo borró")
    borrado_en = models.DateTimeField(auto_now_add=True, verbose_name="Borrado el")
    datos = models.TextField(verbose_name="Copia (JSON)")

    class Meta:
        ordering = ["-borrado_en", "-id"]
        verbose_name = "Pedido borrado"
        verbose_name_plural = "Pedidos borrados"
        permissions = [("administrar_borrados", "Puede restaurar o borrar para siempre los pedidos borrados")]

    def __str__(self):
        return f"#{self.numero} · {self.borrado_por}"
