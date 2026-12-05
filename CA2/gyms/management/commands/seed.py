# ------------------------------------------------------------
# seed command
# ------------------------------------------------------------

# python manage.py seed: fills any empty table, run every time the web container starts
import os

from django.core.management import call_command
from django.core.management.base import BaseCommand

from districts.models import District
from gyms.models import Gym
from transit.models import TransitLine

# each table and the command that fills it; districts first so new gyms get their district straight away
STEPS = [
    (District, "load_districts"),
    (Gym, "populate_gyms"),
    (TransitLine, "populate_transit"),
]


# the command itself
class Command(BaseCommand):
    help = "Load the bundled seed data into any table that is still empty (safe to run on every start)"

    # runs each loading command whose table is still empty
    def handle(self, *args, **options):
        for model, command in STEPS:
            label = model._meta.verbose_name_plural
            if model.objects.exists():
                self.stdout.write(f"{label}: already loaded, skipping")
                continue
            self.stdout.write(f"{label}: empty, running {command}")
            call_command(command, stdout=self.stdout, stderr=self.stderr)

        # bus routes come from the transport for ireland gtfs zip, which is too big to keep in git
        if TransitLine.objects.filter(mode="bus").exists():
            self.stdout.write("bus routes: already loaded, skipping")
        elif os.path.exists(os.path.join("data", "GTFS_Dublin_Bus.zip")):
            self.stdout.write("bus routes: empty, running import_bus")
            call_command("import_bus", stdout=self.stdout, stderr=self.stderr)
        else:
            self.stdout.write("bus routes: no data/GTFS_Dublin_Bus.zip found, skipping")
