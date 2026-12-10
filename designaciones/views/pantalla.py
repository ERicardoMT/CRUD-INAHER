"""La pantalla de Designación diaria, su refresco, Nuevo día, imprimir y exportar."""
from django.contrib import messages
from django.http import HttpResponse, JsonResponse
from django.shortcuts import render
from django.utils import timezone
from django.views.decorators.http import require_GET, require_POST
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from core.excel import fila_segura, guardar
from core.roles import IMPRIMIR, NUEVO_DIA, requiere

from .. import reglas, servicios
from ..forms import ItemDesignacionForm
from ..models import DesignacionDia
from .comun import BORRAR_SIN_ESCRIBIR, a_la_pantalla, datos_pantalla, deshacer_vigente, fragmentos, pedidos_para_ruta


def designacion_hoy(request):
    # Solo lee: las jornadas adelantadas (A14) las acomoda Nuevo día; las viejas, la migración 0020
    datos = datos_pantalla(request)
    jornada = reglas.jornada_activa()
    datos.update({
        "designacion": jornada,
        "hoy": timezone.localdate(),
        "form_item": ItemDesignacionForm(),
        "pedidos_ruta": pedidos_para_ruta(),
        "siguiente_fecha": reglas.siguiente_jornada(jornada),
        # Opciones › Cambiar día: abre el día anterior (solo consulta) en Archivo › Designación diaria
        "dia_anterior": DesignacionDia.objects.filter(fecha__lt=jornada.fecha)
                        .order_by("-fecha").values_list("fecha", flat=True).first(),
        "deshacer": deshacer_vigente(request),
        "borrar_sin_escribir": BORRAR_SIN_ESCRIBIR,
        "firma": reglas.firma(),
    })
    return render(request, "designaciones/designacion_hoy.html", datos)


@require_GET
def actualizar(request):
    """
    La pantalla lo pide sola cada rato: así se ve lo que palomean o anotan desde «Mi lista» sin recargar.
    Si la firma que manda la pantalla es la de ahora, no hubo cambios: responde sin volver a armar la tabla.
    """
    firma = request.GET.get("firma", "")
    if firma and firma == reglas.firma():
        return JsonResponse({"ok": True, "sin_cambios": True, "firma": firma})
    return JsonResponse(fragmentos(request))


@require_POST
@requiere(NUEVO_DIA)
def nuevo_dia(request):
    siguiente, archivadas, con_avance, sin_avance = servicios.cerrar_dia()
    messages.success(
        request,
        f"Día cerrado: {archivadas} tarea(s) con ✓ y {con_avance} avance(s) al Archivo. "
        f"Quedan {con_avance + sin_avance} tarea(s) para el {siguiente:%d/%m/%Y}.",
    )
    return a_la_pantalla(request)


# ---------------------------------------------------------------- imprimir y exportar (regla 8)

@requiere(IMPRIMIR)
def imprimir_lista(request):
    datos = datos_pantalla(request)
    datos.update({
        "ahora": timezone.localtime(),
        "orden_nombre": reglas.ORDENES[datos["orden"]][0].lower(),
    })
    return render(request, "designaciones/imprimir_lista.html", datos)


@requiere(IMPRIMIR)
def exportar_excel(request):
    """Todas las tareas del día, sin aplicar el buscador. Números como número, fechas como fecha."""
    datos = datos_pantalla(request)
    ahora = timezone.localtime()
    wb = Workbook()
    ws = wb.active
    ws.title = "Designación"
    ws.append([f"INAHER · Designación diaria · {ahora:%d/%m/%Y %H:%M}"])
    ws["A1"].font = Font(bold=True, size=14)
    ws.append([f"Orden: {reglas.ORDENES[datos['orden']][0].lower()} · {len(datos['tareas'])} tarea(s)"])
    ws.append([])
    encabezados = [
        "Quién", "# Pedido", "Paso", "Producto", "Partida", "Notas del pedido", "Operación madre",
        "Operación detallada", "Máquina", "Detalle", "Cant", "Min", "✓", "Hechas", "Faltan",
        "Min restantes", "Fecha salida", "Alerta", "Estado",
    ]
    ws.append(encabezados)
    fila_enc = ws.max_row
    for celda in ws[fila_enc]:
        celda.font = Font(bold=True)
        celda.fill = PatternFill("solid", fgColor="E8EEF6")

    for t in datos["tareas"]:
        numero = t.pedido.numero if t.pedido_id else "STOCK"
        ws.append(fila_segura([
            t.quien.nombre if t.quien_id else "",
            int(numero) if numero.isdigit() else numero,
            t.paso or None,
            t.producto,
            t.partida_texto,
            t.notas_pedido,
            t.operacion_madre.nombre,
            t.operacion_detallada.nombre,
            t.maquina.nombre if t.maquina_id else "",
            t.detalle,
            t.cantidad,
            None if t.sin_tiempo else t.minutos,
            "✓" if t.hecho else "",
            t.hechas if t.lleva_hechas else None,
            t.faltan if t.lleva_hechas else None,
            t.min_restantes,
            t.pedido.fecha_salida if t.pedido_id else None,
            t.alerta_info["texto"] if t.alerta_info else "",
            t.estado_texto,
        ]))
    for fila in ws.iter_rows(min_row=fila_enc + 1):
        fila[16].number_format = "DD/MM/YYYY"
        for i in (3, 7):
            fila[i].alignment = Alignment(wrap_text=True, vertical="top")
    for i, ancho in enumerate([12, 10, 6, 34, 14, 26, 26, 40, 22, 26, 7, 7, 4, 8, 8, 10, 12, 11, 18], start=1):
        ws.column_dimensions[get_column_letter(i)].width = ancho
    ws.freeze_panes = ws.cell(row=fila_enc + 1, column=1)
    ws.auto_filter.ref = f"A{fila_enc}:{get_column_letter(len(encabezados))}{ws.max_row}"

    respuesta = HttpResponse(content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    respuesta["Content-Disposition"] = f'attachment; filename="designacion_{ahora:%Y%m%d_%H%M}.xlsx"'
    guardar(wb, respuesta)
    return respuesta
