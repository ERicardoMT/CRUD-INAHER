"""Módulo Envíos (Corrección 25): lista del día, foráneo/local, fotos obligatorias, guía compartida y permisos."""
import shutil
import tempfile
from datetime import timedelta
from io import BytesIO

from django.contrib.auth.models import Permission, User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from PIL import Image

from designaciones.models import DesignacionDia, ItemDesignacion, OperacionDetallada, OperacionMadre, Operario
from pedidos.models import Cliente, Entrega, PartidaPedido, Pedido

from .models import Envio

MEDIA = tempfile.mkdtemp()
CLAVE = "Clave-segura-123"


def foto(nombre="foto.png"):
    salida = BytesIO()
    Image.new("RGB", (40, 30), "teal").save(salida, "PNG")
    return SimpleUploadedFile(nombre, salida.getvalue(), content_type="image/png")


def dar_enviar(user, *tipos):
    """«Puede enviar» con sus tipos de envío (los dos si no se dicen)."""
    codenames = ["puede_enviar"] + [f"enviar_{t.lower()}" for t in (tipos or Envio.Tipo.values)]
    user.user_permissions.add(*Permission.objects.filter(content_type__app_label="envios", codename__in=codenames))


@override_settings(MEDIA_ROOT=MEDIA)
class EnviosTests(TestCase):

    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(MEDIA, ignore_errors=True)

    def setUp(self):
        hoy = timezone.localdate()
        self.dia = DesignacionDia.objects.create(fecha=hoy)
        self.noe_user = User.objects.create_user("noe", password=CLAVE, first_name="Noé")
        dar_enviar(self.noe_user)
        self.angel = Operario.objects.create(nombre="Ángel")
        self.noe = Operario.objects.create(nombre="Noé", usuario=self.noe_user)
        madre = OperacionMadre.objects.create(nombre="Empaquetar")
        self.empaquetar = OperacionDetallada.objects.create(madre=madre, nombre="Empaquetar pedido chico")
        cliente = Cliente.objects.create(nombre="Lapsolite")
        self.pedido = Pedido.objects.create(numero="5170", cliente=cliente, fecha_salida=hoy)
        PartidaPedido.objects.create(pedido=self.pedido, cantidad=8, descripcion="IVH-4 de 1/2 galv")
        self.pedido.actualizar_resumen()
        self.tarea = ItemDesignacion.objects.create(
            designacion=self.dia, pedido=self.pedido, quien=self.angel, paso=9,
            operacion_madre=madre, operacion_detallada=self.empaquetar, cantidad=8,
        )
        self.client.force_login(self.noe_user)

    def abrir(self, tipo=Envio.Tipo.FORANEO):
        self.client.post(reverse("envios:tipo", args=[self.pedido.pk]), {"tipo": tipo})
        return Envio.objects.get(pedido=self.pedido, cerrado_en__isnull=True)

    def test_solo_quien_puede_enviar(self):
        otro = User.objects.create_user("victor", password=CLAVE)
        Operario.objects.create(nombre="Víctor", usuario=otro)
        self.client.force_login(otro)
        r = self.client.get(reverse("envios:hoy"))
        self.assertRedirects(r, reverse("mi_lista"))  # personal de piso sin permiso: a su lista

    def test_personal_de_piso_con_permiso_ve_envios_pero_no_el_panel(self):
        r = self.client.get(reverse("envios:hoy"))
        self.assertContains(r, "Por enviar hoy")
        self.assertContains(r, "#5170")
        self.assertContains(r, "Empaque sin palomear")
        self.assertRedirects(self.client.get(reverse("pedidos:lista")), reverse("mi_lista"))

    def test_al_palomear_el_empaque_sale_empacado_con_quien(self):
        self.tarea.poner_check(True, "Ángel")
        r = self.client.get(reverse("envios:hoy"))
        self.assertContains(r, "Empacado")
        self.assertContains(r, "Empacó: Ángel (tarea)")

    def test_foraneo_pide_dos_fotos_y_guia(self):
        self.tarea.poner_check(True, "Ángel")
        envio = self.abrir()
        url = reverse("envios:ficha", args=[envio.pk])
        r = self.client.post(url, {"accion": "enviar", "paqueteria": "PAQUETEXPRESS", "guia": "PX7741 0093"}, follow=True)
        self.assertContains(r, "faltan 2 foto(s)")
        self.assertIsNone(Envio.objects.get(pk=envio.pk).cerrado_en)

        self.client.post(url, {"accion": "guardar", "paqueteria": "PAQUETEXPRESS", "guia": "PX77410093",
                               "foto_PRODUCTO": foto()})
        r = self.client.get(url)
        self.assertContains(r, '<span class="px-falta">1 foto</span>')
        self.client.post(url, {"accion": "enviar", "paqueteria": "PAQUETEXPRESS", "guia": "PX77410093",
                               "cajas": 1, "kg": "6.5", "foto_CAJA": foto()})
        envio.refresh_from_db()
        self.assertTrue(envio.cerrado)
        self.assertEqual(envio.fotos.first().tomada_por, "Noé")
        self.pedido.refresh_from_db()
        self.assertEqual(self.pedido.estado, Pedido.Estado.ENTREGADO)
        self.assertEqual(envio.entrega.guia, "PX77410093")  # la misma guía de «Enviado» en la ficha
        self.assertEqual(envio.entrega.paqueteria, "PAQUETEXPRESS")

    def test_sin_palomear_el_empaque_si_se_envia_y_la_tarea_se_palomea_sola(self):
        """Control 03-dic: Noé envía sin esperar la ✓ de Empaquetar del administrador."""
        envio = self.abrir()
        self.client.post(reverse("envios:ficha", args=[envio.pk]), {
            "accion": "enviar", "paqueteria": "ESTAFETA", "guia": "123", "foto_PRODUCTO": foto(), "foto_CAJA": foto()})
        self.assertTrue(Envio.objects.get(pk=envio.pk).cerrado)
        self.tarea.refresh_from_db()
        self.assertTrue(self.tarea.hecho)
        self.assertEqual(self.tarea.hecho_por, "Noé")

    def test_local_tres_fotos_y_quien_recoge(self):
        self.tarea.poner_check(True, "Ángel")
        envio = self.abrir(Envio.Tipo.LOCAL)
        url = reverse("envios:ficha", args=[envio.pk])
        self.client.post(url, {"accion": "enviar", "recoge": "Omar Ramírez", "foto_PRODUCTO": foto(), "foto_CAJA": foto()})
        self.assertFalse(Envio.objects.get(pk=envio.pk).cerrado)
        self.client.post(url, {"accion": "enviar", "recoge": "Omar Ramírez", "foto_COMPROBANTE": foto()})
        envio.refresh_from_db()
        self.assertTrue(envio.cerrado)
        self.assertEqual(envio.entrega.recibe, "Omar Ramírez")
        self.assertEqual(envio.entrega.paqueteria, Entrega.Paqueteria.CLIENTE_RECOGE)

    def test_local_solo_pide_la_foto_de_la_entrega(self):
        """S12 (09-dic): el pedido local no se empaca; las fotos de caja son opcionales."""
        envio = self.abrir(Envio.Tipo.LOCAL)
        url = reverse("envios:ficha", args=[envio.pk])
        r = self.client.get(url)
        self.assertContains(r, "la de la entrega es obligatoria; las de caja, opcionales")
        self.assertContains(r, "<small>(opcional)</small>", count=2)
        r = self.client.post(url, {"accion": "guardar", "recoge": "Omar Ramírez"}, follow=True)
        self.assertContains(r, "Guardado.")  # A11: «Guardar sin entregar» avisa
        self.client.post(url, {"accion": "enviar", "recoge": "Omar Ramírez", "foto_COMPROBANTE": foto()})
        self.assertTrue(Envio.objects.get(pk=envio.pk).cerrado)

    def test_por_enviar_separa_hoy_y_atrasados_de_los_que_siguen(self):
        """A11 (09-dic): lo de hoy y lo atrasado arriba; lo empacado que sale después, aparte."""
        hoy = timezone.localdate()
        despues = Pedido.objects.create(numero="5180", fecha_salida=hoy + timedelta(days=3))
        Envio.objects.create(pedido=despues, tipo=Envio.Tipo.FORANEO)
        r = self.client.get(reverse("envios:hoy"))
        texto = r.content.decode()
        self.assertIn("Hoy y atrasados · 1", texto)
        self.assertIn("Los que siguen · 1", texto)
        self.assertLess(texto.index("#5170"), texto.index("Los que siguen"))
        self.assertLess(texto.index("Los que siguen"), texto.index("#5180"))

    def test_otra_paqueteria_con_texto(self):
        self.tarea.poner_check(True, "Ángel")
        envio = self.abrir()
        self.client.post(reverse("envios:ficha", args=[envio.pk]), {
            "accion": "enviar", "paqueteria": "OTRA", "paqueteria_otra": "Tresguerras", "guia": "TG-55",
            "foto_PRODUCTO": foto(), "foto_CAJA": foto()})
        envio.refresh_from_db()
        self.assertTrue(envio.cerrado)
        self.assertEqual(envio.entrega.paqueteria_nombre, "Tresguerras")

    def test_guia_capturada_en_la_ficha_del_pedido_aparece_en_envios(self):
        envio = self.abrir()
        admin = User.objects.create_superuser("marcos", "m@x.mx", CLAVE)
        self.client.force_login(admin)
        self.client.post(reverse("pedidos:registrar_entrega", args=[self.pedido.pk]), {
            "fecha": timezone.localdate().isoformat(), "paqueteria": "ESTAFETA", "guia": "8823110455",
            f"partida_{self.pedido.partidas.first().pk}": 8,
        })
        envio.refresh_from_db()
        self.assertEqual((envio.guia, envio.paqueteria), ("8823110455", "ESTAFETA"))

    def test_historial_busca_y_marca_sin_foto(self):
        Entrega.objects.create(pedido=self.pedido, cantidad=8, paqueteria="MERCADO_LIBRE", guia="45009912")
        r = self.client.get(reverse("envios:historial"), {"q": "4500"})
        self.assertContains(r, "#5170")
        self.assertContains(r, "sin foto")
        r = self.client.get(reverse("envios:historial"), {"q": "lapso"})
        self.assertContains(r, "#5170")
        r = self.client.get(reverse("envios:historial"), {"q": "zzz"})
        self.assertNotContains(r, "#5170 ")

    def test_permisos_solo_los_cambia_el_administrador(self):
        r = self.client.get(reverse("core:permisos_piso"))
        self.assertNotEqual(r.status_code, 200)
        admin = User.objects.create_superuser("marcos", "m@x.mx", CLAVE)
        self.client.force_login(admin)
        denisse = User.objects.create_user("denisse", password=CLAVE)
        self.assertContains(self.client.get(reverse("core:permisos_piso")), "¿Quién puede enviar?")
        cambiar = reverse("core:permiso_piso_cambiar", args=[denisse.pk, "local"])
        self.client.post(cambiar)
        denisse = User.objects.get(pk=denisse.pk)
        self.assertTrue(denisse.has_perm("envios.puede_enviar"))  # con un tipo ya entra a Envíos
        self.assertTrue(denisse.has_perm("envios.enviar_local"))
        self.assertFalse(denisse.has_perm("envios.enviar_foraneo"))
        self.client.post(cambiar)
        self.assertFalse(User.objects.get(pk=denisse.pk).has_perm("envios.puede_enviar"))
