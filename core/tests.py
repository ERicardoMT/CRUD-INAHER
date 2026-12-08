import tempfile

from django.contrib.auth.models import User
from django.test import RequestFactory, TestCase, override_settings
from django.views.defaults import server_error


class PaginasDeErrorTests(TestCase):
    """Sin DEBUG (así corren las pruebas y el uso diario) se ven páginas sencillas, sin datos técnicos."""

    def test_404_sencilla_sin_lista_de_direcciones(self):
        respuesta = self.client.get("/no-existe/")
        self.assertContains(respuesta, "No encontramos esta página", status_code=404)
        self.assertContains(respuesta, "Ir al inicio", status_code=404)
        self.assertNotContains(respuesta, "URLconf", status_code=404)

    def test_500_se_dibuja_sin_sesion_ni_contexto(self):
        respuesta = server_error(RequestFactory().get("/"))
        self.assertEqual(respuesta.status_code, 500)
        self.assertIn("Algo salió mal", respuesta.content.decode())

    def test_fotos_se_sirven_sin_debug_y_solo_con_sesion(self):
        with tempfile.TemporaryDirectory() as carpeta, override_settings(MEDIA_ROOT=carpeta):
            with open(f"{carpeta}/foto.txt", "w") as archivo:
                archivo.write("foto")
            self.assertEqual(self.client.get("/media/foto.txt").status_code, 302)
            self.client.force_login(User.objects.create_user("ana"))
            respuesta = self.client.get("/media/foto.txt")
            self.assertEqual(respuesta.status_code, 200)
            self.assertEqual(b"".join(respuesta.streaming_content), b"foto")
            respuesta.close()
