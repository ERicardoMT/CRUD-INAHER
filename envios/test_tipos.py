"""Envíos foráneos / locales por separado (10-dic): a cada quien solo le aparecen los que tiene prendidos."""
import importlib

from django.apps import apps
from django.contrib.auth.models import Group, Permission, User
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from core.acceso import es_de_piso, tipos_de_envio
from designaciones.models import Operario
from pedidos.models import Entrega, Pedido

from .models import Envio
from .tests import CLAVE, dar_enviar

MIGRACION_0002 = importlib.import_module("envios.migrations.0002_tipos_de_envio")


class TiposDeEnvioTests(TestCase):

    def setUp(self):
        hoy = timezone.localdate()
        self.pedido = Pedido.objects.create(numero="5170", fecha_salida=hoy)
        self.otro = Pedido.objects.create(numero="5171", fecha_salida=hoy)
        self.noe = User.objects.create_user("noe", password=CLAVE, first_name="Noé")
        Operario.objects.create(nombre="Noé", usuario=self.noe)
        dar_enviar(self.noe, Envio.Tipo.LOCAL)
        self.client.force_login(self.noe)

    def test_solo_local_ve_solo_el_boton_local(self):
        self.assertEqual(tipos_de_envio(self.noe), ["LOCAL"])
        self.assertTrue(es_de_piso(self.noe))  # los permisos de tipo no lo vuelven «de oficina»
        r = self.client.get(reverse("envios:hoy"))
        self.assertContains(r, 'value="LOCAL"')
        self.assertNotContains(r, 'value="FORANEO"')
        self.assertContains(r, "Envío local")
        r = self.client.get(reverse("envios:elegir", args=[self.pedido.pk]))
        self.assertContains(r, 'value="LOCAL"')
        self.assertNotContains(r, 'value="FORANEO"')

    def test_no_abre_ni_cambia_a_un_tipo_que_no_tiene(self):
        r = self.client.post(reverse("envios:tipo", args=[self.pedido.pk]), {"tipo": "FORANEO"}, follow=True)
        self.assertContains(r, "No tienes permiso de envíos foráneos")
        self.assertFalse(Envio.objects.exists())

        self.client.post(reverse("envios:tipo", args=[self.pedido.pk]), {"tipo": "LOCAL"})
        envio = Envio.objects.get()
        self.assertEqual(envio.tipo, Envio.Tipo.LOCAL)
        r = self.client.get(reverse("envios:ficha", args=[envio.pk]))
        self.assertNotContains(r, "Cambiar a foráneo")  # solo tiene local: no hay a qué cambiar

    def test_no_ve_los_envios_del_otro_tipo(self):
        foraneo = Envio.objects.create(pedido=self.otro, tipo=Envio.Tipo.FORANEO)
        Envio.objects.create(pedido=self.pedido, tipo=Envio.Tipo.LOCAL)
        r = self.client.get(reverse("envios:hoy"))
        self.assertContains(r, "#5170")
        self.assertNotContains(r, "#5171")
        r = self.client.get(reverse("envios:ficha", args=[foraneo.pk]), follow=True)
        self.assertContains(r, "No tienes permiso de envíos foráneos")
        # ni le cambia el tipo al ya empezado
        self.client.post(reverse("envios:tipo", args=[self.otro.pk]), {"tipo": "LOCAL"})
        self.assertEqual(Envio.objects.get(pk=foraneo.pk).tipo, Envio.Tipo.FORANEO)

    def test_historial_solo_de_sus_tipos(self):
        Entrega.objects.create(pedido=self.pedido, cantidad=1, paqueteria=Entrega.Paqueteria.CLIENTE_RECOGE)
        Entrega.objects.create(pedido=self.otro, cantidad=1, paqueteria="ESTAFETA", guia="123")
        r = self.client.get(reverse("envios:historial"))
        self.assertContains(r, "#5170")
        self.assertNotContains(r, "#5171")

    def test_con_los_dos_ve_las_dos_opciones(self):
        dar_enviar(self.noe)
        noe = User.objects.get(pk=self.noe.pk)
        self.assertEqual(tipos_de_envio(noe), ["FORANEO", "LOCAL"])
        r = self.client.get(reverse("envios:hoy"))
        self.assertContains(r, 'value="FORANEO"')
        self.assertContains(r, 'value="LOCAL"')
        self.assertContains(r, "¿Foráneo o local?")


class SinMigrarTests(TestCase):
    """Si falta correr migrate, Módulos avisa en lugar de no guardar (y no le quita Envíos a nadie)."""

    def test_avisa_y_no_quita_puede_enviar(self):
        admin = User.objects.create_superuser("marcos", "m@x.mx", CLAVE)
        noe = User.objects.create_user("noe", password=CLAVE, first_name="Noé")
        dar_enviar(noe)
        Permission.objects.filter(content_type__app_label="envios", codename__in=["enviar_foraneo", "enviar_local"]).delete()
        self.client.force_login(admin)

        r = self.client.post(reverse("core:usuario_editar", args=[noe.pk]), {
            "username": "noe", "first_name": "Noé", "rol": "trabajador", "envio_local": "on"})
        self.assertContains(r, "python manage.py migrate")
        r = self.client.post(reverse("core:permiso_piso_cambiar", args=[noe.pk, "local"]), follow=True)
        self.assertContains(r, "python manage.py migrate")
        self.assertTrue(User.objects.get(pk=noe.pk).has_perm("envios.puede_enviar"))


class MigracionTiposTests(TestCase):
    """Nadie pierde nada: quien ya tenía «Puede enviar» recibe los dos tipos."""

    def test_da_los_dos_a_quien_ya_enviaba(self):
        enviar = Permission.objects.get(content_type__app_label="envios", codename="puede_enviar")
        ya = User.objects.create_user("ya")
        ya.user_permissions.add(enviar)
        grupo = Group.objects.create(name="Administrador")
        grupo.permissions.add(enviar)
        nadie = User.objects.create_user("nadie")

        MIGRACION_0002.dar_los_dos(apps, None)

        self.assertEqual(tipos_de_envio(User.objects.get(pk=ya.pk)), ["FORANEO", "LOCAL"])
        self.assertEqual(set(grupo.permissions.values_list("codename", flat=True)),
                         {"puede_enviar", "enviar_foraneo", "enviar_local"})
        self.assertEqual(tipos_de_envio(User.objects.get(pk=nadie.pk)), [])
