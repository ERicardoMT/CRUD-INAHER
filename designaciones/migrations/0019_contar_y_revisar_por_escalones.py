"""
C34 (09-dic): «Contar y revisar productos de compra y venta» va por la cantidad del pedido, como la hoja
(Config S32 a T36), no con 3 min fijos: hasta 999 pz, 3 min · hasta 5,000, 6 · hasta 10,000, 10 · más, 15.
Se quita su tiempo fijo (manda sobre los escalones) y sus tareas activas toman los minutos nuevos.
"""
from decimal import ROUND_HALF_UP, Decimal

from django.db import migrations

NOMBRES = ("Contar y revisar productos de compra y venta", "Contar y revisar producto de compra")
CORTES = [(999, "3"), (5000, "6"), (10000, "10"), (None, "15")]


def por_escalones(apps, schema_editor):
    Detallada = apps.get_model("designaciones", "OperacionDetallada")
    TiempoFijo = apps.get_model("designaciones", "TiempoFijo")
    Escalon = apps.get_model("designaciones", "Escalon")
    Item = apps.get_model("designaciones", "ItemDesignacion")

    for nombre in NOMBRES:
        for operacion in Detallada.objects.filter(nombre__iexact=nombre):
            TiempoFijo.objects.filter(operacion=operacion).delete()
            Escalon.objects.filter(operacion=operacion).delete()
            Escalon.objects.bulk_create(
                Escalon(operacion=operacion, hasta=hasta, minutos=Decimal(m)) for hasta, m in CORTES
            )
            activas = Item.objects.filter(
                operacion_detallada=operacion, designacion__cerrada=False,
                fecha_cierre__isnull=True, cerrada_al_archivar=False,
            )
            for tarea in activas:
                exactos = next(Decimal(m) for hasta, m in CORTES if hasta is None or tarea.cantidad <= hasta)
                tarea.min_exactos = exactos
                tarea.minutos = int(exactos.quantize(Decimal("1"), rounding=ROUND_HALF_UP))
                tarea.min_restantes = 0 if tarea.hecho else tarea.minutos  # por pedido: solo ✓
                tarea.save(update_fields=["min_exactos", "minutos", "min_restantes"])


class Migration(migrations.Migration):

    dependencies = [
        ("designaciones", "0018_pasar_a_manana_y_min_exactos"),
    ]

    operations = [
        migrations.RunPython(por_escalones, migrations.RunPython.noop),
    ]
