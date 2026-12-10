"""
Prueba de seguridad de todo el sistema (10-dic-2026): se ataca como lo haría alguien de fuera o de dentro.

- Sin sesión no se abre nada (ni pantallas ni archivos subidos).
- Cabeceras de seguridad y cookies.
- CSRF: ninguna acción se hace sin el token del formulario.
- Inyección: XSS guardado en los datos, fórmulas en los Excel, SQL y basura en los parámetros (nunca un 500).
- Archivos: rutas con «..», archivos disfrazados de foto, bombas de descompresión y PDF falsos.
- Sesión: redirección abierta al entrar, cambio de contraseña, baja, escalar privilegios.
"""
import shutil
import tempfile
from io import BytesIO

from django.contrib.auth.models import User
from django.contrib.messages import get_messages
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from openpyxl import load_workbook
from PIL import Image

from designaciones.models import DesignacionDia, ItemDesignacion, OperacionDetallada, OperacionMadre, Operario
from envios.models import Envio, FotoEnvio
from pedidos.models import AdjuntoPedido, Cliente, PartidaPedido, Pedido

from .test_permisos import CAMBIAN_DATOS, VALORES, _rutas
from .usuarios import ADMINISTRADOR, CAPTURA, TRABAJADOR, asignar_rol

CLAVE = "Clave-segura-123"
MEDIA = tempfile.mkdtemp()

XSS = '<script>alert("xss")</script>'
XSS_ATRIBUTO = '"><img src=x onerror=alert(1)>'
FORMULA = '=HYPERLINK("http://x.invalid","INYECCION")'
# Basura en todos los parámetros que leen las pantallas
BASURA = {
    "q": "' OR '1'='1' -- \x00", "fecha": "2026-13-45", "desde": "0000-00-00", "hasta": "abc", "dia": "-1",
    "page": "-1", "pagina": "99999999999999999999", "ver": "../../etc/passwd", "orden": "1;DROP TABLE x",
    "tipo": "<x>", "rango": "1e309", "estado": "NaN", "turno": "%", "id": "[]", "anio": "99999", "mes": "13",
    "persona": "x", "maquina": "-0", "familia": "\\", "semana": "2026-W99", "campo": "__class__",
}


def _url(nombre, patron, pk):
    """La URL con el pk del pedido (o el id dado) en cada número, y valores de ejemplo en lo demás."""
    argumentos = {
        clave: pk if type(conv).__name__ == "IntConverter" else VALORES.get(clave, "x")
        for clave, conv in patron.pattern.converters.items()
    }
    return reverse(nombre, kwargs=argumentos)


def _png(ancho=40, alto=30):
    salida = BytesIO()
    Image.new("1", (ancho, alto)).save(salida, "PNG")
    return salida.getvalue()


@override_settings(MEDIA_ROOT=MEDIA)
class SeguridadTests(TestCase):

    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(MEDIA, ignore_errors=True)

    @classmethod
    def setUpTestData(cls):
        cls.jefe = User.objects.create_superuser("jefe", "j@x.mx", CLAVE)
        cls.admin = User.objects.create_user("marcos", password=CLAVE, first_name="Marcos")
        asignar_rol(cls.admin, ADMINISTRADOR)
        cls.captura = User.objects.create_user("denisse", password=CLAVE, first_name="Denisse")
        asignar_rol(cls.captura, CAPTURA)
        cls.trabajador = User.objects.create_user("noe", password=CLAVE, first_name="Noé")
        asignar_rol(cls.trabajador, TRABAJADOR)

        # Datos «envenenados»: se guardan directo (sin las validaciones de los formularios),
        # como si hubieran entrado por otro camino. Las pantallas tienen que mostrarlos sin ejecutarlos.
        hoy = timezone.localdate()
        cliente = Cliente.objects.create(nombre=XSS)
        cls.pedido = Pedido.objects.create(numero="9001", cliente=cliente, fecha_salida=hoy,
                                           descripcion=FORMULA, notas=XSS_ATRIBUTO)
        PartidaPedido.objects.create(pedido=cls.pedido, cantidad=3, descripcion=FORMULA)
        cls.pedido.actualizar_resumen()
        cls.noe = Operario.objects.create(nombre=XSS_ATRIBUTO, usuario=cls.trabajador)
        cls.otro = Operario.objects.create(nombre="Ángel")
        madre = OperacionMadre.objects.create(nombre="Empaquetar")
        detallada = OperacionDetallada.objects.create(madre=madre, nombre=XSS)
        cls.dia = DesignacionDia.objects.create(fecha=hoy)
        cls.tarea_ajena = ItemDesignacion.objects.create(
            designacion=cls.dia, pedido=cls.pedido, quien=cls.otro, paso=1,
            operacion_madre=madre, operacion_detallada=detallada, cantidad=3,
        )
        cls.envio = Envio.objects.create(pedido=cls.pedido, tipo=Envio.Tipo.FORANEO, nota=XSS)
        cls.rutas = dict(_rutas())

    def entrar(self, user, **kwargs):
        cliente = Client(raise_request_exception=False, **kwargs)
        cliente.force_login(user)
        return cliente

    # ------------------------------------------------------------ sin sesión

    def test_sin_sesion_no_se_abre_nada(self):
        anonimo = Client(raise_request_exception=False)
        entrar = reverse("core:entrar")
        for nombre, patron in self.rutas.items():
            if nombre in ("core:entrar", "core:salir"):
                continue
            url = _url(nombre, patron, self.pedido.pk)
            for metodo in (anonimo.get, anonimo.post):
                r = metodo(url)
                with self.subTest(url=url, metodo=metodo.__name__):
                    self.assertEqual(r.status_code, 302)
                    self.assertTrue(r["Location"].startswith(entrar))
        for archivo in ("/media/pedidos/adjuntos/x.pdf", "/media/envios/x.jpg", "/media/../config/settings.py"):
            r = anonimo.get(archivo)
            with self.subTest(archivo=archivo):
                self.assertEqual(r.status_code, 302)

    # ------------------------------------------------------------ cabeceras y cookies

    def test_cabeceras_de_seguridad(self):
        r = Client().get(reverse("core:entrar"))
        csp = r["Content-Security-Policy"]
        script = next(d for d in csp.split(";") if d.strip().startswith("script-src"))
        self.assertNotIn("unsafe-inline", script)
        self.assertNotIn("unsafe-eval", script)
        self.assertIn("frame-ancestors 'none'", csp)
        self.assertIn("object-src 'none'", csp)
        self.assertEqual(r["X-Frame-Options"], "DENY")
        self.assertEqual(r["X-Content-Type-Options"], "nosniff")
        self.assertEqual(r["Referrer-Policy"], "same-origin")
        self.assertIn("Permissions-Policy", r)

    def test_cookies_de_sesion(self):
        cliente = Client()
        cliente.get(reverse("core:entrar"))
        r = cliente.post(reverse("core:entrar"), {"username": "marcos", "password": CLAVE})
        sesion = r.cookies["sessionid"]
        self.assertTrue(sesion["httponly"])
        self.assertEqual(sesion["samesite"], "Lax")
        self.assertTrue(cliente.cookies["csrftoken"]["httponly"])

    # ------------------------------------------------------------ CSRF

    def test_ninguna_accion_sin_token_csrf(self):
        cliente = self.entrar(self.jefe, enforce_csrf_checks=True)
        antes = (Pedido.objects.count(), Envio.objects.count(), ItemDesignacion.objects.count(), User.objects.count())
        for nombre in sorted(CAMBIAN_DATOS):
            url = _url(nombre, self.rutas[nombre], self.pedido.pk)
            r = cliente.post(url, {"x": "1"})
            with self.subTest(url=url):
                caduco = any("caducado" in m.message for m in get_messages(r.wsgi_request))
                self.assertTrue(r.status_code == 403 or caduco, r.status_code)
            r = cliente.post(url, {"x": "1"}, headers={"x-requested-with": "XMLHttpRequest"})
            with self.subTest(url=url, ajax=True):
                self.assertEqual(r.status_code, 403)
        despues = (Pedido.objects.count(), Envio.objects.count(), ItemDesignacion.objects.count(), User.objects.count())
        self.assertEqual(antes, despues)

    def test_csrf_vencido_no_redirige_fuera(self):
        cliente = self.entrar(self.jefe, enforce_csrf_checks=True)
        r = cliente.post(reverse("pedidos:notas", args=[self.pedido.pk]), headers={"referer": "https://malo.example/"})
        self.assertEqual(r.status_code, 302)
        self.assertNotIn("malo.example", r["Location"])

    # ------------------------------------------------------------ XSS, fórmulas y basura en parámetros

    def test_xss_guardado_no_se_ejecuta_en_ninguna_pantalla(self):
        cliente = self.entrar(self.jefe)
        for nombre, patron in self.rutas.items():
            if nombre == "core:salir":
                continue
            url = _url(nombre, patron, self.pedido.pk)
            r = cliente.get(url)
            with self.subTest(url=url):
                self.assertNotEqual(r.status_code, 500)
                if "text/html" in r.get("Content-Type", ""):
                    html = r.content.decode("utf-8", "replace")
                    self.assertNotIn('<script>alert("xss")', html)
                    self.assertNotIn("<img src=x onerror", html)

    def test_excel_no_convierte_texto_en_formula(self):
        """Un dato que empieza con «=» no debe volverse fórmula en los Excel que se descargan."""
        cliente = self.entrar(self.jefe)
        revisados = 0
        for nombre, patron in self.rutas.items():
            if "export" not in nombre and "hoja" not in nombre:
                continue
            r = cliente.get(_url(nombre, patron, self.pedido.pk))
            if r.status_code != 200 or "spreadsheet" not in r.get("Content-Type", ""):
                continue
            revisados += 1
            libro = load_workbook(BytesIO(b"".join(r.streaming_content) if r.streaming else r.content))
            for hoja in libro.worksheets:
                for fila in hoja.iter_rows():
                    for celda in fila:
                        with self.subTest(export=nombre, celda=celda.coordinate):
                            self.assertFalse(celda.data_type == "f" and "INYECCION" in str(celda.value),
                                             f"{nombre} {hoja.title}!{celda.coordinate} = {celda.value}")
        self.assertGreater(revisados, 3)

    def test_basura_en_parametros_nunca_da_500(self):
        for usuario in (self.jefe, self.captura, self.trabajador):
            cliente = self.entrar(usuario)
            for nombre, patron in self.rutas.items():
                if nombre == "core:salir":
                    continue
                url = _url(nombre, patron, self.pedido.pk)
                for metodo in (cliente.get, cliente.post):
                    r = metodo(url, BASURA)
                    with self.subTest(usuario=usuario.username, url=url, metodo=metodo.__name__):
                        self.assertLess(r.status_code, 500)

    def test_ids_que_no_existen_o_absurdos(self):
        cliente = self.entrar(self.jefe)
        for nombre, patron in self.rutas.items():
            if not any(type(c).__name__ == "IntConverter" for c in patron.pattern.converters.values()):
                continue
            for pk in (0, 2**31, 2**63 - 1):
                url = _url(nombre, patron, pk)
                for metodo in (cliente.get, cliente.post):
                    r = metodo(url)
                    with self.subTest(url=url, metodo=metodo.__name__):
                        self.assertLess(r.status_code, 500)

    # ------------------------------------------------------------ archivos

    def test_rutas_con_puntos_no_salen_de_media(self):
        cliente = self.entrar(self.jefe)
        for ruta in ("/media/../config/settings.py", "/media/..%2Fconfig%2Fsettings.py", "/media/%2e%2e/.env",
                     "/media/....//....//.env", "/media/C:/Windows/win.ini", "/media//etc/passwd"):
            r = cliente.get(ruta)
            with self.subTest(ruta=ruta):
                self.assertNotEqual(r.status_code, 200)
                self.assertNotIn(b"SECRET_KEY", b"".join(r.streaming_content) if r.streaming else r.content)

    def test_foto_de_envio_disfrazada_o_bomba(self):
        cliente = self.entrar(self.jefe)
        url = reverse("envios:ficha", args=[self.envio.pk])
        disfraces = {
            "html.jpg": b"<html><script>alert(1)</script></html>",
            "svg.png": b'<svg xmlns="http://www.w3.org/2000/svg" onload="alert(1)"/>',
            "vacia.jpg": b"",
            "bomba.png": _png(20000, 20000),  # 400 millones de píxeles en unos KB
        }
        for nombre, contenido in disfraces.items():
            r = cliente.post(url, {"foto_PRODUCTO": SimpleUploadedFile(nombre, contenido, content_type="image/jpeg")})
            with self.subTest(archivo=nombre):
                self.assertLess(r.status_code, 500)
                self.assertFalse(FotoEnvio.objects.exists())

    def test_adjunto_de_pedido_solo_foto_o_pdf_de_verdad(self):
        cliente = self.entrar(self.admin)
        url = reverse("pedidos:adjuntar", args=[self.pedido.pk])
        malos = {
            "pagina.html": b"<script>alert(1)</script>",
            "falso.pdf": b"<html>no soy pdf</html>",
            "programa.exe": b"MZ\x90\x00",
            "foto.svg": b'<svg xmlns="http://www.w3.org/2000/svg" onload="alert(1)"/>',
            "doble.pdf.html": b"%PDF-1.4",
            "bomba.png": _png(20000, 20000),
        }
        for nombre, contenido in malos.items():
            r = cliente.post(url, {"archivo": SimpleUploadedFile(nombre, contenido)})
            with self.subTest(archivo=nombre):
                self.assertLess(r.status_code, 500)
                self.assertFalse(AdjuntoPedido.objects.exists())
        cliente.post(url, {"archivo": SimpleUploadedFile("buena.png", _png())})
        self.assertEqual(AdjuntoPedido.objects.count(), 1)

    # ------------------------------------------------------------ sesión y privilegios

    def test_entrar_no_redirige_a_otro_sitio(self):
        for siguiente in ("https://malo.example/", "//malo.example/", "/\\malo.example/", "https:malo.example"):
            cliente = Client()
            r = cliente.post(reverse("core:entrar") + f"?next={siguiente}",
                             {"username": "marcos", "password": CLAVE, "next": siguiente})
            with self.subTest(next=siguiente):
                self.assertEqual(r.status_code, 302)
                self.assertNotIn("malo.example", r["Location"])

    def test_mensaje_de_error_no_revela_si_el_usuario_existe(self):
        existe = Client().post(reverse("core:entrar"), {"username": "marcos", "password": "mala-mala-1"})
        no_existe = Client().post(reverse("core:entrar"), {"username": "fantasma", "password": "mala-mala-1"})
        self.assertContains(existe, "Usuario o contraseña incorrectos.")
        self.assertContains(no_existe, "Usuario o contraseña incorrectos.")

    def test_cambio_de_contrasena_o_baja_cierra_la_sesion(self):
        sesion = self.entrar(self.captura)
        self.assertEqual(sesion.get(reverse("pedidos:lista")).status_code, 200)
        jefe = self.entrar(self.jefe)
        jefe.post(reverse("core:usuario_contrasena", args=[self.captura.pk]),
                  {"password1": "Otra-clave-segura-456", "password2": "Otra-clave-segura-456"})
        self.assertEqual(sesion.get(reverse("pedidos:lista")).status_code, 302)

        sesion = self.entrar(User.objects.get(pk=self.captura.pk))
        jefe.post(reverse("core:usuario_baja", args=[self.captura.pk]))
        self.assertFalse(User.objects.get(pk=self.captura.pk).is_active)
        self.assertEqual(sesion.get(reverse("pedidos:lista")).status_code, 302)

    def test_nadie_se_sube_de_rol(self):
        cliente = self.entrar(self.captura)
        cliente.post(reverse("core:usuario_editar", args=[self.captura.pk]), {
            "username": "denisse", "first_name": "Denisse", "rol": ADMINISTRADOR})
        cliente.post(reverse("core:permiso_piso_cambiar", args=[self.captura.pk, "foraneo"]))
        captura = User.objects.get(pk=self.captura.pk)
        self.assertFalse(captura.has_perm("auth.change_user"))
        self.assertFalse(captura.has_perm("envios.enviar_foraneo"))
        self.assertFalse(captura.is_staff or captura.is_superuser)

    def test_alta_no_acepta_campos_de_mas(self):
        """Mandar is_superuser / is_staff a mano en el formulario no sirve de nada."""
        cliente = self.entrar(self.admin)
        cliente.post(reverse("core:usuario_nuevo"), {
            "username": "colado", "first_name": "Colado", "last_name": "López", "rol": TRABAJADOR,
            "password1": "Planta-2026-xyz", "password2": "Planta-2026-xyz",
            "is_superuser": "on", "is_staff": "on", "groups": "1", "user_permissions": "1",
        })
        colado = User.objects.get(username="colado")
        self.assertFalse(colado.is_superuser or colado.is_staff)
        self.assertFalse(colado.user_permissions.exists())

    def test_trabajador_no_palomea_tareas_ajenas(self):
        cliente = self.entrar(self.trabajador)
        for nombre, datos in (("mi_lista_marcar", {"hecho": "1"}), ("mi_lista_piezas", {"piezas": "3"})):
            r = cliente.post(reverse(nombre, args=[self.tarea_ajena.pk]), datos)
            with self.subTest(url=nombre):
                self.assertEqual(r.status_code, 404)
        self.tarea_ajena.refresh_from_db()
        self.assertFalse(self.tarea_ajena.hecho)

    def test_salir_solo_por_post(self):
        cliente = self.entrar(self.admin)
        self.assertEqual(cliente.get(reverse("core:salir")).status_code, 405)
        self.assertEqual(cliente.get(reverse("pedidos:lista")).status_code, 200)

    def test_error_404_no_muestra_detalles(self):
        r = self.entrar(self.jefe).get("/no-existe-esta-pagina/")
        self.assertEqual(r.status_code, 404)
        self.assertNotIn(b"URLconf", r.content)
        self.assertNotIn(b"Traceback", r.content)
