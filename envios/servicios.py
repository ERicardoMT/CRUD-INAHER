"""Reglas de Envíos: qué sale hoy, en qué paso va cada pedido y cómo se cierra un envío."""
from datetime import datetime, time, timedelta

from django.db import transaction
from django.db.models import Prefetch, Q
from django.utils import timezone

from designaciones.models import MADRE_EMPAQUETAR, ItemDesignacion
from pedidos.models import Entrega, EntregaPartida, MovimientoPedido, Pedido

from .models import Envio, FotoEnvio

# Horas de corte del día (se muestran arriba de «Por enviar hoy»)
HORAS_CORTE = [
    ("Mercado Libre", time(12, 30)),
    ("Guías", time(13, 0)),
    ("Paquetexpress", time(14, 50)),
]

POR_EMPACAR, EMPACADO, LISTO, ENVIADO = "por_empacar", "empacado", "listo", "enviado"
PASOS = [(POR_EMPACAR, "Por empacar"), (EMPACADO, "Empacado"), (LISTO, "Listo"), (ENVIADO, "Enviado")]


def horas_de_corte(ahora=None):
    """Las que ya pasaron, la siguiente (resaltada) y las que faltan."""
    ahora = timezone.localtime(ahora)
    lista, siguiente = [], False
    for nombre, hora in HORAS_CORTE:
        if hora <= ahora.time():
            estado = "paso"
        elif not siguiente:
            estado, siguiente = "siguiente", True
        else:
            estado = "falta"
        lista.append({"nombre": nombre, "hora": hora, "estado": estado})
    return lista


def tareas_empaque(pedido):
    """Las tareas Empaquetar vigentes del pedido (la copia de la jornada abierta, o la ya palomeada)."""
    return [t for t in pedido.items_designacion.all()
            if t.operacion_madre.nombre == MADRE_EMPAQUETAR and (t.hecho or not t.designacion.cerrada)
            and not (t.cerrada_al_archivar and not t.hecho)]


def empaque_de(pedido):
    """
    Por empacar / Empacado y quién lo empacó, según la tarea de la designación.
    Solo informa: el envío ya no espera la ✓ de Empaquetar (Control 03-dic); al enviar se palomea sola.
    """
    tareas = tareas_empaque(pedido)
    if not tareas:
        return {"estado": POR_EMPACAR, "texto": "Sin tarea de empaque"}
    if any(not t.hecho for t in tareas):
        return {"estado": POR_EMPACAR, "texto": "Empaque sin palomear (se palomea solo al enviar)"}
    hecha = max(tareas, key=lambda t: t.hecho_en or timezone.now())
    quien = hecha.quien.nombre if hecha.quien_id else (hecha.hecho_por or "sin nombre")
    return {"estado": EMPACADO, "texto": f"Empacó: {quien} (tarea)"}


def paso_de(envio, empaque):
    """En qué paso de la barra va: Por empacar → Empacado → Listo → Enviado."""
    if envio and envio.cerrado:
        return ENVIADO
    if envio and not envio.fotos_faltan and not envio.datos_faltan():
        return LISTO
    return empaque["estado"]


def _pedidos_con_tareas():
    tareas = ItemDesignacion.objects.select_related("operacion_madre", "quien", "designacion")
    return Pedido.objects.select_related("cliente").prefetch_related(
        "partidas", Prefetch("items_designacion", queryset=tareas),
        Prefetch("envios", queryset=Envio.objects.filter(cerrado_en__isnull=True).prefetch_related("fotos"),
                 to_attr="envio_abierto"),
    )


def pendientes_de_hoy(hoy=None):
    """
    Pedidos por enviar: sin archivar y sin entregar, que salen hoy (o ya debían salir),
    que ya están empacados o que ya tienen un envío empezado.
    """
    hoy = hoy or timezone.localdate()
    empacar = Q(items_designacion__operacion_madre__nombre=MADRE_EMPAQUETAR, items_designacion__hecho=True)
    pedidos = (_pedidos_con_tareas()
               .filter(archivado=False).exclude(estado=Pedido.Estado.ENTREGADO)
               .filter(Q(fecha_salida__lte=hoy) | empacar | Q(envios__cerrado_en__isnull=True))
               .distinct())
    filas = []
    for p in pedidos:
        envio = p.envio_abierto[0] if p.envio_abierto else None
        empaque = empaque_de(p)
        filas.append({
            "pedido": p, "envio": envio, "empaque": empaque, "paso": paso_de(envio, empaque),
            "fotos_faltan": len(envio.fotos_faltan) if envio else 2, "cerrado": False,
        })
    orden = {EMPACADO: 0, LISTO: 0, POR_EMPACAR: 1}
    filas.sort(key=lambda f: (orden.get(f["paso"], 2), f["pedido"].fecha_salida or hoy, f["pedido"].numero))
    return filas


def separar_por_salida(filas, hoy=None):
    """
    «Hoy y atrasados» (sale hoy, ya debía salir o no tiene fecha) y «Los que siguen»
    (empacados o con envío empezado que salen después) (A11, 09-dic).
    """
    hoy = hoy or timezone.localdate()
    ya, despues = [], []
    for fila in filas:
        salida = fila["pedido"].fecha_salida
        (despues if salida and salida > hoy else ya).append(fila)
    return ya, despues


def salieron_hoy(hoy=None):
    """Entregas registradas hoy (desde Envíos o desde la ficha del pedido)."""
    hoy = hoy or timezone.localdate()
    inicio = timezone.make_aware(datetime.combine(hoy, time.min))
    return historial().filter(registrada_en__gte=inicio, registrada_en__lt=inicio + timedelta(days=1))


def historial():
    return (Entrega.objects.select_related("pedido__cliente")
            .prefetch_related(Prefetch("envios", queryset=Envio.objects.prefetch_related("fotos")))
            .order_by("-registrada_en", "-id"))


def de_los_tipos(entregas, tipos):
    """
    Solo las entregas de los tipos de envío que ve quien consulta (10-dic).
    Las registradas en la ficha del pedido (sin envío) cuentan como locales si «el cliente recoge».
    """
    if set(tipos) >= set(Envio.Tipo.values):
        return entregas
    if not tipos:
        return entregas.none()
    recoge = Q(paqueteria=Entrega.Paqueteria.CLIENTE_RECOGE)
    sin_envio = Q(envios__isnull=True) & (recoge if Envio.Tipo.LOCAL in tipos else ~recoge)
    return entregas.filter(Q(envios__tipo__in=tipos) | sin_envio).distinct()


def fila_historial(entrega):
    """Cada envío con sus fotos; los que no tienen, en rojo."""
    envio = entrega.envios.all()[0] if entrega.envios.all() else None
    if envio:
        fotos = len(envio.fotos.all())
        local = envio.tipo == Envio.Tipo.LOCAL
    else:
        fotos = 1 if entrega.acuse else 0
        local = entrega.paqueteria == Entrega.Paqueteria.CLIENTE_RECOGE
    if local:
        detalle = f"Local · recogió {entrega.recibe}" if entrega.recibe else "Local"
    else:
        detalle = " · ".join(filter(None, [entrega.paqueteria_nombre, entrega.guia]))
    return {"entrega": entrega, "envio": envio, "fotos": fotos, "local": local, "detalle": detalle}


# ---------------------------------------------------------------- cerrar

@transaction.atomic
def cerrar(envio, quien):
    """
    Marcar como enviado (foráneo) o entregado (local). Registra la entrega del pedido
    con lo que falta por entregar: es la misma que se ve en «Enviado» de la ficha.
    Si ya se había registrado desde la ficha, se liga a esa.
    """
    pedido = Pedido.objects.prefetch_related(
        "partidas__entregas", "entregas", "items_designacion__operacion_madre", "items_designacion__designacion",
    ).get(pk=envio.pedido_id)
    # Si ya salió, ya se empacó: la tarea Empaquetar pendiente se palomea sola con quien envía
    for tarea in tareas_empaque(pedido):
        tarea.poner_check(True, quien)
    foraneo = envio.tipo == Envio.Tipo.FORANEO
    if pedido.cantidad_por_entregar:
        entrega = Entrega.objects.create(
            pedido=pedido, cantidad=pedido.cantidad_por_entregar,
            paqueteria=envio.paqueteria if foraneo else Entrega.Paqueteria.CLIENTE_RECOGE,
            paqueteria_otra=envio.paqueteria_otra if foraneo and envio.paqueteria == Envio.Paqueteria.OTRA else "",
            guia=envio.guia if foraneo else "",
            recibe="" if foraneo else envio.recoge,
            nota=envio.nota, registrada_por=quien,
        )
        EntregaPartida.objects.bulk_create(
            EntregaPartida(entrega=entrega, partida=p, cantidad=p.faltan) for p in pedido.partidas.all() if p.faltan
        )
        pedido.actualizar_por_entregas()
        MovimientoPedido.registrar(pedido, MovimientoPedido.Accion.ENTREGA, quien,
                                   f"{'Enviado' if foraneo else 'Entregado'} desde Envíos · {entrega}")
    else:
        entrega = pedido.entregas.filter(envios__isnull=True).order_by("-registrada_en", "-id").first()
    envio.entrega = entrega
    envio.cerrado_en = timezone.now()
    envio.cerrado_por = quien
    envio.save(update_fields=["entrega", "cerrado_en", "cerrado_por"])
    envio.pasar_guia_a_la_entrega()
    return envio


def _deshacer_entrega(envio, quien, detalle):
    if envio.entrega_id:
        envio.entrega.quitar(quien, f"{detalle} · {envio.entrega}")


@transaction.atomic
def regresar(envio, quien):
    """Administrador: deshace «Enviado/Entregado». El envío vuelve a «Por enviar hoy» con sus datos y fotos."""
    _deshacer_entrega(envio, quien, "Envío regresado a «Por enviar»")
    envio.entrega, envio.cerrado_en, envio.cerrado_por = None, None, ""
    envio.save(update_fields=["entrega", "cerrado_en", "cerrado_por"])


@transaction.atomic
def eliminar(envio, quien):
    """Administrador: borra el envío con sus fotos y, si ya había salido, su entrega."""
    _deshacer_entrega(envio, quien, "Envío eliminado")
    for f in envio.fotos.all():
        f.imagen.delete(save=False)
    envio.delete()


def guia_desde_la_ficha(entrega):
    """Cuando se registra «Enviado» en la ficha del pedido, la guía aparece sola en su envío abierto."""
    if not entrega.guia:
        return
    envio = Envio.objects.filter(pedido=entrega.pedido, cerrado_en__isnull=True, tipo=Envio.Tipo.FORANEO).first()
    if envio and not envio.guia:
        envio.guia = entrega.guia
        if not envio.paqueteria and entrega.paqueteria in Envio.Paqueteria.values:
            envio.paqueteria, envio.paqueteria_otra = entrega.paqueteria, entrega.paqueteria_otra
        envio.save(update_fields=["guia", "paqueteria", "paqueteria_otra"])


def quitar_foto(envio, tipo):
    """Borra la foto de ese tipo y su archivo. Devuelve True si había una."""
    anterior = envio.fotos.filter(tipo=tipo).first()
    if not anterior:
        return False
    anterior.imagen.delete(save=False)
    anterior.delete()
    return True


def guardar_foto(envio, tipo, archivo, quien):
    from pedidos.fotos import comprimir_foto

    quitar_foto(envio, tipo)  # una foto por tipo: la nueva reemplaza a la anterior
    return FotoEnvio.objects.create(envio=envio, tipo=tipo, imagen=comprimir_foto(archivo), tomada_por=quien)
