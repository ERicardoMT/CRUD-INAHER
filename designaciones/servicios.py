"""
Designación diaria: lo que cambia datos, sin request ni pantallas (auditoría 10-dic, arquitectura 1).
Las vistas leen la petición, llaman aquí y responden; Borrados, Mi lista y Editar ruta usan lo mismo
sin importar vistas. Las reglas de cálculo siguen en reglas.py.
"""
from django.db import transaction
from django.db.models import F
from django.utils import timezone

from borrados.servicios import mandar_tareas_a_borrados
from pedidos.models import Pedido

from . import reglas
from .models import MAQUINA_MANUAL, DesignacionDia, ItemDesignacion, Maquina, OperacionDetallada, OperacionMadre


def sincronizar_pedidos(*pedidos):
    """Tras cambiar tareas: Empaquetar al final, estatus por ✓/avance y bandera DETENIDO por tareas bloqueadas."""
    for pedido in {p for p in pedidos if p}:
        reglas.empaquetar_al_final(pedido)
        pedido.refresh_from_db()
        pedido.sincronizar_estatus()
        pedido.sincronizar_detenido()


def completar_tarea(tarea):
    """Lo que se llena solo al agregar: STOCK, paso, máquina sola."""
    tarea.es_stock = not tarea.pedido_id
    if tarea.es_stock:
        tarea.partida = None
        tarea.paso = 0
    else:
        siguiente = reglas.paso_siguiente(tarea.pedido_id, tarea.partida_id, sin=tarea.pk)
        if not tarea.paso or tarea.paso > siguiente:
            tarea.paso = siguiente  # sin huecos: a lo más, el paso que sigue (S11, 09-dic)
    if not tarea.maquina_id:
        if tarea.operacion_detallada.es_tarea_especial:
            tarea.maquina = Maquina.objects.filter(nombre=MAQUINA_MANUAL).first()
        else:
            tarea.maquina = tarea.operacion_madre.maquina_sola()


def quitar_tareas(tareas, quien):
    """
    Borrar tareas: salen de Designación y van a Borrados, de donde se restauran (A2, 09-dic).
    Regresa el registro de Borrados (None si no había nada) para poder deshacer.
    """
    pedidos = list(Pedido.objects.filter(pk__in=tareas.values("pedido")))
    borrado = mandar_tareas_a_borrados(tareas, quien)
    if borrado:
        sincronizar_pedidos(*pedidos)
    return borrado


# ---------------------------------------------------------------- Cargar ruta (regla 7)

def operacion_por_nombre(madre_nombre, detallada_nombre):
    madre, _ = OperacionMadre.objects.get_or_create(nombre=str(madre_nombre).strip()[:150])
    detallada, _ = OperacionDetallada.objects.get_or_create(madre=madre, nombre=str(detallada_nombre).strip()[:200])
    return madre, detallada


def crear_tareas_de_ruta(pedido, partidas, grupos, empaquetar):
    """
    Un paso = una tarea, sin persona y sin detalle. Un solo Empaquetar al final, con la cantidad total.
    El estatus del pedido no cambia. Regresa las tareas creadas.
    """
    maquinas = {m.nombre.lower(): m for m in Maquina.objects.filter(activa=True)}
    jornada = reglas.jornada_activa()
    creadas = []
    with transaction.atomic():
        ultimo = 0
        for grupo in grupos:
            partida = partidas[grupo["partida_id"]]
            for paso in grupo.get("pasos") or []:
                madre, detallada = operacion_por_nombre(paso.get("madre", ""), paso.get("detallada", ""))
                orden = int(paso.get("orden") or 0)
                ultimo = max(ultimo, orden)
                creadas.append(ItemDesignacion.objects.create(
                    designacion=jornada, pedido=pedido, partida=partida, paso=orden,
                    operacion_madre=madre, operacion_detallada=detallada,
                    maquina=maquinas.get(str(paso.get("maquina") or "").lower()),
                    cantidad=partida.cantidad,
                ))
        if empaquetar:
            madre, detallada = operacion_por_nombre(empaquetar.get("madre", ""), empaquetar.get("detallada", ""))
            creadas.append(ItemDesignacion.objects.create(
                designacion=jornada, pedido=pedido, partida=None, paso=ultimo + 1,
                operacion_madre=madre, operacion_detallada=detallada,
                maquina=maquinas.get(str(empaquetar.get("maquina") or "").lower()),
                cantidad=pedido.cantidad,
            ))
    sincronizar_pedidos(pedido)  # sigue EN ESPERA: no hay ✓ ni avance
    return creadas


# ---------------------------------------------------------------- Nuevo día (regla 9)

def _fecha_de(tarea):
    """La del día en que se palomeó o se capturó el avance, no la del botón."""
    momento = tarea.hecho_en or tarea.hechas_en
    return timezone.localtime(momento).date() if momento else tarea.designacion.fecha


def _quitar_copias_viejas(jornada):
    """
    Al reabrir una jornada ya cerrada (p. ej. una que se adelantó de más dando «Nuevo día» varias veces),
    sus tareas sin terminar son copias que ya pasaron a otra jornada: si revivieran, saldrían repetidas.
    Las que no tienen nada propio se borran; las que tienen Min real o avance se quedan archivadas en ese día.
    """
    copias = jornada.items.filter(hecho=False, fecha_cierre__isnull=True, cerrada_al_archivar=False)
    copias.filter(min_real__isnull=True, piezas_hechas__lte=F("piezas_base")).delete()
    copias.update(fecha_cierre=jornada.fecha)


def cerrar_dia():
    """
    Con ✓: se archivan y salen. Con avance y sin ✓: se archiva lo de hoy y la tarea se queda
    con lo que falta. Sin avance: se quedan igual. Regresa (fecha nueva, archivadas, con avance, sin avance).
    Las tareas solo pasan al día hábil siguiente a hoy: si la jornada abierta ya es ese día,
    se cierra en su lugar (se archivan ✓ y avances) sin adelantar la fecha.
    """
    reglas.acomodar_adelantadas()  # nada se queda fuera del pizarrón en jornadas adelantadas (A14 y S9)
    actual = reglas.jornada_activa()
    siguiente = reglas.siguiente_jornada(actual)
    tareas = list(reglas.tareas_activas(con_las_de_manana=True))
    archivadas = con_avance = sin_avance = 0

    with transaction.atomic():
        nuevo, creada = DesignacionDia.objects.get_or_create(fecha=siguiente)
        en_su_lugar = nuevo.pk == actual.pk
        if not creada and not en_su_lugar and nuevo.cerrada:
            _quitar_copias_viejas(nuevo)
        nuevo.cerrada = False
        nuevo.molde_1 = nuevo.molde_2 = ""  # también se vacían los 2 moldes
        nuevo.save()

        for t in tareas:
            if t.designacion_id == nuevo.pk and not en_su_lugar:
                continue
            if t.hecho:
                t.fecha_cierre, t.cierre = _fecha_de(t), ItemDesignacion.Cierre.CHECK
                t.save(update_fields=["fecha_cierre", "cierre"])
                archivadas += 1
                continue

            continuacion = ItemDesignacion.objects.get(pk=t.pk)
            continuacion.pk = None
            continuacion.designacion = nuevo
            continuacion.para_manana = False  # ya es mañana: regresa a la tabla
            continuacion.min_real, continuacion.min_real_por, continuacion.min_real_en = None, "", None

            if t.tiene_avance:
                # Mañana amanece con lo que falta: Min = min/pz × (Cant − Hechas)
                continuacion.piezas_base = t.piezas_hechas
                continuacion.save()
                # Lo de hoy se archiva: piezas hechas hoy y Min hechos hoy (el estándar de ese día)
                piezas_hoy, min_hoy = t.hechas_hoy, t.min_hechos_hoy
                t.fecha_cierre, t.cierre = _fecha_de(t), ItemDesignacion.Cierre.AVANCE
                t.min_exactos = t.operacion_detallada.minutos_exactos(piezas_hoy)  # lleva Hechas: min/pz × piezas
                t.cantidad = t.piezas_hechas = piezas_hoy
                t.piezas_base = 0
                t.minutos, t.min_restantes = min_hoy, 0
                t.hecho = True
                t.save(update_fields=["fecha_cierre", "cierre", "cantidad", "piezas_hechas",
                                      "piezas_base", "minutos", "min_exactos", "min_restantes", "hecho"])
                con_avance += 1
            else:
                if not en_su_lugar:
                    continuacion.save()  # igual: persona, máquina, detalle y cantidad
                sin_avance += 1

        DesignacionDia.objects.filter(cerrada=False).exclude(pk=nuevo.pk).update(cerrada=True)
        ItemDesignacion.objects.filter(reglas.Q_ACTIVA, para_manana=True).update(para_manana=False)  # cerrada en su lugar
    return siguiente, archivadas, con_avance, sin_avance
