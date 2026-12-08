"""
Reglas de Designación diaria (versión 2, 18-nov-2026).
Las comparten la pantalla, la impresión, el Excel y Nuevo día para que siempre coincidan.
"""
import unicodedata
from collections import defaultdict
from datetime import date, timedelta

from django.db.models import Q
from django.utils import timezone

from core.models import Configuracion
from eficiencia.calendario import Calendario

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

Q_ACTIVA = Q(designacion__cerrada=False, fecha_cierre__isnull=True, cerrada_al_archivar=False)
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
    empaques = [t for t in tareas if not t.partida_id and t.operacion_madre.nombre == MADRE_EMPAQUETAR]
    ultimo = max((t.paso for t in tareas if t not in empaques), default=0)
    pendientes = [t.pk for t in empaques if not t.hecho and t.paso != ultimo + 1]
    if pendientes:
        ItemDesignacion.objects.filter(pk__in=pendientes).update(paso=ultimo + 1)


def tareas_activas():
    """Todo lo que no se ha archivado, no solo lo creado hoy (punto 1 de la pantalla)."""
    return (
        ItemDesignacion.objects.filter(Q_ACTIVA)
        .select_related(
            "quien", "pedido", "pedido__cliente", "partida", "maquina",
            "operacion_madre", "operacion_detallada__madre", "operacion_detallada__tiempo_fijo",
        )
        .prefetch_related("operacion_detallada__escalones", "pedido__partidas")
    )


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
    """Todas las personas activas, con o sin tareas. Libres = turno − asignados (rojo si es negativo)."""
    filas = []
    for operario in Operario.objects.filter(activo=True).order_by("orden", "nombre"):
        suyas = [t for t in tareas if t.quien_id == operario.pk]
        asignados = sum(t.minutos for t in suyas)
        hechos = sum(t.min_hechos_hoy for t in suyas)
        filas.append({
            "operario": operario,
            "asignados": asignados,
            "hechos": hechos,
            "libres": turno - asignados,
            "pct": min(round(hechos * 100 / asignados), 100) if asignados else 0,
            "tareas": len(suyas),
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
