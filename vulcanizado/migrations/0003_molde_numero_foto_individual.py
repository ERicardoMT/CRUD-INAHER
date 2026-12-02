"""
Control 02-dic, 24b: el «#» reconoce a cada molde al volver a importar el Excel, el modelo ya
se puede repetir (juego viejo y nuevo) y se agrega la «Foto del molde individual».
Los moldes que ya existen reciben su número en el orden en que se dieron de alta.
"""
import django.core.validators
from django.db import migrations, models

import pedidos.models


def numerar(apps, schema_editor):
    Molde = apps.get_model("vulcanizado", "Molde")
    for numero, molde in enumerate(Molde.objects.order_by("pk"), start=1):
        molde.numero = numero
        molde.save(update_fields=["numero"])


class Migration(migrations.Migration):

    dependencies = [
        ("vulcanizado", "0002_molde_mis_notas"),
    ]

    operations = [
        migrations.AlterField(
            model_name="molde",
            name="modelo",
            field=models.CharField(max_length=60, verbose_name="Modelo"),
        ),
        migrations.AddField(
            model_name="molde",
            name="numero",
            field=models.PositiveIntegerField(blank=True, null=True, unique=True, verbose_name="Número de molde (#)"),
        ),
        migrations.AddField(
            model_name="molde",
            name="foto_individual",
            field=models.ImageField(
                blank=True, upload_to="vulcanizado/moldes/", verbose_name="Foto del molde individual",
                validators=[django.core.validators.FileExtensionValidator(["jpg", "jpeg", "png", "webp"]),
                            pedidos.models.max_5mb],
            ),
        ),
        migrations.RunPython(numerar, migrations.RunPython.noop),
    ]
