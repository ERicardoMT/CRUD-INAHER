"""
Excel que se descargan: que ningún dato capturado se vuelva fórmula ni tumbe la descarga (prueba de seguridad 10-dic).

- fila_segura: quita los caracteres de control que Excel no acepta (openpyxl truena con ellos: un
  tabulador vertical pegado desde otro Excel o un «\\x00» en la búsqueda daban error 500).
- guardar: antes de guardar, todo lo que openpyxl tomó por fórmula (texto que empieza con «=») se guarda
  como texto. Así «=HYPERLINK(…)» escrito en un pedido se ve tal cual y no abre nada al abrir el archivo.
  Ninguna exportación del sistema escribe fórmulas a propósito.
"""
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE


def texto_seguro(valor):
    return ILLEGAL_CHARACTERS_RE.sub("", valor) if isinstance(valor, str) else valor


def fila_segura(fila):
    return [texto_seguro(valor) for valor in fila]


def guardar(libro, destino):
    for hoja in libro.worksheets:
        for fila in hoja.iter_rows():
            for celda in fila:
                if celda.data_type == "f":
                    celda.data_type = "s"
    libro.save(destino)
