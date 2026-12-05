# ------------------------------------------------------------
# load districts command
# ------------------------------------------------------------

# python manage.py load_districts: loads the district boundaries and tags every gym with its district
import json
from pathlib import Path

from django.contrib.gis.geos import GEOSGeometry, MultiPolygon
from django.contrib.gis.gdal import GDALException
from django.contrib.gis.geos import GEOSException
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from districts.models import District
from gyms.models import Gym

# the bundled boundaries file. boundaries © openstreetmap contributors (odbl); see the attribution in the file itself
DEFAULT_FILE = Path(__file__).resolve().parents[2] / "data" / "dublin_districts.geojson"


# the command itself
class Command(BaseCommand):
    # the description shown by python manage.py help load_districts
    help = "Load Dublin district boundaries from GeoJSON and assign each gym to its district"

    # --file to load a different geojson file, --clear to delete the old districts first
    def add_arguments(self, parser):
        parser.add_argument("--file", default=str(DEFAULT_FILE), help="GeoJSON FeatureCollection to load")
        parser.add_argument("--clear", action="store_true", help="Delete existing districts first")

    # all in one transaction, so a bad file leaves the old districts untouched
    @transaction.atomic
    def handle(self, *args, file, clear=False, **options):
        if clear:
            deleted, _ = District.objects.all().delete()
            self.stdout.write(f"Deleted {deleted} existing districts")

        # read the file, with a clear message for each way it can go wrong
        path = Path(file)
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            raise CommandError(f"File not found: {path}. Check the --file path.")
        except (OSError, UnicodeDecodeError) as exc:
            raise CommandError(f"Could not read {path}: {exc}")
        except json.JSONDecodeError as exc:
            raise CommandError(f"{path} is not valid JSON ({exc}).")
        # it has to be a featurecollection with at least one feature
        features = data.get("features") if isinstance(data, dict) else None
        if not isinstance(features, list) or not features:
            raise CommandError(f"{path} must be a GeoJSON FeatureCollection with at least one feature.")

        # save each district, in the order they're in the file
        for order, feature in enumerate(features):
            try:
                props = feature["properties"]
                code, name = props["code"], props["name"]
                geom = GEOSGeometry(json.dumps(feature["geometry"]), srid=4326)
            except (KeyError, TypeError) as exc:
                raise CommandError(f"Feature #{order + 1} is missing required data: {exc}")
            except (GEOSException, GDALException, ValueError) as exc:
                raise CommandError(f"Feature #{order + 1} has an invalid geometry: {exc}")
            if geom.geom_type not in ("Polygon", "MultiPolygon"):
                raise CommandError(f"Feature #{order + 1} ({code}) must be a Polygon or MultiPolygon, "
                                   f"not {geom.geom_type}.")
            # the model stores multipolygons, so wrap a single polygon in one
            if geom.geom_type == "Polygon":
                geom = MultiPolygon(geom, srid=4326)
            # update the district if it's already there, add it if not
            District.objects.update_or_create(
                code=code,
                defaults={"name": name, "osm_id": props.get("osm_id"),
                          "sort_order": order, "boundary": geom},
            )
        self.stdout.write(f"Loaded {len(features)} districts")

        # ------------------------------------------------------------
        # tag every gym with its district
        # ------------------------------------------------------------

        # gym.save() looks up the containing district, so re-saving refreshes every gym
        unassigned = []
        for gym in Gym.objects.all():
            gym.save(update_fields=["district"])
            if not gym.district:
                unassigned.append(gym.name)
        if unassigned:
            self.stderr.write("Gyms outside every district: " + ", ".join(unassigned))

        self.stdout.write(self.style.SUCCESS(
            f"Done: {District.objects.count()} districts, "
            f"{Gym.objects.count() - len(unassigned)}/{Gym.objects.count()} gyms assigned"))
