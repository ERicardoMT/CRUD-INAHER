"""Correcciones pendientes del 9-dic-2026 (A1, A2, A4, A8, A9, A12, A14/S9 y B7)."""
from datetime import timedelta
from decimal import Decimal

import importlib

from django.apps import apps
from django.urls import reverse

from borrados.models import PedidoBorrado
from eficiencia import calculos
from pedidos.models import MovimientoPedido, Pedido

from . import reglas
from .models import TAREA_ESPECIAL, DesignacionDia, ItemDesignacion, OperacionDetallada, OperacionMadre
from .tests import BaseDesignacion
from .servicios import cerrar_dia

MIGRACION_0020 = importlib.import_module("designaciones.migrations.0020_acomodar_jornadas_adelantadas")


class BorrarYPasarAMananaTests(BaseDesignacion):
    """A2: «Borrar tareas» manda a Borrados; «Pasar a mañana» saca del día sin borrar."""

    def test_borrar_tareas_van_a_borrados_y_se_restauran(self):
        t = self.tarea(self.cortar, 4, self.p5135, self.p5135.partidas.first(), quien=self.noe)
        self.client.post(reverse("designaciones:quitar_seleccionadas"), {"item_ids": [t.pk]})
        self.assertFalse(ItemDesignacion.objects.filter(pk=t.pk).exists())
        borrado = PedidoBorrado.objects.get()
        self.assertTrue(borrado.es_de_tareas)
        self.assertContains(self.client.get(reverse("borrados:lista")), "5135")

        self.client.post(reverse("borrados:restaurar", args=[borrado.pk]))
        restaurada = ItemDesignacion.objects.get(pk=t.pk)
        self.assertEqual((restaurada.quien, restaurada.designacion), (self.noe, reglas.jornada_activa()))
        self.assertFalse(PedidoBorrado.objects.exists())

    def test_borrar_muchas_o_de_varios_pedidos_pide_escribir_borrar(self):
        """N4: más de 10 tareas o de más de un pedido no se borran sin escribir BORRAR (Enter ya no vacía el pizarrón)."""
        unas = [self.tarea(self.cortar, 4, self.p5135, self.p5135.partidas.first()).pk,
                self.tarea(self.carear, 20, self.p5136, self.p5136.partidas.first()).pk]
        url = reverse("designaciones:quitar_seleccionadas")
        self.assertContains(self.client.get(reverse("designaciones:hoy")), 'id="modalBorrar"')
        r = self.client.post(url, {"item_ids": unas}, follow=True)
        self.assertContains(r, "hay que escribir BORRAR")
        self.assertEqual(ItemDesignacion.objects.filter(pk__in=unas).count(), 2)
        self.client.post(url, {"item_ids": unas, "confirmar": "borrar"})
        self.assertFalse(ItemDesignacion.objects.filter(pk__in=unas).exists())

        once = [self.tarea(self.cortar, 4, self.p5135, self.p5135.partidas.first()).pk for _ in range(11)]
        self.client.post(url, {"item_ids": once})
        self.assertEqual(ItemDesignacion.objects.filter(pk__in=once).count(), 11)
        diez = once[:10]
        self.client.post(url, {"item_ids": diez})  # de 1 a 10 de un pedido: basta el aviso de siempre
        self.assertEqual(ItemDesignacion.objects.filter(pk__in=once).count(), 1)

    def test_deshacer_regresa_las_tareas_desde_borrados(self):
        t = self.tarea(self.cortar, 4)
        self.client.post(reverse("designaciones:quitar_seleccionadas"), {"item_ids": [t.pk]})
        self.client.post(reverse("designaciones:deshacer_quitar"))
        self.assertTrue(ItemDesignacion.objects.filter(pk=t.pk).exists())
        self.assertFalse(PedidoBorrado.objects.exists())

    def test_pasar_a_manana_y_regresar(self):
        partida = self.p5136.partidas.first()
        t = self.tarea(self.carear, 20, self.p5136, partida, quien=self.noe)
        hecha = self.tarea(self.cortar, 20, self.p5136, partida, quien=self.noe)
        hecha.poner_check(True)
        url = reverse("designaciones:pasar_a_manana")

        self.client.post(url, {"item_ids": [t.pk, hecha.pk]})
        self.assertTrue(self.recargar(t).para_manana)
        self.assertFalse(self.recargar(hecha).para_manana)  # lo palomeado ya se hizo hoy
        self.assertNotIn(t.pk, [x.pk for x in reglas.tareas_activas()])
        self.assertContains(self.client.get(reverse("designaciones:hoy")), "1 tarea pasa a mañana")

        self.client.post(url, {"item_ids": [t.pk], "regresar": "1"})
        self.assertFalse(self.recargar(t).para_manana)

    def test_nuevo_dia_trae_las_que_pasaron_a_manana(self):
        t = self.tarea(self.carear, 20, self.p5136, self.p5136.partidas.first(), quien=self.noe)
        self.client.post(reverse("designaciones:pasar_a_manana"), {"item_ids": [t.pk]})
        siguiente, *_ = cerrar_dia()
        activas = list(reglas.tareas_activas())
        self.assertEqual([a.operacion_detallada_id for a in activas], [self.carear.pk])
        self.assertEqual(activas[0].designacion.fecha, siguiente)
        self.assertFalse(activas[0].para_manana)


class SinRutaTests(BaseDesignacion):
    """A1 y A3: «ya tiene ruta» y «sin ruta» solo cuentan tareas vivas."""

    def test_sin_ruta_solo_con_tareas_vivas(self):
        partida = self.p5135.partidas.first()
        self.assertIn(self.p5135, Pedido.objects.sin_ruta())
        t = self.tarea(self.cortar, 4, self.p5135, partida)
        self.assertNotIn(self.p5135, Pedido.objects.sin_ruta())

        ItemDesignacion.objects.filter(pk=t.pk).update(fecha_cierre=self.hoy)  # ya archivada
        self.assertIn(self.p5135, Pedido.objects.sin_ruta())
        info = self.client.get(reverse("designaciones:api_ruta_pedido"), {"pedido_id": self.p5135.pk}).json()
        self.assertEqual(info["partidas"][0]["tareas"], 0)  # Cargar ruta ya no avisa «ya tiene tareas»
        self.assertContains(self.client.get(reverse("pedidos:lista")), "sin ruta")
        direccion = self.client.get(reverse("eficiencia:direccion"))  # A3: renglón en rojo arriba de la carga
        self.assertIn("5135", [p.numero for p in direccion.context["sin_ruta"]])


class CantidadYDetenidoTests(BaseDesignacion):

    def test_subir_la_cantidad_regresa_la_palomita_y_queda_en_la_bitacora(self):
        """A4: 20 → 25 con la ✓ puesta: la tarea vuelve a «En proceso» (20 de 25) y se avisa."""
        partida = self.p5136.partidas.first()
        t = self.tarea(self.carear, 20, self.p5136, partida, quien=self.noe)
        t.poner_check(True)
        pedido = Pedido.objects.get(pk=self.p5136.pk)
        r = self.client.post(reverse("pedidos:editar", args=[pedido.pk]), {
            "fecha_captura": pedido.fecha_captura.isoformat(), "fecha_salida": pedido.fecha_salida.isoformat(),
            "estado": pedido.estado,
            "partidas-TOTAL_FORMS": "1", "partidas-INITIAL_FORMS": "1",
            "partidas-MIN_NUM_FORMS": "1", "partidas-MAX_NUM_FORMS": "1000",
            "partidas-0-id": partida.pk, "partidas-0-cantidad": "25", "partidas-0-descripcion": partida.descripcion,
        }, follow=True)
        t = self.recargar(t)
        self.assertEqual((t.cantidad, t.piezas_hechas, t.hecho), (25, 20, False))
        self.assertContains(r, "regresaron a «En proceso»")
        self.assertTrue(MovimientoPedido.objects.filter(pedido_numero=pedido.numero, detalle__contains="Cant 20 → 25").exists())
        self.assertEqual(Pedido.objects.get(pk=pedido.pk).estado, Pedido.Estado.EN_PROCESO)

    def test_entregado_quita_el_detenido(self):
        """A12: al marcar entregado se quita la bandera DETENIDO."""
        p = Pedido.objects.get(pk=self.p5135.pk)
        p.detenido, p.detenido_manual, p.detenido_por = True, True, "Falta material"
        p.save()
        p.establecer_estado(Pedido.Estado.ENTREGADO)
        p.refresh_from_db()
        self.assertEqual((p.detenido, p.detenido_manual, p.detenido_por), (False, False, ""))


class MinutosExactosTests(BaseDesignacion):

    def test_eficiencia_con_el_tiempo_sin_redondear(self):
        """A8: 4 pzas × 0.855 = 3.42 min; el Min sigue en 3, la eficiencia usa 3.42."""
        t = self.tarea(self.cortar, 4, min_real=Decimal("3.42"))
        self.assertEqual((t.minutos, t.min_exactos), (3, Decimal("3.4200")))
        self.assertEqual(t.eficiencia, 100)  # con el Min redondeado daría 88 %
        self.assertEqual(calculos.eficiencia_de([t]), (100, 1))

    def test_tarea_especial_muestra_su_detalle(self):
        """A9: «Tarea especial (ver Detalle)» se ve con el texto del Detalle."""
        madre, _ = OperacionMadre.objects.get_or_create(nombre=TAREA_ESPECIAL[0])
        especial, _ = OperacionDetallada.objects.get_or_create(madre=madre, nombre=TAREA_ESPECIAL[1])
        t = self.tarea(especial, 1, min_estimado_pz=Decimal("30"), detalle="Rebabear moldes de pad")
        self.assertEqual(t.nombre_operacion, "Rebabear moldes de pad")
        self.assertEqual(self.tarea(self.cortar, 4).nombre_operacion, self.cortar.nombre)


class JornadasAdelantadasTests(BaseDesignacion):

    def test_tareas_de_jornadas_adelantadas_regresan_al_pizarron(self):
        """A14/S9: las tareas sin terminar de jornadas cerradas a futuro siguen en la jornada abierta."""
        partida = self.p5136.partidas.first()
        futura = DesignacionDia.objects.create(fecha=self.hoy + timedelta(days=5), cerrada=True)
        perdida = self.tarea(self.carear, 20, self.p5136, partida, quien=self.noe)
        perdida.designacion = futura
        perdida.save()
        self.assertNotIn(perdida.pk, [t.pk for t in reglas.tareas_activas()])

        # Abrir Designación ya no escribe en la base (auditoría 10-dic): la tarea sigue donde estaba
        self.client.get(reverse("designaciones:hoy"))
        self.assertEqual(self.recargar(perdida).designacion, futura)

        # La regla (la usa Nuevo día) y la migración 0020 (una sola vez) la regresan al pizarrón
        for acomodar in (reglas.acomodar_adelantadas, lambda: MIGRACION_0020.acomodar(apps, None)):
            with self.subTest(acomodar=acomodar):
                perdida.designacion = DesignacionDia.objects.get_or_create(fecha=futura.fecha, cerrada=True)[0]
                perdida.save()
                acomodar()
                self.assertEqual(self.recargar(perdida).designacion, self.dia)
                self.assertIn(perdida.pk, [t.pk for t in reglas.tareas_activas()])
                self.assertFalse(DesignacionDia.objects.filter(fecha=futura.fecha).exists())


class TarjetaDelDiaTests(BaseDesignacion):

    def test_cuadra_con_designacion(self):
        """B7: «N tareas del día · X en Designación · Y ya cerradas»."""
        partida = self.p5136.partidas.first()
        viva = self.tarea(self.carear, 20, self.p5136, partida)
        cerrada = self.tarea(self.cortar, 20, self.p5136, partida, fecha_cierre=self.hoy)
        manana = self.tarea(self.barrenar, 20, self.p5136, partida, para_manana=True)
        tarjeta = calculos.tarjetas_dia([viva, cerrada, manana], 0, "")[0]
        self.assertEqual(tarjeta["valor"], 3)
        self.assertEqual(tarjeta["texto"], "1 en Designación · 1 ya cerrada · 1 pasan a mañana")
