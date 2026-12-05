#!/usr/bin/env python
# ------------------------------------------------------------
# django command line
# ------------------------------------------------------------

# runs management commands, e.g. python manage.py migrate
import os
import sys


# points django at our settings and runs the command typed after manage.py
def main():
    os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'european_mapping.settings')
    try:
        from django.core.management import execute_from_command_line
    except ImportError as exc:
        raise ImportError(
            "Couldn't import Django. Are you sure it's installed and "
            "available on your PYTHONPATH environment variable? Did you "
            "forget to activate a virtual environment?"
        ) from exc
    execute_from_command_line(sys.argv)


# only run when started directly, not when imported
if __name__ == '__main__':
    main()
