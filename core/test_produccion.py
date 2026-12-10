"""
El sistema tal como corre en cPanel (10-dic-2026): DEBUG apagado, collectstatic con huella y compresión,
WhiteNoise, caché en archivos compartida por los procesos y HTTPS obligatorio.
Si falta un estático en el manifiesto o algo de la configuración de producción truena, sale aquí y no en el servidor.
"""
import re
import shutil
import tempfile
from pathlib import Path

from django.conf import settings
from django.contrib.auth.models import User
from django.core.cache import caches
from django.core.management import call_command
from django.test import Client, TestCase, override_settings
from django.urls import reverse

from .usuarios import ADMINISTRADOR, asignar_rol

ESTATICOS = tempfile.mkdtemp()
CACHE = tempfile.mkdtemp()
PRODUCCION = dict(
    DEBUG=False,
    STATIC_ROOT=Path(ESTATICOS),
    STORAGES={
        "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
        "staticfiles": {"BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage"},
    },
    WHITENOISE_USE_FINDERS=False,  # como en el servidor: solo lo que dejó collectstatic
    MIDDLEWARE=[settings.MIDDLEWARE[0], "whitenoise.middleware.WhiteNoiseMiddleware",
                *[m for m in settings.MIDDLEWARE[1:] if "whitenoise" not in m]],
    CACHES={"default": {"BACKEND": "django.core.cache.backends.filebased.FileBasedCache", "LOCATION": CACHE}},
    SECURE_SSL_REDIRECT=True,
    SESSION_COOKIE_SECURE=True,
    CSRF_COOKIE_SECURE=True,
)


class ClienteHttps(Client):
    """Cliente que siempre entra por HTTPS (como el navegador con el candado)."""

    def generic(self, *args, secure=True, **kwargs):
        return super().generic(*args, secure=True, **kwargs)


@override_settings(**PRODUCCION)
class ProduccionTests(TestCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        call_command("collectstatic", interactive=False, verbosity=0)

    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(ESTATICOS, ignore_errors=True)
        shutil.rmtree(CACHE, ignore_errors=True)

    @classmethod
    def setUpTestData(cls):
        cls.admin = User.objects.create_user("marcos", password="Clave-segura-123", first_name="Marcos")
        asignar_rol(cls.admin, ADMINISTRADOR)

    def test_sin_https_redirige_a_https(self):
        r = Client().get(reverse("core:entrar"))
        self.assertEqual(r.status_code, 301)
        self.assertTrue(r["Location"].startswith("https://"))

    def test_entra_y_los_estaticos_salen_con_huella_comprimidos_y_con_cache(self):
        cliente = ClienteHttps()
        cliente.get(reverse("core:entrar"))
        r = cliente.post(reverse("core:entrar"), {"username": "marcos", "password": "Clave-segura-123"}, follow=True)
        self.assertEqual(r.status_code, 200)
        self.assertTrue(cliente.cookies["sessionid"]["secure"])
        html = cliente.get(reverse("pedidos:lista")).content.decode()
        enlaces = re.findall(r'(?:href|src)="(/static/[^"]+)"', html)
        self.assertTrue(enlaces)
        for enlace in enlaces:
            with self.subTest(enlace=enlace):
                self.assertRegex(enlace, r"\.[0-9a-f]{12}\.(css|js|png|svg|ico|webp|jpg)$")  # huella en el nombre
                r = cliente.get(enlace, headers={"accept-encoding": "gzip"})
                self.assertEqual(r.status_code, 200)
                self.assertIn("max-age=315360000", r["Cache-Control"])  # el navegador no lo vuelve a pedir
                if enlace.endswith((".css", ".js")):
                    self.assertEqual(r.get("Content-Encoding"), "gzip")

    def test_todas_las_pantallas_abren_con_el_manifiesto(self):
        """Un {% static %} a un archivo que no existe tumba la página en producción: aquí se nota."""
        from .test_permisos import _rutas

        cliente = ClienteHttps(raise_request_exception=False)
        cliente.force_login(User.objects.create_superuser("jefe", "j@x.mx", "Clave-segura-123"))
        for nombre, patron in _rutas():
            if nombre == "core:salir" or patron.pattern.converters:
                continue
            r = cliente.get(reverse(nombre))
            with self.subTest(url=nombre):
                self.assertLess(r.status_code, 500)

    def test_bloqueo_de_entrada_se_guarda_en_la_cache_compartida(self):
        for _ in range(settings.LOGIN_INTENTOS_POR_USUARIO):
            ClienteHttps().post(reverse("core:entrar"), {"username": "marcos", "password": "mala"})
        self.assertTrue(any(Path(CACHE).iterdir()))  # en archivos: lo ven todos los procesos
        r = ClienteHttps().post(reverse("core:entrar"), {"username": "marcos", "password": "Clave-segura-123"})
        self.assertEqual(r.status_code, 200)  # bloqueado: se queda en la pantalla de entrar
        caches["default"].clear()
