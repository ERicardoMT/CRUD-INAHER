"""
Entrada del sistema en cPanel (Setup Python App, que usa Passenger).

En cPanel › Setup Python App:
  Application root:          la carpeta del proyecto (donde está este archivo)
  Application startup file:  passenger_wsgi.py
  Application Entry point:   application

Para que tome cambios de código: python manage.py ... y luego  touch tmp/restart.txt
(o el botón «Restart» de Setup Python App). Ver README › Producción en cPanel.
"""
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

from config.wsgi import application  # noqa: E402,F401
