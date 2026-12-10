"""
Catálogo de moldes ↔ Excel «Moldes de Neopreno» (Control 02-dic, 24b).

- Exportar: el catálogo completo con las mismas columnas que lee Importar. Con el catálogo vacío
  sale solo el renglón de encabezados: esa es la plantilla. Las fotos van pegadas en su celda, en miniatura
  (la foto completa se ve en la ficha del molde).
- Importar: busca los encabezados en las primeras 15 filas y reconoce las columnas por su nombre
  (sin acentos ni mayúsculas). Cada molde se reconoce por su «#»; sin «#», por el modelo. Los que
  ya existen no se dan de alta otra vez: solo se corrige lo que cambió. Los renglones nuevos se
  crean. Lo que no venga en el Excel se deja como está.
- Fotos: las de las columnas de foto (pegadas sobre la celda, o «en la celda» de Excel 365) entran
  a los moldes que todavía no tienen esa foto. Para cambiar una foto, se cambia en la ficha del molde.
- Fotos en ZIP (opción b): cada foto nombrada con el # del molde; esas sí reemplazan a la que había.
"""
import posixpath
import re
import unicodedata
import xml.etree.ElementTree as ET
import zipfile
from collections import defaultdict
from decimal import Decimal, InvalidOperation
from io import BytesIO
from pathlib import PurePosixPath

from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import transaction
from openpyxl import Workbook, load_workbook
from openpyxl.drawing.image import Image as ImagenExcel
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.utils.cell import coordinate_to_tuple
from openpyxl.worksheet.datavalidation import DataValidation

from core.excel import fila_segura
from pedidos.fotos import comprimir_foto

from .models import Molde, cabe

COLUMNAS = {
    "modelo": ["modelo", "molde", "clave", "producto"],
    "condicion": ["condicion", "estado del molde", "estado"],
    "num_moldes": ["numero de moldes", "no de moldes", "num moldes", "moldes", "cantidad de moldes", "cavidades"],
    "piezas_tandada": ["piezas por tandada", "pz por tandada", "pzas por tandada", "piezas tandada", "por tandada", "tandada"],
    "tandadas": ["tandadas", "numero de tandadas", "no de tandadas", "num tandadas"],
    "tiempo_min": ["tiempo de vulcanizado", "tiempo vulcanizado", "tiempo", "minutos"],
    "gramaje_g": ["gramaje", "gramos", "peso"],
    "notas": ["notas", "nota", "observaciones", "observacion", "comentarios"],
    "mis_notas": ["mis notas"],
    "foto_molde": ["foto del molde", "foto molde", "foto de molde", "imagen del molde", "imagen molde"],
    "foto_individual": ["molde individual"],
    "foto_pieza": ["pieza final", "foto pieza", "foto de la pieza", "imagen de la pieza", "producto final"],
}
# El número de molde: «#» o un encabezado que sea exactamente uno de estos
NUMERO = {"no", "num", "numero", "numero de molde", "no de molde", "id"}
CONDICIONES = {"nuevo": "NUEVO", "ok": "OK", "bien": "OK", "bueno": "OK", "viejo": "VIEJO", "danado": "DANADO", "malo": "DANADO"}
FOTOS = ("foto_molde", "foto_individual", "foto_pieza")
# Exportar: columnas y títulos en orden (los mismos que reconoce Importar)
EXPORTAR = [
    ("numero", "#", 6), ("modelo", "Modelo", 18), ("condicion", "Condición", 11), ("num_moldes", "No. de moldes", 10),
    ("piezas_tandada", "Piezas por tandada", 11), ("tandadas", "Tandadas", 10), ("tiempo_min", "Tiempo de vulcanizado (min)", 13),
    ("gramaje_g", "Gramaje (g)", 10), ("notas", "Notas", 36), ("mis_notas", "Mis notas", 30),
    ("foto_molde", "Foto del molde", 16), ("foto_individual", "Foto del molde individual", 16),
    ("foto_pieza", "Foto de la pieza final", 16),
]
ALTO_FOTO = 72  # px de las fotos pegadas en el Excel
MINIATURA = 240  # px del lado mayor: el Excel lleva miniaturas, no la foto completa (B3: pesaba 26 MB)
REL_ID = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"


def _limpio(valor):
    texto = unicodedata.normalize("NFKD", str(valor or ""))
    texto = "".join(c for c in texto if not unicodedata.combining(c)).lower()
    return " ".join(re.sub(r"[^a-z0-9 ]", " ", texto).split())


def _columnas(fila):
    """{campo: índice} según los encabezados; la coincidencia más larga gana."""
    encontrados = {}
    for i, celda in enumerate(fila):
        texto = _limpio(celda)
        if str(celda or "").strip() == "#" or texto in NUMERO:
            encontrados.setdefault("numero", i)
            continue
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
    return int(n) if entero else n.quantize(Decimal("0.1"))  # como se guarda: 1 decimal


# ---------------------------------------------------------------- Exportar

def exportar_moldes():
    """Libro con el catálogo completo; con el catálogo vacío, solo los encabezados (la plantilla)."""
    libro = Workbook()
    hoja = libro.active
    hoja.title = "Moldes de Neopreno"
    hoja.append([titulo for _, titulo, _ in EXPORTAR])
    for i, (_, _, ancho) in enumerate(EXPORTAR, start=1):
        hoja.column_dimensions[get_column_letter(i)].width = ancho
        celda = hoja.cell(row=1, column=i)
        celda.font = Font(bold=True, color="FFFFFF")
        celda.fill = PatternFill("solid", fgColor="1F3A68")
        celda.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    hoja.row_dimensions[1].height = 32
    hoja.freeze_panes = "C2"
    condiciones = DataValidation(type="list", formula1='"Nuevo,Ok,Viejo,Dañado"', allow_blank=True)
    hoja.add_data_validation(condiciones)
    condiciones.add("C2:C2000")

    columna = {campo: get_column_letter(i) for i, (campo, _, _) in enumerate(EXPORTAR, start=1)}
    for fila, molde in enumerate(Molde.objects.order_by("numero", "pk"), start=2):
        hoja.append(fila_segura([
            molde.get_condicion_display() if campo == "condicion" else getattr(molde, campo)
            for campo, _, _ in EXPORTAR if campo not in FOTOS
        ]))
        pegadas = [_pegar_foto(hoja, getattr(molde, campo), f"{columna[campo]}{fila}") for campo in FOTOS]
        hoja.row_dimensions[fila].height = ALTO_FOTO * 0.8 if any(pegadas) else None
        for celda in hoja[fila]:
            celda.alignment = Alignment(vertical="top", wrap_text=True)
    return libro


def _pegar_foto(hoja, foto, celda):
    if not foto:
        return False
    try:
        with foto.open("rb") as archivo:
            imagen = ImagenExcel(BytesIO(comprimir_foto(archivo, lado_mayor=MINIATURA, calidad=70).read()))
    except (OSError, ValueError):  # la foto ya no está en el disco o no es imagen
        return False
    imagen.width, imagen.height = round(imagen.width * ALTO_FOTO / imagen.height), ALTO_FOTO
    hoja.add_image(imagen, celda)
    return True


# ---------------------------------------------------------------- Importar

def importar_moldes(archivo):
    """Devuelve cuántos moldes corrigió, creó y dejó sin cambio, cuántas fotos entraron y cuántos renglones omitió."""
    try:
        libro = load_workbook(archivo, data_only=True)  # completo (no read_only) para leer las fotos
    except Exception as e:  # archivo dañado o no es Excel
        raise ValueError("No se pudo leer el archivo: debe ser un Excel (.xlsx).") from e
    hoja = libro.worksheets[0]
    filas = list(hoja.iter_rows(min_row=1, min_col=1, values_only=True))  # índices = posición real en la hoja
    columnas, inicio = {}, 0
    for i, fila in enumerate(filas[:15]):
        columnas = _columnas(fila)
        if "modelo" in columnas:
            inicio = i + 1
            break
    if "modelo" not in columnas:
        raise ValueError("No encontré la columna «Modelo» (o «Molde») en las primeras filas del Excel. "
                         "Usa «Exportar Excel» para bajar la plantilla con las columnas correctas.")
    fotos = _fotos_de(hoja, archivo) if any(campo in columnas for campo in FOTOS) else {}

    r = {"corregidos": 0, "nuevos": 0, "sin_cambio": 0, "omitidos": 0, "fotos": 0}
    existentes = list(Molde.objects.order_by("numero", "pk"))
    por_numero = {m.numero: m for m in existentes if m.numero}
    por_modelo = defaultdict(list)
    for m in existentes:
        por_modelo[m.modelo.strip().lower()].append(m)
    usados, nuevos = set(), []

    with transaction.atomic():
        for n, fila in enumerate(filas[inicio:], start=inicio):
            def valor(campo):
                i = columnas.get(campo)
                return fila[i] if i is not None and i < len(fila) else None

            datos = _datos(columnas, valor)
            if not datos["modelo"]:
                r["omitidos"] += 1
                continue
            numero = _numero(valor("numero"), entero=True) if "numero" in columnas else None
            imagenes = {campo: fotos[(n, columnas[campo])] for campo in FOTOS
                        if campo in columnas and (n, columnas[campo]) in fotos}
            if numero:
                molde = por_numero.get(numero)
            else:  # sin «#»: por el modelo; el juego viejo y el nuevo son renglones distintos
                libres = [m for m in por_modelo[datos["modelo"].lower()] if m.pk not in usados]
                molde = libres[0] if libres else None
            if molde is None:
                nuevos.append((numero, datos, imagenes))
                continue
            usados.add(molde.pk)
            cambios = [campo for campo, nuevo in datos.items() if getattr(molde, campo) != nuevo]
            for campo in cambios:
                setattr(molde, campo, datos[campo])
            puestas = _poner_fotos(molde, imagenes)
            if cambios or puestas:
                molde.save()
                r["corregidos"] += 1
                r["fotos"] += puestas
            else:
                r["sin_cambio"] += 1

        # Al final, para que un «#» escrito en el Excel no choque con uno puesto solo
        ocupados = set(Molde.objects.exclude(numero=None).values_list("numero", flat=True))
        for numero, datos, imagenes in nuevos:
            molde = Molde(numero=numero if numero not in ocupados else None, **datos)
            r["fotos"] += _poner_fotos(molde, imagenes)
            molde.save()
            ocupados.add(molde.numero)
            r["nuevos"] += 1
    return r


def _datos(columnas, valor):
    """Lo que trae el renglón, solo de las columnas que vienen en el Excel."""
    datos = {"modelo": str(valor("modelo") or "").strip()[:60]}
    if "condicion" in columnas and valor("condicion"):
        datos["condicion"] = CONDICIONES.get(_limpio(valor("condicion")), "NUEVO")
    for campo, entero in (("num_moldes", True), ("piezas_tandada", True), ("tandadas", True),
                          ("tiempo_min", False), ("gramaje_g", False)):
        numero = _numero(valor(campo), entero) if campo in columnas else None
        if campo in columnas and cabe(campo, numero):  # con más dígitos de los permitidos, no se cambia
            datos[campo] = numero
    for campo in ("notas", "mis_notas"):
        if campo in columnas:
            datos[campo] = str(valor(campo) or "").strip()
    return datos


def _poner_fotos(molde, imagenes):
    """Pone las fotos del Excel que el molde todavía no tiene. Devuelve cuántas puso."""
    puestas = 0
    for campo, contenido in imagenes.items():
        if getattr(molde, campo):
            continue
        try:
            foto = comprimir_foto(SimpleUploadedFile(f"molde-{campo}.png", contenido))
        except Exception:  # formato que Pillow no abre (EMF, dañada…): se sube a mano en la ficha
            continue
        setattr(molde, campo, foto)
        puestas += 1
    return puestas


def importar_fotos_zip(archivo):
    """
    Fotos en un ZIP, nombradas con el # del molde (opción b del Control 02-dic, 24b):
    «7.jpg» o «7 molde.jpg» = foto del molde, «7 individual.jpg» = molde individual, «7 pieza.jpg» = pieza final.
    También sirven carpetas: «individual/7.jpg», «pieza/7.jpg». Reemplazan la foto que ya tenía.
    """
    try:
        zf = zipfile.ZipFile(archivo)
    except (OSError, zipfile.BadZipFile) as e:
        raise ValueError("No se pudo leer el archivo: debe ser un .zip con las fotos.") from e
    r = {"fotos": 0, "sin_molde": set(), "no_reconocidas": 0}
    moldes = {m.numero: m for m in Molde.objects.exclude(numero=None)}
    cambiados, viejas = {}, []
    with zf, transaction.atomic():
        for info in zf.infolist():
            ruta = PurePosixPath(info.filename)
            if info.is_dir() or "__MACOSX" in ruta.parts or ruta.name.startswith(".") \
                    or ruta.suffix.lower() not in (".jpg", ".jpeg", ".png", ".webp"):
                continue
            nombre = re.match(r"\s*#?\s*(\d+)(.*)$", ruta.stem)
            molde = moldes.get(int(nombre.group(1))) if nombre else None
            if molde is None:
                if nombre:
                    r["sin_molde"].add(int(nombre.group(1)))
                else:
                    r["no_reconocidas"] += 1
                continue
            texto = _limpio(" ".join([*ruta.parent.parts, nombre.group(2)]))
            campo = ("foto_individual" if "individual" in texto
                     else "foto_pieza" if "pieza" in texto or "final" in texto else "foto_molde")
            try:
                foto = comprimir_foto(SimpleUploadedFile(ruta.name, zf.read(info)))
            except Exception:  # dañada o formato que Pillow no abre
                r["no_reconocidas"] += 1
                continue
            anterior = getattr(molde, campo)
            if anterior and anterior._committed:  # la que ya estaba en el disco (no otra del mismo ZIP)
                viejas.append(anterior.name)
            setattr(molde, campo, foto)
            cambiados[molde.pk] = molde
            r["fotos"] += 1
        for molde in cambiados.values():
            molde.save()
        # Las fotos reemplazadas se borran del disco solo si todo se guardó
        transaction.on_commit(lambda: [Molde._meta.get_field("foto_molde").storage.delete(n) for n in viejas])
    r["sin_molde"] = sorted(r["sin_molde"])
    return r


def _fotos_de(hoja, archivo):
    """{(fila, columna): bytes}, base 0: las pegadas sobre la celda y las «en la celda»."""
    fotos = {}
    for imagen in getattr(hoja, "_images", []):
        desde = getattr(imagen.anchor, "_from", None)
        if desde is None:
            continue
        try:
            fotos.setdefault((desde.row, desde.col), imagen._data())
        except Exception:
            continue
    for lugar, contenido in _fotos_en_celda(archivo).items():
        fotos.setdefault(lugar, contenido)
    return fotos


def _fotos_en_celda(archivo):
    """Imágenes «en la celda» (Excel 365 › Colocar en celda), que openpyxl no lee."""
    try:
        archivo.seek(0)
        zf = zipfile.ZipFile(archivo)
    except (AttributeError, OSError, zipfile.BadZipFile):
        return {}
    with zf:
        nombres = set(zf.namelist())
        if "xl/richData/rdrichvalue.xml" not in nombres:
            return {}
        try:
            return _leer_fotos_en_celda(zf, nombres)
        except (KeyError, ValueError, IndexError, ET.ParseError):
            return {}


def _leer_fotos_en_celda(zf, nombres):
    def xml(ruta):
        return ET.fromstring(zf.read(ruta))

    def hijos(nodo, nombre):
        return [e for e in nodo if e.tag.rsplit("}", 1)[-1] == nombre]

    def destinos(rels, carpeta):
        salida = {}
        for rel in xml(rels):
            destino = rel.get("Target", "")
            salida[rel.get("Id")] = (destino.lstrip("/") if destino.startswith("/")
                                     else posixpath.normpath(posixpath.join(carpeta, destino)))
        return salida

    # 1) Valor enriquecido → archivo de la imagen
    relaciones = destinos("xl/richData/_rels/richValueRel.xml.rels", "xl/richData")
    imagenes = [relaciones.get(rel.get(REL_ID)) for rel in hijos(xml("xl/richData/richValueRel.xml"), "rel")]
    posicion = []  # en cada estructura, qué <v> trae el número de imagen
    if "xl/richData/rdrichvaluestructure.xml" in nombres:
        for estructura in hijos(xml("xl/richData/rdrichvaluestructure.xml"), "s"):
            claves = [k.get("n") for k in hijos(estructura, "k")]
            posicion.append(claves.index("_rvRel:LocalImageIdentifier") if "_rvRel:LocalImageIdentifier" in claves else None)
    valores = []
    for rv in hijos(xml("xl/richData/rdrichvalue.xml"), "rv"):
        s = int(rv.get("s", 0))
        pos = posicion[s] if s < len(posicion) else 0
        vs = [v.text for v in hijos(rv, "v")]
        try:
            valores.append(imagenes[int(vs[pos])] if pos is not None else None)
        except (IndexError, TypeError, ValueError):
            valores.append(None)

    # 2) «vm» de la celda → valor enriquecido (metadata.xml; si no viene, vm − 1)
    indice = {}
    if "xl/metadata.xml" in nombres:
        meta = xml("xl/metadata.xml")
        futuros = []
        for fm in hijos(meta, "futureMetadata"):
            if fm.get("name") == "XLRICHVALUE":
                futuros = [int(next((e.get("i") for e in bk.iter() if e.tag.endswith("}rvb")), -1))
                           for bk in hijos(fm, "bk")]
        for bloque in hijos(meta, "valueMetadata"):
            for vm, bk in enumerate(hijos(bloque, "bk"), start=1):
                rc = hijos(bk, "rc")
                if rc and 0 <= int(rc[0].get("v", -1)) < len(futuros):
                    indice[vm] = futuros[int(rc[0].get("v"))]

    # 3) Las celdas con imagen de la primera hoja
    primera = next(e for e in xml("xl/workbook.xml").iter() if e.tag.endswith("}sheet"))
    ruta_hoja = destinos("xl/_rels/workbook.xml.rels", "xl")[primera.get(REL_ID)]
    fotos = {}
    for celda in xml(ruta_hoja).iter():
        if not (celda.tag.endswith("}c") and celda.get("vm")):
            continue
        vm = int(celda.get("vm"))
        i = indice.get(vm, vm - 1)
        ruta = valores[i] if 0 <= i < len(valores) else None
        if ruta in nombres:
            fila, columna = coordinate_to_tuple(celda.get("r"))
            fotos[(fila - 1, columna - 1)] = zf.read(ruta)
    return fotos
