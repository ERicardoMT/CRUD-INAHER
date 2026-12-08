"""Control 02-dic, 24b: catálogo de moldes con exportar, plantilla, importar sin duplicar y fotos."""
import shutil
import tempfile
import zipfile
from decimal import Decimal
from io import BytesIO

from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from openpyxl import Workbook, load_workbook
from openpyxl.drawing.image import Image as ImagenExcel
from PIL import Image

from .excel import EXPORTAR, importar_moldes
from .models import Molde

MEDIA = tempfile.mkdtemp()


def png(color="gray"):
    salida = BytesIO()
    Image.new("RGB", (40, 30), color).save(salida, "PNG")
    return salida.getvalue()


def excel(filas, imagenes=()):
    """Bytes de un .xlsx con esos renglones y fotos pegadas [(celda, bytes)]."""
    libro = Workbook()
    for fila in filas:
        libro.active.append(fila)
    for celda, contenido in imagenes:
        libro.active.add_image(ImagenExcel(BytesIO(contenido)), celda)
    salida = BytesIO()
    libro.save(salida)
    return salida.getvalue()


def con_foto_en_celda(contenido, celda, imagen):
    """Agrega una imagen «en la celda» como la guarda Excel 365 (richData + metadata)."""
    entrada, salida = zipfile.ZipFile(BytesIO(contenido)), BytesIO()
    partes = {
        "xl/media/image1.png": imagen,
        "xl/richData/richValueRel.xml": '<richValueRels xmlns="http://schemas.microsoft.com/office/spreadsheetml/2022/richvaluerel" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><rel r:id="rId1"/></richValueRels>',
        "xl/richData/_rels/richValueRel.xml.rels": '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" '
        'Target="../media/image1.png"/></Relationships>',
        "xl/richData/rdrichvaluestructure.xml": '<rvStructures xmlns="http://schemas.microsoft.com/office/spreadsheetml/2017/richdata" '
        'count="1"><s t="_localImage"><k n="_rvRel:LocalImageIdentifier" t="i"/><k n="CalcOrigin" t="i"/></s></rvStructures>',
        "xl/richData/rdrichvalue.xml": '<rvData xmlns="http://schemas.microsoft.com/office/spreadsheetml/2017/richdata" count="1">'
        '<rv s="0"><v>0</v><v>5</v></rv></rvData>',
        "xl/metadata.xml": '<metadata xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
        'xmlns:xlrd="http://schemas.microsoft.com/office/spreadsheetml/2017/richdata">'
        '<metadataTypes count="1"><metadataType name="XLRICHVALUE"/></metadataTypes>'
        '<futureMetadata name="XLRICHVALUE" count="1"><bk><extLst><ext uri="{3e2802c4-a4d2-4d8b-9148-e3be6c30e623}">'
        '<xlrd:rvb i="0"/></ext></extLst></bk></futureMetadata>'
        '<valueMetadata count="1"><bk><rc t="1" v="0"/></bk></valueMetadata></metadata>',
    }
    with zipfile.ZipFile(salida, "w") as nuevo:
        for item in entrada.infolist():
            datos = entrada.read(item.filename)
            if item.filename == "xl/worksheets/sheet1.xml":
                datos = datos.replace(f'<c r="{celda}"'.encode(), f'<c r="{celda}" vm="1"'.encode())
            nuevo.writestr(item, datos)
        for ruta, datos in partes.items():
            nuevo.writestr(ruta, datos)
    return salida.getvalue()


def archivo(contenido):
    return SimpleUploadedFile("moldes.xlsx", contenido)


@override_settings(MEDIA_ROOT=MEDIA)
class CatalogoExcelTests(TestCase):

    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(MEDIA, ignore_errors=True)

    def setUp(self):
        self.client.force_login(User.objects.create_superuser("marcos", "m@x.mx", "Clave-segura-123"))

    def exportar(self):
        r = self.client.get(reverse("vulcanizado:exportar"))
        self.assertEqual(r.status_code, 200)
        return r, load_workbook(BytesIO(r.content)).active

    def test_con_el_catalogo_vacio_exportar_es_la_plantilla(self):
        r, hoja = self.exportar()
        self.assertIn("Plantilla_moldes", r["Content-Disposition"])
        self.assertEqual(hoja.max_row, 1)
        self.assertEqual([c.value for c in hoja[1]], [titulo for _, titulo, _ in EXPORTAR])
        self.assertContains(self.client.get(reverse("vulcanizado:moldes")), "esa es la plantilla")

    def test_exportar_corregir_e_importar_no_duplica(self):
        m250 = Molde.objects.create(modelo="M-250", piezas_tandada=8, tiempo_min=20, condicion="OK")
        Molde.objects.create(modelo="MLY-80", piezas_tandada=5, tiempo_min=14)
        Molde.objects.create(modelo="DN-65", piezas_tandada=5, notas="Faltan pernos")
        _, hoja = self.exportar()
        self.assertEqual(hoja.max_row, 4)
        hoja["H2"] = 180         # gramaje de M-250
        hoja["G3"] = 15          # tiempo de MLY-80
        hoja.append([None, "NS-1", "Nuevo", 2, 6])
        salida = BytesIO()
        hoja.parent.save(salida)

        r = self.client.post(reverse("vulcanizado:importar"), {"archivo": archivo(salida.getvalue())}, follow=True)
        self.assertIn("2 corregidos · 1 nuevo · 1 sin cambio", [str(m) for m in r.context["messages"]][0])
        self.assertEqual(Molde.objects.count(), 4)
        m250.refresh_from_db()
        self.assertEqual((m250.gramaje_g, m250.tiempo_min, m250.condicion), (Decimal("180.0"), Decimal("20.0"), "OK"))
        self.assertEqual(Molde.objects.get(modelo="MLY-80").tiempo_min, Decimal("15.0"))
        self.assertEqual(Molde.objects.get(modelo="NS-1").numero, 4)

    def test_juego_viejo_y_nuevo_se_reconocen_por_su_numero(self):
        filas = [["Moldes de Neopreno"], ["#", "Modelo", "Condición", "Piezas por tandada"],
                 [7, "M-338", "Viejo", 4], [8, "M-338", "Nuevo", 6]]
        self.assertEqual(importar_moldes(archivo(excel(filas)))["nuevos"], 2)
        filas[3][3] = 8
        r = importar_moldes(archivo(excel(filas)))
        self.assertEqual((r["corregidos"], r["nuevos"], r["sin_cambio"]), (1, 0, 1))
        self.assertEqual(list(Molde.objects.order_by("numero").values_list("numero", "condicion", "piezas_tandada")),
                         [(7, "VIEJO", 4), (8, "NUEVO", 8)])

    def test_tandadas_no_se_confunde_con_piezas_por_tandada(self):
        filas = [["Modelo", "Piezas por tandada", "Tandadas"], ["ACD-9", 1, 9]]
        importar_moldes(archivo(excel(filas)))
        self.assertEqual(Molde.objects.values_list("piezas_tandada", "tandadas").get(), (1, 9))
        _, hoja = self.exportar()
        titulos = [c.value for c in hoja[1]]
        self.assertEqual(hoja.cell(row=2, column=titulos.index("Tandadas") + 1).value, 9)

    def test_sin_numero_el_mismo_modelo_dos_veces_son_dos_moldes(self):
        filas = [["Modelo", "Condición"], ["IVH-3", "Viejo"], ["IVH-3", "Nuevo"]]
        importar_moldes(archivo(excel(filas)))
        r = importar_moldes(archivo(excel(filas)))
        self.assertEqual((r["nuevos"], r["sin_cambio"]), (0, 2))
        self.assertEqual(Molde.objects.filter(modelo="IVH-3").count(), 2)

    def test_las_fotos_pegadas_entran_con_la_importacion(self):
        filas = [["#", "Modelo", "Foto del molde", "Foto del molde individual", "Foto de la pieza final"], [1, "M-250"]]
        contenido = excel(filas, [("C2", png("red")), ("D2", png("blue")), ("E2", png("green"))])
        r = importar_moldes(archivo(contenido))
        self.assertEqual((r["nuevos"], r["fotos"]), (1, 3))
        molde = Molde.objects.get()
        self.assertTrue(molde.foto_molde and molde.foto_individual and molde.foto_pieza)
        # Otra vez el mismo archivo: ya tiene sus fotos, no se cambia nada
        r = importar_moldes(archivo(contenido))
        self.assertEqual((r["sin_cambio"], r["fotos"]), (1, 0))

    def test_las_fotos_en_la_celda_de_excel_365_tambien_entran(self):
        contenido = con_foto_en_celda(excel([["Modelo", "Foto de la pieza final"], ["SPORT", "foto"]]), "B2", png())
        r = importar_moldes(archivo(contenido))
        self.assertEqual(r["fotos"], 1)
        self.assertTrue(Molde.objects.get(modelo="SPORT").foto_pieza)

    def test_exportar_lleva_las_fotos_y_reimportar_no_las_duplica(self):
        importar_moldes(archivo(excel([["Modelo", "Foto del molde"], ["M-250"]], [("B2", png())])))
        _, hoja = self.exportar()
        self.assertEqual(len(hoja._images), 1)
        salida = BytesIO()
        hoja.parent.save(salida)
        r = importar_moldes(archivo(salida.getvalue()))
        self.assertEqual((r["sin_cambio"], r["nuevos"], r["fotos"]), (1, 0, 0))

    def test_exportar_pega_miniaturas_no_la_foto_completa(self):
        """B3 (08-dic): con 149 moldes el Excel pesaba 26 MB porque llevaba las fotos completas."""
        grande = BytesIO()
        Image.new("RGB", (1600, 1200), "teal").save(grande, "JPEG")
        importar_moldes(archivo(excel([["Modelo", "Foto del molde"], ["M-250"]], [("B2", grande.getvalue())])))
        _, hoja = self.exportar()
        self.assertLessEqual(max(Image.open(BytesIO(hoja._images[0]._data())).size), 240)

    def test_fotos_en_zip_por_numero_de_molde(self):
        """Opción b: ZIP con las fotos nombradas por el # del molde; reemplazan la que había."""
        Molde.objects.create(numero=7, modelo="M-338")
        importar_moldes(archivo(excel([["#", "Modelo", "Foto del molde"], [7, "M-338"]], [("C2", png("red"))])))
        vieja = Molde.objects.get(numero=7).foto_molde.name
        zip_fotos = BytesIO()
        with zipfile.ZipFile(zip_fotos, "w") as zf:
            zf.writestr("fotos/7.jpg", png("blue"))              # foto del molde (reemplaza)
            zf.writestr("fotos/7 individual.png", png("green"))  # molde individual
            zf.writestr("pieza/#7.png", png("yellow"))           # pieza final, por carpeta
            zf.writestr("99 pieza.jpg", png())                   # no hay molde #99
            zf.writestr("sin numero.jpg", png())
            zf.writestr("leeme.txt", "no es foto")
        with self.captureOnCommitCallbacks(execute=True):  # borra la foto reemplazada, como al guardar de verdad
            r = self.client.post(reverse("vulcanizado:importar_fotos"),
                                 {"fotos": SimpleUploadedFile("fotos.zip", zip_fotos.getvalue())}, follow=True)
        aviso = [str(m) for m in r.context["messages"]][0]
        self.assertIn("3 fotos puestas · sin molde con ese número: #99 · 1 sin número", aviso)
        molde = Molde.objects.get(numero=7)
        self.assertTrue(molde.foto_individual and molde.foto_pieza)
        self.assertNotEqual(molde.foto_molde.name, vieja)
        self.assertFalse(molde.foto_molde.storage.exists(vieja))  # la reemplazada se borra del disco

    def test_tope_de_digitos_en_la_ficha_y_al_importar(self):
        datos = {"modelo": "M-250", "condicion": "NUEVO", "num_moldes": 12345, "tandadas": 1000,
                 "piezas_tandada": 999, "gramaje_g": "99999.5"}
        r = self.client.post(reverse("vulcanizado:molde_nuevo"), datos)
        self.assertContains(r, "Máximo 4 dígitos.")
        self.assertContains(r, "Máximo 3 dígitos.")
        self.assertContains(r, 'data-digitos="5"')
        self.assertFalse(Molde.objects.exists())
        datos.update(num_moldes=9999, tandadas=999)
        self.client.post(reverse("vulcanizado:molde_nuevo"), datos)
        self.assertEqual(Molde.objects.values_list("num_moldes", "tandadas", "piezas_tandada").get(), (9999, 999, 999))

        filas = [["Modelo", "Tandadas", "Piezas por tandada"], ["M-250", 1000, 8]]  # 1000 no cabe: no se cambia
        importar_moldes(archivo(excel(filas)))
        self.assertEqual(Molde.objects.values_list("tandadas", "piezas_tandada").get(), (999, 8))

    def test_ficha_con_foto_del_molde_individual_y_numero(self):
        molde = Molde.objects.create(modelo="M-250")
        r = self.client.get(reverse("vulcanizado:molde", args=[molde.pk]))
        self.assertContains(r, "Foto del molde individual")
        self.assertContains(r, 'name="numero"')
