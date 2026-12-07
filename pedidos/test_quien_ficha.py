"""Ficha del pedido › Tareas en Designación: asignar Quién desde ahí (lo mismo que en Designación diaria)."""
from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from core.usuarios import CAPTURA, asignar_rol
from designaciones.models import DesignacionDia, ItemDesignacion, OperacionDetallada, OperacionMadre, Operario

from .models import PartidaPedido, Pedido


class QuienDesdeLaFichaTests(TestCase):

    def setUp(self):
        self.pedido = Pedido.objects.create(numero="5190")
        partida = PartidaPedido.objects.create(pedido=self.pedido, cantidad=10, descripcion="R-3 de M10 x 100 mm")
        madre = OperacionMadre.objects.create(nombre="Cortar en sierra cinta")
        self.tarea = ItemDesignacion.objects.create(
            designacion=DesignacionDia.objects.create(fecha=timezone.localdate()), pedido=self.pedido,
            partida=partida, paso=1, operacion_madre=madre, cantidad=10,
            operacion_detallada=OperacionDetallada.objects.create(madre=madre, nombre="Cortar varilla"),
        )
        self.angel = Operario.objects.create(nombre="Angel")
        Operario.objects.create(nombre="Baja", activo=False)
        self.ficha = reverse("pedidos:detalle", args=[self.pedido.pk])

    def test_el_administrador_elige_quien_en_la_ficha(self):
        self.client.force_login(User.objects.create_superuser("marcos", "m@x.mx", "Clave-segura-123"))
        r = self.client.get(self.ficha)
        self.assertContains(r, 'class="form-select form-select-sm ficha-quien"')
        self.assertContains(r, f'<option value="{self.angel.pk}">Angel</option>')
        self.assertNotContains(r, ">Baja<")  # solo personas activas

        r = self.client.post(reverse("designaciones:guardar_campo", args=[self.tarea.pk]),
                             {"campo": "quien", "valor": self.angel.pk, "ligero": "1"},
                             HTTP_X_REQUESTED_WITH="XMLHttpRequest")
        self.assertEqual(r.json(), {"ok": True})
        self.tarea.refresh_from_db()
        self.assertEqual(self.tarea.quien, self.angel)

    def test_captura_solo_lo_ve(self):
        denisse = User.objects.create_user("denisse", password="Clave-segura-123")
        asignar_rol(denisse, CAPTURA)
        self.client.force_login(denisse)
        self.assertNotContains(self.client.get(self.ficha), 'class="form-select form-select-sm ficha-quien"')
