"""Pedidos › Opciones › «Buscar en todos los pedidos» (también los archivados) y Envíos › «Todos los envíos»."""
from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from pedidos.models import Pedido


class BuscarTodosTests(TestCase):

    def setUp(self):
        self.client.force_login(User.objects.create_superuser("marcos", "m@x.mx", "Clave-segura-123"))
        for numero, archivado in (("7001", False), ("7002", True)):
            Pedido.objects.create(numero=numero, archivado=archivado).actualizar_busqueda()
        self.url = reverse("pedidos:lista")

    def numeros(self, **params):
        return {p.numero for p in self.client.get(self.url, params).context["pedidos"]}

    def test_opciones_tiene_el_boton(self):
        self.assertContains(self.client.get(self.url), "Buscar en todos los pedidos")

    def test_todos_los_pedidos_incluye_archivados(self):
        self.assertEqual(self.numeros(ver="completo"), {"7001", "7002"})

    def test_buscar_en_todos_encuentra_archivados(self):
        self.assertEqual(self.numeros(ver="completo", q="7002"), {"7002"})
        self.assertEqual(self.numeros(q="7002"), set())  # la búsqueda normal sigue sin archivados

    def test_envios_tiene_buscador_y_todos_arriba(self):
        r = self.client.get(reverse("envios:hoy"))
        self.assertContains(r, "Todos los envíos")
        self.assertContains(r, f'action="{reverse("envios:historial")}"')
        r = self.client.get(reverse("envios:historial"))
        self.assertEqual(r.status_code, 200)
        self.assertIn("pagina", r.context)
