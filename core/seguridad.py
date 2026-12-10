"""
Bloqueo de fuerza bruta en el inicio de sesión: muchos intentos fallidos → esperar unos minutos.

Tres contadores (auditoría 10-dic, 1.4):
- usuario + equipo (5): quien se equivoca de contraseña espera; desde otro equipo la cuenta sigue entrando,
  así nadie le bloquea la cuenta a otro con 5 intentos.
- equipo (20): un mismo equipo no prueba muchas cuentas.
- cuenta (50, desde cualquier equipo): frena que muchos equipos ataquen la misma cuenta.
"""
import hashlib

from django.conf import settings
from django.core.cache import cache


def ip_de(request):
    """
    La IP real. Detrás del devtunnel o de un proxy todos llegan con la IP del proxy: con
    DJANGO_PROXIES=N se toma la que agregó el proxy número N en X-Forwarded-For (no la que
    manda el navegador, que se puede inventar).
    """
    proxies = settings.PROXIES_CONFIABLES
    reenviadas = [ip.strip() for ip in request.META.get("HTTP_X_FORWARDED_FOR", "").split(",") if ip.strip()]
    if proxies and len(reenviadas) >= proxies:
        return reenviadas[-proxies]
    return request.META.get("REMOTE_ADDR", "")


def _contadores(request, usuario):
    """Las claves no guardan el nombre de usuario tal cual."""
    cuenta = hashlib.sha256((usuario or "").strip().lower().encode()).hexdigest()
    ip = ip_de(request)
    return (
        (f"login:usuario:{cuenta}:{ip}", settings.LOGIN_INTENTOS_POR_USUARIO),
        (f"login:ip:{ip}", settings.LOGIN_INTENTOS_POR_IP),
        (f"login:cuenta:{cuenta}", settings.LOGIN_INTENTOS_POR_CUENTA),
    )


def esta_bloqueado(request, usuario):
    return any(cache.get(clave, 0) >= limite for clave, limite in _contadores(request, usuario))


def registrar_fallo(request, usuario):
    segundos = settings.LOGIN_BLOQUEO_MINUTOS * 60
    for clave, _ in _contadores(request, usuario):
        cache.add(clave, 0, segundos)
        try:
            cache.incr(clave)
        except ValueError:  # expiró justo entre las dos líneas
            cache.set(clave, 1, segundos)


def limpiar(request, usuario):
    """Al entrar bien solo se limpia su contador (usuario + equipo): el del equipo y el de la cuenta siguen."""
    cache.delete(_contadores(request, usuario)[0][0])


class CabecerasSeguridad:
    """
    Cabeceras extra en todas las respuestas:
    - CSP: el navegador solo carga scripts, estilos e imágenes de este sitio y del CDN de Bootstrap.
      No corre scripts escritos dentro de la página (lo que bloquea casi cualquier XSS), ni de otros dominios;
      tampoco plugins, cambiar la dirección base ni mandar formularios a otro sitio.
    - Permissions-Policy: apaga permisos que el sistema no usa (ubicación, micrófono, pagos, USB).
    """

    CSP = "; ".join([
        "default-src 'self'",
        # Sin 'unsafe-inline' (auditoría 1.6): los scripts están en static/ y las acciones van con data-* (js/acciones.js)
        "script-src 'self' https://cdn.jsdelivr.net",
        # Los estilos sí: hay atributos style en las plantillas
        "style-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net",
        "font-src 'self' https://cdn.jsdelivr.net data:",
        "img-src 'self' data: blob:",
        # El CDN solo por los .map de Bootstrap que pide la consola del navegador (F12); el sistema no lo usa
        "connect-src 'self' https://cdn.jsdelivr.net",
        "object-src 'none'",
        "base-uri 'self'",
        "form-action 'self'",
        "frame-ancestors 'none'",
    ])
    PERMISOS = "camera=(self), geolocation=(), microphone=(), payment=(), usb=()"

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        respuesta = self.get_response(request)
        respuesta.setdefault("Content-Security-Policy", self.CSP)
        respuesta.setdefault("Permissions-Policy", self.PERMISOS)
        return respuesta