import shutil
import tempfile
from decimal import Decimal
from pathlib import Path

from django.contrib.auth.models import Permission, User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from designaciones.models import DesignacionDia, ItemDesignacion, OperacionDetallada, OperacionMadre, Operario
from eficiencia import calculos
from pedidos.models import AdjuntoPedido, Entrega, EntregaPartida, MovimientoPedido, Pago, PartidaPedido, Pedido

from .models import PedidoBorrado

MEDIA = tempfile.mkdtemp()


@override_settings(MEDIA_ROOT=MEDIA)
class BorradosTests(TestCase):

    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(MEDIA, ignore_errors=True)

    def setUp(self):
        self.admin = User.objects.create_superuser("marcos", "m@inaher.mx", "Clave-segura-123")
        self.client.force_login(self.admin)
        hoy = timezone.localdate()
        self.operario = Operario.objects.create(nombre="Vilchis")
        madre = OperacionMadre.objects.create(nombre="Rebabear")
        self.op = OperacionDetallada.objects.create(madre=madre, nombre="Rebabear en esmeril", minutos_estandar=Decimal("0.07"))
        self.dia = DesignacionDia.objects.create(fecha=hoy)

        self.pedido = Pedido.objects.create(numero="SIM013", fecha_salida=hoy)
        self.partida = PartidaPedido.objects.create(pedido=self.pedido, cantidad=97, descripcion="Taco NS")
        self.pedido.actualizar_resumen()
        # Una tarea ya archivada con ✓ y Min real (lo que seguía saliendo en Eficiencia)
        self.tarea = ItemDesignacion.objects.create(
            designacion=self.dia, quien=self.operario, pedido=self.pedido, partida=self.partida,
            operacion_madre=madre, operacion_detallada=self.op, cantidad=97, minutos=7,
            hecho=True, fecha_cierre=hoy, cierre="CHECK", min_real=Decimal("5"),
        )
        entrega = Entrega.objects.create(pedido=self.pedido, cantidad=97)
        EntregaPartida.objects.create(entrega=entrega, partida=self.partida, cantidad=97)
        Pago.objects.create(pedido=self.pedido, monto=Decimal("1500"))
        self.adjunto = AdjuntoPedido.objects.create(
            pedido=self.pedido, archivo=SimpleUploadedFile("nota.pdf", b"%PDF-1.4 prueba"),
        )

    def eliminar(self):
        self.client.post(reverse("pedidos:eliminar", args=[self.pedido.pk]), {"confirmar": "1"})
        return PedidoBorrado.objects.get(numero="SIM013")

    def test_eliminar_lo_saca_de_todos_lados(self):
        self.assertTrue(calculos.tareas_del_dia(self.dia.fecha).exists())
        borrado = self.eliminar()

        self.assertFalse(Pedido.objects.exists())
        self.assertFalse(ItemDesignacion.objects.exists())
        self.assertFalse(Entrega.objects.exists() or Pago.objects.exists() or AdjuntoPedido.objects.exists())
        self.assertFalse(calculos.tareas_del_dia(self.dia.fecha).exists())
        self.assertEqual((borrado.tareas, borrado.con_avance, borrado.borrado_por), (1, True, "marcos"))
        self.assertTrue(Path(self.adjunto.archivo.path).exists())  # el archivo espera por si se restaura

        r = self.client.get(reverse("borrados:lista"))
        self.assertContains(r, "SIM013")
        self.assertContains(r, "con ✓ o avance")

    def test_restaurar_regresa_todo_tal_cual(self):
        borrado = self.eliminar()
        r = self.client.post(reverse("borrados:restaurar", args=[borrado.pk]))
        self.assertRedirects(r, reverse("pedidos:detalle", args=[self.pedido.pk]))

        self.assertFalse(PedidoBorrado.objects.exists())
        tarea = ItemDesignacion.objects.get(pk=self.tarea.pk)
        self.assertEqual((tarea.pedido_id, tarea.partida_id, tarea.min_real, tarea.hecho),
                         (self.pedido.pk, self.partida.pk, Decimal("5"), True))
        self.assertEqual(EntregaPartida.objects.get().partida_id, self.partida.pk)
        self.assertEqual(Pago.objects.get().monto, Decimal("1500"))
        self.assertEqual(AdjuntoPedido.objects.get().archivo.name, self.adjunto.archivo.name)
        self.assertEqual([t.pk for t in calculos.tareas_del_dia(self.dia.fecha)], [self.tarea.pk])
        self.assertEqual(MovimientoPedido.objects.first().detalle, "Restaurado desde Borrados")

    def test_no_restaura_si_el_numero_ya_se_uso(self):
        borrado = self.eliminar()
        Pedido.objects.create(numero="SIM013")
        r = self.client.post(reverse("borrados:restaurar", args=[borrado.pk]), follow=True)
        self.assertContains(r, "Ya hay otro pedido #SIM013")
        self.assertTrue(PedidoBorrado.objects.exists())
        self.assertFalse(ItemDesignacion.objects.exists())

    def test_si_ya_no_existe_la_persona_se_queda_sin_asignar(self):
        borrado = self.eliminar()
        self.operario.delete()
        self.client.post(reverse("borrados:restaurar", args=[borrado.pk]))
        self.assertIsNone(ItemDesignacion.objects.get(pk=self.tarea.pk).quien)

    def test_borrar_para_siempre_quita_tambien_el_archivo(self):
        borrado = self.eliminar()
        ruta = Path(self.adjunto.archivo.path)
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(reverse("borrados:borrar", args=[borrado.pk]))
        self.assertFalse(PedidoBorrado.objects.exists())
        self.assertFalse(ruta.exists())

    def test_solo_con_permiso(self):
        borrado = self.eliminar()
        captura = User.objects.create_user("captura", password="Clave-segura-123")
        captura.user_permissions.add(Permission.objects.get(codename="exportar_tareas"))
        self.client.force_login(captura)
        self.assertEqual(self.client.get(reverse("borrados:lista")).status_code, 403)
        self.assertEqual(self.client.post(reverse("borrados:restaurar", args=[borrado.pk])).status_code, 403)
        self.assertNotContains(self.client.get(reverse("pedidos:lista")), reverse("borrados:lista"))

        captura.user_permissions.add(Permission.objects.get(codename="administrar_borrados"))
        self.client.force_login(User.objects.get(pk=captura.pk))
        self.assertContains(self.client.get(reverse("pedidos:lista")), reverse("borrados:lista"))
