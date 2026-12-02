"""
Configuración › Usuarios › ¿Quién puede enviar? (Envíos, pantalla 6).

Interruptor «Puede enviar» por usuario; solo el administrador lo cambia.
Abajo, el mismo interruptor para quien vulcaniza (captura el reporte del día).
"""
from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import permission_required
from django.contrib.auth.models import Permission
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from .acceso import ENVIAR, VULCANIZAR
from .usuarios import GESTIONAR, ROLES, rol_de

User = get_user_model()
INTERRUPTORES = {
    "enviar": (ENVIAR, "Puede enviar"),
    "vulcanizar": (VULCANIZAR, "Vulcaniza"),
}
solo_administra = permission_required(GESTIONAR, raise_exception=True)


def _permiso(completo):
    app, codename = completo.split(".")
    return Permission.objects.get(content_type__app_label=app, codename=codename)


@solo_administra
def lista(request):
    usuarios = list(User.objects.filter(is_active=True).prefetch_related("groups", "user_permissions")
                    .select_related("operario").order_by("first_name", "username"))
    filas = []
    for u in usuarios:
        propios = {f"{p.content_type.app_label}.{p.codename}" for p in u.user_permissions.select_related("content_type")}
        filas.append({
            "user": u,
            "nombre": u.get_full_name() or u.username,
            "rol": ROLES.get(rol_de(u), "Sin rol"),
            "enviar": u.is_superuser or ENVIAR in propios,
            "vulcanizar": u.is_superuser or VULCANIZAR in propios,
        })
    return render(request, "core/usuarios/permisos_piso.html", {"filas": filas})


@require_POST
@solo_administra
def cambiar(request, pk, clave):
    if clave not in INTERRUPTORES:
        return redirect("core:permisos_piso")
    user = get_object_or_404(User, pk=pk, is_active=True)
    completo, nombre = INTERRUPTORES[clave]
    if user.is_superuser:
        messages.info(request, f"«{user.username}» es superusuario: siempre puede.")
        return redirect("core:permisos_piso")
    permiso = _permiso(completo)
    if user.user_permissions.filter(pk=permiso.pk).exists():
        user.user_permissions.remove(permiso)
        messages.success(request, f"{user.get_full_name() or user.username} ya no tiene «{nombre}».")
    else:
        user.user_permissions.add(permiso)
        messages.success(request, f"{user.get_full_name() or user.username} ahora tiene «{nombre}».")
    return redirect("core:permisos_piso")
