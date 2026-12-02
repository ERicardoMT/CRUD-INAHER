"""
Control 02-dic, corrección 26: máquinas posibles por operación madre, leídas de Catálogos.

Da de alta «Esmeril de banco» y carga las máquinas posibles de las 4 operaciones madre que
llegaban vacías a «Cargar ruta» (tomadas de Config de la hoja; la primera es la preferida).
"""
from django.db import migrations, models

MAQUINAS_POSIBLES = {
    "Barrenar base": "Taladro fresador / Taladro de banco (alta velocidad) / Fresadora / Torno convencional",
    "Barrenar rótula": "Torno convencional / Taladro fresador",
    "Pulir charola inox": "Esmeril de banco / Torno convencional",
    "Barrenar base maquinada": "Torno convencional / Fresadora / Taladro fresador",
}


def cargar(apps, schema_editor):
    Maquina = apps.get_model("designaciones", "Maquina")
    OperacionMadre = apps.get_model("designaciones", "OperacionMadre")
    madres = OperacionMadre.objects.filter(nombre__in=MAQUINAS_POSIBLES)
    if not madres.exists():  # base nueva o de pruebas: el catálogo todavía no se carga
        return
    Maquina.objects.get_or_create(nombre="Esmeril de banco", defaults={"tipo": "Esmeril"})
    for madre in madres:
        madre.tipo_maquina = MAQUINAS_POSIBLES[madre.nombre]
        madre.save(update_fields=["tipo_maquina"])


class Migration(migrations.Migration):

    dependencies = [
        ("designaciones", "0016_operario_usuario"),
    ]

    operations = [
        migrations.AlterField(
            model_name="operacionmadre",
            name="tipo_maquina",
            field=models.CharField(blank=True, max_length=300, verbose_name="Máquinas posibles (en orden)"),
        ),
        migrations.RunPython(cargar, migrations.RunPython.noop),
    ]
