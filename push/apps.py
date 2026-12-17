from django.apps import AppConfig


class PushConfig(AppConfig):
    name = "push"
    verbose_name = "Lembretes e notificações"

    def ready(self):
        from . import signals  # noqa: F401  (registra o receptor do logout)
