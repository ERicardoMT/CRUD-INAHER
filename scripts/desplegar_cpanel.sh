#!/usr/bin/env bash
# Pone al día el sistema en cPanel con lo último de GitHub. Se corre en la Terminal de cPanel (o SSH):
#
#   source /home/USUARIO/virtualenv/inaher/3.12/bin/activate    <- el comando exacto lo da Setup Python App
#   cd ~/inaher && bash scripts/desplegar_cpanel.sh
#
# Si algún paso falla, se detiene ahí y el sistema sigue con la versión anterior (todavía no se reinició).
set -euo pipefail
cd "$(dirname "$0")/.."

paso() { printf '\n== %s\n' "$1"; }

if [ -n "$(git status --porcelain --untracked-files=no)" ]; then
    echo "Hay archivos cambiados a mano en el servidor. Revisa «git status» antes de actualizar."
    exit 1
fi

paso "Código (git pull)";            git pull --ff-only
paso "Dependencias";                 pip install --quiet -r requirements-cpanel.txt
paso "Respaldo antes de migrar";     python manage.py respaldar --sin-fotos
paso "Migraciones";                  python manage.py migrate --noinput
paso "Caché de sesiones vencidas";   python manage.py clearsessions
paso "Archivos estáticos";           python manage.py collectstatic --noinput
paso "Revisión de seguridad";        python manage.py check --deploy --fail-level ERROR
paso "Reinicio";                     mkdir -p tmp && touch tmp/restart.txt

printf '\nListo: el sistema ya corre con la versión nueva.\n'
