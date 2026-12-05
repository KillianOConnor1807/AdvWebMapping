# ------------------------------------------------------------
# asgi entry point
# ------------------------------------------------------------

# the app object that async servers (not used, gunicorn uses wsgi) loads
import os

from django.core.asgi import get_asgi_application

# use our settings file unless one is already set
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'european_mapping.settings')

application = get_asgi_application()
