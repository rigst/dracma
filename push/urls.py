from django.urls import path

from . import views

app_name = "push"

urlpatterns = [
    path("subscribe/", views.subscribe, name="subscribe"),
    path("unsubscribe/", views.unsubscribe, name="unsubscribe"),
    path("resposta/", views.resposta, name="resposta"),
    path("responder/", views.responder, name="responder"),
    path("lembretes/", views.preferencias, name="preferencias"),
    path("lembretes/aviso/", views.dispensar_aviso, name="dispensar_aviso"),
]
