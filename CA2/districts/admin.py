# ------------------------------------------------------------
# district admin
# ------------------------------------------------------------

from django.contrib.gis import admin

from .models import District


# shows districts in django admin with a map for editing the boundary
@admin.register(District)
class DistrictAdmin(admin.GISModelAdmin):
    # columns in the list page
    list_display = ["code", "name", "osm_id"]
    # the search box looks in these fields
    search_fields = ["code", "name"]
