# ------------------------------------------------------------
# wsgi entry point
# ------------------------------------------------------------

# the app object that gunicorn, which serves the app in production loads
import os

from django.core.wsgi import get_wsgi_application

# use our settings file unless one is already set
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'european_mapping.settings')

application = get_wsgi_application()
