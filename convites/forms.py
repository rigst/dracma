"""Formulário de quem nasceu no Telegram e quer entrar também com senha."""

from __future__ import annotations

from django import forms
from django.contrib.auth import get_user_model
from django.contrib.auth.forms import SetPasswordForm

from .models import DOMINIO_SEM_EMAIL


class DefinirAcessoForm(SetPasswordForm):
    """E-mail e senha de uma vez. Sem a senha atual, porque ela não existe."""

    email = forms.EmailField(
        label="E-mail",
        help_text="Para entrar no portal e recuperar a senha se esquecer.",
    )

    field_order = ["email", "new_password1", "new_password2"]

    def __init__(self, user, *args, **kwargs):
        kwargs.setdefault("label_suffix", "")
        super().__init__(user, *args, **kwargs)
        if not user.email.endswith(f"@{DOMINIO_SEM_EMAIL}"):
            self.fields["email"].initial = user.email

    def clean_email(self):
        email = (self.cleaned_data.get("email") or "").strip().lower()
        if email.endswith(f"@{DOMINIO_SEM_EMAIL}"):
            raise forms.ValidationError("Use um e-mail de verdade.")
        outros = get_user_model().objects.exclude(pk=self.user.pk)
        if outros.filter(email__iexact=email).exists():
            raise forms.ValidationError("Já existe uma conta com este e-mail.")
        return email

    def save(self, commit=True):
        self.user.email = self.cleaned_data["email"]
        return super().save(commit=commit)
