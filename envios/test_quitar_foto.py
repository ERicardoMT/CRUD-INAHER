"""Envíos: eliminar una foto mal tomada (administradores y quien tiene «Puede enviar»)."""
import shutil
import tempfile

from django.contrib.auth.models import User
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from core.usuarios import CAPTURA, asignar_rol
from designaciones.models import Operario
from pedidos.models import Pedido

from . import servicios
from .models import Envio, FotoEnvio
from .tests import CLAVE, dar_enviar, foto

MEDIA = tempfile.mkdtemp()


@override_settings(MEDIA_ROOT=MEDIA)
class QuitarFotoTests(TestCase):

    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(MEDIA, ignore_errors=True)

    def setUp(self):
        self.envio = Envio.objects.create(pedido=Pedido.objects.create(numero="5170"), tipo=Envio.Tipo.FORANEO)
        self.foto = servicios.guardar_foto(self.envio, FotoEnvio.Tipo.PRODUCTO, foto(), "Noé")
        self.url = reverse("envios:quitar_foto", args=[self.envio.pk, FotoEnvio.Tipo.PRODUCTO])

    def entrar_como_quien_envia(self):
        noe = User.objects.create_user("noe", password=CLAVE, first_name="Noé")
        dar_enviar(noe)
        Operario.objects.create(nombre="Noé", usuario=noe)
        self.client.force_login(noe)

    def test_quien_puede_enviar_ve_el_boton_y_elimina_la_foto(self):
        self.entrar_como_quien_envia()
        r = self.client.get(reverse("envios:ficha", args=[self.envio.pk]))
        self.assertContains(r, 'class="px-foto-quitar"', count=1)  # solo en la foto que ya se tomó
        archivo = self.foto.imagen.name
        r = self.client.post(self.url, follow=True)
        self.assertRedirects(r, reverse("envios:ficha", args=[self.envio.pk]))
        self.assertContains(r, "Foto eliminada")
        self.assertFalse(self.envio.fotos.exists())
        self.assertFalse(self.foto.imagen.storage.exists(archivo))  # también se borra del disco

    def test_el_administrador_tambien_puede(self):
        self.client.force_login(User.objects.create_superuser("marcos", "m@x.mx", CLAVE))
        self.client.post(self.url)
        self.assertFalse(self.envio.fotos.exists())

    def test_sin_permiso_de_enviar_no_puede(self):
        denisse = User.objects.create_user("denisse", password=CLAVE)
        asignar_rol(denisse, CAPTURA)
        self.client.force_login(denisse)
        self.assertEqual(self.client.post(self.url).status_code, 403)
        self.assertTrue(self.envio.fotos.exists())

    def test_ya_cerrado_no_se_elimina(self):
        self.entrar_como_quien_envia()
        self.envio.cerrado_en = timezone.now()
        self.envio.save(update_fields=["cerrado_en"])
        self.assertNotContains(self.client.get(reverse("envios:ficha", args=[self.envio.pk])), "px-foto-quitar")
        self.client.post(self.url)
        self.assertTrue(self.envio.fotos.exists())
