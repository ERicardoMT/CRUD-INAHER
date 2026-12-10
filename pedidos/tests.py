import json
from datetime import timedelta
from io import BytesIO
from django.contrib.auth.models import Permission, User
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from openpyxl import load_workbook

from designaciones.models import (
    DesignacionDia,
    ItemDesignacion,
    OperacionDetallada,
    OperacionMadre,
    Operario,
)

from .forms import PedidoForm, PartidaFormSet
from .models import MovimientoPedido, PartidaPedido, Pedido

# Lo que Pedidos pide para capturar y para borrar o archivar (core.permisos)
PERMISOS_PEDIDOS = ("add_pedido", "change_pedido", "delete_pedido")


def con_permisos_de_pedidos(usuario):
    usuario.user_permissions.add(*Permission.objects.filter(content_type__app_label="pedidos", codename__in=PERMISOS_PEDIDOS))
    return usuario


class PruebaConSesion(TestCase):
    """Con login obligatorio, cada prueba entra con un usuario que captura, archiva y elimina pedidos."""

    def setUp(self):
        self.usuario = con_permisos_de_pedidos(User.objects.create_user("prueba", password="Clave-segura-123"))
        self.client.force_login(self.usuario)

    def entrar_como(self, nombre):
        """Para la bitácora: queda registrado el usuario con sesión, no un nombre escrito."""
        usuario = User.objects.create_user(nombre.lower(), password="Clave-segura-123", first_name=nombre)
        self.client.force_login(con_permisos_de_pedidos(usuario))


class ReglasHistoricoTests(PruebaConSesion):

    def setUp(self):
        super().setUp()
        self.hoy = timezone.localdate()
        self.operario = Operario.objects.create(nombre="Ángel")
        self.madre = OperacionMadre.objects.create(nombre="Cortar")
        self.detallada = OperacionDetallada.objects.create(madre=self.madre, nombre="Cortar varilla")
        self.dia = DesignacionDia.objects.create(fecha=self.hoy)

    def crear_pedido(self, numero, **kwargs):
        pedido = Pedido.objects.create(numero=numero, **kwargs)
        PartidaPedido.objects.create(pedido=pedido, cantidad=4, descripcion="REBO 400")
        pedido.actualizar_resumen()
        return pedido

    def crear_tarea(self, pedido, hecho, minutos=30):
        return ItemDesignacion.objects.create(
            designacion=self.dia, quien=self.operario, pedido=pedido,
            operacion_madre=self.madre, operacion_detallada=self.detallada,
            minutos=minutos, hecho=hecho,
        )

    # ----- Archivar -----
    def test_archivar_terminado_es_directo(self):
        pedido = self.crear_pedido("A1", estado=Pedido.Estado.TERMINADO)
        self.crear_tarea(pedido, hecho=True)

        self.client.post(reverse("pedidos:archivar"), {"pedido_ids": [pedido.pk]})

        pedido.refresh_from_db()
        self.assertTrue(pedido.archivado)
        self.assertFalse(pedido.archivado_sin_terminar)
        self.assertEqual(MovimientoPedido.objects.get().accion, MovimientoPedido.Accion.ARCHIVADO)

    def test_archivar_con_tareas_sin_palomear_pide_confirmar(self):
        pedido = self.crear_pedido("A2", estado=Pedido.Estado.EN_PROCESO)
        self.crear_tarea(pedido, hecho=True)
        self.crear_tarea(pedido, hecho=False)

        respuesta = self.client.post(reverse("pedidos:archivar"), {"pedido_ids": [pedido.pk]})
        self.assertTemplateUsed(respuesta, "pedidos/pedido_confirm_archivar.html")
        pedido.refresh_from_db()
        self.assertFalse(pedido.archivado)

        self.entrar_como("Denisse")
        self.client.post(reverse("pedidos:archivar"), {
            "pedido_ids": [pedido.pk], "confirmar": "1",
            "terminado": "no", "motivo": "CANCELADO",
        })
        pedido.refresh_from_db()
        self.assertTrue(pedido.archivado)
        self.assertTrue(pedido.archivado_sin_terminar)
        mov = MovimientoPedido.objects.get()
        self.assertEqual(mov.accion, MovimientoPedido.Accion.ARCHIVADO_SIN_TERMINAR)
        self.assertEqual(mov.usuario, "Denisse")

    def test_archivado_sale_de_activos_y_carga_de_planta(self):
        pedido = self.crear_pedido("A3", estado=Pedido.Estado.EN_PROCESO, archivado=True)
        self.assertNotIn(pedido, Pedido.objects.por_filtro("activos"))
        self.assertNotIn(pedido, Pedido.objects.por_filtro("todos"))
        self.assertNotIn(pedido, Pedido.objects.carga_planta())
        self.assertIn(pedido, Pedido.objects.por_filtro("historico"))

    def test_desarchivar(self):
        pedido = self.crear_pedido("A4", archivado=True, archivado_sin_terminar=True)
        url = reverse("pedidos:desarchivar")

        # Sin permiso: 403 y el pedido sigue archivado
        respuesta = self.client.post(url, {"pedido_ids": [pedido.pk]})
        self.assertEqual(respuesta.status_code, 403)
        pedido.refresh_from_db()
        self.assertTrue(pedido.archivado)

        # Con el permiso "Puede desarchivar pedidos": regresa a Activos
        usuario = User.objects.create_user("admin_prueba", password="Clave-segura-123")
        usuario.user_permissions.add(Permission.objects.get(codename="desarchivar_pedido"))
        self.client.force_login(usuario)
        self.client.post(url, {"pedido_ids": [pedido.pk]})
        pedido.refresh_from_db()
        self.assertFalse(pedido.archivado)
        self.assertFalse(pedido.archivado_sin_terminar)
        self.assertEqual(MovimientoPedido.objects.get().accion, MovimientoPedido.Accion.DESARCHIVADO)

    # ----- Eliminar -----
    def test_eliminar_sin_avance_registra_bitacora(self):
        pedido = self.crear_pedido("E1")
        tarea = self.crear_tarea(pedido, hecho=False)
        url = reverse("pedidos:eliminar", args=[pedido.pk])

        # Queda en la bitácora el usuario con sesión, aunque escriban otro nombre
        self.entrar_como("Denisse")
        self.client.post(url, {"confirmar": "1", "quien": "Otro nombre"})
        self.assertFalse(Pedido.objects.filter(pk=pedido.pk).exists())
        self.assertFalse(ItemDesignacion.objects.filter(pk=tarea.pk).exists())
        mov = MovimientoPedido.objects.get()
        self.assertEqual((mov.accion, mov.pedido_numero, mov.usuario), ("ELIMINADO", "E1", "Denisse"))

    def test_con_avance_avisa_y_ofrece_archivar(self):
        pedido = self.crear_pedido("E2")
        self.crear_tarea(pedido, hecho=True)
        url = reverse("pedidos:eliminar", args=[pedido.pk])

        respuesta = self.client.get(url)
        self.assertContains(respuesta, "Archivar en su lugar")
        self.assertContains(respuesta, "Mandar a Borrados")
        self.assertTrue(Pedido.objects.filter(pk=pedido.pk).exists())  # solo con confirmar

    def test_eliminar_seleccionados_van_todos_a_borrados(self):
        from borrados.models import PedidoBorrado

        libre = self.crear_pedido("E3")
        con_avance = self.crear_pedido("E4")
        self.crear_tarea(con_avance, hecho=True)

        self.client.post(reverse("pedidos:eliminar_seleccionados"), {
            "pedido_ids": [libre.pk, con_avance.pk], "confirmar": "1", "quien": "Denisse",
        })
        self.assertFalse(Pedido.objects.filter(pk__in=[libre.pk, con_avance.pk]).exists())
        self.assertFalse(ItemDesignacion.objects.exists())
        self.assertEqual(sorted(PedidoBorrado.objects.values_list("numero", flat=True)), ["E3", "E4"])

    # ----- Opciones del listado -----
    def test_ordenar_por_fecha_de_captura(self):
        self.crear_pedido("O1", fecha_captura=self.hoy - timedelta(days=5), fecha_salida=self.hoy)
        self.crear_pedido("O2", fecha_captura=self.hoy, fecha_salida=self.hoy + timedelta(days=9))

        por_salida = self.client.get(reverse("pedidos:lista"))
        self.assertEqual([p.numero for p in por_salida.context["pedidos"]], ["O1", "O2"])

        por_captura = self.client.get(reverse("pedidos:lista"), {"orden": "fecha_captura"})
        self.assertEqual([p.numero for p in por_captura.context["pedidos"]], ["O2", "O1"])

    def test_exportar_excel_respeta_el_filtro(self):
        self.crear_pedido("X1", estado=Pedido.Estado.EN_PROCESO)
        self.crear_pedido("X2", estado=Pedido.Estado.ENTREGADO)

        respuesta = self.client.get(reverse("pedidos:exportar_excel"), {"ver": "activos"})
        hoja = load_workbook(BytesIO(respuesta.content)).active
        numeros = [fila[0] for fila in hoja.iter_rows(min_row=6, values_only=True)]
        self.assertEqual(numeros, ["X1"])

    def test_impresiones(self):
        pedido = self.crear_pedido("P1")
        listado = self.client.get(reverse("pedidos:imprimir_listado"), {"ver": "activos", "orden": "estatus"})
        self.assertContains(listado, "INAHER · Pedidos activos")
        self.assertContains(listado, "orden:</strong> estatus")
        self.assertContains(listado, 'counter(pages)')

        ficha = self.client.get(reverse("pedidos:imprimir_ficha", args=[pedido.pk]))
        self.assertContains(ficha, "INAHER · Pedido P1")
        self.assertContains(ficha, "REBO 400")
        self.assertContains(ficha, "size: letter portrait;")



    def test_impresion_listado_con_varias_partidas(self):
        pedido = self.crear_pedido("IMP-1")

        PartidaPedido.objects.create(
            pedido=pedido,
            cantidad=12,
            descripcion="MT-3 inoxidable con descripcion extensa",
        )

        pedido.actualizar_resumen()

        respuesta = self.client.get(
            reverse("pedidos:imprimir_listado"),
            {"ver": "activos"},
        )

        self.assertEqual(respuesta.status_code, 200)
        self.assertContains(respuesta, 'class="listado-impreso"')
        self.assertContains(respuesta, 'class="partidas-impresas"')
        self.assertContains(respuesta, "table-layout: fixed")
        self.assertContains(respuesta, "<colgroup>")
        self.assertContains(respuesta, "size: landscape;")

        self.assertContains(
            respuesta,
            '<div class="partida-impresa">'
            '<span class="num">4</span>'
            '<span>REBO 400</span>'
            '</div>',
            html=True,
        )

        self.assertContains(
            respuesta,
            '<div class="partida-impresa">'
            '<span class="num">12</span>'
            '<span>MT-3 inoxidable con descripcion extensa</span>'
            '</div>',
            html=True,
        )


class ReglasEstatusTests(PruebaConSesion):
    """Reglas de estatus (lista), DETENIDO (bandera), estado por fecha y avance."""

    def setUp(self):
        super().setUp()
        self.usuario.user_permissions.add(*Permission.objects.filter(
            codename__in=["palomear_designacion", "editar_designacion"],
        ))
        self.hoy = timezone.localdate()
        self.operario = Operario.objects.create(nombre="Ángel")
        self.madre = OperacionMadre.objects.create(nombre="Cortar")
        # 1 min/pz: los minutos de cada tarea salen de su cantidad (regla 2 de Designación)
        self.detallada = OperacionDetallada.objects.create(
            madre=self.madre, nombre="Cortar varilla", minutos_estandar=1,
        )
        self.dia = DesignacionDia.objects.create(fecha=self.hoy)
        self.pedido = Pedido.objects.create(numero="R1", fecha_salida=self.hoy + timedelta(days=5))
        self.p1 = PartidaPedido.objects.create(pedido=self.pedido, cantidad=4, descripcion="REBO 400")
        self.p2 = PartidaPedido.objects.create(pedido=self.pedido, cantidad=6, descripcion="SCN-90 inox")
        self.pedido.actualizar_resumen()

    def tarea(self, partida=None, minutos=30, hecho=False, bloqueado_por=""):
        return ItemDesignacion.objects.create(
            designacion=self.dia, quien=self.operario, pedido=self.pedido, partida=partida,
            operacion_madre=self.madre, operacion_detallada=self.detallada,
            cantidad=minutos, hecho=hecho, bloqueado_por=bloqueado_por,
        )

    def toggle(self, item):
        self.client.post(reverse("designaciones:toggle_hecho", args=[item.pk]))
        self.pedido.refresh_from_db()

    # ----- Estatus -----
    def test_ciclo_automatico_y_fecha_de_terminado(self):
        self.assertEqual(self.pedido.estado, Pedido.Estado.EN_ESPERA)
        t1, t2 = self.tarea(self.p1), self.tarea(self.p2)

        self.toggle(t1)
        self.assertEqual(self.pedido.estado, Pedido.Estado.EN_PROCESO)

        self.toggle(t2)
        self.assertEqual(self.pedido.estado, Pedido.Estado.TERMINADO)
        self.assertEqual(self.pedido.fecha_terminado, self.hoy)

        self.toggle(t2)  # se quita una ✓
        self.assertEqual(self.pedido.estado, Pedido.Estado.EN_PROCESO)
        self.assertIsNone(self.pedido.fecha_terminado)

    def test_terminado_a_mano_guarda_fecha(self):
        self.client.post(reverse("pedidos:cambiar_estado", args=[self.pedido.pk]), {"estado": "TERMINADO"})
        self.pedido.refresh_from_db()
        self.assertEqual(self.pedido.estado, Pedido.Estado.TERMINADO)
        self.assertEqual(self.pedido.fecha_terminado, self.hoy)

    def test_entregado_desde_la_lista_pide_fecha_y_cantidad(self):
        respuesta = self.client.post(reverse("pedidos:cambiar_estado", args=[self.pedido.pk]), {"estado": "ENTREGADO"})
        self.assertRedirects(respuesta, reverse("pedidos:registrar_entrega", args=[self.pedido.pk]))
        self.pedido.refresh_from_db()
        self.assertEqual(self.pedido.estado, Pedido.Estado.EN_ESPERA)

    def test_entrega_parcial_y_completa(self):
        url = reverse("pedidos:registrar_entrega", args=[self.pedido.pk])
        datos = {"fecha": self.hoy.isoformat(), "paqueteria": "CLIENTE_RECOGE"}

        # Partida 1 completa (4 de 4) y partida 2 nada: entrega parcial
        self.client.post(url, {**datos, f"partida_{self.p1.pk}": 4, f"partida_{self.p2.pk}": 0})
        self.pedido.refresh_from_db()
        self.assertEqual(self.pedido.estado, Pedido.Estado.EN_PROCESO)
        self.assertTrue(self.pedido.entrega_parcial)
        self.assertEqual(self.pedido.cantidad_entregada, 4)
        self.assertIn(self.pedido, Pedido.objects.por_filtro("activos"))

        # No deja entregar más de lo que falta en la partida
        self.client.post(url, {**datos, f"partida_{self.p2.pk}": 7})
        self.pedido.refresh_from_db()
        self.assertEqual(self.pedido.cantidad_entregada, 4)

        self.client.post(url, {**datos, f"partida_{self.p2.pk}": 6})
        self.pedido.refresh_from_db()
        self.assertEqual(self.pedido.estado, Pedido.Estado.ENTREGADO)
        self.assertEqual(self.pedido.fecha_entrega, self.hoy)
        self.assertNotIn(self.pedido, Pedido.objects.por_filtro("activos"))

        # Quitar una entrega reabre el pedido
        entrega = self.pedido.entregas.last()
        self.client.post(reverse("pedidos:eliminar_entrega", args=[entrega.pk]))
        self.pedido.refresh_from_db()
        self.assertNotEqual(self.pedido.estado, Pedido.Estado.ENTREGADO)

    def test_las_tareas_no_cierran_un_entregado(self):
        self.pedido.establecer_estado(Pedido.Estado.ENTREGADO)
        t = self.tarea()
        self.toggle(t)
        self.assertEqual(self.pedido.estado, Pedido.Estado.ENTREGADO)

    # ----- DETENIDO -----
    def test_detenido_automatico_por_tarea_bloqueada(self):
        t = self.tarea(bloqueado_por="Base MT-2 · llega 12 nov")
        self.client.post(reverse("designaciones:toggle_hecho", args=[t.pk]))  # dispara la sincronización
        self.client.post(reverse("designaciones:toggle_hecho", args=[t.pk]))
        self.pedido.refresh_from_db()
        self.assertTrue(self.pedido.detenido)
        self.assertFalse(self.pedido.detenido_manual)
        self.assertEqual(self.pedido.detenido_por, "Base MT-2 · llega 12 nov")

        t.bloqueado_por = ""
        t.save()
        self.pedido.sincronizar_detenido()
        self.pedido.refresh_from_db()
        self.assertFalse(self.pedido.detenido)

    def test_lo_automatico_no_apaga_una_bandera_manual(self):
        self.pedido.detenido = True
        self.pedido.detenido_manual = True
        self.pedido.detenido_por = "Cliente pidió esperar"
        self.pedido.save()

        self.pedido.sincronizar_detenido()  # no hay tareas bloqueadas
        self.pedido.refresh_from_db()
        self.assertTrue(self.pedido.detenido)
        self.assertEqual(self.pedido.detenido_por, "Cliente pidió esperar")

    # ----- Estado por fecha -----
    def test_estado_por_fecha(self):
        casos = {-2: "ATRASADO", 0: "SALE HOY", 1: "URGENTE", 2: "URGENTE", 3: "EN TIEMPO"}
        for dias, texto in casos.items():
            self.pedido.fecha_salida = self.hoy + timedelta(days=dias)
            self.assertEqual(self.pedido.alerta_estado["texto"], texto, dias)
            self.assertEqual(self.pedido.dias_restantes, dias)
        self.assertNotEqual(
            Pedido(fecha_salida=self.hoy, estado="EN_ESPERA").alerta_estado["clase"],
            Pedido(fecha_salida=self.hoy + timedelta(days=1), estado="EN_ESPERA").alerta_estado["clase"],
        )
        self.pedido.estado = Pedido.Estado.TERMINADO
        self.assertIsNone(self.pedido.dias_restantes)

    # ----- Avance -----
    def test_avance_por_partida_y_pedido(self):
        self.tarea(self.p1, minutos=30, hecho=True)
        self.tarea(self.p1, minutos=30, hecho=False)
        self.tarea(self.p2, minutos=40, hecho=False)
        self.tarea(None, minutos=10, hecho=False)  # Empaquetar: todo el pedido

        filas = {f["partida"].pk: f["pct"] for f in self.pedido.avance_partidas()}
        self.assertEqual(filas, {self.p1.pk: 50, self.p2.pk: 0})

        pedido = Pedido.objects.con_minutos().get(pk=self.pedido.pk)
        self.assertEqual((pedido.min_total, pedido.min_restante, pedido.pct_avance), (110, 80, 27))

    def test_ruta_carga_por_partida_y_empaquetar_una_vez(self):
        """La vista previa del motor (una llamada por partida) se guarda con un solo Empaquetar."""
        paso = lambda n: {"orden": n, "madre": "Cortar", "detallada": "Cortar varilla", "maquina": ""}  # noqa: E731
        self.client.post(
            reverse("designaciones:cargar_ruta"),
            json.dumps({
                "pedido_id": self.pedido.pk,
                "partidas": [
                    {"partida_id": self.p1.pk, "pasos": [paso(n) for n in range(1, 6)]},
                    {"partida_id": self.p2.pk, "pasos": [paso(n) for n in range(1, 6)]},
                ],
                "empaquetar": {"madre": "Empaquetar", "detallada": "Empaquetar pedido chico", "maquina": ""},
            }),
            content_type="application/json",
        )
        tareas = ItemDesignacion.objects.filter(pedido=self.pedido)
        self.assertEqual(tareas.filter(operacion_madre__nombre="Empaquetar").count(), 1)
        self.assertEqual(tareas.filter(partida=self.p1).count(), 5)
        self.assertEqual(tareas.filter(partida=self.p2).count(), 5)


class CorreccionesFichaPedidoTests(PruebaConSesion):

    def setUp(self):
        super().setUp()
        self.hoy = timezone.localdate()

        self.operario = Operario.objects.create(
            nombre="Operario de prueba"
        )

        self.madre = OperacionMadre.objects.create(
            nombre="Corte"
        )

        self.detallada = OperacionDetallada.objects.create(
            madre=self.madre,
            nombre="Cortar varilla",
        )

        self.dia = DesignacionDia.objects.create(
            fecha=self.hoy
        )

        self.pedido = Pedido.objects.create(
            numero="SAE-TEST-01",
            fecha_salida=self.hoy + timedelta(days=5),
        )

        self.partida = PartidaPedido.objects.create(
            pedido=self.pedido,
            cantidad=10,
            descripcion="REBO 400",
        )

        self.pedido.actualizar_resumen()

        self.tarea = ItemDesignacion.objects.create(
            designacion=self.dia,
            quien=self.operario,
            pedido=self.pedido,
            partida=self.partida,
            paso=1,
            operacion_madre=self.madre,
            operacion_detallada=self.detallada,
            cantidad=10,
            minutos=30,
            hecho=True,
        )

    def datos_partida(self, **extra):
        datos = {
            "partidas-TOTAL_FORMS": "1",
            "partidas-INITIAL_FORMS": "1",
            "partidas-MIN_NUM_FORMS": "1",
            "partidas-MAX_NUM_FORMS": "1000",
            "partidas-0-id": str(self.partida.pk),
            "partidas-0-cantidad": str(self.partida.cantidad),
            "partidas-0-descripcion": self.partida.descripcion,
        }

        datos.update(extra)
        return datos

    def test_numero_sae_bloqueado_al_editar(self):
        form = PedidoForm(instance=self.pedido)
        self.assertTrue(form.fields["numero"].disabled)

    def test_no_permite_eliminar_partida_con_tarea_completada(self):
        datos = self.datos_partida(
            **{"partidas-0-DELETE": "on"}
        )

        formset = PartidaFormSet(
            data=datos,
            instance=self.pedido,
            prefix="partidas",
        )

        self.assertFalse(formset.is_valid())
        self.assertIn(
            "no se pueden eliminar",
            str(formset.non_form_errors()).lower(),
        )

    def test_permite_cambiar_cantidad_de_partida_con_avance(self):
        datos = self.datos_partida(
            **{"partidas-0-cantidad": "12"}
        )

        formset = PartidaFormSet(
            data=datos,
            instance=self.pedido,
            prefix="partidas",
        )

        self.assertTrue(formset.is_valid(), formset.errors)
        self.assertTrue(formset.forms[0].tiene_avance)

    def test_ficha_muestra_tareas_de_designacion_solo_consulta(self):
        respuesta = self.client.get(
            reverse("pedidos:detalle", args=[self.pedido.pk])
        )

        self.assertEqual(respuesta.status_code, 200)
        self.assertContains(respuesta, "Tareas en Designación")
        self.assertContains(respuesta, "Cortar varilla")
        self.assertContains(respuesta, "Completada")

class PedidoFichaPaginaTests(PruebaConSesion):

    def crear_pedido(self, numero):
        pedido = Pedido.objects.create(
            numero=numero,
            fecha_salida=timezone.localdate() + timedelta(days=3),
            notas="Cliente solicita entrega prioritaria.",
        )

        PartidaPedido.objects.create(
            pedido=pedido,
            cantidad=4,
            descripcion="REBO 400",
        )

        PartidaPedido.objects.create(
            pedido=pedido,
            cantidad=6,
            descripcion="SCN-90 inox",
        )

        pedido.actualizar_resumen()
        return pedido

    def test_ficha_muestra_distribucion_de_dos_columnas(self):
        pedido = self.crear_pedido("FICHA-01")

        respuesta = self.client.get(
            reverse("pedidos:detalle", args=[pedido.pk])
        )

        self.assertEqual(respuesta.status_code, 200)

        for texto in (
            "pedido-ficha-grid",
            "Partidas",
            "Tareas en Designación",
            "Seguimiento",
            "Entregas",
            "Notas y fotos",
            "Bitácora",
            "REBO 400",
            "SCN-90 inox",
        ):
            self.assertContains(respuesta, texto)

    def test_listado_abre_la_ficha_solo_desde_el_numero(self):
        pedido = self.crear_pedido("FICHA-02")

        respuesta = self.client.get(reverse("pedidos:lista"))

        self.assertEqual(respuesta.status_code, 200)
        self.assertContains(
            respuesta,
            f'<a href="{reverse("pedidos:detalle", args=[pedido.pk])}" class="fw-bold text-primary">#FICHA-02</a>',
            html=True,
        )
        self.assertNotContains(respuesta, "data-pedido-url")

class RegistrarPedidoTests(PruebaConSesion):
    """A10 + S3 (09-dic): cursor en Número, salida sugerida, Tab sin «Quitar partida» y «Guardar y cargar ruta»."""

    def datos(self, **extra):
        hoy = timezone.localdate()
        return {
            "numero": "5300", "fecha_captura": hoy.isoformat(),
            "fecha_salida": (hoy + timedelta(days=7)).isoformat(), "estado": Pedido.Estado.EN_ESPERA,
            "partidas-TOTAL_FORMS": "1", "partidas-INITIAL_FORMS": "0",
            "partidas-MIN_NUM_FORMS": "1", "partidas-MAX_NUM_FORMS": "1000",
            "partidas-0-cantidad": "4", "partidas-0-descripcion": "REBO 400", **extra,
        }

    def test_formulario_listo_para_capturar(self):
        hoy = timezone.localdate()
        Pedido.objects.create(numero="5299", fecha_captura=hoy - timedelta(days=30), fecha_salida=hoy - timedelta(days=16))
        pagina = self.client.get(reverse("pedidos:crear"))
        form = pagina.context["form"]
        self.assertIn("autofocus", form.fields["numero"].widget.attrs)
        sugerida = form.initial["fecha_salida"]  # lo que tardó el último pedido: 14 días, en día hábil
        self.assertGreaterEqual(sugerida, hoy + timedelta(days=14))
        self.assertLess(sugerida.weekday(), 5)
        self.assertContains(pagina, "sugerida · cámbiala si hace falta")
        self.assertContains(pagina, 'tabindex="-1"')
        self.assertNotContains(pagina, "Guardar y cargar ruta")  # sin permiso de cargar rutas

    def test_guardar_y_cargar_ruta(self):
        self.usuario.user_permissions.add(Permission.objects.get(codename="editar_designacion"))
        self.assertContains(self.client.get(reverse("pedidos:crear")), "Guardar y cargar ruta")
        respuesta = self.client.post(reverse("pedidos:crear"), self.datos(despues="ruta"))
        pedido = Pedido.objects.get(numero="5300")
        self.assertRedirects(respuesta, f"{reverse('designaciones:hoy')}?ruta={pedido.pk}", fetch_redirect_response=False)
        # Guardar normal sigue regresando a Pedidos
        respuesta = self.client.post(reverse("pedidos:crear"), self.datos(numero="5301"))
        self.assertRedirects(respuesta, reverse("pedidos:lista"), fetch_redirect_response=False)
