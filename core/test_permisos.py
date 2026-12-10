"""
Recorre todas las URL del sistema con un usuario Captura y otro Trabajador (auditoría 10-dic, 1.2 y arquitectura 3).

- Cada URL nueva tiene que quedar clasificada aquí: en CAMBIAN_DATOS (y, si Captura puede, en CAPTURA_PUEDE)
  o en SOLO_LECTURA. Así nadie agrega una acción sin pensar quién puede usarla.
- Captura no puede usar ninguna acción que cambie datos salvo las de CAPTURA_PUEDE.
- El Trabajador (personal de piso) no entra a nada fuera de sus pantallas, ni a las fotos de otros módulos.
"""
from django.contrib.auth.models import User
from django.contrib.messages import get_messages
from django.test import Client, TestCase
from django.urls import URLPattern, URLResolver, get_resolver, reverse

from designaciones.models import Operario

from .permisos import SIN_PERMISO
from .usuarios import CAPTURA, TRABAJADOR, asignar_rol

CAMBIAN_DATOS = {
    # Catálogos, configuración y usuarios
    "core:guardar_configuracion", "core:madre_nueva", "core:madre", "core:guardar_catalogo", "core:eliminar_catalogo",
    "core:ruta_familia_nueva", "core:ruta_familia", "core:ruta_paso_nuevo", "core:ruta_paso", "core:ruta_paso_activo",
    "core:ruta_paso_quitar", "core:guardar_tarifas", "core:agregar_dia", "core:quitar_dia", "core:usuario_nuevo",
    "core:usuario_editar", "core:usuario_contrasena", "core:usuario_baja", "core:usuario_reactivar",
    "core:permiso_piso_cambiar",
    # Pedidos
    "pedidos:crear", "pedidos:editar", "pedidos:cambiar_estado", "pedidos:detener", "pedidos:registrar_entrega",
    "pedidos:eliminar_entrega", "pedidos:eliminar", "pedidos:eliminar_seleccionados", "pedidos:archivar",
    "pedidos:desarchivar", "pedidos:notas", "pedidos:adjuntar", "pedidos:quitar_adjunto",
    # Envíos
    "envios:tipo", "envios:ficha", "envios:quitar_foto", "envios:regresar", "envios:eliminar",
    # Designación
    "designaciones:agregar_item", "designaciones:toggle_hecho", "designaciones:guardar_campo",
    "designaciones:editar_item", "designaciones:eliminar_item", "designaciones:quitar_seleccionadas",
    "designaciones:deshacer_quitar", "designaciones:pasar_a_manana", "designaciones:asignar_persona",
    "designaciones:nuevo_dia", "designaciones:api_minutos_ruta", "designaciones:cargar_ruta",
    "designaciones:editar_ruta_pedido", "designaciones:eliminar_ruta_pedido",
    # Mi lista (solo las tareas propias)
    "mi_lista_marcar", "mi_lista_piezas",
    # Estudio de tiempos
    "tiempos:nueva", "tiempos:editar", "tiempos:borrar", "tiempos:parametros", "tiempos:aprobar",
    "tiempos:tiempo_fijo", "tiempos:agregar_nueva", "tiempos:importar", "tiempos:deshacer_importacion",
    # Archivo, Eficiencia, Vulcanizado y Borrados
    "archivo:facturado", "archivo:pagado", "archivo:quitar_pago",
    "eficiencia:min_real", "eficiencia:cambiar_estandar",
    "vulcanizado:captura", "vulcanizado:cancelar_dia", "vulcanizado:firmar", "vulcanizado:molde_nuevo",
    "vulcanizado:molde", "vulcanizado:importar", "vulcanizado:importar_fotos",
    "borrados:restaurar", "borrados:borrar",
}

# Lo que Captura sí cambia: capturar pedidos sin borrarlos (decisión del 10-dic)
CAPTURA_PUEDE = {
    "pedidos:crear", "pedidos:editar", "pedidos:cambiar_estado", "pedidos:detener", "pedidos:registrar_entrega",
    "pedidos:notas", "pedidos:adjuntar",
}
# Las de Mi lista se protegen por dueño: con tareas de otro responden 404
POR_DUENO = {"mi_lista_marcar", "mi_lista_piezas"}

SOLO_LECTURA = {
    "core:inicio", "core:entrar", "core:salir", "core:catalogos", "core:rutas", "core:usuarios", "core:permisos_piso",
    "core:modulo_pendiente",
    "pedidos:lista", "pedidos:detalle", "pedidos:imprimir_ficha", "pedidos:imprimir_listado",
    "pedidos:imprimir_fichas", "pedidos:exportar_excel", "pedidos:bitacora", "pedidos:numero_disponible",
    "envios:hoy", "envios:historial", "envios:ver_entrega", "envios:elegir",
    "designaciones:hoy", "designaciones:actualizar", "designaciones:imprimir_lista", "designaciones:exportar_excel",
    "designaciones:api_operaciones_detalladas", "designaciones:api_pedido_info", "designaciones:api_ruta_pedido",
    "designaciones:api_catalogo_rutas",
    "mi_lista",
    "tiempos:lista", "tiempos:exportar", "tiempos:operaciones", "tiempos:exportar_operaciones", "tiempos:operacion",
    "archivo:pedidos", "archivo:imprimir", "archivo:exportar", "archivo:buscar", "archivo:tareas",
    "archivo:designacion", "archivo:exportar_tareas",
    "eficiencia:tareas", "eficiencia:operaciones", "eficiencia:minutos", "eficiencia:direccion",
    "eficiencia:exportar_todo", "eficiencia:exportar",
    "lista_trabajo:lista", "lista_trabajo:imprimir", "lista_trabajo:exportar",
    "vulcanizado:plan", "vulcanizado:captura_estado", "vulcanizado:reporte", "vulcanizado:bitacora",
    "vulcanizado:hoja", "vulcanizado:estadisticas", "vulcanizado:moldes", "vulcanizado:exportar",
    "borrados:lista",
}

VALORES = {"tipo": "maquina", "fecha": "2026-12-10", "clave": "foraneo", "tabla": "tareas", "slug": "eficiencia"}


def _rutas(patrones=None, espacio=""):
    """(nombre completo, patrón) de todas las URL con nombre."""
    for p in get_resolver().url_patterns if patrones is None else patrones:
        if isinstance(p, URLResolver):
            yield from _rutas(p.url_patterns, f"{espacio}{p.namespace}:" if p.namespace else espacio)
        elif isinstance(p, URLPattern) and p.name:
            yield f"{espacio}{p.name}", p


def _url(nombre, patron):
    argumentos = {
        clave: 999999 if type(conv).__name__ == "IntConverter" else VALORES.get(clave, "x")
        for clave, conv in patron.pattern.converters.items()
    }
    return reverse(nombre, kwargs=argumentos)


def _negado(respuesta):
    return respuesta.status_code == 403 or any(m.message == SIN_PERMISO for m in get_messages(respuesta.wsgi_request))


class PermisosPorUrlTests(TestCase):

    @classmethod
    def setUpTestData(cls):
        cls.captura = User.objects.create_user("denisse", password="Clave-segura-123", first_name="Denisse")
        asignar_rol(cls.captura, CAPTURA)
        cls.trabajador = User.objects.create_user("noe", password="Clave-segura-123", first_name="Noe")
        Operario.objects.create(nombre="Noe", usuario=cls.trabajador)
        asignar_rol(cls.trabajador, TRABAJADOR)
        cls.rutas = dict(_rutas())

    def test_todas_las_url_estan_clasificadas(self):
        sin_clasificar = set(self.rutas) - CAMBIAN_DATOS - SOLO_LECTURA
        self.assertFalse(sin_clasificar, f"Clasifica estas URL en core/test_permisos.py: {sorted(sin_clasificar)}")
        self.assertFalse(CAMBIAN_DATOS & SOLO_LECTURA)
        self.assertLessEqual(CAPTURA_PUEDE, CAMBIAN_DATOS)

    def pedir(self, usuario, url):
        """Cada petición con su propia sesión: los avisos de una no se cuelan en la siguiente."""
        cliente = Client()
        cliente.force_login(usuario)
        return cliente.post(url, {})

    def test_captura_solo_cambia_lo_que_le_toca(self):
        dejadas, negadas = [], []
        for nombre in sorted(CAMBIAN_DATOS):
            respuesta = self.pedir(self.captura, _url(nombre, self.rutas[nombre]))
            if nombre in CAPTURA_PUEDE:
                if _negado(respuesta):
                    negadas.append(nombre)
            elif not (_negado(respuesta) or (nombre in POR_DUENO and respuesta.status_code == 404)):
                dejadas.append(f"{nombre} ({respuesta.status_code})")
        self.assertFalse(dejadas, f"Captura pudo usar acciones que no le tocan: {dejadas}")
        self.assertFalse(negadas, f"A Captura se le negaron acciones de su rol: {negadas}")

    def test_trabajador_solo_entra_a_su_lista(self):
        self.client.force_login(self.trabajador)
        su_lista = reverse("mi_lista")
        dejadas = []
        for nombre, patron in sorted(self.rutas.items()):
            if nombre in {"mi_lista", "core:salir", "core:entrar"} or nombre in POR_DUENO:
                continue
            respuesta = self.client.post(_url(nombre, patron), {})
            if not (respuesta.status_code == 302 and respuesta["Location"] == su_lista):
                dejadas.append(f"{nombre} ({respuesta.status_code})")
        self.assertFalse(dejadas, f"El trabajador entró a pantallas que no son suyas: {dejadas}")

    def test_trabajador_no_ve_fotos_de_otros_modulos(self):
        self.client.force_login(self.trabajador)
        for ruta in ("/media/pedidos/adjuntos/2026/12/x.pdf", "/media/acuses/2026/12/x.jpg",
                     "/media/envios/2026/12/x.jpg", "/media/envios/../pedidos/adjuntos/x.pdf"):
            with self.subTest(ruta=ruta):
                respuesta = self.client.get(ruta)
                self.assertEqual(respuesta.status_code, 302)
                self.assertEqual(respuesta["Location"], reverse("mi_lista"))
