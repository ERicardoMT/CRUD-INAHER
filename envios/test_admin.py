"""Control 03-dic: el administrador corrige, regresa o elimina un envío ya cerrado; los cuadros de «Por enviar hoy» filtran."""
import shutil
import tempfile

from django.contrib.auth.models import User
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from core.usuarios import ADMINISTRADOR, asignar_rol
from designaciones.models import Operario
from pedidos.models import Entrega, MovimientoPedido, PartidaPedido, Pedido

from . import servicios
from .models import Envio, FotoEnvio
from .tests import CLAVE, dar_enviar, foto

MEDIA = tempfile.mkdtemp()


@override_settings(MEDIA_ROOT=MEDIA)
class EnvioCerradoAdminTests(TestCase):

    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(MEDIA, ignore_errors=True)

    def setUp(self):
        hoy = timezone.localdate()
        self.pedido = Pedido.objects.create(numero="5170", fecha_salida=hoy)
        PartidaPedido.objects.create(pedido=self.pedido, cantidad=8, descripcion="IVH-4 de 1/2 galv")
        self.pedido.actualizar_resumen()
        self.envio = Envio.objects.create(pedido=self.pedido, tipo=Envio.Tipo.FORANEO,
                                          paqueteria="ESTAFETA", guia="EST123")
        for tipo in (FotoEnvio.Tipo.PRODUCTO, FotoEnvio.Tipo.CAJA):
            servicios.guardar_foto(self.envio, tipo, foto(), "Noé")
        servicios.cerrar(self.envio, "Noé")
        self.pendiente = Pedido.objects.create(numero="5171", fecha_salida=hoy)
        PartidaPedido.objects.create(pedido=self.pendiente, cantidad=2, descripcion="Base")
        self.pendiente.actualizar_resumen()
        self.ficha = reverse("envios:ficha", args=[self.envio.pk])

    def entrar_admin(self):
        marcos = User.objects.create_user("marcos", password=CLAVE, first_name="Marcos")
        asignar_rol(marcos, ADMINISTRADOR)
        self.client.force_login(marcos)

    def entrar_noe(self):
        noe = User.objects.create_user("noe", password=CLAVE, first_name="Noé")
        dar_enviar(noe)
        Operario.objects.create(nombre="Noé", usuario=noe)
        self.client.force_login(noe)

    def test_quien_envia_no_puede_regresar_ni_eliminar(self):
        self.entrar_noe()
        r = self.client.get(self.ficha)
        self.assertNotContains(r, "regresarEnvio")
        self.assertContains(r, 'value="EST123" disabled')  # ya enviado: solo lectura
        self.assertEqual(self.client.post(reverse("envios:regresar", args=[self.envio.pk])).status_code, 403)
        self.assertEqual(self.client.post(reverse("envios:eliminar", args=[self.envio.pk])).status_code, 403)
        self.client.post(self.ficha, {"accion": "guardar", "paqueteria": "ESTAFETA", "guia": "OTRA"})
        self.assertEqual(Envio.objects.get(pk=self.envio.pk).guia, "EST123")  # cerrado: no lo cambia

    def test_admin_regresa_el_envio_a_por_enviar(self):
        self.entrar_admin()
        self.assertContains(self.client.get(self.ficha), "Regresar a «Por enviar»")
        self.client.post(reverse("envios:regresar", args=[self.envio.pk]))
        self.envio.refresh_from_db()
        self.pedido.refresh_from_db()
        self.assertFalse(self.envio.cerrado)
        self.assertIsNone(self.envio.entrega)
        self.assertEqual(self.envio.fotos.count(), 2)  # conserva sus fotos
        self.assertFalse(Entrega.objects.filter(pedido=self.pedido).exists())
        self.assertNotEqual(self.pedido.estado, Pedido.Estado.ENTREGADO)
        self.assertTrue(MovimientoPedido.objects.filter(accion=MovimientoPedido.Accion.ENTREGA_QUITADA).exists())
        self.assertContains(self.client.get(reverse("envios:hoy"), {"ver": "por_salir"}), "#5170")

    def test_admin_elimina_el_envio_con_sus_fotos(self):
        self.entrar_admin()
        archivos = [f.imagen.name for f in self.envio.fotos.all()]
        r = self.client.post(reverse("envios:eliminar", args=[self.envio.pk]))
        self.assertRedirects(r, reverse("envios:hoy"))
        self.assertFalse(Envio.objects.filter(pk=self.envio.pk).exists())
        self.assertFalse(Entrega.objects.filter(pedido=self.pedido).exists())
        storage = FotoEnvio._meta.get_field("imagen").storage
        self.assertFalse(any(storage.exists(a) for a in archivos))

        # Una pestaña vieja de ese envío ya no da «Page not found»: lo manda a «Por enviar hoy»
        self.entrar_noe()
        r = self.client.get(self.ficha, follow=True)
        self.assertRedirects(r, reverse("envios:hoy"))
        self.assertContains(r, "Ese envío ya no existe")

    def test_admin_corrige_la_guia_y_se_ve_en_la_entrega(self):
        self.entrar_admin()
        self.client.post(self.ficha, {"accion": "guardar", "paqueteria": "PAQUETEXPRESS", "guia": "px 9911"})
        self.envio.refresh_from_db()
        self.assertEqual((self.envio.guia, self.envio.entrega.guia), ("PX9911", "PX9911"))
        self.assertEqual(self.envio.entrega.paqueteria, "PAQUETEXPRESS")
        self.assertTrue(self.envio.cerrado)  # sigue enviado
        r = self.client.post(self.ficha, {"accion": "guardar", "paqueteria": "PAQUETEXPRESS", "guia": ""})
        self.assertContains(r, "No se guardó: falta el número de guía")
        self.assertEqual(Envio.objects.get(pk=self.envio.pk).guia, "PX9911")

    def test_admin_cambia_y_borra_fotos_de_un_envio_cerrado(self):
        self.entrar_admin()
        self.assertContains(self.client.get(self.ficha), 'class="px-foto-quitar"', count=2)
        self.client.post(reverse("envios:quitar_foto", args=[self.envio.pk, FotoEnvio.Tipo.CAJA]))
        self.assertEqual(self.envio.fotos.count(), 1)
        self.client.post(self.ficha, {"accion": "guardar", "paqueteria": "ESTAFETA", "guia": "EST123",
                                      "foto_CAJA": foto()})
        self.assertEqual(self.envio.fotos.get(tipo=FotoEnvio.Tipo.CAJA).tomada_por, "Marcos")

    def test_no_regresa_si_el_pedido_esta_archivado(self):
        self.entrar_admin()
        Pedido.objects.filter(pk=self.pedido.pk).update(archivado=True)
        self.client.post(reverse("envios:regresar", args=[self.envio.pk]))
        self.assertTrue(Envio.objects.get(pk=self.envio.pk).cerrado)

    def test_los_cuadros_de_arriba_filtran(self):
        self.entrar_noe()
        url = reverse("envios:hoy")
        r = self.client.get(url)
        self.assertContains(r, "#5170")
        self.assertContains(r, "#5171")
        r = self.client.get(url, {"ver": "salieron"})
        self.assertContains(r, "#5170")
        self.assertNotContains(r, "#5171")
        self.assertContains(r, "es-activa")
        r = self.client.get(url, {"ver": "por_salir"})
        self.assertContains(r, "#5171")
        self.assertNotContains(r, "#5170")
        r = self.client.get(url, {"ver": "sin_foto"})
        self.assertContains(r, "#5171")  # aún sin envío: sin foto
        self.assertNotContains(r, "#5170")  # salió con sus 2 fotos
        self.assertContains(self.client.get(url, {"ver": "otra"}), "#5170")  # filtro desconocido: todos


class TarjetaEnviadosTests(TestCase):

    def test_pedidos_tiene_la_tarjeta_enviados_y_filtra(self):
        self.client.force_login(User.objects.create_superuser("marcos", "m@x.mx", CLAVE))
        Pedido.objects.create(numero="9001", estado=Pedido.Estado.ENTREGADO)
        Pedido.objects.create(numero="9002")
        r = self.client.get(reverse("pedidos:lista"))
        self.assertContains(r, "Enviados")
        self.assertContains(r, "?ver=entregados")
        r = self.client.get(reverse("pedidos:lista"), {"ver": "entregados"})
        self.assertContains(r, "9001")
        self.assertNotContains(r, ">9002<")
