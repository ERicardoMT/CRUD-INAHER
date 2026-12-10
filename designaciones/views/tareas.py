"""Edición en el renglón, agregar, editar, quitar, Pasar a mañana y Asignar persona."""
from django.contrib import messages
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from borrados.models import PedidoBorrado
from borrados.servicios import restaurar
from core.roles import EDITAR, PALOMEAR, nombre_de, requiere

from .. import reglas, servicios
from ..forms import ItemDesignacionForm
from ..models import ItemDesignacion, Maquina, Operario
from .comun import BORRAR_SIN_ESCRIBIR, a_la_pantalla, error, ids_marcados, quitar_con_deshacer, respuesta

# ---------------------------------------------------------------- edición en el renglón (regla 6)

CAMPOS_RENGLON = {"quien", "maquina", "detalle", "cantidad", "piezas_hechas"}


@require_POST
@requiere(EDITAR)
def guardar_campo(request, pk):
    """Todo lo azul se cambia en el renglón y se guarda al salir de la casilla."""
    tarea = get_object_or_404(ItemDesignacion.objects.filter(reglas.Q_ACTIVA), pk=pk)
    campo = request.POST.get("campo", "")
    valor = (request.POST.get("valor") or "").strip()
    quien = nombre_de(request.user)

    if campo not in CAMPOS_RENGLON:
        return error(request, "Ese dato no se edita aquí.")

    if campo == "piezas_hechas":
        if not tarea.lleva_hechas:
            return error(request, "Esta tarea no lleva Hechas: solo se palomea.")
        valor = valor or "0"
        if not valor.isdigit():
            return error(request, "Hechas debe ser un número entero de 0 a Cant.")
        if int(valor) > tarea.cantidad:
            return error(request, f"Hechas no puede pasar de {tarea.cantidad}.")
        tarea.poner_hechas(int(valor), quien)

    elif campo == "cantidad":
        if not valor.isdigit():
            return error(request, "La cantidad es un número entero, cero o más.")
        cantidad = int(valor)
        if cantidad < tarea.hechas:
            return error(request, f"Cant no puede ser menor que Hechas ({tarea.hechas}).")
        tarea.cantidad = cantidad
        tarea.cantidad_manual = True
        tarea.save()  # recalcula Min y Min restantes

    elif campo == "quien":
        operario = Operario.objects.filter(pk=valor, activo=True).first() if valor.isdigit() else None
        if valor and not operario:
            return error(request, "Elige una persona activa del catálogo.")
        tarea.quien = operario
        tarea.save(update_fields=["quien"])

    elif campo == "maquina":
        maquina = Maquina.objects.filter(pk=valor, activa=True).first() if valor.isdigit() else None
        if valor and not maquina:
            return error(request, "Esa máquina no está activa.")
        tarea.maquina = maquina  # si no es de los tipos de la operación queda en naranja: avisa, no bloquea
        tarea.save(update_fields=["maquina"])

    elif campo == "detalle":
        tarea.detalle = valor[:255]
        tarea.save(update_fields=["detalle"])

    servicios.sincronizar_pedidos(tarea.pedido)
    return respuesta(request)


@require_POST
@requiere(PALOMEAR)
def toggle_item_hecho(request, pk):
    """✓: palomear pone Hechas = Cant; quitarla regresa Hechas a lo que tenía."""
    tarea = get_object_or_404(ItemDesignacion.objects.filter(reglas.Q_ACTIVA), pk=pk)
    tarea.poner_check(not tarea.hecho, nombre_de(request.user))
    servicios.sincronizar_pedidos(tarea.pedido)
    return respuesta(request)


# ---------------------------------------------------------------- agregar, editar, quitar

def _errores_de(form):
    partes = []
    for campo, errores in form.errors.items():
        etiqueta = form.fields[campo].label if campo in form.fields else ""
        partes.append(f"{etiqueta}: {' '.join(errores)}" if etiqueta else " ".join(errores))
    return "; ".join(partes)


@require_POST
@requiere(EDITAR)
def agregar_item(request):
    """Agregar tarea: lo que no viene de una ruta (stock, vulcanizado, Chemlok…)."""
    form = ItemDesignacionForm(request.POST)
    if form.is_valid():
        tarea = form.save(commit=False)
        tarea.designacion = reglas.jornada_activa()
        servicios.completar_tarea(tarea)
        tarea.save()
        servicios.sincronizar_pedidos(tarea.pedido)
        destino = tarea.quien.nombre if tarea.quien_id else "sin asignar"
        messages.success(request, f"Tarea agregada ({destino}).")
    else:
        messages.error(request, f"No se agregó la tarea. {_errores_de(form)}")
    return a_la_pantalla(request)


@requiere(EDITAR)
def editar_item(request, pk):
    item = get_object_or_404(ItemDesignacion.objects.filter(reglas.Q_ACTIVA), pk=pk)  # lo archivado no cambia
    if request.method == "POST":
        pedido_anterior = item.pedido
        form = ItemDesignacionForm(request.POST, instance=item)
        if form.is_valid():
            tarea = form.save(commit=False)
            if "cantidad" in form.changed_data:
                tarea.cantidad_manual = True
            servicios.completar_tarea(tarea)
            tarea.save()
            servicios.sincronizar_pedidos(pedido_anterior, tarea.pedido)
            messages.success(request, "Tarea actualizada.")
            return redirect("designaciones:hoy")
    else:
        form = ItemDesignacionForm(instance=item)

    return render(request, "designaciones/item_form.html", {
        "form": form,
        "item": item,
        "designacion": item.designacion,
    })


@require_POST
@requiere(EDITAR)
def eliminar_item(request, pk):
    quitar_con_deshacer(request, ItemDesignacion.objects.filter(reglas.Q_ACTIVA, pk=pk))
    return a_la_pantalla(request)


@require_POST
@requiere(EDITAR)
def quitar_seleccionadas(request):
    ids = ids_marcados(request)
    if not ids:
        messages.warning(request, "Marca al menos una tarea con la casilla de la izquierda.")
        return a_la_pantalla(request)
    tareas = ItemDesignacion.objects.filter(reglas.Q_ACTIVA, pk__in=ids)
    muchas = tareas.count() > BORRAR_SIN_ESCRIBIR or tareas.order_by().values("pedido").distinct().count() > 1
    if muchas and (request.POST.get("confirmar") or "").strip().upper() != "BORRAR":
        messages.error(request, f"No se borró nada: para borrar más de {BORRAR_SIN_ESCRIBIR} tareas "
                                "o de más de un pedido hay que escribir BORRAR.")
        return a_la_pantalla(request)
    quitar_con_deshacer(request, tareas)
    return a_la_pantalla(request)


@require_POST
@requiere(EDITAR)
def deshacer_quitar(request):
    copia = request.session.pop("designacion_deshacer", None) or {}
    borrado = PedidoBorrado.objects.filter(pk=copia.get("borrado"), tipo=PedidoBorrado.Tipo.TAREAS).first()
    if not borrado:
        messages.info(request, "No hay nada que deshacer.")
    elif timezone.now().timestamp() > copia["vence"] + 5:  # 5 s de gracia por la red
        messages.warning(request, "Ya pasó el tiempo para deshacer: las tareas siguen en Borrados.")
    else:
        try:
            servicios.sincronizar_pedidos(*restaurar(borrado))
            messages.success(request, f"Se regresaron {borrado.tareas} tarea(s).")
        except ValueError as exc:
            messages.error(request, f"No se regresaron las tareas. {exc}")
    return a_la_pantalla(request)


@require_POST
@requiere(EDITAR)
def pasar_a_manana(request):
    """
    Opciones › Pasar a mañana: saca del día las tareas marcadas sin borrarlas (A2, 09-dic).
    No salen en la tabla, en Mi lista ni en la carga; con «Nuevo día» regresan solas. «Regresar a hoy» las devuelve.
    """
    ids = ids_marcados(request)
    regresar = request.POST.get("regresar") == "1"
    if not ids:
        messages.warning(request, "Marca al menos una tarea con la casilla de la izquierda.")
        return a_la_pantalla(request)
    tareas = ItemDesignacion.objects.filter(reglas.Q_ACTIVA, pk__in=ids, para_manana=regresar)
    if not regresar:
        tareas = tareas.filter(hecho=False)  # lo palomeado ya se hizo hoy
    n = tareas.update(para_manana=not regresar)
    messages.success(request, f"{n} tarea(s) regresaron a hoy." if regresar
                     else f"{n} tarea(s) pasan a mañana: salen de hoy y regresan con «Nuevo día».")
    return a_la_pantalla(request)


@require_POST
@requiere(EDITAR)
def asignar_persona(request):
    """Opciones › Asignar persona a las tareas marcadas (vacío = sin asignar)."""
    ids = ids_marcados(request)
    valor = request.POST.get("quien", "")
    operario = Operario.objects.filter(pk=valor, activo=True).first() if valor.isdigit() else None
    if not ids:
        messages.warning(request, "Marca al menos una tarea con la casilla de la izquierda.")
    elif valor and not operario:
        messages.error(request, "Elige una persona activa del catálogo.")
    else:
        n = ItemDesignacion.objects.filter(reglas.Q_ACTIVA, pk__in=ids).update(quien=operario)
        destino = operario.nombre if operario else "sin asignar"
        messages.success(request, f"{n} tarea(s) → {destino}.")
    return a_la_pantalla(request)
