"""
Rangos de fechas de las pantallas (botones «90 días · Este mes · …» y Desde/Hasta a mano).
Los usan Archivo, Eficiencia y Estudio de tiempos; antes vivían en archivo/views.py y las otras
apps importaban esa vista (auditoría 10-dic, arquitectura 1).
"""
from datetime import date, timedelta

from django.utils.dateparse import parse_date

from .paginas import con_parametros


def fecha_de(texto):
    try:
        return parse_date(texto or "")
    except ValueError:
        return None


def texto_rango(desde, hasta):
    if not (desde or hasta):
        return "todas las fechas"
    inicio = f"{desde:%d/%m/%Y}" if desde else "…"
    fin = f"{hasta:%d/%m/%Y}" if hasta else "…"
    return f"{inicio} – {fin}"


def rangos_archivo(hoy):
    """Botones del Archivo: clave → (nombre, desde, hasta)."""
    return {
        "90": ("90 días", hoy - timedelta(days=90), hoy),
        "mes": ("Este mes", hoy.replace(day=1), hoy),
        "anio": ("Este año", hoy.replace(month=1, day=1), hoy),
        "anterior": (str(hoy.year - 1), date(hoy.year - 1, 1, 1), date(hoy.year - 1, 12, 31)),
        "todo": ("Todo", None, None),
    }


def leer_rango(request, hoy, rangos=rangos_archivo, defecto="90"):
    """Botón de rango o Desde/Hasta a mano (escribir una fecha pasa a "fechas a mano")."""
    opciones = rangos(hoy)
    clave = request.GET.get("rango")
    if clave is None and not (request.GET.get("desde") or request.GET.get("hasta")):
        clave = defecto
    if clave in opciones:
        _, desde, hasta = opciones[clave]
        return clave, desde, hasta
    return "", fecha_de(request.GET.get("desde")), fecha_de(request.GET.get("hasta"))


def botones_rango(request, hoy, activo, rangos=rangos_archivo):
    return [
        {"nombre": nombre, "activo": clave == activo,
         "url": con_parametros(request, quitar=("desde", "hasta", "tarjeta", "q"), rango=clave)}
        for clave, (nombre, _, _) in rangos(hoy).items()
    ]
