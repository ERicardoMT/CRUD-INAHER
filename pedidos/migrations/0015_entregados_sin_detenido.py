"""A12 (09-dic): un pedido ENTREGADO ya salió; los que se quedaron con la bandera DETENIDO se limpian."""
from django.db import migrations


def quitar_detenido(apps, schema_editor):
    Pedido = apps.get_model("pedidos", "Pedido")
    Pedido.objects.filter(estado="ENTREGADO", detenido=True).update(
        detenido=False, detenido_manual=False, detenido_por="", detenido_fecha_esperada=None,
    )


class Migration(migrations.Migration):

    dependencies = [
        ("pedidos", "0014_alter_entrega_paqueteria"),
    ]

    operations = [
        migrations.RunPython(quitar_detenido, migrations.RunPython.noop),
    ]
