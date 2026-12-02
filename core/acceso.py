"""
A dónde va cada quien al entrar.

- Administrador / Captura (cualquier usuario con permisos de oficina, staff o superusuario): el panel principal.
- Personal de piso (sin permisos de oficina): solo sus pantallas de celular:
  «Mi lista de hoy» si está ligado a una persona, Envíos si tiene «Puede enviar»
  y Vulcanizado (captura) si es quien vulcaniza. Cualquier otra pantalla lo regresa a la suya.
"""
from django.shortcuts import redirect
from django.urls import reverse

ENVIAR = "envios.puede_enviar"
VULCANIZAR = "vulcanizado.capturar_vulcanizado"

# Permisos que se dan a personal de piso sin abrirle el panel principal, y la pantalla que abren
PERMISOS_DE_PISO = {
    ENVIAR: ("/envios/", "envios:hoy"),
    VULCANIZAR: ("/vulcanizado/captura/", "vulcanizado:captura"),
}
SIEMPRE = ("/salir/", "/entrar/", "/static/", "/media/", "/favicon.ico")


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
    if permisos - set(PERMISOS_DE_PISO):
        return False
    return bool(_operario(user) or permisos)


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
            if not request.path.startswith(permitidas):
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
