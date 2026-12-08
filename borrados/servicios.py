"""
Borrados: eliminar un pedido lo saca de todos lados (Pedidos, Designación, Eficiencia, Archivo, Envíos)
y guarda una copia completa para restaurarlo o borrarlo para siempre.
"""
from django.contrib.admin.utils import NestedObjects
from django.core import serializers
from django.db import router, transaction
from django.db.models import FileField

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


def _todo_lo_de(pedido):
    """El pedido y todo lo que se borra con él. Sus tareas van aparte: el pedido solo se les quita (SET_NULL)."""
    juntar = NestedObjects(using=router.db_for_write(Pedido))
    juntar.collect([pedido])
    tareas = list(pedido.items_designacion.all())
    if tareas:
        juntar.collect(tareas)
    objetos = [o for modelo in _en_orden(juntar.data) for o in sorted(juntar.data[modelo], key=lambda o: o.pk)]
    return objetos, tareas


@transaction.atomic
def mandar_a_borrados(pedido, quien):
    objetos, tareas = _todo_lo_de(pedido)
    borrado = PedidoBorrado.objects.create(
        numero=pedido.numero,
        cliente=str(pedido.cliente or "")[:150],
        descripcion=(pedido.descripcion or "")[:255],
        tareas=len(tareas),
        con_avance=any(t.hecho or t.piezas_hechas > t.piezas_base for t in tareas),
        borrado_por=(quien or "Sin nombre")[:150],
        datos=serializers.serialize("json", objetos),
    )
    pedido.items_designacion.all().delete()
    pedido.delete()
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


@transaction.atomic
def restaurar(borrado):
    """Regresa el pedido y todo lo suyo tal como estaba. Regresa el pedido."""
    if Pedido.objects.filter(numero=borrado.numero).exists():
        raise ValueError(f"Ya hay otro pedido #{borrado.numero}: cambia su número antes de restaurar este.")
    for obj in serializers.deserialize("json", borrado.datos):
        _soltar_faltantes(obj.object)
        obj.save()
    borrado.delete()
    return Pedido.objects.get(numero=borrado.numero)


def borrar_para_siempre(borrado):
    """Ya no se puede regresar: también se borran sus fotos y archivos."""
    archivos = [
        getattr(obj.object, campo.name)
        for obj in serializers.deserialize("json", borrado.datos)
        for campo in obj.object._meta.concrete_fields if isinstance(campo, FileField)
    ]
    borrado.delete()
    transaction.on_commit(lambda: [a.storage.delete(a.name) for a in archivos if a])
