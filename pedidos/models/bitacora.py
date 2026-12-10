from django.db import models



class MovimientoPedido(models.Model):
    """Bitácora: quién eliminó, archivó o desarchivó un pedido."""
    class Accion(models.TextChoices):
        ELIMINADO = "ELIMINADO", "Eliminado"
        ARCHIVADO = "ARCHIVADO", "Archivado"
        ARCHIVADO_SIN_TERMINAR = "ARCHIVADO_SIN_TERMINAR", "Archivado sin terminar"
        DESARCHIVADO = "DESARCHIVADO", "Desarchivado"
        FOLIO_CAMBIADO = "FOLIO_CAMBIADO", "Folio de factura cambiado"
        CAPTURADO = "CAPTURADO", "Capturado"
        EDITADO = "EDITADO", "Editado"
        ESTATUS = "ESTATUS", "Estatus"
        ENTREGA = "ENTREGA", "Entrega registrada"
        ENTREGA_QUITADA = "ENTREGA_QUITADA", "Entrega quitada"
        NOTAS = "NOTAS", "Notas"
        ADJUNTO = "ADJUNTO", "Adjunto agregado"
        ADJUNTO_QUITADO = "ADJUNTO_QUITADO", "Adjunto quitado"
        FACTURA = "FACTURA", "Factura"
        PAGO = "PAGO", "Pago registrado"
        PAGO_QUITADO = "PAGO_QUITADO", "Pago quitado"
        RUTA = "RUTA", "Ruta cargada en Designación"

    fecha = models.DateTimeField(auto_now_add=True, verbose_name="Fecha")
    accion = models.CharField(max_length=30, choices=Accion.choices, verbose_name="Acción")
    # Se guarda el número como texto para que el registro sobreviva a la eliminación
    pedido_numero = models.CharField(max_length=30, verbose_name="# Pedido")
    detalle = models.CharField(max_length=255, blank=True, default="", verbose_name="Detalle")
    usuario = models.CharField(max_length=150, verbose_name="Quién")

    class Meta:
        ordering = ["-fecha", "-id"]
        verbose_name = "Movimiento de pedido"
        verbose_name_plural = "Bitácora de pedidos"

    def __str__(self):
        return f"{self.get_accion_display()} · {self.pedido_numero} · {self.usuario}"
    @classmethod
    def registrar(cls, pedido, accion, usuario, detalle=""):
        """Un solo lugar para anotar en la bitácora."""
        return cls.objects.create(
            pedido_numero=pedido.numero, accion=accion,
            usuario=(usuario or "Sin nombre")[:150], detalle=str(detalle)[:255],
        )
