"""
Respaldo de la base MySQL y de las fotos (auditoría 10-dic, 2): python manage.py respaldar

- inaher-AAAAMMDD-HHMM.sql.gz: la base completa (mysqldump, en una sola transacción: no detiene el sistema).
- inaher-AAAAMMDD-HHMM-fotos.zip: la carpeta media (adjuntos, acuses, envíos, vulcanizado).
- Borra los respaldos de más de RESPALDOS_DIAS días (30 si no se dice).

La carpeta es RESPALDOS_DIR del .env (mejor una que se sincronice fuera de la laptop, p. ej. OneDrive);
si no hay, «respaldos/» dentro del proyecto (no se sube a git). Para que corra solo cada día,
ver «Respaldos» en el README (Programador de tareas con scripts/respaldar.ps1).

Restaurar: crear la base vacía y luego
    gzip -dc inaher-….sql.gz | mysql -u root -p inaher
"""
import gzip
import os
import shutil
import subprocess
import zipfile
from datetime import timedelta
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import connection
from django.utils import timezone

PREFIJO = "inaher-"
MYSQLDUMP_WINDOWS = Path("C:/Program Files/MySQL/MySQL Server 8.0/bin/mysqldump.exe")


def _mysqldump():
    encontrado = os.environ.get("MYSQLDUMP") or shutil.which("mysqldump")
    if encontrado:
        return encontrado
    if MYSQLDUMP_WINDOWS.exists():
        return str(MYSQLDUMP_WINDOWS)
    raise CommandError("No encontré mysqldump. Pon su ruta en .env como MYSQLDUMP=…/mysqldump.exe")


class Command(BaseCommand):
    help = "Respalda la base MySQL (.sql.gz) y las fotos (.zip), y borra los respaldos viejos."

    def add_arguments(self, parser):
        parser.add_argument("--sin-fotos", action="store_true", help="Solo la base, sin la carpeta media.")

    def handle(self, *args, **opciones):
        if connection.vendor != "mysql":
            raise CommandError("Este respaldo es para MySQL.")
        carpeta = Path(os.environ.get("RESPALDOS_DIR") or settings.BASE_DIR / "respaldos")
        carpeta.mkdir(parents=True, exist_ok=True)
        nombre = PREFIJO + timezone.localtime().strftime("%Y%m%d-%H%M")

        base = carpeta / f"{nombre}.sql.gz"
        self._base(base)
        self.stdout.write(f"Base: {base} ({base.stat().st_size // 1024} KB)")

        if not opciones["sin_fotos"] and Path(settings.MEDIA_ROOT).exists():
            fotos = carpeta / f"{nombre}-fotos.zip"
            self._fotos(Path(settings.MEDIA_ROOT), fotos)
            self.stdout.write(f"Fotos: {fotos} ({fotos.stat().st_size // 1024} KB)")

        borrados = self._limpiar(carpeta, int(os.environ.get("RESPALDOS_DIAS") or 30))
        self.stdout.write(self.style.SUCCESS(f"Respaldo listo. Se borraron {borrados} respaldo(s) viejo(s)."))

    def _base(self, destino):
        datos = settings.DATABASES["default"]
        comando = [
            _mysqldump(), "--single-transaction", "--routines", "--triggers", "--no-tablespaces",
            "--default-character-set=utf8mb4", f"--host={datos['HOST'] or '127.0.0.1'}",
            f"--port={datos['PORT'] or 3306}", f"--user={datos['USER']}", datos["NAME"],
        ]
        # La contraseña va por variable de entorno, no en la línea de comandos (no sale en la lista de procesos)
        entorno = {**os.environ, "MYSQL_PWD": datos["PASSWORD"]}
        parcial = destino.with_suffix(".parcial")
        try:
            with gzip.open(parcial, "wb") as salida:
                proceso = subprocess.Popen(comando, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=entorno)
                shutil.copyfileobj(proceso.stdout, salida)
                _, error = proceso.communicate()
            if proceso.returncode:
                raise CommandError(f"mysqldump falló: {error.decode(errors='replace').strip()}")
            parcial.replace(destino)
        finally:
            parcial.unlink(missing_ok=True)

    def _fotos(self, origen, destino):
        with zipfile.ZipFile(destino, "w", zipfile.ZIP_STORED) as zip_:  # las fotos ya van comprimidas
            for archivo in origen.rglob("*"):
                if archivo.is_file():
                    zip_.write(archivo, archivo.relative_to(origen))

    def _limpiar(self, carpeta, dias):
        limite = (timezone.now() - timedelta(days=dias)).timestamp()
        viejos = [a for a in carpeta.glob(f"{PREFIJO}*") if a.is_file() and a.stat().st_mtime < limite]
        for archivo in viejos:
            archivo.unlink()
        return len(viejos)
