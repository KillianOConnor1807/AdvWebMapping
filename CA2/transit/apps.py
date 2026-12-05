# ------------------------------------------------------------
# transit app settings
# ------------------------------------------------------------

from django.apps import AppConfig


# registers the transit app: luas, dart and bus lines and stops
class TransitConfig(AppConfig):
    # new tables get 64-bit auto-incrementing ids
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'transit'
