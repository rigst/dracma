from django.contrib import admin
from unfold.admin import ModelAdmin

from .models import PreferenciaLembrete, PushSubscription


@admin.register(PushSubscription)
class PushSubscriptionAdmin(ModelAdmin):
    """Só leitura e sem as chaves na lista: elas cifram o que chega ao
    aparelho e não ajudam ninguém a diagnosticar nada."""

    list_display = ("usuario", "aparelho", "criada_em", "ultimo_envio_em")
    list_select_related = ("usuario",)
    search_fields = ("usuario__email", "usuario__username")
    readonly_fields = ("usuario", "endpoint", "user_agent", "criada_em", "ultimo_envio_em")
    exclude = ("p256dh", "auth")

    @admin.display(description="aparelho")
    def aparelho(self, obj):
        return obj.user_agent[:60]

    def has_add_permission(self, request):
        return False


@admin.register(PreferenciaLembrete)
class PreferenciaLembreteAdmin(ModelAdmin):
    list_display = ("usuario", "canal", "mostrar_valores", "atualizada_em")
    list_filter = ("canal", "mostrar_valores")
    list_select_related = ("usuario",)
    search_fields = ("usuario__email", "usuario__username")
    # O que o lembrete vem abrindo: ajuda a entender "por que ela recebeu isso".
    readonly_fields = ("ultimos_ganchos",)
