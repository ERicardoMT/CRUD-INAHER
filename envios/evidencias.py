"""Fotos y firmas móviles con validación de contenido y auditoría de captura."""
import base64
import binascii
import re
from io import BytesIO
from uuid import uuid4

from django.core.exceptions import ValidationError
from django.core.files.base import ContentFile
from PIL import Image, ImageChops, UnidentifiedImageError

from pedidos.fotos import comprimir_foto

from .models import EvidenciaEnvio


FOTOS = {
    "foto_producto": EvidenciaEnvio.Tipo.PRODUCTO,
    "foto_caja": EvidenciaEnvio.Tipo.CAJA,
}
MAX_ORIGINAL = 15 * 1024 * 1024
MAX_FIRMA = 600 * 1024
FIRMA = re.compile(r"^data:image/png;base64,([A-Za-z0-9+/=]+)$")


def preparar_fotos(archivos):
    """Comprime sin metadatos GPS, antes de iniciar las escrituras en la BD."""
    preparadas = []
    for campo, tipo in FOTOS.items():
        archivo = archivos.get(campo)
        if not archivo:
            continue
        if archivo.size > MAX_ORIGINAL:
            raise ValidationError("La foto original no puede superar 15 MB.")
        try:
            imagen = comprimir_foto(archivo)
        except (OSError, ValueError, UnidentifiedImageError, Image.DecompressionBombError):
            raise ValidationError("La fotografía no es una imagen válida.")
        if imagen.size > 5 * 1024 * 1024:
            raise ValidationError("La foto comprimida supera 5 MB.")
        # Evita nombres adivinables como /media/envios/2026/12/producto.jpg.
        imagen.name = f"{uuid4().hex}.jpg"
        preparadas.append((tipo, imagen))
    return preparadas


def preparar_firma(data_url):
    if not data_url:
        return None
    match = FIRMA.fullmatch(data_url)
    if not match or len(match.group(1)) > MAX_FIRMA * 2:
        raise ValidationError("La firma debe ser una imagen PNG del recuadro.")
    try:
        datos = base64.b64decode(match.group(1), validate=True)
        if len(datos) > MAX_FIRMA:
            raise ValueError
        imagen = Image.open(BytesIO(datos))
        imagen.verify()
        imagen = Image.open(BytesIO(datos))
        if imagen.format != "PNG" or imagen.width > 1200 or imagen.height > 500:
            raise ValueError
        colores = imagen.convert("RGB")
        fondo = Image.new("RGB", colores.size, "white")
        if ImageChops.difference(colores, fondo).getbbox() is None:
            raise ValueError
    except (ValueError, OSError, binascii.Error, UnidentifiedImageError, Image.DecompressionBombError):
        raise ValidationError("La firma está vacía o no es válida. Firma dentro del recuadro.")
    return ContentFile(datos, name=f"firma-{uuid4().hex}.png")


def guardar_evidencias(envio, usuario, fotos, firma):
    for tipo, archivo in fotos:
        evidencia = EvidenciaEnvio(envio=envio, tipo=tipo, capturada_por=usuario, archivo=archivo)
        evidencia.full_clean()
        evidencia.save()
    if firma:
        evidencia = EvidenciaEnvio(
            envio=envio, tipo=EvidenciaEnvio.Tipo.FIRMA,
            capturada_por=usuario, archivo=firma,
        )
        evidencia.full_clean()
        evidencia.save()
