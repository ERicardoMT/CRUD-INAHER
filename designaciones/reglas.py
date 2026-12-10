"""
Reglas de Designación diaria (versión 2, 18-nov-2026).
Las comparten la pantalla, la impresión, el Excel y Nuevo día para que siempre coincidan.
"""
import hashlib
import unicodedata
from collections import defaultdict
from datetime import date, timedelta

from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from core.models import Configuracion
from eficiencia.calendario import Calendario
from pedidos.models import q_tarea_viva

from .models import MADRE_EMPAQUETAR, DesignacionDia, ItemDesignacion, Maquina, Operario

# Ordenar (regla 8): solo cambia la vista
ORDENES = {
    "urgencia": ("Urgencia", "fecha de salida · pedido · paso"),
    "persona": ("Persona", "persona · pedido · paso"),
    "operacion": ("Operación", "madre · detallada · persona"),
    "maquina": ("Máquina", "máquina · madre · detallada"),
}

ESTADOS = {
    "hecha": ("Hecha", "estado-hecha"),
    "proceso": ("En proceso", "estado-proceso"),
    "espera": ("Espera paso anterior", "estado-espera"),
    "lista": ("Lista", "estado-lista"),
}

Q_ACTIVA = q_tarea_viva()
# La de la jornada abierta o lo ya archivado (✓ o avance). Sin las copias sin terminar que deja Nuevo día
# en las jornadas cerradas: esa tarea siguió en la jornada nueva y, si allá se borra, ya no cuenta.
Q_REAL = Q_ACTIVA | Q(fecha_cierre__isnull=False)


def sin_acentos(texto):
    texto = unicodedata.normalize("NFD", str(texto or "").lower())
    return "".join(c for c in texto if unicodedata.category(c) != "Mn")


# ---------------------------------------------------------------- jornada y tareas

def jornada_abierta():
    """La jornada abierta más reciente, o None (no crea nada: para consultar)."""
    return DesignacionDia.objects.filter(cerrada=False).order_by("-fecha").first()


def dia_de_trabajo():
    """Fecha de la jornada abierta (después de «Nuevo día» ya es la de mañana); si no hay, hoy."""
    jornada = jornada_abierta()
    return jornada.fecha if jornada else timezone.localdate()


def jornada_activa():
    """La jornada abierta más reciente. Si no hay ninguna, la de hoy."""
    return jornada_abierta() or DesignacionDia.objects.get_or_create(fecha=timezone.localdate())[0]


def empaquetar_al_final(pedido):
    """
    «Empaquetar» de todo el pedido va siempre después del último paso (S11, 07-dic): al agregar,
    quitar o cambiar pasos se renumera. Si ya tiene ✓ se deja como quedó.
    """
    tareas = list(ItemDesignacion.objects.filter(Q_ACTIVA, pedido=pedido).select_related("operacion_madre"))
    empaques = [t for t in tareas if es_empaque_final(t)]
    ultimo = max((t.paso for t in tareas if t not in empaques), default=0)
    pendientes = [t.pk for t in empaques if not t.hecho and t.paso != ultimo + 1]
    if pendientes:
        ItemDesignacion.objects.filter(pk__in=pendientes).update(paso=ultimo + 1)
    return ultimo + 1


def es_empaque_final(tarea):
    """El Empaquetar de todo el pedido (sin partida): su número lo pone empaquetar_al_final, nadie más."""
    return not tarea.partida_id and tarea.operacion_madre.nombre == MADRE_EMPAQUETAR


def pasos_siguientes(pedido_id, sin=None):
    """
    El paso que sigue en cada partida ({partida_id: paso}) y en todo el pedido ({None: paso}),
    sin contar el Empaquetar, que siempre va al final (S11, 09-dic).
    """
    tareas = [
        t for t in ItemDesignacion.objects.filter(Q_ACTIVA, pedido_id=pedido_id).exclude(pk=sin)
        .select_related("operacion_madre") if not es_empaque_final(t)
    ]
    siguientes = {None: max((t.paso for t in tareas), default=0) + 1}
    for t in tareas:
        if t.partida_id:
            siguientes[t.partida_id] = max(siguientes.get(t.partida_id, 1), t.paso + 1)
    return siguientes


def paso_siguiente(pedido_id, partida_id, sin=None):
    """Agregar tarea propone (y no deja pasar de) el paso que sigue en esa partida o en el pedido."""
    return pasos_siguientes(pedido_id, sin).get(partida_id, 1)


def tareas_activas(con_las_de_manana=False):
    """
    Todo lo que no se ha archivado, no solo lo creado hoy (punto 1 de la pantalla).
    Sin las que se pasaron a mañana, salvo que se pidan (Nuevo día y la lista «Pasan a mañana»).
    """
    tareas = ItemDesignacion.objects.filter(Q_ACTIVA)
    if not con_las_de_manana:
        tareas = tareas.filter(para_manana=False)
    return (
        tareas
        .select_related(
            "quien", "pedido", "pedido__cliente", "partida", "maquina",
            "operacion_madre", "operacion_detallada__madre", "operacion_detallada__tiempo_fijo",
        )
        .prefetch_related("operacion_detallada__escalones", "pedido__partidas")
    )


def _misma_tarea(t):
    """Las copias que deja Nuevo día de una misma tarea comparten esto."""
    return (t.pedido_id, t.partida_id, t.paso, t.operacion_detallada_id, t.descripcion_manual)


def acomodar_adelantadas():
    """
    A14 y S9 (09-dic): jornadas cerradas con fecha después de la abierta, «adelantadas» de cuando Nuevo día
    se daba varias veces. Sus tareas sin terminar siguen en la jornada abierta, una sola vez cada una (la copia
    más nueva); las demás copias se borran o, si tienen Min real o avance, se archivan en su día.
    Las jornadas adelantadas que quedan vacías se quitan. Regresa cuántas tareas pasaron a la abierta.
    """
    abierta = jornada_abierta()
    futuras = DesignacionDia.objects.filter(cerrada=True, fecha__gt=abierta.fecha) if abierta else None
    if not futuras or not futuras.exists():
        return 0
    pendientes = (ItemDesignacion.objects.filter(designacion__in=futuras, hecho=False, fecha_cierre__isnull=True,
                                                 cerrada_al_archivar=False)
                  .select_related("designacion").order_by("-designacion__fecha", "-pk"))
    vivas = {_misma_tarea(t) for t in ItemDesignacion.objects.filter(Q_ACTIVA)}
    movidas = 0
    with transaction.atomic():
        for t in pendientes:
            if _misma_tarea(t) not in vivas:
                vivas.add(_misma_tarea(t))
                t.designacion = abierta
                t.save(update_fields=["designacion"])
                movidas += 1
            elif t.min_real is None and t.piezas_hechas <= t.piezas_base:
                t.delete()
            else:
                t.fecha_cierre = t.designacion.fecha
                t.save(update_fields=["fecha_cierre"])
        futuras.filter(items__isnull=True).delete()
    return movidas


def siguiente_jornada(actual, hoy=None):
    """
    El día hábil que sigue a HOY (sin domingo). Si la jornada abierta es de días atrás, hoy.
    Nunca más allá: dar «Nuevo día» varias veces ya no adelanta las tareas a otros días (Control 03-dic).
    """
    hoy = hoy or timezone.localdate()
    if actual.fecha < hoy:
        return hoy
    return Calendario().siguiente_habil(hoy + timedelta(days=1))


# ---------------------------------------------------------------- estado y marcas (reglas 3 y 4)

def _espera_paso_anterior(tarea, pendientes):
    """
    En su misma partida hay un paso menor sin ✓.
    El Empaquetar del pedido (tarea sin partida) espera a todas las demás tareas del pedido.
    """
    for otra in pendientes.get(tarea.pedido_id, ()):
        if otra.pk == tarea.pk:
            continue
        if not tarea.partida_id:
            return True
        if otra.partida_id == tarea.partida_id and otra.paso < tarea.paso:
            return True
    return False


def calcular_estado(tarea, pendientes):
    """Hecha · En proceso (manda sobre las otras dos) · Espera paso anterior · Lista."""
    if tarea.hecho:
        return "hecha"
    if tarea.lleva_hechas and tarea.piezas_hechas > 0:
        return "proceso"
    if tarea.pedido_id and _espera_paso_anterior(tarea, pendientes):
        return "espera"
    return "lista"


def producto_de(tarea):
    """Solo la descripción de su partida y cuál es; el Empaquetar dice "Todo el pedido"."""
    if not tarea.pedido_id:
        return tarea.descripcion_manual or "Para stock (ver Detalle)", ""
    partidas = list(tarea.pedido.partidas.all())
    if tarea.partida_id:
        if len(partidas) > 1:
            numero = next((i for i, p in enumerate(partidas, 1) if p.pk == tarea.partida_id), None)
            return tarea.partida.descripcion, f"partida {numero} de {len(partidas)}" if numero else ""
        return tarea.partida.descripcion, ""
    if len(partidas) > 1:
        return f"Todo el pedido ({len(partidas)} partidas)", ""
    return (partidas[0].descripcion if partidas else tarea.pedido.descripcion), ""


def preparar(tareas, maquinas=None):
    """Le pone a cada tarea su estado, producto, alerta y marcas de color (las calcula con TODAS)."""
    tareas = list(tareas)
    maquinas = list(maquinas if maquinas is not None else Maquina.objects.filter(activa=True))
    pendientes = defaultdict(list)
    for t in tareas:
        if not t.hecho and t.pedido_id:
            pendientes[t.pedido_id].append(t)

    opciones_por_madre = {}
    for t in tareas:
        clave = calcular_estado(t, pendientes)
        t.estado_clave = clave
        t.estado_texto, t.estado_clase = ESTADOS[clave]
        t.producto, t.partida_texto = producto_de(t)
        t.notas_pedido = t.pedido.notas if t.pedido_id else ""
        t.alerta_info = t.pedido.alerta_estado if t.pedido_id else None

        madre = t.operacion_madre
        if madre.pk not in opciones_por_madre:
            opciones_por_madre[madre.pk] = madre.opciones_maquina(maquinas)
        t.opciones_maquina = maquinas if t.es_especial else opciones_por_madre[madre.pk]

        # Marcas: avisan, no bloquean
        t.marca_maquina = ""
        if t.es_especial:
            pass  # acepta cualquier máquina: nunca rojo ni naranja
        elif not t.maquina_id:
            t.marca_maquina = "rojo"
        elif madre.tipos and t.maquina not in opciones_por_madre[madre.pk]:
            t.marca_maquina = "naranja"
        t.marca_operacion = t.aviso_material
        t.texto_busqueda = sin_acentos(" ".join(filter(None, [
            t.pedido.numero if t.pedido_id else "stock",
            t.pedido.cliente.nombre if t.pedido_id and t.pedido.cliente_id else "",
            t.producto, t.notas_pedido, t.quien.nombre if t.quien_id else "sin asignar",
            madre.nombre, t.operacion_detallada.nombre, t.maquina.nombre if t.maquina_id else "",
            t.detalle,
        ])))
    return tareas


# ---------------------------------------------------------------- orden (regla 8)

def _salida(t):
    return t.pedido.fecha_salida if t.pedido_id and t.pedido.fecha_salida else date.max


def _clave_urgencia(t):
    sin_pedido = not t.pedido_id
    return (sin_pedido, _salida(t), t.pedido.numero if t.pedido_id else "",
            t.partida_id is None, t.partida_id or 0, t.paso, t.pk)


def ordenar(tareas, orden):
    if orden == "persona":
        clave = lambda t: (t.quien_id is not None, sin_acentos(t.quien.nombre) if t.quien_id else "",  # noqa: E731
                           t.pedido.numero if t.pedido_id else "~", t.paso, t.pk)
    elif orden == "operacion":
        clave = lambda t: (sin_acentos(t.operacion_madre.nombre), sin_acentos(t.operacion_detallada.nombre),  # noqa: E731
                           t.quien_id is not None, sin_acentos(t.quien.nombre) if t.quien_id else "", t.pk)
    elif orden == "maquina":
        clave = lambda t: (t.maquina_id is not None, sin_acentos(t.maquina.nombre) if t.maquina_id else "",  # noqa: E731
                           sin_acentos(t.operacion_madre.nombre), sin_acentos(t.operacion_detallada.nombre), t.pk)
    else:
        clave = _clave_urgencia
    return sorted(tareas, key=clave)

def agrupar(tareas, orden):
    """
    Franjas de la tabla (Correcciones 24-nov, punto 8): una por el grupo del orden elegido.
    Urgencia → pedido · Persona → persona · Operación → operación madre · Máquina → máquina.
    Las tareas ya vienen ordenadas (ordenar), así que cada grupo queda junto.
    """
    grupos = []
    for t in tareas:
        if orden == "persona":
            clave, titulo, pedido = f"p{t.quien_id or 0}", t.quien.nombre if t.quien_id else "Sin asignar", None
        elif orden == "operacion":
            clave, titulo, pedido = f"o{t.operacion_madre_id}", t.operacion_madre.nombre, None
        elif orden == "maquina":
            clave, titulo, pedido = f"m{t.maquina_id or 0}", t.maquina.nombre if t.maquina_id else "Sin máquina", None
        elif t.pedido_id:
            clave, titulo, pedido = f"d{t.pedido_id}", t.pedido.numero, t.pedido
        else:
            clave, titulo, pedido = "stock", "Stock · sin pedido", None
        if not grupos or grupos[-1]["clave"] != clave:
            grupos.append({"clave": clave, "titulo": titulo, "pedido": pedido,
                           "alerta": t.alerta_info if pedido else None, "tareas": []})
        grupos[-1]["tareas"].append(t)
    return grupos

# ---------------------------------------------------------------- tarjetas y carga por persona (regla 5)

def turno_minutos():
    return Configuracion.actual().turno_minutos


def tarjetas(tareas):
    """
    De todo el día: el buscador, el orden y ocultar palomeadas no las cambian.
    Min hechos cuenta todo lo palomeado, tenga o no persona (decisión de Marcos, 07-dic); para que el
    avance no pase de 100 %, las tareas sin persona que ya tienen ✓ o avance también suman a lo asignado.
    """
    asignadas = [t for t in tareas if t.quien_id]
    sin_asignar = [t for t in tareas if not t.quien_id]
    asignados = sum(t.minutos for t in asignadas)
    hechos = sum(t.min_hechos_hoy for t in tareas)
    base = asignados + sum(t.minutos for t in sin_asignar if t.min_hechos_hoy)
    return {
        "tareas": len(tareas),
        "con_check": sum(1 for t in tareas if t.hecho),
        "en_proceso": sum(1 for t in tareas if t.estado_clave == "proceso"),
        "sin_tiempo": sum(1 for t in tareas if t.sin_tiempo),
        "min_asignados": asignados,
        "sin_asignar_tareas": len(sin_asignar),
        "sin_asignar_min": sum(t.minutos for t in sin_asignar),
        "min_hechos": hechos,
        "avance": min(round(hechos * 100 / base), 100) if base else 0,
    }


def carga_por_persona(tareas, turno):
    """
    Todas las personas activas, con o sin tareas, para los dos paneles (A6 y B4, 09-dic):
    Asignada = min asignados contra el turno (libres en rojo si es negativo).
    Avance = min estándar de lo palomeado (✓ y piezas) contra lo asignado; se llena solo.
    """
    filas = []
    for operario in Operario.objects.filter(activo=True).order_by("orden", "nombre"):
        suyas = [t for t in tareas if t.quien_id == operario.pk]
        asignados = sum(t.minutos for t in suyas)
        hechos = sum(t.min_hechos_hoy for t in suyas)
        filas.append({
            "operario": operario,
            "asignados": asignados,
            "hechos": hechos,
            "faltan": asignados - hechos,
            "libres": turno - asignados,
            "pct": min(round(hechos * 100 / asignados), 100) if asignados else 0,
            "pct_turno": min(round(asignados * 100 / turno), 100) if turno else 0,
            "excedido": asignados > turno,
            "tareas": len(suyas),
            "con_check": sum(1 for t in suyas if t.hecho),
            "sin_tiempo": sum(1 for t in suyas if t.sin_tiempo),
        })
    return filas


# ---------------------------------------------------------------- Nuevo día (regla 9)

def resumen_nuevo_dia(tareas):
    """Qué va a pasar con cada grupo de tareas antes de cerrar."""
    con_check = [t for t in tareas if t.hecho]
    con_avance = [t for t in tareas if t.tiene_avance]
    sin_avance = [t for t in tareas if not t.hecho and not t.tiene_avance]
    return {
        "con_check": con_check,
        "con_avance": con_avance,
        "sin_avance": sin_avance,
        "con_min_real": [t for t in tareas if t.min_real],
    }


# ---------------------------------------------------------------- firma del pizarrón (refresco cada 15 s)

CAMPOS_FIRMA = (
    "pk", "designacion_id", "pedido_id", "partida_id", "paso", "quien_id", "maquina_id", "operacion_detallada_id",
    "detalle", "cantidad", "piezas_hechas", "piezas_base", "minutos", "min_restantes", "hecho", "para_manana",
    "pedido__fecha_actualizacion",
)


def firma():
    """
    Huella corta de todo lo que pinta la pantalla de Designación: tareas vivas (y las de mañana), el pedido
    de cada una, el día, el turno y las personas y máquinas activas. Si no cambió, el refresco automático
    no vuelve a armar ni a dibujar la tabla (auditoría 10-dic, arquitectura 6; como ya lo hace Vulcanizado).
    """
    filas = list(tareas_activas(con_las_de_manana=True).order_by("pk").values_list(*CAMPOS_FIRMA))
    contexto = (
        timezone.localdate(), turno_minutos(),
        list(Operario.objects.filter(activo=True).order_by("pk").values_list("pk", "nombre", "orden")),
        list(Maquina.objects.filter(activa=True).order_by("pk").values_list("pk", "nombre")),
    )
    # Solo para saber si algo cambió (no es seguridad): SHA1 basta y es rápido
    return hashlib.sha1(repr((filas, contexto)).encode(), usedforsecurity=False).hexdigest()[:16]

