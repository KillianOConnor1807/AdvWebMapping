# ------------------------------------------------------------
# dashboard app settings
# ------------------------------------------------------------

from django.apps import AppConfig


# registers the dashboard app: the web pages (map, analytics, login, pwa files)
class DashboardConfig(AppConfig):
    # new tables get 64-bit auto-incrementing ids
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'dashboard'
