from django.urls import path

from . import views

app_name = "envios"

urlpatterns = [
    path("", views.hoy, name="hoy"),
    path("historial/", views.historial, name="historial"),
    path("historial/<int:pk>/", views.ver_entrega, name="ver_entrega"),
    path("pedido/<int:pk>/", views.elegir, name="elegir"),
    path("pedido/<int:pk>/tipo/", views.tipo, name="tipo"),
    path("envio/<int:pk>/", views.ficha, name="ficha"),
    path("envio/<int:pk>/foto/<str:tipo>/quitar/", views.quitar_foto, name="quitar_foto"),
    path("envio/<int:pk>/regresar/", views.regresar, name="regresar"),
    path("envio/<int:pk>/eliminar/", views.eliminar, name="eliminar"),
]
