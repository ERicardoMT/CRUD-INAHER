"""
Pedidos, en partes (auditoría 10-dic, arquitectura 5): listado, ficha, formulario, acciones y entregas.
Los permisos de cada acción vienen de core.permisos (capturar / borrar).
"""
from .acciones import archivar_pedidos, cambiar_estado, desarchivar_pedidos, detener, eliminar_pedidos
from .entregas import eliminar_entrega, registrar_entrega
from .ficha import PedidoDetailView, adjuntar, guardar_notas, imprimir_ficha, quitar_adjunto
from .formulario import PedidoCreateView, PedidoUpdateView, numero_disponible
from .listado import PedidoListView, bitacora, exportar_excel, imprimir_fichas, imprimir_listado, listado_pedidos
