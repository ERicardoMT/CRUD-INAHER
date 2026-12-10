"""
A dónde va cada quien al entrar.

- Administrador / Captura (cualquier usuario con permisos de oficina, staff o superusuario): el panel principal.
- Personal de piso (sin permisos de oficina): solo sus pantallas de celular:
  «Mi lista de hoy» si está ligado a una persona, Envíos si tiene «Puede enviar»
  y Vulcanizado (captura) si es quien vulcaniza. Cualquier otra pantalla lo regresa a la suya.
"""
import posixpath

from django.shortcuts import redirect
from django.urls import reverse

ENVIAR = "envios.puede_enviar"
VULCANIZAR = "vulcanizado.capturar_vulcanizado"
# Qué envíos hace cada quien (10-dic): foráneo, local o los dos. «Puede enviar» (la entrada al
# módulo) va prendido solo si tiene alguno de estos; lo pone al día core.usuarios.sincronizar_envios.
ENVIAR_TIPO = {
    "FORANEO": "envios.enviar_foraneo",
    "LOCAL": "envios.enviar_local",
}

# Permisos que se dan a personal de piso sin abrirle el panel principal, y la pantalla que abren
PERMISOS_DE_PISO = {
    ENVIAR: ("/envios/", "envios:hoy"),
    VULCANIZAR: ("/vulcanizado/captura/", "vulcanizado:captura"),
}
# Los de piso que no abren pantalla propia (no lo vuelven «de oficina»)
SOLO_DE_PISO = set(PERMISOS_DE_PISO) | set(ENVIAR_TIPO.values())
# Fotos subidas que ve cada quien de piso (auditoría 1.5): solo las de su módulo, no los adjuntos
# de pedidos ni los acuses. La oficina las ve todas.
FOTOS_DE_PISO = {
    ENVIAR: "/media/envios/",
    VULCANIZAR: "/media/vulcanizado/",
}
SIEMPRE = ("/salir/", "/entrar/", "/static/", "/favicon.ico")


def _operario(user):
    operario = getattr(user, "operario", None) if hasattr(user, "operario") else None
    return operario if operario and operario.activo else None


def es_de_piso(user):
    """Sin permisos de oficina, y con persona ligada o algún permiso de piso."""
    if not getattr(user, "is_authenticated", False) or user.is_staff or user.is_superuser:
        return False
    # Rol Trabajador con persona activa: siempre personal de piso, aunque tenga algún permiso extra
    from .usuarios import TRABAJADOR, rol_de

    if _operario(user) and rol_de(user) == TRABAJADOR:
        return True
    permisos = user.get_all_permissions()
    if permisos - SOLO_DE_PISO:
        return False
    return bool(_operario(user) or permisos)


def tipos_de_envio(user):
    """Los tipos de envío que puede hacer («FORANEO», «LOCAL»), en el orden de la pregunta."""
    return [tipo for tipo, permiso in ENVIAR_TIPO.items() if user.has_perm(permiso)]


def es_solo_trabajador(user):
    """Compatibilidad: personal de piso (ve sus pantallas de celular, no el panel)."""
    return es_de_piso(user)


def pantallas_de(user):
    """Las pantallas que abre: [(prefijo, nombre de url)] en orden de inicio."""
    pantallas = [("/mi-lista/", "mi_lista")] if _operario(user) else []
    pantallas += [PERMISOS_DE_PISO[p] for p in PERMISOS_DE_PISO if user.has_perm(p)]
    return pantallas


def inicio_de(user):
    pantallas = pantallas_de(user)
    return reverse(pantallas[0][1]) if pantallas else reverse("core:salir")


class SoloSuLista:
    """El personal de piso solo ve sus pantallas (y puede salir)."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        user = request.user
        if es_de_piso(user):
            permitidas = SIEMPRE + tuple(prefijo for prefijo, _ in pantallas_de(user))
            fotos = tuple(FOTOS_DE_PISO[p] for p in FOTOS_DE_PISO if user.has_perm(p))
            # normpath: «/media/envios/../pedidos/…» no se cuela como si fuera de Envíos
            ruta = posixpath.normpath(request.path) + ("/" if request.path.endswith("/") else "")
            if not ruta.startswith(permitidas + fotos):
                return redirect(inicio_de(user))
        return self.get_response(request)


def contexto(request):
    """Para las plantillas: si es personal de piso y a qué otras pantallas puede saltar."""
    user = getattr(request, "user", None)
    if not getattr(user, "is_authenticated", False):
        return {}
    de_piso = es_de_piso(user)
    return {
        "es_de_piso": de_piso,
        "pantallas_piso": [nombre for _, nombre in pantallas_de(user)] if de_piso else [],
    }
