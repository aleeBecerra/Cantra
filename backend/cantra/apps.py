from django.apps import AppConfig


class CantraConfig(AppConfig):
    name = 'cantra'

    def ready(self):
        from .synthetic_model import initialize_synthetic_model

        initialize_synthetic_model()
