# ------------------------------------------------------------
# transit admin
# ------------------------------------------------------------

from django.contrib.gis import admin

from .models import TransitLine, TransitStop


# shows luas, dart and bus lines in django admin with a map for editing the route
@admin.register(TransitLine)
class TransitLineAdmin(admin.GISModelAdmin):
    # columns in the list page
    list_display = ["name", "mode", "colour"]
    # filter the list by luas, dart or bus
    list_filter = ["mode"]


# shows stops in django admin with a map for moving them
@admin.register(TransitStop)
class TransitStopAdmin(admin.GISModelAdmin):
    # columns in the list page
    list_display = ["name", "line"]
    # filter the list by line
    list_filter = ["line"]
    # the search box looks at stop names
    search_fields = ["name"]
