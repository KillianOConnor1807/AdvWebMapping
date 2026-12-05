# ------------------------------------------------------------
# gym admin
# ------------------------------------------------------------

from django.contrib import admin as django_admin
from django.contrib.gis import admin

from .models import Gym, Rating


# shows gyms in django admin with a map for placing them
@admin.register(Gym)
class GymAdmin(admin.GISModelAdmin):
    # columns in the list page
    list_display = ["name", "district", "level", "beginner_friendly", "price_per_month", "owner"]
    # filters down the side of the list page
    list_filter = ["level", "beginner_friendly", "district"]
    # the search box looks in these fields
    search_fields = ["name", "address", "eircode"]
    # district is worked out from the location, so it can't be typed in
    readonly_fields = ["district", "created_at", "last_updated"]
    # open the location map widget over dublin rather than the whole world
    gis_widget_kwargs = {"attrs": {"default_lon": -6.26, "default_lat": 53.35, "default_zoom": 11}}

    # a new gym belongs to the admin who added it
    def save_model(self, request, obj, form, change):
        if not change and obj.owner is None:
            obj.owner = request.user
        super().save_model(request, obj, form, change)


# lets staff see and remove ratings
@django_admin.register(Rating)
class RatingAdmin(django_admin.ModelAdmin):
    # columns in the list page
    list_display = ["gym", "user", "stars", "updated_at"]
    # filters down the side of the list page
    list_filter = ["stars", "gym"]
    # the search box looks at gym names and usernames
    search_fields = ["gym__name", "user__username"]
