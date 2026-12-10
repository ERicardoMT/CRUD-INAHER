"""Fotos subidas desde el celular: se reducen a 1,600 px por lado y se guardan como JPEG."""
from io import BytesIO
from pathlib import Path

from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import InMemoryUploadedFile
from PIL import Image, ImageOps

LADO_MAYOR = 1600
# Un celular saca fotos de 12 a 50 megapíxeles. Más que esto en 5 MB es una «bomba de descompresión»:
# unos KB que al abrirse ocupan gigas de memoria (prueba de seguridad 10-dic).
MAX_PIXELES = 60_000_000


class FotoInvalida(ValidationError, ValueError):
    """Es ValidationError (formularios, Envíos, Vulcanizado) y ValueError (los que ya atrapaban ese)."""


def comprimir_foto(archivo, lado_mayor=LADO_MAYOR, calidad=80):
    """La foto ya reducida. Si no es una imagen que se pueda abrir, ValidationError con el motivo."""
    try:
        imagen = Image.open(archivo)  # solo lee el encabezado: todavía no ocupa memoria
        if imagen.width * imagen.height > MAX_PIXELES:
            raise FotoInvalida("La imagen es demasiado grande (más de 60 megapíxeles).")
        imagen = ImageOps.exif_transpose(imagen)  # respeta la orientación del celular
        imagen.thumbnail((lado_mayor, lado_mayor))
    except FotoInvalida:
        raise
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
        raise FotoInvalida("No se pudo leer la imagen. Sube una foto JPG, PNG o WEBP.") from None
    if imagen.mode not in ("RGB", "L"):
        imagen = imagen.convert("RGB")
    salida = BytesIO()
    imagen.save(salida, "JPEG", quality=calidad, optimize=True)  # sin EXIF: no guarda la ubicación GPS
    tamano = salida.tell()
    salida.seek(0)
    return InMemoryUploadedFile(salida, "acuse", f"{Path(archivo.name).stem}.jpg", "image/jpeg", tamano, None)
