"""Lo que comparten las vistas de Pedidos."""
from django.shortcuts import redirect

from django.utils.http import url_has_allowed_host_and_scheme



def volver(request, por_defecto="pedidos:lista"):
    siguiente = request.POST.get("next") or request.GET.get("next") or ""
    if url_has_allowed_host_and_scheme(siguiente, allowed_hosts={request.get_host()}):
        return redirect(siguiente)
    return redirect(por_defecto)


def minutos_a_horas(minutos):
    return round(minutos / 60, 1)


def ids_seleccionados(request):
    return [i for i in request.POST.getlist("pedido_ids") if str(i).isdigit()]
