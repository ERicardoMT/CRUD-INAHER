from django.urls import path

from . import views

app_name = "vulcanizado"

urlpatterns = [
    path("", views.plan, name="plan"),
    path("captura/", views.captura, name="captura"),
    path("captura/estado/", views.captura_estado, name="captura_estado"),
    path("reporte/<str:fecha>/", views.reporte, name="reporte"),
    path("reporte/<str:fecha>/cancelar/", views.cancelar_dia, name="cancelar_dia"),
    path("bitacora/", views.bitacora, name="bitacora"),
    path("bitacora/hoja/", views.hoja, name="hoja"),
    path("bitacora/firmar/", views.firmar, name="firmar"),
    path("estadisticas/", views.estadisticas, name="estadisticas"),
    path("moldes/", views.moldes, name="moldes"),
    path("moldes/nuevo/", views.molde, name="molde_nuevo"),
    path("moldes/importar/", views.importar, name="importar"),
    path("moldes/exportar/", views.exportar, name="exportar"),
    path("moldes/fotos/", views.importar_fotos, name="importar_fotos"),
    path("moldes/<int:pk>/", views.molde, name="molde"),
]
