from django.urls import path

from . import views

app_name = "envios"

urlpatterns = [
    path("", views.lista, name="lista"),
    path("historial/", views.historial, name="historial"),
    path("evidencia/<int:pk>/", views.evidencia, name="evidencia"),
    path("pedido/<int:pk>/nuevo/", views.nuevo, name="nuevo"),
    path("<int:pk>/", views.editar, name="editar"),
]
