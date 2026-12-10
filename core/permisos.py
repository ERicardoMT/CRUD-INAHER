"""
Quién puede qué: la tabla única de permisos del sistema (auditoría 10-dic, 1.2).

Toda vista que cambia datos lleva @requiere_permiso(...) con una de estas constantes (o el
@requiere de Designación en core.roles). La prueba core.test_permisos recorre todas las URL con un
usuario Captura y otro Trabajador: si alguien agrega una vista que cambia datos sin permiso, falla.

| Acción                                                    | Permiso                         | Admin | Captura | Trabajador |
|-----------------------------------------------------------|---------------------------------|:-:|:-:|:-:|
| Ver, buscar, imprimir y exportar                          | (sesión iniciada)               | ✓ | ✓ | — |
| Registrar y editar pedidos, estatus, detener, entregas,   | CAPTURAR_PEDIDOS                | ✓ | ✓ | — |
|   notas y adjuntos                                        |                                 |   |   |   |
| Eliminar, archivar, quitar entregas y adjuntos            | BORRAR_PEDIDOS                  | ✓ | — | — |
| Catálogos: máquinas y operaciones (guardar y eliminar)    | CATALOGOS                       | ✓ | — | — |
| Turno y eficiencia, días inhábiles                        | CONFIGURACION                   | ✓ | — | — |
| Designación (cargar ruta, ✓, Nuevo día…)                  | ver core.roles                  | ✓ | — | — |
| Envíos / Vulcanizado                                      | ver core.acceso (de piso)       | ✓ | — | por permiso |

Los permisos se dan por rol en core.usuarios.PERMISOS_ROL (grupos de Django).
"""
from functools import wraps

from django.core.exceptions import PermissionDenied
from django.http import JsonResponse

CAPTURAR_PEDIDOS = "pedidos.change_pedido"
BORRAR_PEDIDOS = "pedidos.delete_pedido"
CATALOGOS = "designaciones.change_operaciondetallada"
CONFIGURACION = "core.change_configuracion"

SIN_PERMISO = "Tu usuario no tiene permiso para esta acción."


def es_ajax(request):
    return request.headers.get("x-requested-with") == "XMLHttpRequest" or request.content_type == "application/json"


def negar(request):
    """Sin permiso: 403 en JSON para las llamadas de JavaScript; la página 403 para lo demás."""
    if es_ajax(request):
        return JsonResponse({"ok": False, "error": SIN_PERMISO}, status=403)
    raise PermissionDenied(SIN_PERMISO)


def requiere_permiso(*permisos):
    """Decorador: la vista solo corre si el usuario tiene todos los permisos."""
    def decorador(vista):
        @wraps(vista)
        def envuelta(request, *args, **kwargs):
            if request.user.has_perms(permisos):
                return vista(request, *args, **kwargs)
            return negar(request)
        return envuelta
    return decorador
