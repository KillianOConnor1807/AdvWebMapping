# ------------------------------------------------------------
# districts app settings
# ------------------------------------------------------------

from django.apps import AppConfig


# registers the districts app: dublin postal district boundaries
class DistrictsConfig(AppConfig):
    # new tables get 64-bit auto-incrementing ids
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'districts'
