"""
Configuración › Usuarios › ¿Quién puede enviar? (Envíos, pantalla 6).

Interruptores «Foráneo» y «Local» por usuario (10-dic): a cada quien le aparecen solo los
envíos que tiene prendidos; con cualquiera de los dos entra a Envíos. Solo el administrador los cambia.
Abajo, el mismo interruptor para quien vulcaniza (captura el reporte del día).
"""
from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import permission_required
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from .acceso import ENVIAR_TIPO, VULCANIZAR
from .usuarios import FALTA_MIGRAR, GESTIONAR, ROLES, permiso_de, rol_de, sincronizar_envios

User = get_user_model()
INTERRUPTORES = {
    "foraneo": (ENVIAR_TIPO["FORANEO"], "Envíos foráneos"),
    "local": (ENVIAR_TIPO["LOCAL"], "Envíos locales"),
    "vulcanizar": (VULCANIZAR, "Vulcaniza"),
}
solo_administra = permission_required(GESTIONAR, raise_exception=True)


@solo_administra
def lista(request):
    usuarios = list(User.objects.filter(is_active=True).prefetch_related("groups", "user_permissions")
                    .select_related("operario").order_by("first_name", "username"))
    filas = []
    for u in usuarios:
        propios = {f"{p.content_type.app_label}.{p.codename}" for p in u.user_permissions.select_related("content_type")}
        fila = {
            "user": u,
            "nombre": u.get_full_name() or u.username,
            "rol": ROLES.get(rol_de(u), "Sin rol"),
        }
        fila.update({clave: u.is_superuser or completo in propios for clave, (completo, _) in INTERRUPTORES.items()})
        fila["tipos"] = [{"clave": "foraneo", "texto": "Foráneo", "on": fila["foraneo"]},
                         {"clave": "local", "texto": "Local", "on": fila["local"]}]
        fila["enviar"] = fila["foraneo"] or fila["local"]
        filas.append(fila)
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
    permiso = permiso_de(completo)
    if permiso is None:
        messages.error(request, FALTA_MIGRAR)
        return redirect("core:permisos_piso")
    if user.user_permissions.filter(pk=permiso.pk).exists():
        user.user_permissions.remove(permiso)
        messages.success(request, f"{user.get_full_name() or user.username} ya no tiene «{nombre}».")
    else:
        user.user_permissions.add(permiso)
        messages.success(request, f"{user.get_full_name() or user.username} ahora tiene «{nombre}».")
    sincronizar_envios(user)
    return redirect("core:permisos_piso")
