from django.db import migrations, transaction

# Una sola vez (auditoría 10-dic): las jornadas «adelantadas» de cuando Nuevo día se daba varias veces.
# Antes esto corría cada vez que se abría Designación; ahora la pantalla solo lee y Nuevo día lo sigue
# haciendo (designaciones.reglas.acomodar_adelantadas). Es una copia fija de esa regla con los modelos de
# la migración, porque una migración no debe depender del código que cambie después.


def _misma_tarea(t):
    """Las copias que deja Nuevo día de una misma tarea comparten esto."""
    return (t.pedido_id, t.partida_id, t.paso, t.operacion_detallada_id, t.descripcion_manual)


def acomodar(apps, schema_editor):
    DesignacionDia = apps.get_model("designaciones", "DesignacionDia")
    ItemDesignacion = apps.get_model("designaciones", "ItemDesignacion")
    abierta = DesignacionDia.objects.filter(cerrada=False).order_by("-fecha").first()
    if not abierta:
        return
    futuras = DesignacionDia.objects.filter(cerrada=True, fecha__gt=abierta.fecha)
    if not futuras.exists():
        return
    pendientes = (ItemDesignacion.objects.filter(designacion__in=futuras, hecho=False, fecha_cierre__isnull=True,
                                                 cerrada_al_archivar=False)
                  .select_related("designacion").order_by("-designacion__fecha", "-pk"))
    vivas = {_misma_tarea(t) for t in ItemDesignacion.objects.filter(
        designacion__cerrada=False, fecha_cierre__isnull=True, cerrada_al_archivar=False)}
    with transaction.atomic():
        for t in pendientes:
            if _misma_tarea(t) not in vivas:  # la copia más nueva sigue en el pizarrón
                vivas.add(_misma_tarea(t))
                t.designacion = abierta
                t.save(update_fields=["designacion"])
            elif t.min_real is None and t.piezas_hechas <= t.piezas_base:  # copia sin nada propio
                t.delete()
            else:  # copia con Min real o avance: se archiva en su día
                t.fecha_cierre = t.designacion.fecha
                t.save(update_fields=["fecha_cierre"])
        futuras.filter(items__isnull=True).delete()


class Migration(migrations.Migration):

    dependencies = [
        ("designaciones", "0019_contar_y_revisar_por_escalones"),
    ]

    operations = [migrations.RunPython(acomodar, migrations.RunPython.noop)]
