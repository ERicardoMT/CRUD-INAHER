from django.contrib.auth.management import create_permissions
from django.db import migrations


def dar_permiso(apps, schema_editor):
    """El grupo Administrador ve Borrados desde ya (sin esperar a que se abra Usuarios)."""
    config = apps.get_app_config("borrados")
    config.models_module = True  # en migraciones no lo trae y create_permissions no haría nada
    create_permissions(config, verbosity=0, apps=apps)
    config.models_module = None
    Group = apps.get_model("auth", "Group")
    Permission = apps.get_model("auth", "Permission")
    permiso = Permission.objects.filter(content_type__app_label="borrados", codename="administrar_borrados").first()
    if permiso:
        for grupo in Group.objects.filter(name="Administrador"):
            grupo.permissions.add(permiso)


class Migration(migrations.Migration):

    dependencies = [
        ("borrados", "0001_initial"),
        ("auth", "0012_alter_user_first_name_max_length"),
        ("contenttypes", "0002_remove_content_type_name"),
    ]

    operations = [migrations.RunPython(dar_permiso, migrations.RunPython.noop)]
