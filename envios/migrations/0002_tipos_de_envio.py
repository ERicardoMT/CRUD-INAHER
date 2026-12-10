# Envíos foráneos / locales por separado (10-dic).
# Nadie pierde nada: quien ya tenía «Puede enviar» (propio o por su grupo) recibe los dos tipos.
from django.contrib.auth.management import create_permissions
from django.db import migrations

TIPOS = ["enviar_foraneo", "enviar_local"]


def dar_los_dos(apps, schema_editor):
    config = apps.get_app_config("envios")
    config.models_module = True  # en migraciones no lo trae y create_permissions no haría nada
    create_permissions(config, verbosity=0, apps=apps)
    config.models_module = None
    Permission = apps.get_model("auth", "Permission")
    User = apps.get_model("auth", "User")
    Group = apps.get_model("auth", "Group")
    tipos = list(Permission.objects.filter(content_type__app_label="envios", codename__in=TIPOS))
    if not tipos:
        return
    for user in User.objects.filter(user_permissions__content_type__app_label="envios",
                                    user_permissions__codename="puede_enviar").distinct():
        user.user_permissions.add(*tipos)
    for grupo in Group.objects.filter(permissions__content_type__app_label="envios",
                                      permissions__codename="puede_enviar").distinct():
        grupo.permissions.add(*tipos)


class Migration(migrations.Migration):

    dependencies = [
        ("envios", "0001_initial"),
        ("auth", "0012_alter_user_first_name_max_length"),
        ("contenttypes", "0002_remove_content_type_name"),
    ]

    operations = [
        migrations.AlterModelOptions(
            name="envio",
            options={
                "ordering": ["-creado_en", "-id"],
                "permissions": [
                    ("puede_enviar", "Puede enviar"),
                    ("enviar_foraneo", "Hace envíos foráneos"),
                    ("enviar_local", "Hace envíos locales"),
                ],
                "verbose_name": "Envío",
                "verbose_name_plural": "Envíos",
            },
        ),
        migrations.RunPython(dar_los_dos, migrations.RunPython.noop),
    ]
