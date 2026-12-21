from django.apps import AppConfig


class CatalogConfig(AppConfig):
    name = "catalog"

    def ready(self):
        from . import wishlist  # noqa: F401  (connects the login and sign-up signals)
