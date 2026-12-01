"""Integración del módulo móvil: fotos, firma, permisos y búsqueda."""
import base64
from datetime import timedelta
from io import BytesIO
from tempfile import TemporaryDirectory

from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from PIL import Image, ImageDraw

from core.usuarios import CAPTURA, TRABAJADOR, asignar_rol
from designaciones.models import DesignacionDia, ItemDesignacion, OperacionDetallada, OperacionMadre, Operario
from pedidos.models import Pedido

from .models import Envio, EvidenciaEnvio


class EnviosInterfazTests(TestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._media = TemporaryDirectory()
        cls._media_settings = override_settings(MEDIA_ROOT=cls._media.name)
        cls._media_settings.enable()

    @classmethod
    def tearDownClass(cls):
        cls._media_settings.disable()
        cls._media.cleanup()
        super().tearDownClass()

    def setUp(self):
        self.admin = User.objects.create_superuser("marcos", "m@inaher.mx", "Clave-segura-123")
        self.client.force_login(self.admin)
        self.pedido = Pedido.objects.create(
            numero="ENV-900", fecha_salida=timezone.localdate(), cantidad=3,
        )
        self.tipo = Envio.Tipo.FORANEO
        self.url_nuevo = reverse("envios:nuevo", args=[self.pedido.pk])

    def _datos(self, tipo="FORANEO", **opciones):
        datos = {
            "tipo": tipo, "fecha_programada": timezone.localdate().isoformat(),
            "cantidad": 3, "cajas": 1,
            "paqueteria": "PAQUETEXPRESS", "guia": "GUIA900", "peso_kg": "2.50",
        }
        if tipo == "LOCAL":
            datos.update({"medio_local": "RECOGE", "recibe": "Ana Cliente", "paqueteria": "", "guia": ""})
        datos.update(opciones)
        return datos

    def _crear(self, tipo="FORANEO"):
        respuesta = self.client.post(self.url_nuevo, self._datos(tipo))
        self.assertEqual(respuesta.status_code, 302, str(respuesta.context["form"].errors) if respuesta.context else "")
        envio = Envio.objects.get(pedido=self.pedido)
        return envio, reverse("envios:editar", args=[envio.pk])

    def _foto(self, nombre):
        buffer = BytesIO()
        Image.new("RGB", (12, 12), "white").save(buffer, "JPEG")
        return SimpleUploadedFile(nombre, buffer.getvalue(), content_type="image/jpeg")

    def _empaquetar(self):
        madre = OperacionMadre.objects.create(nombre="Empaquetar")
        op = OperacionDetallada.objects.create(madre=madre, nombre="Empaquetar pedido")
        dia = DesignacionDia.objects.create(fecha=timezone.localdate())
        tarea = ItemDesignacion.objects.create(
            designacion=dia, pedido=self.pedido, operacion_madre=madre,
            operacion_detallada=op, cantidad=3,
        )
        tarea.poner_check(True, "Ángel")

    def _firma(self, blanco=False):
        imagen = Image.new("RGB", (240, 80), "white")
        if not blanco:
            ImageDraw.Draw(imagen).line([(12, 50), (40, 20), (90, 60), (220, 12)], fill="black", width=3)
        buffer = BytesIO()
        imagen.save(buffer, "PNG")
        return "data:image/png;base64," + base64.b64encode(buffer.getvalue()).decode("ascii")

    def test_lista_en_menu_y_crear_no_escribe_en_get(self):
        self.assertContains(self.client.get(reverse("envios:lista")), "Por enviar hoy")
        self.assertContains(self.client.get(reverse("core:inicio")), "Envíos")
        self.assertContains(self.client.get(self.url_nuevo), "Preparar envío")
        self.assertEqual(Envio.objects.count(), 0)
        self._crear()
        self.assertEqual(Envio.objects.count(), 1)
        self.assertEqual(self.client.get(self.url_nuevo).status_code, 302)
        self.assertEqual(Envio.objects.count(), 1)

    def test_fotos_se_guardan_con_usuario_y_fecha(self):
        envio, url = self._crear()
        datos = self._datos(accion="guardar", foto_producto=self._foto("producto.jpg"), foto_caja=self._foto("caja.jpg"))
        self.assertEqual(self.client.post(url, datos).status_code, 302)
        self.assertEqual(envio.evidencias.count(), 2)
        for evidencia in envio.evidencias.all():
            self.assertEqual(evidencia.capturada_por, self.admin)
            self.assertIsNotNone(evidencia.capturada_en)
            self.assertTrue(evidencia.archivo.name.endswith(".jpg"))
            self.assertEqual(self.client.get(reverse("envios:evidencia", args=[evidencia.pk])).status_code, 200)
        self.assertContains(self.client.get(url), "Producto dentro de la caja")

    def test_no_finaliza_sin_empacar_fotos_y_transicion(self):
        envio, url = self._crear()
        self.client.post(url, self._datos(accion="listo"))
        envio.refresh_from_db()
        self.assertEqual(envio.estado, Envio.Estado.POR_EMPACAR)
        self._empaquetar()
        self.client.post(url, self._datos(accion="listo"))
        envio.refresh_from_db()
        self.assertEqual(envio.estado, Envio.Estado.LISTO)
        self.client.post(url, self._datos(accion="finalizar"))
        envio.refresh_from_db()
        self.assertEqual(envio.estado, Envio.Estado.LISTO)
        datos = self._datos(accion="finalizar", foto_producto=self._foto("producto.jpg"), foto_caja=self._foto("caja.jpg"))
        self.assertEqual(self.client.post(url, datos).status_code, 302)
        envio.refresh_from_db()
        self.assertEqual(envio.estado, Envio.Estado.ENVIADO)
        self.assertEqual(envio.enviado_por, self.admin)
        self.assertEqual(self.client.post(url, self._datos(accion="guardar")).status_code, 403)
        self.assertContains(self.client.get(reverse("envios:historial"), {"q": "GUIA900"}), "ENV-900")

    def test_local_requiere_firma_real_no_blanca(self):
        envio, url = self._crear("LOCAL")
        self._empaquetar()
        self.client.post(url, self._datos("LOCAL", accion="listo"))
        self.client.post(url, self._datos(
            "LOCAL", accion="guardar", foto_producto=self._foto("producto.jpg"), foto_caja=self._foto("caja.jpg"),
        ))
        self.client.post(url, self._datos("LOCAL", accion="finalizar"))
        envio.refresh_from_db()
        self.assertEqual(envio.estado, Envio.Estado.LISTO)
        self.client.post(url, self._datos("LOCAL", accion="finalizar", firma_data=self._firma(blanco=True)))
        self.assertEqual(envio.evidencias.filter(tipo=EvidenciaEnvio.Tipo.FIRMA).count(), 0)
        self.client.post(url, self._datos("LOCAL", accion="finalizar", firma_data=self._firma()))
        envio.refresh_from_db()
        self.assertEqual(envio.estado, Envio.Estado.ENTREGADO)
        self.assertEqual(envio.evidencias.filter(tipo=EvidenciaEnvio.Tipo.FIRMA).count(), 1)

    def test_rechaza_archivo_que_no_es_foto(self):
        envio, url = self._crear()
        datos = self._datos(accion="guardar", foto_producto=SimpleUploadedFile("no.jpg", b"contenido falso"))
        self.client.post(url, datos)
        self.assertFalse(envio.evidencias.exists())

    def test_captura_sin_permiso_no_entra(self):
        captura = User.objects.create_user("denisse", password="Clave-segura-123")
        asignar_rol(captura, CAPTURA)
        self.client.force_login(captura)
        self.assertEqual(self.client.get(reverse("envios:lista")).status_code, 403)
        self.assertEqual(self.client.post(self.url_nuevo, self._datos()).status_code, 403)

    def test_trabajador_autorizado_ve_envios_pero_no_pedidos(self):
        trabajador = User.objects.create_user("noe", password="Clave-segura-123")
        asignar_rol(trabajador, TRABAJADOR)
        Operario.objects.create(nombre="Noe", usuario=trabajador)
        from django.contrib.auth.models import Permission

        trabajador.user_permissions.add(Permission.objects.get(codename="puede_enviar"))
        self.client.force_login(trabajador)
        self.assertContains(self.client.get(reverse("envios:lista")), "Envíos")
        self.assertContains(self.client.get(reverse("mi_lista")), "Envíos")
        self.assertRedirects(self.client.get(reverse("pedidos:lista")), reverse("mi_lista"))

    def test_historial_busca_por_pedido_cliente_guia(self):
        envio, url = self._crear()
        self._empaquetar()
        self.client.post(url, self._datos(accion="listo"))
        self.client.post(url, self._datos(accion="finalizar", foto_producto=self._foto("producto.jpg"), foto_caja=self._foto("caja.jpg")))
        for buscar in ("ENV-900", "GUIA900"):
            self.assertContains(self.client.get(reverse("envios:historial"), {"q": buscar}), "ENV-900")
        self.assertNotContains(self.client.get(reverse("envios:historial"), {"q": "NO-EXISTE"}), "ENV-900")
