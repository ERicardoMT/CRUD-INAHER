"""
Borrados: eliminar un pedido lo saca de todos lados (Pedidos, Designación, Eficiencia, Archivo, Envíos)
y guarda una copia completa para restaurarlo o borrarlo para siempre.
Lo mismo con las tareas que se borran de Designación (Borrar tareas, Eliminar ruta, A2 09-dic).
"""
from django.contrib.admin.utils import NestedObjects
from django.core import serializers
from django.db import router, transaction
from django.db.models import FileField

from designaciones.models import ItemDesignacion
from designaciones.reglas import jornada_activa
from pedidos.models import Pedido

from .models import PedidoBorrado


def _en_orden(modelos):
    """Padres antes que hijos: así se regresan sin romper ninguna llave."""
    pendientes, orden = list(modelos), []
    while pendientes:
        libre = next(
            (m for m in pendientes
             if not {f.related_model for f in m._meta.concrete_fields if f.is_relation} & (set(pendientes) - {m})),
            pendientes[0],
        )
        orden.append(libre)
        pendientes.remove(libre)
    return orden


def _juntar(*grupos):
    """Los objetos y todo lo que se borra con ellos, padres primero."""
    juntar = NestedObjects(using=router.db_for_write(Pedido))
    for grupo in grupos:
        if grupo:
            juntar.collect(grupo)
    return [o for modelo in _en_orden(juntar.data) for o in sorted(juntar.data[modelo], key=lambda o: o.pk)]


def _con_avance(tareas):
    return any(t.hecho or t.piezas_hechas > t.piezas_base for t in tareas)


@transaction.atomic
def mandar_a_borrados(pedido, quien):
    # Sus tareas van aparte: el pedido solo se les quita (SET_NULL)
    tareas = list(pedido.items_designacion.all())
    borrado = PedidoBorrado.objects.create(
        numero=pedido.numero,
        cliente=str(pedido.cliente or "")[:150],
        descripcion=(pedido.descripcion or "")[:255],
        tareas=len(tareas),
        con_avance=_con_avance(tareas),
        borrado_por=(quien or "Sin nombre")[:150],
        datos=serializers.serialize("json", _juntar([pedido], tareas)),
    )
    pedido.items_designacion.all().delete()
    pedido.delete()
    return borrado


@transaction.atomic
def mandar_tareas_a_borrados(tareas, quien):
    """Borrar tareas de Designación: salen al momento y aquí queda la copia. Regresa el registro o None."""
    tareas = list(tareas.select_related("pedido__cliente", "operacion_detallada"))
    if not tareas:
        return None
    pedidos = list({t.pedido_id: t.pedido for t in tareas if t.pedido_id}.values())
    numeros = [p.numero for p in pedidos] + (["STOCK"] if any(not t.pedido_id for t in tareas) else [])
    borrado = PedidoBorrado.objects.create(
        tipo=PedidoBorrado.Tipo.TAREAS,
        numero=", ".join(numeros)[:30],
        cliente=", ".join(dict.fromkeys(str(p.cliente) for p in pedidos if p.cliente_id))[:150],
        descripcion=" · ".join(dict.fromkeys(t.operacion_detallada.nombre for t in tareas))[:255],
        tareas=len(tareas),
        con_avance=_con_avance(tareas),
        borrado_por=(quien or "Sin nombre")[:150],
        datos=serializers.serialize("json", _juntar(tareas)),
    )
    ItemDesignacion.objects.filter(pk__in=[t.pk for t in tareas]).delete()
    return borrado


def _soltar_faltantes(objeto):
    """Si algo que usaba ya no existe (cliente, persona, máquina…), se queda vacío; si es obligatorio, no se puede."""
    for campo in objeto._meta.concrete_fields:
        valor = getattr(objeto, campo.attname) if campo.is_relation else None
        if valor is None or campo.related_model._base_manager.filter(pk=valor).exists():
            continue
        if not campo.null:
            raise ValueError(
                f"Ya no existe {campo.related_model._meta.verbose_name} que usaba "
                f"({objeto._meta.verbose_name}). Vuelve a darlo de alta o bórralo para siempre."
            )
        setattr(objeto, campo.attname, None)


def _a_su_lugar(tarea, jornada):
    """La tarea viva regresa a la jornada abierta (aunque ya se haya dado Nuevo día), con su pedido."""
    if tarea.pedido_id and not Pedido.objects.filter(pk=tarea.pedido_id).exists():
        raise ValueError("Su pedido ya no existe: restáuralo primero en Borrados.")
    if not tarea.fecha_cierre and not tarea.cerrada_al_archivar:
        tarea.designacion = jornada


@transaction.atomic
def restaurar(borrado):
    """
    Regresa todo tal como estaba. Regresa la lista de pedidos que tocó (para recalcular su estatus).
    El pedido no se regresa si ya hay otro con su número; las tareas, si su pedido ya no existe.
    """
    if not borrado.es_de_tareas and Pedido.objects.filter(numero=borrado.numero).exists():
        raise ValueError(f"Ya hay otro pedido #{borrado.numero}: cambia su número antes de restaurar este.")
    jornada = jornada_activa() if borrado.es_de_tareas else None
    pedidos = set()
    for obj in serializers.deserialize("json", borrado.datos):
        if jornada and isinstance(obj.object, ItemDesignacion):
            _a_su_lugar(obj.object, jornada)
        _soltar_faltantes(obj.object)
        obj.save()
        pedidos.add(obj.object.pk if isinstance(obj.object, Pedido) else getattr(obj.object, "pedido_id", None))
    borrado.delete()
    return list(Pedido.objects.filter(pk__in=pedidos - {None}))


def borrar_para_siempre(borrado):
    """Ya no se puede regresar: también se borran sus fotos y archivos."""
    archivos = [
        getattr(obj.object, campo.name)
        for obj in serializers.deserialize("json", borrado.datos)
        for campo in obj.object._meta.concrete_fields if isinstance(campo, FileField)
    ]
    borrado.delete()
    transaction.on_commit(lambda: [a.storage.delete(a.name) for a in archivos if a])
