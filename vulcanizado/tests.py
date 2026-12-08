"""Módulo Vulcanizado (Corrección 24): pronóstico, captura sin objetivo, fotos, día sin reporte y catálogo."""
import shutil
import tempfile
from datetime import timedelta
from decimal import Decimal
from io import BytesIO

from django.contrib.auth.models import Permission, User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from openpyxl import Workbook

from .models import LineaPlan, Molde, PlanDia, pronostico

MEDIA = tempfile.mkdtemp()
CLAVE = "Clave-segura-123"


def foto():
    from PIL import Image
    salida = BytesIO()
    Image.new("RGB", (40, 30), "gray").save(salida, "PNG")
    return SimpleUploadedFile("f.png", salida.getvalue(), content_type="image/png")


@override_settings(MEDIA_ROOT=MEDIA)
class VulcanizadoTests(TestCase):

    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(MEDIA, ignore_errors=True)

    def setUp(self):
        self.hoy = timezone.localdate()
        self.marcos = User.objects.create_superuser("marcos", "m@x.mx", CLAVE)
        self.ernesto = User.objects.create_user("ernesto", password=CLAVE, first_name="Ernesto")
        self.ernesto.user_permissions.add(Permission.objects.get(codename="capturar_vulcanizado"))
        self.m250 = Molde.objects.create(modelo="M-250", piezas_tandada=8, tandadas=12, tiempo_min=20, gramaje_g=180,
                                         notas="Se deben echar las 8")
        self.mly80 = Molde.objects.create(modelo="MLY-80", piezas_tandada=5, tandadas=14, tiempo_min=14)
        self.sin_tandadas = Molde.objects.create(modelo="DN-65", piezas_tandada=5, tiempo_min=10)

    def mandar(self, fecha=None, a=None, b=None, **extra):
        self.client.force_login(self.marcos)
        datos = {"fecha": (fecha or self.hoy).isoformat(), "molde_a": (a or self.m250).pk,
                 "molde_b": (b or self.mly80).pk, "accion": "mandar", **extra}
        self.client.post(reverse("vulcanizado:plan"), datos)
        return PlanDia.objects.get(fecha=fecha or self.hoy)

    def test_manda_el_de_menos_tandadas(self):
        """Ejemplo de la Corrección 33: ACD-9 (1 pz, 9 tandadas) con Barra (2 pz, 12) → 9 y 18 pz, no 9 y 24."""
        acd9 = Molde(modelo="ACD-9", piezas_tandada=1, tandadas=9)
        barra = Molde(modelo="Barra de Antivibratoria", piezas_tandada=2, tandadas=12)
        for a, b in ((acd9, barra), (barra, acd9)):  # da igual cuál va de A
            r = pronostico(a, b)
            self.assertEqual((r["tandadas"], r["manda"], r["empate"]), (9, acd9, False))
        self.assertEqual((pronostico(acd9, barra)["a"], pronostico(acd9, barra)["b"]), (9, 18))
        barra.tandadas = 9
        self.assertTrue(pronostico(acd9, barra)["empate"])

    def test_sin_tandadas_en_un_molde_no_hay_cuenta(self):
        r = pronostico(self.m250, self.sin_tandadas)
        self.assertEqual((r["tandadas"], r["a"], r["b"]), (None, None, None))

    def test_plan_y_mandar(self):
        plan = self.mandar()
        self.assertTrue(plan.mandado)
        self.assertEqual([(l.tandadas_plan, l.objetivo) for l in plan.lineas_ordenadas()], [(12, 96), (12, 60)])
        r = self.client.get(reverse("vulcanizado:plan"))
        self.assertContains(r, "12 tandadas de cada uno (manda M-250, el de menos tandadas)")
        self.assertContains(r, "12 tandadas × 5 pz")

    def test_sin_tandadas_el_objetivo_va_a_mano(self):
        plan = self.mandar(b=self.sin_tandadas)
        self.assertFalse(plan.mandado)  # falta el objetivo a mano
        plan = self.mandar(b=self.sin_tandadas, objetivo_1="90", objetivo_2="50")
        self.assertTrue(plan.mandado)
        self.assertEqual([l.objetivo for l in plan.lineas_ordenadas()], [90, 50])

    def test_quien_vulcaniza_no_ve_el_objetivo_y_envia_con_4_fotos(self):
        plan = self.mandar()
        a, b = plan.lineas_ordenadas()
        self.client.force_login(self.ernesto)
        r = self.client.get(reverse("vulcanizado:captura"))
        self.assertContains(r, "M-250")
        self.assertNotContains(r, "96 pz")
        self.assertNotContains(r, "pronóstico")
        datos = {f"tandadas_{a.pk}": 12, f"buenas_{a.pk}": 94, f"merma_{a.pk}": 2, f"obs_{b.pk}": "FALTA_PULIR",
                 f"tandadas_{b.pk}": 10, f"buenas_{b.pk}": 48, f"merma_{b.pk}": 2, "paso_algo": ["FALLA_PRENSA"],
                 f"foto_moldes_{a.pk}": foto(), f"foto_pieza_{a.pk}": foto(), f"foto_moldes_{b.pk}": foto(),
                 "accion": "enviar"}
        self.client.post(reverse("vulcanizado:captura"), datos)
        plan.refresh_from_db()
        self.assertFalse(plan.enviado)  # falta 1 foto
        self.client.post(reverse("vulcanizado:captura"), {**{k: v for k, v in datos.items() if not k.startswith("foto")},
                                                          f"foto_pieza_{b.pk}": foto()})
        plan.refresh_from_db()
        self.assertTrue(plan.enviado)
        self.assertEqual(plan.buenas_total, 142)
        self.assertEqual(plan.cumplio, 91)
        self.assertEqual(Molde.objects.get(pk=self.mly80.pk).observacion, "FALTA_PULIR")
        # Ya enviado, no lo puede cambiar
        self.client.post(reverse("vulcanizado:captura"), {f"buenas_{a.pk}": 1, "accion": "guardar"})
        self.assertEqual(LineaPlan.objects.get(pk=a.pk).buenas, 94)

    def test_si_le_cambian_los_moldes_su_pantalla_se_entera(self):
        self.client.force_login(self.ernesto)
        estado = reverse("vulcanizado:captura_estado")
        self.assertEqual(self.client.get(estado).json()["firma"], "sin-plan")

        plan = self.mandar()
        self.client.force_login(self.ernesto)
        r = self.client.get(reverse("vulcanizado:captura"))
        firma = r.context["firma"]
        self.assertEqual(self.client.get(estado).json()["firma"], firma)
        a = plan.lineas_ordenadas()[0]

        # El administrador cambia el molde A: la firma cambia y lo que tenía capturado no cae en el molde nuevo
        self.mandar(a=self.sin_tandadas, objetivo_1="40")
        self.client.force_login(self.ernesto)
        self.assertNotEqual(self.client.get(estado).json()["firma"], firma)
        r = self.client.post(reverse("vulcanizado:captura"), {"firma": firma, f"buenas_{a.pk}": 50}, follow=True)
        self.assertContains(r, "Te cambiaron los modelos")
        self.assertEqual(LineaPlan.objects.get(pk=a.pk).buenas, 0)
        self.assertContains(r, "DN-65")

    def test_dia_sin_reporte_bloquea_el_siguiente(self):
        ayer = self.mandar(fecha=self.hoy - timedelta(days=1))
        self.mandar()
        self.assertTrue(ayer.sin_reporte)
        self.client.force_login(self.ernesto)
        r = self.client.get(reverse("vulcanizado:captura"))
        self.assertContains(r, "quedó sin reporte")
        self.assertContains(r, "Hoy te esperan: <strong>M-250</strong> y <strong>MLY-80</strong>")
        self.assertEqual(r.context["plan"].pk, ayer.pk)
        firma = r.context["firma"]

        # El administrador ve por qué no le sale y puede cancelar ese día
        self.client.force_login(self.marcos)
        self.assertContains(self.client.get(reverse("vulcanizado:plan")), "no verá los modelos de hoy")
        self.client.post(reverse("vulcanizado:cancelar_dia", args=[ayer.fecha.isoformat()]))
        ayer.refresh_from_db()
        self.assertFalse(ayer.sin_reporte)
        self.assertIn("Se canceló", ayer.correcciones)
        self.assertNotContains(self.client.get(reverse("vulcanizado:plan")), "no verá los modelos de hoy")

        # Su pantalla cambia sola al de hoy
        self.client.force_login(self.ernesto)
        self.assertNotEqual(self.client.get(reverse("vulcanizado:captura_estado")).json()["firma"], firma)
        self.assertEqual(self.client.get(reverse("vulcanizado:captura")).context["plan"].fecha, self.hoy)
        # Quien vulcaniza no puede cancelar (lo regresa a su pantalla)
        r = self.client.post(reverse("vulcanizado:cancelar_dia", args=[self.hoy.isoformat()]))
        self.assertRedirects(r, reverse("vulcanizado:captura"))

    def test_corregir_queda_anotado(self):
        plan = self.mandar()
        plan.enviado_en = timezone.now()
        plan.save()
        a = plan.lineas_ordenadas()[0]
        self.client.post(reverse("vulcanizado:reporte", args=[self.hoy.isoformat()]), {f"buenas_{a.pk}": 90})
        plan.refresh_from_db()
        self.assertIn("M-250 buenas 0 → 90", plan.correcciones)

    def test_bitacora_estadisticas_hoja_y_firmar(self):
        plan = self.mandar()
        plan.enviado_en = timezone.now()
        plan.save()
        self.assertContains(self.client.get(reverse("vulcanizado:bitacora")), "Enviado")
        self.assertContains(self.client.get(reverse("vulcanizado:estadisticas")), "M-250")
        self.assertContains(self.client.get(reverse("vulcanizado:hoja")), "96")
        self.client.post(reverse("vulcanizado:firmar"))
        plan.refresh_from_db()
        self.assertIsNotNone(plan.hoja_firmada_en)

    def test_quien_vulcaniza_no_entra_al_administrador(self):
        self.client.force_login(self.ernesto)
        self.assertRedirects(self.client.get(reverse("vulcanizado:bitacora")), reverse("vulcanizado:captura"))
        self.assertRedirects(self.client.get("/"), reverse("vulcanizado:captura"))

    def test_catalogo_busca_por_nota_e_importa_excel(self):
        self.client.force_login(self.marcos)
        r = self.client.get(reverse("vulcanizado:moldes"), {"q": "echar"})
        self.assertContains(r, "M-250")
        self.assertNotContains(r, "MLY-80")
        libro = Workbook()
        hoja = libro.active
        hoja.append(["Moldes de Neopreno"])
        hoja.append(["Modelo", "Condición", "No. de moldes", "Piezas por tandada", "Notas"])
        hoja.append(["Rebo 600", "Nuevo", 2, None, "Faltan hacer pernos"])
        hoja.append(["M-250", "Ok", 8, 8, "Pulir los moldes del piso"])
        hoja.append([None, None, None, None, None])
        salida = BytesIO()
        libro.save(salida)
        archivo = SimpleUploadedFile("moldes.xlsx", salida.getvalue())
        self.client.post(reverse("vulcanizado:importar"), {"archivo": archivo})
        rebo = Molde.objects.get(modelo="Rebo 600")
        self.assertEqual((rebo.num_moldes, rebo.faltante), (2, "Falta todo"))
        m250 = Molde.objects.get(modelo="M-250")
        self.assertEqual((m250.condicion, m250.tiempo_min), ("OK", Decimal("20.0")))  # lo que no viene, se queda

    def test_mis_notas_solo_las_ve_el_administrador(self):
        self.m250.mis_notas = "Próxima corrección: abrir salida de rebaba"
        self.m250.save()
        self.mandar()
        self.assertContains(self.client.get(reverse("vulcanizado:plan")), "abrir salida de rebaba")
        self.assertContains(self.client.get(reverse("vulcanizado:moldes"), {"q": "abrir salida"}), "M-250")
        self.client.force_login(self.ernesto)
        r = self.client.get(reverse("vulcanizado:captura"))
        self.assertContains(r, "Se deben echar las 8")  # las notas normales sí
        self.assertNotContains(r, "abrir salida de rebaba")
        self.assertNotContains(r, "Mis notas")

    def test_estadisticas_semana_y_mes(self):
        dias = [(0, 96, 60), (1, 90, 55), (2, 80, 40)]  # 100 %, 93 %, 77 %
        lunes = self.hoy - timedelta(days=self.hoy.weekday())
        for i, (n, ba, bb) in enumerate(dias):
            fecha = lunes - timedelta(days=7) + timedelta(days=n)
            plan = self.mandar(fecha=fecha)
            a, b = plan.lineas_ordenadas()
            LineaPlan.objects.filter(pk=a.pk).update(buenas=ba, merma=2)
            LineaPlan.objects.filter(pk=b.pk).update(buenas=bb, merma=1)
            plan.enviado_en = timezone.now() if i else timezone.make_aware(
                timezone.datetime.combine(fecha, timezone.datetime.min.time()).replace(hour=17))
            plan.paso_algo = "FALLA_PRENSA" if i else ""
            plan.save()
        r = self.client.get(reverse("vulcanizado:estadisticas"), {"fecha": (lunes - timedelta(days=7)).isoformat()})
        c = r.context
        self.assertEqual((c["dias"], c["cumplio"], c["cerca"], c["abajo"]), (3, 1, 1, 1))
        self.assertEqual((c["a_tiempo"], c["debidos"]), (1, 3))
        self.assertEqual(c["moldes"][0]["veces"], 3)
        self.assertContains(r, "falla de prensa (2 días)")
        self.assertContains(r, "Mejor día: lunes (100 %)")
        r = self.client.get(reverse("vulcanizado:estadisticas"), {"periodo": "mes", "fecha": lunes.isoformat()})
        self.assertEqual(r.status_code, 200)
