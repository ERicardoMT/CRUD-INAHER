"""Ligas con parámetros y paginación de 50 en 50: las comparten Archivo, Eficiencia y Pedidos."""
from django.core.paginator import Paginator

POR_PAGINA = 50


def con_parametros(request, quitar=(), **poner):
    """Liga a esta misma página cambiando parámetros: búsqueda, filtros y página viajan en la dirección."""
    consulta = request.GET.copy()
    for clave in ("page", *quitar, *poner):
        consulta.pop(clave, None)
    for clave, valor in poner.items():
        if valor:
            consulta[clave] = valor
    return f"?{consulta.urlencode()}"


def paginar(request, consulta, por_pagina=POR_PAGINA):
    """La página pedida (?page=) y los números a mostrar (1 … 4 5 6 … 20). Úsese con archivo/_paginacion.html."""
    paginador = Paginator(consulta, por_pagina)
    pagina = paginador.get_page(request.GET.get("page"))
    return pagina, paginador.get_elided_page_range(pagina.number, on_each_side=1, on_ends=1)
