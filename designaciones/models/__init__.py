"""
Modelos de Designación, en partes (auditoría 10-dic, arquitectura 5): catálogo (personas, máquinas,
operaciones y tiempos), jornada (días y tareas) y rutas de producción. Aquí quedan las constantes y
ayudantes que usan otras apps (MADRE_EMPAQUETAR, MAQUINA_MANUAL…).
"""
import re
from decimal import ROUND_HALF_UP, Decimal

from django.core.validators import MinValueValidator
from django.db import models

def redondear(valor):
    """
    Como ROUND() de la hoja: el medio minuto sube (40.5 → 41).
    round() de Python redondea al par (40.5 → 40), por eso no se usa.
    """
    return int(Decimal(str(valor)).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


# Operación del catálogo para tareas temporales (regla 6): el tiempo vive en la tarea
TAREA_ESPECIAL = ("Tarea especial", "Tarea especial (ver Detalle)")
MAQUINA_MANUAL = "Tarea manual"
MATERIALES = ("fierro-galv", "inox-304")
MADRE_EMPAQUETAR = "Empaquetar"


def material_de_texto(texto):
    """inox si el texto lo dice (inox, acero 304/316); si no, fierro-galv. Igual que el motor de rutas."""
    t = (texto or "").lower()
    if re.search(r"inox|acero 30[46]|t-?30[46]|ss ?30[46]", t):
        return "inox-304"
    return "fierro-galv"


def material_de_operacion(nombre):
    """fierro-galv o inox-304 si el nombre de la operación lo trae; si no, None (operación sin material)."""
    for material in MATERIALES:
        if material in (nombre or ""):
            return material
    return None


def clase_eficiencia(pct):
    """Verde 90 % o más · ámbar 75 a 89 · rojo menos de 75."""
    if pct is None:
        return ""
    if pct >= 90:
        return "efic-ok"
    return "efic-media" if pct >= 75 else "efic-baja"

def campo_tarifa():
    return models.DecimalField(
        max_digits=8, decimal_places=2, null=True, blank=True,
        validators=[MinValueValidator(Decimal("0"))], verbose_name="Tarifa por hora ($)",
    )


# ---------------------------------------------------------------- modelos (cada tema en su archivo)
# Van al final: los archivos de abajo toman de aquí los ayudantes de arriba.
from .catalogo import Escalon, Maquina, NombreAnterior, OperacionDetallada, OperacionMadre, Operario, TiempoFijo
from .jornada import DesignacionDia, ItemDesignacion
from .rutas import FamiliaRuta, PasoRuta
