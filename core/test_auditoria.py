"""Correcciones de la auditoría del 10-dic: bloqueo de login, números y la firma de Designación."""
from decimal import Decimal

from django.contrib.auth.models import User
from django.core.cache import cache
from django.test import RequestFactory, TestCase, override_settings
from django.urls import reverse

from designaciones import reglas
from designaciones.models import DesignacionDia, ItemDesignacion, OperacionDetallada, OperacionMadre

from .configuracion import _tarifa
from .numeros import decimal_de
from .seguridad import ip_de


class IpRealTests(TestCase):
    """1.4: detrás del devtunnel todos llegaban con la IP del proxy."""

    def pedir(self, reenviadas=""):
        extra = {"HTTP_X_FORWARDED_FOR": reenviadas} if reenviadas else {}
        return RequestFactory().get("/", REMOTE_ADDR="10.0.0.1", **extra)

    @override_settings(PROXIES_CONFIABLES=0)
    def test_sin_proxy_no_cree_en_la_cabecera(self):
        self.assertEqual(ip_de(self.pedir("1.2.3.4")), "10.0.0.1")

    @override_settings(PROXIES_CONFIABLES=1)
    def test_con_un_proxy_toma_la_que_agrego_el_proxy(self):
        # El navegador puede inventar la primera; la última la pone el túnel
        self.assertEqual(ip_de(self.pedir("6.6.6.6, 200.1.2.3")), "200.1.2.3")
        self.assertEqual(ip_de(self.pedir()), "10.0.0.1")


@override_settings(LOGIN_INTENTOS_POR_USUARIO=3, LOGIN_INTENTOS_POR_IP=100, LOGIN_INTENTOS_POR_CUENTA=100)
class BloqueoPorEquipoTests(TestCase):

    def setUp(self):
        cache.clear()
        User.objects.create_user("marcos", password="Clave-segura-123")

    def entrar(self, clave, ip):
        return self.client.post(reverse("core:entrar"), {"username": "marcos", "password": clave}, REMOTE_ADDR=ip)

    def test_otro_equipo_no_le_bloquea_la_cuenta(self):
        for _ in range(3):
            self.entrar("mala", "10.0.0.9")
        self.assertContains(self.entrar("Clave-segura-123", "10.0.0.9"), "Demasiados intentos")  # ese equipo espera
        self.assertEqual(self.entrar("Clave-segura-123", "10.0.0.2").status_code, 302)  # Marcos entra desde el suyo


class NumerosTests(TestCase):
    """Bug: «NaN» como estándar o tarifa daba error 500."""

    def test_decimal_de(self):
        self.assertEqual(decimal_de("2,5", 2), Decimal("2.50"))
        for texto in ("NaN", "nan", "Infinity", "-inf", "abc", "", "1e999999"):
            with self.subTest(texto=texto):
                self.assertIsNone(decimal_de(texto, 2))

    def test_tarifa_nan_es_error_y_no_500(self):
        self.assertEqual(_tarifa("NaN"), (None, "«NaN» no es un número"))
        self.assertEqual(_tarifa("$120"), (Decimal("120.00"), None))


class FirmaDesignacionTests(TestCase):
    """El refresco cada 15 s no rearma la tabla si nada cambió."""

    def setUp(self):
        madre = OperacionMadre.objects.create(nombre="Cortar")
        self.tarea = ItemDesignacion.objects.create(
            designacion=DesignacionDia.objects.create(fecha=reglas.dia_de_trabajo()), operacion_madre=madre,
            operacion_detallada=OperacionDetallada.objects.create(madre=madre, nombre="Cortar tira"), cantidad=10,
        )
        self.client.force_login(User.objects.create_superuser("marcos", password="Clave-segura-123"))

    def test_sin_cambios_no_manda_la_tabla(self):
        firma = self.client.get(reverse("designaciones:hoy")).context["firma"]
        datos = self.client.get(reverse("designaciones:actualizar"), {"firma": firma}).json()
        self.assertTrue(datos["sin_cambios"])
        self.assertNotIn("tabla", datos)

        self.tarea.detalle = "urgente"
        self.tarea.save(update_fields=["detalle"])
        datos = self.client.get(reverse("designaciones:actualizar"), {"firma": firma}).json()
        self.assertNotEqual(datos["firma"], firma)
        self.assertIn("urgente", datos["tabla"])
