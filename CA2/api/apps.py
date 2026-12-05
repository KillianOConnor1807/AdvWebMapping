# ------------------------------------------------------------
# api app settings
# ------------------------------------------------------------

from django.apps import AppConfig


# registers the api app: the rest api (json endpoints the map page uses)
class ApiConfig(AppConfig):
    # new tables get 64-bit auto-incrementing ids
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'api'
