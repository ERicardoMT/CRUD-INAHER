from designaciones import mi_lista
from django.urls import path, include, re_path
from django.conf import settings
from django.views.static import serve

# El panel de Django (/admin/) está cerrado: todo se administra desde el sistema
# (Configuración › Usuarios y Catálogos).


def foto_subida(request, path):
    """Fotos subidas (envíos, vulcanizado): también sin DEBUG, y solo con sesión iniciada."""
    return serve(request, path, document_root=settings.MEDIA_ROOT)


urlpatterns = [
    path("", include("core.urls")),
    path("pedidos/", include("pedidos.urls")),
    path("envios/", include("envios.urls")),
    path("designacion/", include("designaciones.urls")),
    # Pantalla de los trabajadores (celular): cada quien ve solo su lista
    path("mi-lista/", mi_lista.mi_lista, name="mi_lista"),
    path("mi-lista/tarea/<int:pk>/marcar/", mi_lista.marcar, name="mi_lista_marcar"),
    path("mi-lista/tarea/<int:pk>/piezas/", mi_lista.anotar_piezas, name="mi_lista_piezas"),
    path("estudio-tiempos/", include("tiempos.urls")),
    path("archivo/", include("archivo.urls")),
    path("eficiencia/", include("eficiencia.urls")),
    path("por-operacion/", include("lista_trabajo.urls")),
    path("vulcanizado/", include("vulcanizado.urls")),
    path("borrados/", include("borrados.urls")),
    re_path(rf"^{settings.MEDIA_URL.lstrip('/')}(?P<path>.*)$", foto_subida),
]
