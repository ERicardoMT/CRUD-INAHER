from django.urls import path

from . import views

app_name = "borrados"

urlpatterns = [
    path("", views.lista, name="lista"),
    path("<int:pk>/restaurar/", views.restaurar, name="restaurar"),
    path("<int:pk>/borrar/", views.borrar, name="borrar"),
]
