"""
Los 4 filtros de Eficiencia (persona, operación madre, detallada y máquina). También los usa
Por operación (lista_trabajo); antes los importaba desde eficiencia/views.py.
"""
from designaciones.models import Maquina, OperacionDetallada, OperacionMadre, Operario

from . import calculos


def leer_filtros(request):
    """Cuatro filtros independientes; vacío = no filtra."""
    elegidos = {clave: request.GET.get(clave, "") for clave in calculos.FILTROS}
    filtros = {calculos.FILTROS[c]: v for c, v in elegidos.items() if v.isdigit()}
    return elegidos, filtros


# Filtro: (etiqueta, catálogo, campo de activo, orden)
CATALOGOS_FILTRO = {
    "quien": ("Persona", Operario, "activo", ("-activo", "nombre")),
    "madre": ("Operación madre", OperacionMadre, "activa", ("-activa", "nombre")),
    "detallada": ("Operación detallada", OperacionDetallada, "activa", ("madre__nombre", "nombre")),
    "maquina": ("Máquina", Maquina, "activa", ("-activa", "nombre")),
}


def selects_filtros(elegidos, tareas):
    """
    Opciones de los 4 filtros: solo lo que aparece en esas tareas de Designación (y lo ya elegido,
    para que no se pierda). Las dadas de baja salen marcadas.
    """
    selects = []
    for clave, (etiqueta, modelo, activo, orden) in CATALOGOS_FILTRO.items():
        usados = set(tareas.values_list(calculos.FILTROS[clave], flat=True))
        if elegidos[clave].isdigit():
            usados.add(int(elegidos[clave]))
        opciones = [(o.pk, o.nombre + ("" if getattr(o, activo) else " (baja)"))
                    for o in modelo.objects.filter(pk__in=usados).order_by(*orden)]
        selects.append({"nombre": clave, "etiqueta": etiqueta, "elegido": elegidos[clave], "opciones": opciones})
    return selects
