"""Control 17/23: editar ruta cargada sin tocar ✓ ni histórico y quitar con deshacer."""
from decimal import Decimal

from django.contrib.auth.models import Permission, User
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from core.usuarios import ADMINISTRADOR, CAPTURA, asignar_rol
from pedidos.models import PartidaPedido, Pedido

from .models import DesignacionDia, ItemDesignacion, OperacionDetallada, OperacionMadre


class RutasCargadasTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_superuser("marcos", "m@inaher.mx", "Clave-segura-123")
        self.client.force_login(self.user)
        self.dia = DesignacionDia.objects.create(fecha=timezone.localdate())
        self.pedido = Pedido.objects.create(numero="RUTA-5162")
        self.partida = PartidaPedido.objects.create(pedido=self.pedido, cantidad=2, descripcion="INX-3")
        self.pedido.actualizar_resumen()
        self.madre = OperacionMadre.objects.create(nombre="Cortar")
        self.op = OperacionDetallada.objects.create(madre=self.madre, nombre="Cortar varilla", minutos_estandar=Decimal("2"))
        self.op_nueva = OperacionDetallada.objects.create(madre=self.madre, nombre="Barrenar discos", minutos_estandar=Decimal("3"))
        self.items = [
            ItemDesignacion.objects.create(designacion=self.dia, pedido=self.pedido, partida=self.partida,
                                           paso=i, cantidad=2, operacion_madre=self.madre, operacion_detallada=self.op)
            for i in range(1, 4)
        ]
        self.url = reverse("designaciones:editar_ruta_pedido", args=[self.pedido.pk])

    def pasos(self):
        return list(ItemDesignacion.objects.filter(pedido=self.pedido, fecha_cierre__isnull=True)
                    .order_by("paso", "pk").values_list("paso", flat=True))

    def test_ficha_y_franja_tienen_enlaces_al_editor(self):
        self.assertContains(self.client.get(reverse("pedidos:detalle", args=[self.pedido.pk])), "Editar ruta del pedido")
        self.assertContains(self.client.get(reverse("designaciones:hoy")), "Eliminar ruta")
        self.assertContains(self.client.get(self.url), "INX-3")

    def test_insertar_entre_pasos_sin_perder_tareas(self):
        respuesta = self.client.post(self.url, {
            "accion": "agregar", "partida_id": self.partida.pk,
            "posicion": 2, "operacion_id": self.op_nueva.pk,
        })
        self.assertEqual(respuesta.status_code, 302)
        self.assertEqual(self.pasos(), [1, 2, 3, 4])
        nueva = ItemDesignacion.objects.get(pedido=self.pedido, operacion_detallada=self.op_nueva)
        self.assertEqual((nueva.paso, nueva.minutos, nueva.cantidad), (2, 6, 2))
        self.assertEqual(ItemDesignacion.objects.filter(pedido=self.pedido).count(), 4)

    def test_actualizar_operacion_recalcula_tiempo(self):
        self.client.post(self.url, {"accion": "cambiar", "tarea_id": self.items[1].pk,
                                    "operacion_id": self.op_nueva.pk})
        self.items[1].refresh_from_db()
        self.assertEqual(self.items[1].operacion_detallada_id, self.op_nueva.pk)
        self.assertEqual(self.items[1].minutos, 6)

    def test_quitar_paso_renumera(self):
        self.client.post(self.url, {"accion": "quitar", "tarea_id": self.items[1].pk})
        self.assertEqual(self.pasos(), [1, 2])
        self.assertFalse(ItemDesignacion.objects.filter(pk=self.items[1].pk).exists())

    def test_abre_en_pedido_entregado_con_tareas(self):
        """B1 (08-dic): «Editar ruta» daba 404 en un pedido ENTREGADO que aún tiene tareas en Designación."""
        Pedido.objects.filter(pk=self.pedido.pk).update(estado=Pedido.Estado.ENTREGADO)
        self.assertContains(self.client.get(self.url), "INX-3")

    def test_empaquetar_queda_al_final_al_quitar_y_agregar(self):
        """S11 (07-dic): Empaquetar de todo el pedido siempre va después del último paso."""
        madre = OperacionMadre.objects.create(nombre="Empaquetar")
        chico = OperacionDetallada.objects.create(madre=madre, nombre="Empaquetar pedido chico")
        empaque = ItemDesignacion.objects.create(designacion=self.dia, pedido=self.pedido, paso=4, cantidad=2,
                                                 operacion_madre=madre, operacion_detallada=chico)
        self.client.post(self.url, {"accion": "quitar", "tarea_id": self.items[1].pk})
        empaque.refresh_from_db()
        self.assertEqual(empaque.paso, 3)
        self.client.post(self.url, {"accion": "agregar", "partida_id": self.partida.pk,
                                    "posicion": 9, "operacion_id": self.op_nueva.pk})
        empaque.refresh_from_db()
        self.assertEqual(empaque.paso, 4)

    def test_empaquetar_aparte_y_agregar_tarea_propone_el_paso_siguiente(self):
        """S11 (09-dic): Empaquetar no se numera con su grupo; Agregar tarea propone y no deja pasar del paso que sigue."""
        madre = OperacionMadre.objects.create(nombre="Empaquetar")
        chico = OperacionDetallada.objects.create(madre=madre, nombre="Empaquetar pedido chico")
        empaque = ItemDesignacion.objects.create(designacion=self.dia, pedido=self.pedido, paso=4, cantidad=2,
                                                 operacion_madre=madre, operacion_detallada=chico)
        pagina = self.client.get(self.url)
        self.assertContains(pagina, "siempre al final")
        self.assertEqual(pagina.context["grupos"][-1]["siguiente"], 1)

        info = self.client.get(reverse("designaciones:api_pedido_info"), {"pedido_id": self.pedido.pk}).json()
        self.assertEqual((info["paso"], info["partidas"][0]["paso"]), (4, 4))

        self.client.post(reverse("designaciones:agregar_item"), {
            "pedido": self.pedido.pk, "partida": self.partida.pk, "paso": 9, "cantidad": 2,
            "operacion_madre": self.madre.pk, "operacion_detallada": self.op_nueva.pk,
        })
        self.assertEqual(ItemDesignacion.objects.get(operacion_detallada=self.op_nueva).paso, 4)
        empaque.refresh_from_db()
        self.assertEqual(empaque.paso, 5)

        self.client.post(self.url, {"accion": "quitar", "tarea_id": empaque.pk})
        self.assertEqual(self.pasos(), [1, 2, 3, 4])

    def test_protege_completados_y_avance(self):
        self.items[1].poner_check(True, "Marcos")
        antes = list(ItemDesignacion.objects.filter(pedido=self.pedido).values_list("pk", "paso", "hecho", "operacion_detallada_id"))
        self.client.post(self.url, {"accion": "agregar", "partida_id": self.partida.pk,
                                    "posicion": 1, "operacion_id": self.op_nueva.pk})
        self.client.post(self.url, {"accion": "cambiar", "tarea_id": self.items[1].pk,
                                    "operacion_id": self.op_nueva.pk})
        self.client.post(self.url, {"accion": "quitar", "tarea_id": self.items[0].pk})
        despues = list(ItemDesignacion.objects.filter(pedido=self.pedido).values_list("pk", "paso", "hecho", "operacion_detallada_id"))
        self.assertEqual(antes, despues)

    def test_eliminar_ruta_pide_confirmacion_y_deja_deshacer(self):
        self.items[1].poner_check(True, "Marcos")
        url = reverse("designaciones:eliminar_ruta_pedido", args=[self.pedido.pk])
        self.assertContains(self.client.get(url), "1 tarea ya tiene ✓")
        self.client.post(url, {})
        self.assertEqual(ItemDesignacion.objects.filter(pedido=self.pedido).count(), 3)
        self.client.post(url, {"confirmar": "SI"})
        self.assertFalse(ItemDesignacion.objects.filter(pedido=self.pedido).exists())
        self.assertContains(self.client.get(reverse("designaciones:hoy")), "Deshacer")
        self.client.post(reverse("designaciones:deshacer_quitar"))
        self.assertEqual(ItemDesignacion.objects.filter(pedido=self.pedido).count(), 3)

    def test_tareas_de_historico_no_se_eliminan(self):
        cerrada = ItemDesignacion.objects.create(
            designacion=self.dia, pedido=self.pedido, partida=self.partida,
            paso=4, cantidad=2, operacion_madre=self.madre,
            operacion_detallada=self.op, fecha_cierre=timezone.localdate(),
        )
        self.client.post(reverse("designaciones:eliminar_ruta_pedido", args=[self.pedido.pk]), {"confirmar": "SI"})
        self.assertTrue(ItemDesignacion.objects.filter(pk=cerrada.pk).exists())

    def test_sin_permiso_no_modifica(self):
        otro = User.objects.create_user("consulta", password="Clave-segura-123")
        self.client.force_login(otro)
        self.client.post(self.url, {"accion": "quitar", "tarea_id": self.items[0].pk})
        self.assertEqual(ItemDesignacion.objects.filter(pedido=self.pedido).count(), 3)

    def test_captura_con_permiso_general_no_puede_editar_ni_eliminar_rutas(self):
        captura = User.objects.create_user("denisse", password="Clave-segura-123")
        asignar_rol(captura, CAPTURA)
        captura.user_permissions.add(Permission.objects.get(codename="editar_designacion"))
        self.client.force_login(captura)
        eliminar_url = reverse("designaciones:eliminar_ruta_pedido", args=[self.pedido.pk])

        self.assertNotContains(self.client.get(reverse("pedidos:detalle", args=[self.pedido.pk])), "Editar ruta del pedido")
        self.assertNotContains(self.client.get(reverse("designaciones:hoy")), "Eliminar ruta")
        self.assertEqual(self.client.get(self.url).status_code, 302)
        self.assertEqual(self.client.get(eliminar_url).status_code, 302)
        self.assertEqual(self.client.post(self.url, {
            "accion": "quitar", "tarea_id": self.items[0].pk,
        }).status_code, 302)
        self.assertEqual(self.client.post(eliminar_url, {"confirmar": "SI"}).status_code, 302)
        self.assertEqual(ItemDesignacion.objects.filter(pedido=self.pedido).count(), 3)

    def test_administrador_sin_superusuario_puede_editar_y_eliminar_rutas(self):
        administrador = User.objects.create_user("victor", password="Clave-segura-123")
        asignar_rol(administrador, ADMINISTRADOR)
        self.assertFalse(administrador.is_superuser)
        self.client.force_login(administrador)

        self.assertContains(self.client.get(reverse("pedidos:detalle", args=[self.pedido.pk])), "Editar ruta del pedido")
        self.assertContains(self.client.get(reverse("designaciones:hoy")), "Eliminar ruta")
        self.assertEqual(self.client.get(self.url).status_code, 200)
        self.client.post(self.url, {"accion": "quitar", "tarea_id": self.items[0].pk})
        self.assertEqual(ItemDesignacion.objects.filter(pedido=self.pedido).count(), 2)
        eliminar_url = reverse("designaciones:eliminar_ruta_pedido", args=[self.pedido.pk])
        self.assertEqual(self.client.get(eliminar_url).status_code, 200)
