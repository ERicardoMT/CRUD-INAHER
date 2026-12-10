"""
Carga de cada pantalla (10-dic-2026, preparación para cPanel).

Cada pantalla se abre con 5 pedidos y con 40. Si con 40 hace más consultas a MySQL que con 5,
consulta una vez por pedido (problema «N+1»): con cientos de pedidos se vuelve lenta y carga el servidor.
Se permite un margen pequeño porque algunas cuentan cosas por día o por persona, no por pedido.
"""
import re
from collections import Counter
from datetime import timedelta

from django.contrib.auth.models import User
from django.db import connection
from django.test import Client, TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from designaciones.models import DesignacionDia, ItemDesignacion, Maquina, OperacionDetallada, OperacionMadre, Operario
from envios.models import Envio
from pedidos.models import Cliente, Entrega, PartidaPedido, Pedido

from .test_permisos import VALORES, _rutas

# Pantallas que no se miden: salir, y las que mandan a otra (su destino ya se mide)
SIN_MEDIR = {"core:salir", "core:entrar"}
MARGEN = 3


def sembrar(desde, cuantos, dia, madre, detallada, maquina, operarios):
    """Pedidos con partidas, tareas de la jornada, envío y entrega, como en un día normal."""
    hoy = timezone.localdate()
    for n in range(desde, desde + cuantos):
        cliente = Cliente.objects.create(nombre=f"Cliente {n}")
        pedido = Pedido.objects.create(numero=str(7000 + n), cliente=cliente, fecha_salida=hoy - timedelta(days=n % 3),
                                       descripcion=f"Pedido {n}")
        for k in range(3):
            partida = PartidaPedido.objects.create(pedido=pedido, cantidad=4 + k, descripcion=f"IVH-{k} de 1/2 galv")
            ItemDesignacion.objects.create(
                designacion=dia, pedido=pedido, partida=partida, quien=operarios[(n + k) % len(operarios)], paso=k + 1,
                operacion_madre=madre, operacion_detallada=detallada, maquina=maquina, cantidad=4 + k,
                hecho=k == 0, hecho_en=timezone.now() if k == 0 else None,
            )
        pedido.actualizar_resumen()
        if n % 2:
            Envio.objects.create(pedido=pedido, tipo=Envio.Tipo.FORANEO if n % 4 == 1 else Envio.Tipo.LOCAL)
        else:
            Entrega.objects.create(pedido=pedido, cantidad=1, paqueteria="ESTAFETA", guia=f"G{n}")


class CargaPorPantallaTests(TestCase):

    @classmethod
    def setUpTestData(cls):
        cls.jefe = User.objects.create_superuser("jefe", "j@x.mx", "Clave-segura-123")
        cls.dia = DesignacionDia.objects.create(fecha=timezone.localdate())
        cls.madre = OperacionMadre.objects.create(nombre="Armar")
        cls.detallada = OperacionDetallada.objects.create(madre=cls.madre, nombre="Armar IVH")
        cls.maquina = Maquina.objects.create(nombre="Prensa 1")
        cls.operarios = [Operario.objects.create(nombre=f"Persona {i}") for i in range(4)]
        Operario.objects.filter(pk=cls.operarios[0].pk).update(usuario=cls.jefe)
        sembrar(0, 5, cls.dia, cls.madre, cls.detallada, cls.maquina, cls.operarios)
        cls.pk = Pedido.objects.order_by("pk").first().pk

    def consultas(self):
        """{url: (consultas, la que más se repite)} de cada pantalla que abre bien."""
        cliente = Client(raise_request_exception=False)
        cliente.force_login(self.jefe)
        cuenta = {}
        for nombre, patron in _rutas():
            if nombre in SIN_MEDIR:
                continue
            argumentos = {clave: self.pk if type(conv).__name__ == "IntConverter" else VALORES.get(clave, "x")
                          for clave, conv in patron.pattern.converters.items()}
            url = reverse(nombre, kwargs=argumentos)
            with CaptureQueriesContext(connection) as capturadas:
                r = cliente.get(url)
            if r.status_code == 200:
                # la misma consulta con otro número: ahí está el «una vez por pedido»
                formas = Counter(re.sub(r"\b\d+\b", "N", q["sql"]) for q in capturadas.captured_queries)
                cuenta[url] = (len(capturadas), formas.most_common(1)[0] if formas else ("", 0))
        return cuenta

    def test_ninguna_pantalla_consulta_una_vez_por_pedido(self):
        con_5 = self.consultas()
        sembrar(5, 35, self.dia, self.madre, self.detallada, self.maquina, self.operarios)
        con_40 = self.consultas()
        crecen = {url: (con_5[url][0], n, repetida) for url, (n, repetida) in con_40.items()
                  if url in con_5 and n > con_5[url][0] + MARGEN}
        reporte = "\n".join(f"  {url}: {a} → {b} consultas; se repite {veces}×: {sql[:300]}"
                            for url, (a, b, (sql, veces)) in sorted(crecen.items(), key=lambda x: -x[1][1]))
        self.assertFalse(crecen, f"Pantallas que consultan una vez por pedido (5 → 40 pedidos):\n{reporte}")
        self.assertGreater(len(con_40), 40)  # sí se midieron las pantallas
