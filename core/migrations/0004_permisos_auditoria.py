from django.contrib.auth.management import create_permissions
from django.db import migrations

# Los permisos nuevos de core.permisos (auditoría 10-dic) para los grupos que ya existen.
# Es la misma lista que core.usuarios.PERMISOS_ROL; aquí va fija porque una migración no debe
# depender del código actual.
NUEVOS = {
    "Administrador": [
        "pedidos.add_pedido", "pedidos.change_pedido", "pedidos.delete_pedido",
        "designaciones.change_operaciondetallada", "core.change_configuracion",
    ],
    "Captura": ["pedidos.add_pedido", "pedidos.change_pedido"],
}


def dar_permisos(apps, schema_editor):
    for etiqueta in ("core", "pedidos", "designaciones"):
        config = apps.get_app_config(etiqueta)
        config.models_module = True  # en migraciones no lo trae y create_permissions no haría nada
        create_permissions(config, verbosity=0, apps=apps)
        config.models_module = None
    Group = apps.get_model("auth", "Group")
    Permission = apps.get_model("auth", "Permission")
    for nombre, permisos in NUEVOS.items():
        for grupo in Group.objects.filter(name=nombre):
            for completo in permisos:
                app, codename = completo.split(".")
                permiso = Permission.objects.filter(content_type__app_label=app, codename=codename).first()
                if permiso:
                    grupo.permissions.add(permiso)


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0003_configuracion_estudio_desvio_pct_and_more"),
        ("pedidos", "0015_entregados_sin_detenido"),
        ("designaciones", "0019_contar_y_revisar_por_escalones"),
        ("auth", "0012_alter_user_first_name_max_length"),
        ("contenttypes", "0002_remove_content_type_name"),
    ]

    operations = [migrations.RunPython(dar_permisos, migrations.RunPython.noop)]
