"""
Importar el Excel «Moldes de Neopreno» al catálogo.

Busca el renglón de encabezados en las primeras 15 filas y reconoce las columnas por su nombre
(sin acentos ni mayúsculas): modelo/molde, condición, número de moldes, piezas por tandada,
tiempo (de vulcanizado), gramaje y notas/observaciones. Lo que no venga se deja como está.
Si el modelo ya existe se actualiza; si no, se crea.
"""
import re
import unicodedata
from decimal import Decimal, InvalidOperation

from openpyxl import load_workbook

from .models import Molde

COLUMNAS = {
    "modelo": ["modelo", "molde", "clave", "producto"],
    "condicion": ["condicion", "estado del molde", "estado"],
    "num_moldes": ["numero de moldes", "no de moldes", "num moldes", "moldes", "cantidad de moldes", "cavidades"],
    "piezas_tandada": ["piezas por tandada", "pz por tandada", "pzas por tandada", "piezas tandada", "por tandada", "tandada"],
    "tiempo_min": ["tiempo de vulcanizado", "tiempo vulcanizado", "tiempo", "minutos"],
    "gramaje_g": ["gramaje", "gramos", "peso"],
    "notas": ["notas", "nota", "observaciones", "observacion", "comentarios"],
}
CONDICIONES = {"nuevo": "NUEVO", "ok": "OK", "bien": "OK", "bueno": "OK", "viejo": "VIEJO", "danado": "DANADO", "malo": "DANADO"}


def _limpio(valor):
    texto = unicodedata.normalize("NFKD", str(valor or ""))
    texto = "".join(c for c in texto if not unicodedata.combining(c)).lower()
    return " ".join(re.sub(r"[^a-z0-9 ]", " ", texto).split())


def _columnas(fila):
    """{campo: índice} según los encabezados; la coincidencia más larga gana."""
    encontrados = {}
    for i, celda in enumerate(fila):
        texto = _limpio(celda) or ""
        if not texto:
            continue
        mejor = None
        for campo, nombres in COLUMNAS.items():
            for nombre in nombres:
                if (texto == nombre or nombre in texto) and (mejor is None or len(nombre) > mejor[1]):
                    mejor = (campo, len(nombre))
        if mejor and mejor[0] not in encontrados:
            encontrados[mejor[0]] = i
    return encontrados


def _numero(valor, entero=False):
    if valor in (None, ""):
        return None
    m = re.search(r"\d+(?:[.,]\d+)?", str(valor))
    if not m:
        return None
    try:
        n = Decimal(m.group().replace(",", "."))
    except InvalidOperation:
        return None
    return int(n) if entero else n


def importar_moldes(archivo):
    try:
        libro = load_workbook(archivo, read_only=True, data_only=True)
    except Exception as e:  # archivo dañado o no es Excel
        raise ValueError("No se pudo leer el archivo: debe ser un Excel (.xlsx).") from e
    hoja = libro.worksheets[0]
    filas = list(hoja.iter_rows(values_only=True))
    columnas, inicio = {}, 0
    for i, fila in enumerate(filas[:15]):
        columnas = _columnas(fila)
        if "modelo" in columnas:
            inicio = i + 1
            break
    if "modelo" not in columnas:
        raise ValueError("No encontré la columna «Modelo» (o «Molde») en las primeras filas del Excel.")

    nuevos = actualizados = omitidos = 0
    for fila in filas[inicio:]:
        def valor(campo):
            i = columnas.get(campo)
            return fila[i] if i is not None and i < len(fila) else None

        modelo = str(valor("modelo") or "").strip()
        if not modelo:
            omitidos += 1
            continue
        datos = {}
        if "condicion" in columnas and valor("condicion"):
            datos["condicion"] = CONDICIONES.get(_limpio(valor("condicion")), "NUEVO")
        for campo, entero in (("num_moldes", True), ("piezas_tandada", True), ("tiempo_min", False), ("gramaje_g", False)):
            if campo in columnas:
                datos[campo] = _numero(valor(campo), entero)
        if "notas" in columnas:
            datos["notas"] = str(valor("notas") or "").strip()
        _, creado = Molde.objects.update_or_create(modelo=modelo[:60], defaults=datos)
        nuevos += creado
        actualizados += not creado
    return {"nuevos": nuevos, "actualizados": actualizados, "omitidos": omitidos}
