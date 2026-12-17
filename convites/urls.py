from django.urls import path

from . import views

app_name = "convites"

urlpatterns = [
    path("", views.acesso, name="acesso"),
    path("entrar/", views.entrar, name="entrar"),
]
