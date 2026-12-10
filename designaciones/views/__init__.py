"""
Designación diaria · versión 2 (18-nov-2026), en partes (auditoría 10-dic, arquitectura 5):
- comun.py: datos de la pantalla, respuestas y Deshacer.
- pantalla.py: la pantalla, su refresco, Nuevo día, imprimir y exportar.
- tareas.py: edición en el renglón, agregar, editar, quitar, Pasar a mañana y Asignar persona.
- rutas.py: catálogos para los formularios y Cargar ruta.
Las reglas de cálculo viven en reglas.py y lo que cambia datos en servicios.py.
"""
from .pantalla import actualizar, designacion_hoy, exportar_excel, imprimir_lista, nuevo_dia
from .rutas import api_minutos_ruta, api_operaciones_detalladas, api_pedido_info, api_ruta_pedido, cargar_ruta
from .tareas import (
    agregar_item, asignar_persona, deshacer_quitar, editar_item, eliminar_item, guardar_campo, pasar_a_manana,
    quitar_seleccionadas, toggle_item_hecho,
)
