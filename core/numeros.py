"""Números escritos por el usuario."""
from decimal import Decimal, InvalidOperation


def decimal_de(texto, lugares):
    """
    Texto → Decimal con `lugares` decimales; None si no es un número finito.
    Acepta coma decimal. «NaN» o «Infinity» son Decimal válidos para Python, pero compararlos
    da error 500 (auditoría 10-dic): aquí regresan None como cualquier texto que no es número.
    """
    try:
        valor = Decimal((texto or "").strip().replace(",", "."))
        return valor.quantize(Decimal(1).scaleb(-lugares)) if valor.is_finite() else None
    except InvalidOperation:  # no es número, o es demasiado grande para esos decimales
        return None
