"""Pruebas del modelo logístico y del permiso por usuario, sin envíos reales."""
from io import BytesIO
from tempfile import TemporaryDirectory

from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from PIL import Image

from core.usuarios import ADMINISTRADOR, CAPTURA, TRABAJADOR, UsuarioForm, asignar_rol
from designaciones.models import DesignacionDia, ItemDesignacion, OperacionDetallada, OperacionMadre
from pedidos.models import Pedido

from .models import Envio, EvidenciaEnvio, MovimientoEnvio


class EnviosModeloTests(TestCase):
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
        self.pedido = Pedido.objects.create(numero="ENV-101", fecha_salida=timezone.localdate())
        self.envio = Envio.objects.create(pedido=self.pedido, tipo=Envio.Tipo.FORANEO, creado_por=self.admin)

    def _foto(self, nombre):
        buffer = BytesIO()
        Image.new("RGB", (4, 4), "white").save(buffer, "PNG")
        return SimpleUploadedFile(nombre, buffer.getvalue(), content_type="image/png")

    def _evidencia(self, tipo):
        return EvidenciaEnvio.objects.create(
            envio=self.envio, tipo=tipo,
            archivo=self._foto(f"{tipo.lower()}.png"), capturada_por=self.admin,
        )

    def _empaquetar(self):
        madre = OperacionMadre.objects.create(nombre="Empaquetar")
        detallada = OperacionDetallada.objects.create(madre=madre, nombre="Empaquetar pedido")
        dia = DesignacionDia.objects.create(fecha=timezone.localdate())
        tarea = ItemDesignacion.objects.create(
            designacion=dia, pedido=self.pedido, operacion_madre=madre,
            operacion_detallada=detallada, cantidad=3,
        )
        tarea.poner_check(True, "Angel")
        return tarea

    def test_estado_empacado_depende_de_tarea_original(self):
        self.assertEqual(self.envio.estado_visible, Envio.Estado.POR_EMPACAR)
        tarea = self._empaquetar()
        self.assertEqual(self.envio.estado_visible, Envio.Estado.EMPACADO)
        tarea.poner_check(False)
        self.assertEqual(self.envio.estado_visible, Envio.Estado.POR_EMPACAR)

    def test_fotos_y_guia_obligatorias_para_finalizar_foraneo(self):
        self._empaquetar()
        self.envio.marcar_listo()
        self.envio.cantidad = 3
        self.envio.cajas = 1
        self.envio.peso_kg = 2
        self.envio.paqueteria = "PAQUETEXPRESS"
        with self.assertRaisesMessage(ValidationError, "número de guía"):
            self.envio.marcar_finalizado(self.admin)
        self.envio.guia = "GUIA123"
        with self.assertRaisesMessage(ValidationError, "foto del producto"):
            self.envio.marcar_finalizado(self.admin)
        self._evidencia(EvidenciaEnvio.Tipo.PRODUCTO)
        with self.assertRaisesMessage(ValidationError, "foto de la caja"):
            self.envio.marcar_finalizado(self.admin)
        self._evidencia(EvidenciaEnvio.Tipo.CAJA)
        self.envio.marcar_finalizado(self.admin)
        self.assertEqual(self.envio.estado, Envio.Estado.ENVIADO)
        self.assertIsNotNone(self.envio.enviado_en)
        with self.assertRaisesMessage(ValidationError, "ya fue finalizado"):
            self.envio.marcar_finalizado(self.admin)

    def test_local_exige_firma_y_nombre_de_quien_recibe(self):
        self._empaquetar()
        self.envio.marcar_listo()
        self.envio.tipo = Envio.Tipo.LOCAL
        self.envio.cantidad = 3
        self.envio.medio_local = Envio.MedioLocal.RECOGE
        self._evidencia(EvidenciaEnvio.Tipo.PRODUCTO)
        self._evidencia(EvidenciaEnvio.Tipo.CAJA)
        with self.assertRaisesMessage(ValidationError, "nombre de quien recibe"):
            self.envio.marcar_finalizado(self.admin)
        self.envio.recibe = "Cliente"
        with self.assertRaisesMessage(ValidationError, "firma de recepción"):
            self.envio.marcar_finalizado(self.admin)
        self._evidencia(EvidenciaEnvio.Tipo.FIRMA)
        self.envio.marcar_finalizado(self.admin)
        self.assertEqual(self.envio.estado, Envio.Estado.ENTREGADO)

    def test_no_duplica_envio_pendiente_del_mismo_pedido(self):
        from django.db import IntegrityError, transaction

        with self.assertRaises(IntegrityError), transaction.atomic():
            Envio.objects.create(pedido=self.pedido, tipo=Envio.Tipo.LOCAL)
        self.envio.estado = Envio.Estado.ENVIADO
        self.envio.save(update_fields=["estado"])
        self.assertIsNotNone(Envio.objects.create(pedido=self.pedido, tipo=Envio.Tipo.LOCAL).pk)

    def test_no_sale_sin_empacar_ni_saltar_listo(self):
        with self.assertRaisesMessage(ValidationError, "Empaquetar"):
            self.envio.marcar_listo()
        self._empaquetar()
        with self.assertRaisesMessage(ValidationError, "Listo para salir"):
            self.envio.marcar_finalizado(self.admin)
        self.envio.marcar_listo()
        self.assertEqual(self.envio.estado_visible, Envio.Estado.LISTO)

    def test_guarda_bitacora_y_pedido_no_cascada(self):
        MovimientoEnvio.objects.create(envio=self.envio, accion="CREADO", usuario=self.admin)
        numero = self.envio.pedido_numero
        self.pedido.delete()
        self.envio.refresh_from_db()
        self.assertIsNone(self.envio.pedido)
        self.assertEqual(self.envio.pedido_numero, numero)
        self.assertEqual(self.envio.movimientos.count(), 1)


class PermisoEnviosTests(TestCase):
    def test_permisos_por_usuario_y_rol(self):
        admin = User.objects.create_user("victor")
        asignar_rol(admin, ADMINISTRADOR)
        self.assertTrue(admin.has_perm("envios.puede_enviar"))

        captura = User.objects.create_user("denisse")
        asignar_rol(captura, CAPTURA)
        self.assertFalse(captura.has_perm("envios.puede_enviar"))
        form = UsuarioForm(
            data={"username": "denisse", "first_name": "Denisse", "rol": CAPTURA, "puede_enviar": "on"},
            usuario=captura,
        )
        self.assertTrue(form.is_valid(), form.errors)
        form.guardar()
        captura = User.objects.get(pk=captura.pk)
        self.assertTrue(captura.has_perm("envios.puede_enviar"))

        form = UsuarioForm(
            data={"username": "denisse", "first_name": "Denisse", "rol": CAPTURA},
            usuario=captura,
        )
        self.assertTrue(form.is_valid(), form.errors)
        form.guardar()
        captura = User.objects.get(pk=captura.pk)
        self.assertFalse(captura.has_perm("envios.puede_enviar"))

    def test_trabajador_con_permiso_no_ve_otras_pantallas(self):
        from designaciones.models import Operario

        trabajador = User.objects.create_user("noe", password="Clave-segura-123")
        asignar_rol(trabajador, TRABAJADOR)
        Operario.objects.create(nombre="Noe", usuario=trabajador)
        from django.contrib.auth.models import Permission

        trabajador.user_permissions.add(Permission.objects.get(codename="puede_enviar"))
        self.client.force_login(trabajador)
        self.assertRedirects(self.client.get(reverse("pedidos:lista")), reverse("mi_lista"))
