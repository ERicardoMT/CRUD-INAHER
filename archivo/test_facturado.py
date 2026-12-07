"""Facturado: el folio es opcional."""
from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from pedidos.models import Pedido


class FacturadoSinFolioTests(TestCase):

    def setUp(self):
        self.client.force_login(User.objects.create_superuser("marcos", "m@x.mx", "Clave-segura-123"))
        self.pedido = Pedido.objects.create(numero="5200")
        self.url = reverse("archivo:facturado", args=[self.pedido.pk])

    def facturar(self, folio):
        return self.client.post(self.url, {
            "factura_estado": Pedido.Factura.FACTURADO,
            "factura_fecha": timezone.localdate().isoformat(),
            "factura_folio": folio,
            "factura_nota": "",
        })

    def test_guarda_sin_folio(self):
        self.assertEqual(self.facturar("").status_code, 204)
        self.pedido.refresh_from_db()
        self.assertEqual(self.pedido.factura_estado, Pedido.Factura.FACTURADO)
        self.assertEqual(self.pedido.factura_folio, "")
        self.assertEqual(self.pedido.factura_texto, "Facturado (sin folio)")

    def test_con_folio_sigue_igual(self):
        self.assertEqual(self.facturar("f-2231").status_code, 204)
        self.pedido.refresh_from_db()
        self.assertEqual(self.pedido.factura_folio, "F-2231")
        self.assertEqual(self.pedido.factura_texto, "F-2231")
