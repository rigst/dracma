"""Gera um par de chaves VAPID para o .env.

    python manage.py gerar_chaves_vapid

Imprime as duas linhas prontas para colar. A privada é a dos 32 bytes "raw"
em base64url, o formato que o pywebpush aceita direto em `vapid_private_key`;
a pública é o ponto P-256 não comprimido (65 bytes), o que o navegador espera
em `applicationServerKey`. Trocar o par desinscreve os aparelhos:
os inscritos com a pública velha deixam de receber até ativarem de novo.
"""

from base64 import urlsafe_b64encode

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from django.core.management.base import BaseCommand


def _b64url(dados: bytes) -> str:
    return urlsafe_b64encode(dados).rstrip(b"=").decode()


def gerar_par() -> tuple[str, str]:
    """(pública, privada) em base64url sem padding."""
    chave = ec.generate_private_key(ec.SECP256R1())
    privada = chave.private_numbers().private_value.to_bytes(32, "big")
    publica = chave.public_key().public_bytes(
        serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint
    )
    return _b64url(publica), _b64url(privada)


class Command(BaseCommand):
    help = "Gera um par de chaves VAPID (notificação do app) para o .env."

    def handle(self, *args, **options):
        publica, privada = gerar_par()
        self.stdout.write(f"VAPID_PUBLIC_KEY={publica}")
        self.stdout.write(f"VAPID_PRIVATE_KEY={privada}")
