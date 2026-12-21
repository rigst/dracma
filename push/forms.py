"""Escolha do canal do lembrete (diálogo "Lembretes" do portal)."""

from __future__ import annotations

from django import forms

from .canais import Situacao
from .models import PreferenciaLembrete

Canal = PreferenciaLembrete.Canal

DESCRICOES: dict[str, str] = {
    Canal.AUTOMATICO: "Pelo Telegram, se estiver conectado; senão, pela notificação do app.",
    Canal.TELEGRAM: "Uma mensagem da Dracma na conversa do Telegram.",
    Canal.PUSH: "Uma notificação do app, que você responde ali mesmo.",
    Canal.AMBOS: "Telegram e notificação, ao mesmo tempo.",
    Canal.DESLIGADO: "Sem lembretes. Você anota quando quiser.",
}


class PreferenciaForm(forms.ModelForm):
    """Opção indisponível aparece desabilitada (com o atalho para ativar, no
    template) e não é aceita no POST, a não ser que já seja a gravada: quem
    escolheu o Telegram e depois bloqueou o bot pode salvar de novo sem ser
    obrigado a trocar."""

    class Meta:
        model = PreferenciaLembrete
        fields = ["canal", "mostrar_valores"]
        widgets = {"canal": forms.RadioSelect}
        help_texts = {
            "mostrar_valores": "Desligado, a notificação cita categoria e percentual, "
            "mas nenhum valor em R$: ela aparece na tela bloqueada.",
        }

    def __init__(self, *args, situacao: Situacao, **kwargs):
        super().__init__(*args, **kwargs)
        self.situacao = situacao
        self.indisponiveis = indisponiveis(situacao)

    def clean_canal(self):
        canal = self.cleaned_data["canal"]
        if canal in self.indisponiveis and canal != self.situacao.preferencia:
            raise forms.ValidationError("Esse canal ainda não está ativo na sua conta.")
        return canal

    def opcoes(self) -> list[dict]:
        """As escolhas já prontas para o template: rótulo, explicação e se
        está desabilitada (e por falta de quê)."""
        atual = self["canal"].value()
        lista = []
        for valor, rotulo in Canal.choices:
            desabilitada = valor in self.indisponiveis and valor != self.situacao.preferencia
            lista.append(
                {
                    "valor": valor,
                    "rotulo": rotulo,
                    "descricao": DESCRICOES[valor],
                    "marcada": valor == atual,
                    "desabilitada": desabilitada,
                    "falta_telegram": desabilitada
                    and valor in (Canal.TELEGRAM, Canal.AMBOS)
                    and not self.situacao.telegram,
                    "falta_push": desabilitada
                    and valor in (Canal.PUSH, Canal.AMBOS)
                    and not self.situacao.push,
                }
            )
        return lista


def indisponiveis(situacao: Situacao) -> set[str]:
    fora: set[str] = set()
    if not situacao.telegram:
        fora |= {Canal.TELEGRAM, Canal.AMBOS}
    if not situacao.push:
        fora |= {Canal.PUSH, Canal.AMBOS}
    return fora
