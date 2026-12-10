"""Archivo › Designación diaria: ver cada día como quedó (también desde Designación › Opciones › Cambiar día)."""
from datetime import timedelta

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from designaciones.models import DesignacionDia, ItemDesignacion, OperacionDetallada, OperacionMadre, Operario
from designaciones.servicios import cerrar_dia
from pedidos.models import PartidaPedido, Pedido


class DesignacionDiariaTests(TestCase):

    def setUp(self):
        self.client.force_login(User.objects.create_superuser("marcos", "m@x.mx", "Clave-segura-123"))
        self.hoy = timezone.localdate()
        self.dia = DesignacionDia.objects.create(fecha=self.hoy)
        madre = OperacionMadre.objects.create(nombre="Cortar")
        self.cortar = OperacionDetallada.objects.create(madre=madre, nombre="Cortar tramo")
        pedido = Pedido.objects.create(numero="5181")
        partida = PartidaPedido.objects.create(pedido=pedido, cantidad=12, descripcion="NS-2 de 5/16 galv")
        self.noe = Operario.objects.create(nombre="Noé")
        crear = dict(designacion=self.dia, pedido=pedido, partida=partida, operacion_madre=madre,
                     operacion_detallada=self.cortar, cantidad=12)
        self.hecha = ItemDesignacion.objects.create(paso=1, quien=self.noe, **crear)
        self.hecha.poner_check(True, "Noé")
        self.pendiente = ItemDesignacion.objects.create(paso=2, **crear)
        self.url = reverse("archivo:designacion")

    def test_el_dia_anterior_se_ve_completo_despues_de_nuevo_dia(self):
        manana, *_ = cerrar_dia()
        r = self.client.get(self.url, {"fecha": self.hoy.isoformat()})
        self.assertContains(r, "5181", count=2)  # la palomeada y la que pasó al día siguiente
        self.assertContains(r, "pasó al día siguiente")
        self.assertContains(r, "cerrada con Nuevo día")
        self.assertContains(r, f"?fecha={manana.isoformat()}")  # flecha al día siguiente

        r = self.client.get(self.url, {"fecha": manana.isoformat()})
        self.assertContains(r, "5181", count=1)  # mañana solo la pendiente
        self.assertContains(r, "jornada abierta")

    def test_lista_de_dias_con_conteos_y_buscador(self):
        r = self.client.get(self.url)
        self.assertContains(r, "Designación diaria")
        self.assertEqual(len(r.context["pagina"].object_list), 1)
        jornada = r.context["pagina"].object_list[0]
        self.assertEqual((jornada.n_tareas, jornada.n_check, jornada.n_pendientes), (2, 1, 1))

        DesignacionDia.objects.create(fecha=self.hoy - timedelta(days=3), cerrada=True)
        r = self.client.get(self.url, {"q": "5181"})  # solo los días en que aparece
        self.assertEqual([j.fecha for j in r.context["pagina"].object_list], [self.hoy])

    def test_busca_dentro_de_un_dia(self):
        r = self.client.get(self.url, {"fecha": self.hoy.isoformat(), "q": "Noé"})
        self.assertContains(r, "5181", count=1)

    def test_designacion_tiene_cambiar_dia_y_archivo_el_buscador_abajo(self):
        ayer = DesignacionDia.objects.create(fecha=self.hoy - timedelta(days=1), cerrada=True)
        r = self.client.get(reverse("designaciones:hoy"))
        self.assertContains(r, "Ver días anteriores")  # S15 (07-dic): antes «Cambiar día…»
        self.assertContains(r, f"{self.url}?fecha={ayer.fecha.isoformat()}")

        r = self.client.get(reverse("archivo:pedidos")).content.decode()
        self.assertLess(r.index('class="archivo-pestanas"'), r.index('class="archivo-buscador"'))
