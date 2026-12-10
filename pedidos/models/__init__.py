"""
Modelos de Pedidos, en partes (auditoría 10-dic, arquitectura 5).
Aquí quedan los ayudantes que usan varias apps (max_5mb, normalizar, q_tarea_viva…): las migraciones los
citan como pedidos.models.<nombre>, así que no se mueven de este archivo.
"""
from django.core.exceptions import ValidationError
from django.core.validators import RegexValidator
from django.db.models import Q
from ..catalogo import modelos_catalogo
import re
import unicodedata


# Al archivar un día, las tareas pendientes se copian a la jornada siguiente y la
# original queda sin ✓ en la jornada cerrada. Para no contarlas doble, solo son
# "vigentes" las tareas hechas o las que están en jornadas abiertas.
Q_ITEM_VIGENTE = Q(hecho=True) | Q(designacion__cerrada=False)
Q_ITEM_VIGENTE_REL = Q(items_designacion__hecho=True) | Q(items_designacion__designacion__cerrada=False)
Q_ITEM_PENDIENTE_REL = Q(items_designacion__hecho=False, items_designacion__designacion__cerrada=False)
Q_ITEM_PENDIENTE = Q(hecho=False, designacion__cerrada=False)

# Tarea viva = sigue en Designación: jornada abierta, sin cerrar en Nuevo día y sin archivar con el pedido.
# Designación la usa como reglas.Q_ACTIVA; aquí, con prefijo, para preguntar desde el pedido.
CAMPOS_TAREA_VIVA = {"designacion__cerrada": False, "fecha_cierre__isnull": True, "cerrada_al_archivar": False}


def q_tarea_viva(prefijo=""):
    return Q(**{prefijo + campo: valor for campo, valor in CAMPOS_TAREA_VIVA.items()})


def porcentaje(parte, total):
    return round(parte * 100 / total) if total else 0

# Letras (con acentos/ñ), números y signos comunes.
texto_seguro = RegexValidator(
    r"^[\w\s.,;:#°/()&'\"¿?¡!@%+\-]*$",
    "Solo letras, números y signos básicos (sin emojis ni símbolos especiales).",
)
solo_guia = RegexValidator(r"^[A-Za-z0-9\-]*$", "La guía solo lleva letras, números y guiones.")

ACUSE_MAX_MB = 5


def max_5mb(archivo):
    if archivo.size > ACUSE_MAX_MB * 1024 * 1024:
        raise ValidationError(f"El archivo pesa más de {ACUSE_MAX_MB} MB.")
solo_folio = RegexValidator(r"^[A-Za-z0-9\-]*$", "Solo letras, números y guiones.")


def normalizar(texto):
    """Para buscar: sin acentos, minúsculas, solo letras y números ("#F-2231" → "f2231")."""
    texto = unicodedata.normalize("NFKD", str(texto or ""))
    texto = "".join(c for c in texto if not unicodedata.combining(c))
    return re.sub(r"[^0-9a-z]", "", texto.lower())

def detectar_modelo(descripcion):
    """Modelo exacto según el catálogo del motor de rutas. R-3 no trae MR-338 ni NR-3."""
    texto = (descripcion or "").upper()
    for modelo in sorted(modelos_catalogo(), key=len, reverse=True):
        partes = [re.escape(p) for p in re.split(r"[\s\-]+", modelo.upper()) if p]
        patron = r"(?<![A-Z0-9])" + r"[\s\-]?".join(partes) + r"(?![A-Z0-9])"
        if re.search(patron, texto):
            return modelo
    return ""


def armar_busqueda(pedido):
    """Texto del buscador: # pedido, cotización, OC, cliente, folio, partidas, modelos y guías."""
    piezas = [pedido.numero, pedido.cotizacion, pedido.oc_cliente, pedido.factura_folio, pedido.descripcion,
              pedido.cliente.nombre if pedido.cliente_id else ""]
    for descripcion, modelo in pedido.partidas.values_list("descripcion", "modelo"):
        piezas += [descripcion, modelo]
    piezas += list(pedido.entregas.values_list("guia", flat=True))
    return "|".join(normalizar(p) for p in piezas if p)


# ---------------------------------------------------------------- modelos (cada tema en su archivo)
# Van al final: los archivos de abajo toman de aquí los ayudantes de arriba.
from .pedido import Cliente, Pedido, PedidoQuerySet
from .partidas import PartidaPedido
from .bitacora import MovimientoPedido
from .entregas import Entrega, EntregaPartida
from .pagos import Pago
from .adjuntos import AdjuntoPedido
