"""Datos de rutas para el motor, conservando el formato JSON original."""

import json
from pathlib import Path

from django.conf import settings
from django.http import JsonResponse
from django.views.decorators.http import require_GET

from .models import FamiliaRuta, Maquina, OperacionMadre, PasoRuta


@require_GET
def catalogo_rutas(request):
    """
    Entrega al motor las rutas administrables.

    Conserva operaciones y demás configuración del JSON original.
    Las familias, sus pasos y las máquinas posibles se leen de SQLite.
    """

    archivo = (
        Path(settings.BASE_DIR)
        / "static/designaciones/data/datos_rutas_inaher.json"
    )

    try:
        datos = json.loads(
            archivo.read_text(encoding="utf-8-sig")
        )
    except (OSError, json.JSONDecodeError):
        return JsonResponse(
            {"error": "No se pudo leer el catálogo de rutas."},
            status=500,
        )

    # En una instalación nueva, antes de importar a SQLite,
    # se mantiene disponible el JSON original.
    #
    # Si ya existen rutas administrables, la base de datos
    # tiene prioridad. Desactivar todas las familias no debe
    # reactivar accidentalmente el catálogo estático.

    if FamiliaRuta.objects.exists() or PasoRuta.objects.exists():

        familias = FamiliaRuta.objects.filter(
            activa=True
        ).order_by(
            "orden",
            "nombre",
        )

        pasos = PasoRuta.objects.filter(
            activo=True,
            familia__activa=True,
        ).select_related(
            "familia",
            "madre",
        ).order_by(
            "familia__orden",
            "familia__nombre",
            "orden",
            "pk",
        )

        datos["familias"] = [
            {
                "familia": familia.nombre,
                "modelos": familia.modelos,
                "descripcion": familia.descripcion,
            }
            for familia in familias
        ]

        datos["rutas"] = [
            {
                "familia": paso.familia.nombre,
                "madre": paso.madre.nombre,
                "detallada": paso.detallada,
                "condicion": paso.condicion,
                "nota": paso.nota,
            }
            for paso in pasos
        ]

    _maquinas_de_catalogos(datos)

    respuesta = JsonResponse(
        datos,
        json_dumps_params={"ensure_ascii": False},
    )

    # Las modificaciones del administrador deben aparecer
    # sin depender de una versión anterior almacenada en caché.
    respuesta["Cache-Control"] = "no-store, max-age=0"

    return respuesta


def _maquinas_de_catalogos(datos):
    """
    Máquinas y máquinas posibles de cada operación madre: las de Catálogos, no las del
    archivo fijo del 23-nov (Control 02-dic, 26). Lo que se cambie en Catálogos sale en
    la siguiente ruta que se cargue. Una madre sin máquinas en Catálogos conserva las del archivo.
    """
    maquinas = list(Maquina.objects.filter(activa=True))
    if maquinas:
        # Mismo orden de antes en la lista de «Cargar ruta»; las nuevas de Catálogos, al final
        orden = {m["maquina"]: i for i, m in enumerate(datos.get("maquinas", []))}
        maquinas.sort(key=lambda m: orden.get(m.nombre, len(orden)))
        datos["maquinas"] = [{"maquina": m.nombre, "tipo": m.tipo.strip()} for m in maquinas]

    # El motor compara exacto: «taladro fresador» se escribe como la máquina o el tipo de Catálogos
    nombres = {m.tipo.strip().lower(): m.tipo.strip() for m in maquinas if m.tipo.strip()}
    nombres.update({m.nombre.lower(): m.nombre for m in maquinas})
    posibles = {
        madre.nombre: " / ".join(nombres.get(t.lower(), t) for t in madre.tipos)
        for madre in OperacionMadre.objects.filter(activa=True)
        if madre.tipos
    }
    madres = datos.get("madres", [])
    for madre in madres:
        madre["tipos"] = posibles.pop(madre["madre"], madre["tipos"])
    datos["madres"] = madres + [{"madre": nombre, "tipos": tipos} for nombre, tipos in posibles.items()]
