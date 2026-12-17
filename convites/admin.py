from django.contrib import admin
from django.utils.html import format_html
from unfold.admin import ModelAdmin

from bot.onboarding import qr_svg

from .models import CadastroPendente, Convite, LinkPortal


@admin.register(Convite)
class ConviteAdmin(ModelAdmin):
    list_display = ("__str__", "usos", "usos_maximos", "expira_em", "ativo", "criado_em")
    list_filter = ("ativo",)
    search_fields = ("nota",)
    fields = (
        "nota",
        "usos_maximos",
        "expira_em",
        "ativo",
        "link_pronto",
        "qr",
        "usos",
        "cadastrados",
    )
    readonly_fields = ("link_pronto", "qr", "usos", "cadastrados")

    def save_model(self, request, obj, form, change):
        if not change and obj.criado_por_id is None:
            obj.criado_por = request.user
        super().save_model(request, obj, form, change)

    @admin.display(description="link")
    def link_pronto(self, obj):
        if obj.pk is None:
            return "Salve para gerar o link."
        link = obj.link()
        if not link:
            return "Configure TELEGRAM_BOT_USERNAME para montar o link."
        # Campo de texto só leitura: um clique seleciona tudo e o copiar não
        # corta um pedaço do token.
        return format_html(
            '<input type="text" readonly value="{}" onclick="this.select()" size="70" '
            'aria-label="Link do convite">',
            link,
        )

    @admin.display(description="QR")
    def qr(self, obj):
        link = obj.link() if obj.pk else ""
        return qr_svg(link) if link else "-"


@admin.register(CadastroPendente)
class CadastroPendenteAdmin(ModelAdmin):
    list_display = ("conta", "convite", "criado_em", "expira_em")


@admin.register(LinkPortal)
class LinkPortalAdmin(ModelAdmin):
    """Só leitura: é trilha de acesso, e o token nem está aqui."""

    list_display = ("usuario", "criado_em", "expira_em", "usado_em")
    readonly_fields = ("usuario", "conta", "token_hash", "criado_em", "expira_em", "usado_em")

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False
