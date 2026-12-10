"""Edición de la ruta *ya cargada* de un pedido.

Independiente del catálogo FamiliaRuta/PasoRuta: solo toca tareas activas.
Las tareas con ✓ o piezas registradas se conservan sin alteración.
"""
from django.contrib import messages
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_http_methods

from core.roles import ADMIN_RUTAS, nombre_de, requiere
from pedidos.models import MovimientoPedido, Pedido

from . import reglas
from .models import ItemDesignacion, OperacionDetallada
from .servicios import sincronizar_pedidos
from .views.comun import deshacer_vigente, quitar_con_deshacer


def _tareas(pedido):
    return list(
        ItemDesignacion.objects.filter(reglas.Q_ACTIVA, pedido=pedido)
        .select_related("partida", "operacion_madre", "operacion_detallada", "maquina")
        .order_by("partida_id", "paso", "pk")
    )


def _grupo(tareas, partida_id):
    """Los pasos que se numeran 1, 2, 3…; el Empaquetar del pedido va aparte, siempre al final (S11, 09-dic)."""
    return sorted(
        (t for t in tareas if t.partida_id == partida_id and not reglas.es_empaque_final(t)),
        key=lambda t: (t.paso, t.pk),
    )


def _vista_grupo(tareas, partida, titulo):
    numeradas = _grupo(tareas, partida.pk if partida else None)
    al_final = [t for t in tareas if reglas.es_empaque_final(t)] if partida is None else []
    for tarea in al_final:
        tarea.al_final = True
    return {"partida": partida, "titulo": titulo, "tareas": numeradas + al_final, "siguiente": len(numeradas) + 1}


def _ordenar_grupo(tareas):
    """Repara huecos/duplicados existentes; nunca renumera una tarea completada."""
    for posicion, tarea in enumerate(tareas, 1):
        if tarea.hecho and tarea.paso != posicion:
            raise ValueError("Hay pasos completados que impiden renumerar. No se modificó la ruta.")
    for posicion, tarea in enumerate(tareas, 1):
        if tarea.paso != posicion:
            ItemDesignacion.objects.filter(pk=tarea.pk).update(paso=posicion)
            tarea.paso = posicion


def _operacion(request):
    valor = str(request.POST.get("operacion_id") or "")
    if not valor.isdigit():
        raise ValueError("Selecciona una operación detallada válida.")
    operacion = OperacionDetallada.objects.filter(pk=valor, activa=True, madre__activa=True).select_related("madre").first()
    if not operacion:
        raise ValueError("La operación no existe o está inactiva.")
    return operacion


def _pedido(request, pk):
    """Cualquier pedido sin archivar: también entregado o terminado si aún tiene tareas en Designación (B1)."""
    return get_object_or_404(Pedido.objects.vigentes(), pk=pk)


@requiere(ADMIN_RUTAS)
@require_http_methods(["GET", "POST"])
def editar(request, pk):
    pedido = _pedido(request, pk)
    if request.method == "POST":
        try:
            with transaction.atomic():
                # Evita que dos editores recorran la misma ruta al mismo tiempo.
                Pedido.objects.select_for_update().get(pk=pedido.pk)
                tareas = _tareas(pedido)
                accion = request.POST.get("accion")
                if accion in ("cambiar", "quitar"):
                    tarea_id = request.POST.get("tarea_id")
                    tarea = next((t for t in tareas if str(t.pk) == tarea_id), None)
                    if not tarea:
                        raise ValueError("La tarea ya no pertenece a esta ruta activa.")
                    if tarea.hecho or tarea.piezas_hechas or tarea.min_real is not None:
                        raise ValueError("Esta tarea tiene ✓, avance o mediciones; no se puede cambiar ni quitar.")
                    grupo = _grupo(tareas, tarea.partida_id)
                    if accion == "cambiar":
                        operacion = _operacion(request)
                        tarea.operacion_madre = operacion.madre
                        tarea.operacion_detallada = operacion
                        opciones = operacion.madre.opciones_maquina()
                        if not tarea.maquina_id or tarea.maquina not in opciones:
                            tarea.maquina = operacion.maquina_sugerida or operacion.madre.maquina_sola()
                        tarea.save()  # recalcula los minutos con los tiempos actuales
                        mensaje = f"Operación del paso {tarea.paso} actualizada."
                    else:
                        grupo = [t for t in grupo if t != tarea]  # el Empaquetar no está en el grupo
                        if any(t.hecho and t.paso != n for n, t in enumerate(grupo, 1)):
                            raise ValueError("No se puede quitar: movería el número de un paso con ✓.")
                        tarea.delete()
                        _ordenar_grupo(grupo)
                        mensaje = "Paso quitado; los siguientes se renumeraron."
                elif accion == "agregar":
                    partida_id = str(request.POST.get("partida_id") or "")
                    if partida_id and (not partida_id.isdigit() or not pedido.partidas.filter(pk=partida_id).exists()):
                        raise ValueError("La partida no pertenece al pedido.")
                    partida = pedido.partidas.filter(pk=partida_id).first() if partida_id else None
                    operacion = _operacion(request)
                    posicion_txt = request.POST.get("posicion") or ""
                    if not posicion_txt.isdigit() or int(posicion_txt) < 1:
                        raise ValueError("Escribe una posición válida (desde 1).")
                    grupo = _grupo(tareas, partida.pk if partida else None)
                    posicion = min(int(posicion_txt), len(grupo) + 1)
                    if any(t.hecho for t in grupo[posicion - 1:]):
                        raise ValueError("No se puede insertar ahí: recorrería un paso con ✓. Inserta después de los completados.")
                    nueva = ItemDesignacion.objects.create(
                        designacion=reglas.jornada_activa(), pedido=pedido, partida=partida,
                        paso=posicion, operacion_madre=operacion.madre,
                        operacion_detallada=operacion,
                        maquina=operacion.maquina_sugerida or operacion.madre.maquina_sola(),
                        cantidad=partida.cantidad if partida else pedido.cantidad,
                    )
                    if reglas.es_empaque_final(nueva):
                        mensaje = "Empaquetar agregado: siempre queda como último paso."
                    else:
                        grupo.insert(posicion - 1, nueva)
                        _ordenar_grupo(grupo)
                        mensaje = f"Paso agregado en la posición {posicion}."
                else:
                    raise ValueError("Acción de ruta desconocida.")
            sincronizar_pedidos(pedido)
            MovimientoPedido.registrar(
                pedido, MovimientoPedido.Accion.RUTA, nombre_de(request.user),
                f"Edición de ruta: {mensaje}",
            )
            messages.success(request, mensaje)
        except ValueError as exc:
            messages.error(request, str(exc))
        return redirect("designaciones:editar_ruta_pedido", pk=pedido.pk)

    tareas = _tareas(pedido)
    grupos = [_vista_grupo(tareas, p, f"{p.cantidad} pzas · {p.descripcion}") for p in pedido.partidas.all()]
    grupos.append(_vista_grupo(tareas, None, "Todo el pedido (p. ej. Empaquetar)"))
    return render(request, "designaciones/rutas_pedido/editar.html", {
        "pedido": pedido, "grupos": grupos,
        "operaciones": OperacionDetallada.objects.filter(activa=True, madre__activa=True).select_related("madre").order_by("madre__nombre", "nombre"),
        "deshacer": deshacer_vigente(request),
        "historicas": ItemDesignacion.objects.filter(pedido=pedido, fecha_cierre__isnull=False).count(),
    })


@requiere(ADMIN_RUTAS)
@require_http_methods(["GET", "POST"])
def eliminar(request, pk):
    """Elimina solo las tareas activas; el histórico queda intacto. Deshacer: 10 s."""
    pedido = _pedido(request, pk)
    tareas = ItemDesignacion.objects.filter(reglas.Q_ACTIVA, pedido=pedido)
    cantidad = tareas.count()
    completas = tareas.filter(hecho=True).count()
    if request.method == "POST":
        if request.POST.get("confirmar") != "SI" or not cantidad:
            messages.error(request, "No se eliminó ninguna tarea. Se requiere confirmación.")
        else:
            borradas = quitar_con_deshacer(request, tareas)
            MovimientoPedido.registrar(
                pedido, MovimientoPedido.Accion.RUTA, nombre_de(request.user),
                f"Ruta retirada: {borradas} tareas activas, incluidas {completas} con ✓. Están en Borrados.",
            )
            messages.warning(request, f"Se borraron {borradas} tareas activas del pedido {pedido.numero}: están en Borrados. Puedes deshacer durante 10 segundos.")
        return redirect("designaciones:hoy")
    return render(request, "designaciones/rutas_pedido/eliminar.html", {
        "pedido": pedido, "cantidad": cantidad, "completas": completas,
        "historicas": ItemDesignacion.objects.filter(pedido=pedido, fecha_cierre__isnull=False).count(),
    })
