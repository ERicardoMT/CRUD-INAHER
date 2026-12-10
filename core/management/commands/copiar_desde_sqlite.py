"""
Pasa los datos de la base SQLite de antes a MySQL (10-dic-2026). Se usa una sola vez, en la base MySQL nueva:

    python manage.py migrate
    python manage.py copiar_desde_sqlite db.sqlite3 --si

No toca el archivo SQLite: trabaja sobre una copia temporal, le aplica las migraciones que le falten
y de ahí copia todo. Lo que ya hubiera en MySQL se borra antes de copiar.
"""
import shutil
import tempfile
from pathlib import Path

from django.apps import apps
from django.core.management import BaseCommand, CommandError, call_command
from django.db import DEFAULT_DB_ALIAS, connections

ORIGEN = "sqlite_origen"
# Se recrean solos en MySQL con «migrate»; los grupos y usuarios los encuentran por nombre
EXCLUIR = ["contenttypes", "auth.permission", "sessions", "admin.logentry"]


class Command(BaseCommand):
    help = "Copia todos los datos de una base SQLite a MySQL (borra lo que haya en MySQL)."

    def add_arguments(self, parser):
        parser.add_argument("ruta", help="La base SQLite de antes, p. ej. db.sqlite3")
        parser.add_argument("--si", action="store_true", help="Confirma que se borra lo que haya en MySQL.")

    def handle(self, *args, ruta, si, **opciones):
        original = Path(ruta)
        if not original.is_file():
            raise CommandError(f"No existe {original}.")
        if connections[DEFAULT_DB_ALIAS].vendor != "mysql":
            raise CommandError("La base principal no es MySQL: revisa .env y config/settings.py.")
        if not si:
            raise CommandError("Esto BORRA lo que haya en MySQL y copia lo de SQLite. Repite con --si.")

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as carpeta:
            copia = Path(carpeta) / "origen.sqlite3"
            shutil.copy2(original, copia)
            self._registrar_origen(copia)
            try:
                self.stdout.write("1/4 · Poniendo al día la copia de SQLite (migraciones)…")
                call_command("migrate", database=ORIGEN, interactive=False, verbosity=0)

                self.stdout.write("2/4 · Leyendo los datos…")
                datos = Path(carpeta) / "datos.json"
                with open(datos, "w", encoding="utf-8") as salida:  # en Windows «output=» usa cp1252 y truena con «→»
                    call_command("dumpdata", database=ORIGEN, natural_foreign=True, natural_primary=True,
                                 exclude=EXCLUIR, stdout=salida, verbosity=0)

                self.stdout.write("3/4 · Vaciando MySQL…")
                call_command("flush", interactive=False, verbosity=0)

                self.stdout.write("4/4 · Copiando a MySQL…")
                call_command("loaddata", str(datos), verbosity=0)
                self._comparar()
            finally:
                connections[ORIGEN].close()  # en Windows el archivo no se puede borrar si sigue abierto
        self.stdout.write(self.style.SUCCESS("Listo: los datos ya están en MySQL. El archivo SQLite quedó sin cambios."))

    def _registrar_origen(self, archivo):
        """Una conexión extra solo mientras corre el comando (no queda en settings)."""
        configurada = connections.configure_settings({
            DEFAULT_DB_ALIAS: dict(connections.settings[DEFAULT_DB_ALIAS]),
            ORIGEN: {"ENGINE": "django.db.backends.sqlite3", "NAME": str(archivo)},
        })
        connections.settings[ORIGEN] = configurada[ORIGEN]

    def _comparar(self):
        """Mismo número de registros en las dos bases, tabla por tabla."""
        distintos = []
        for modelo in apps.get_models():
            etiqueta = modelo._meta.label_lower
            if any(etiqueta == e or etiqueta.startswith(e + ".") for e in EXCLUIR):
                continue
            antes = modelo._base_manager.using(ORIGEN).count()
            ahora = modelo._base_manager.using(DEFAULT_DB_ALIAS).count()
            if antes != ahora:
                distintos.append(f"{etiqueta}: SQLite {antes} · MySQL {ahora}")
        if distintos:
            raise CommandError("No cuadran los registros:\n" + "\n".join(distintos))
        self.stdout.write("   Cuadran todas las tablas.")
