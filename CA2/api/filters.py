# ------------------------------------------------------------
# gym filters
# ------------------------------------------------------------

from django.db.models import Q
from django_filters import rest_framework as filters

from districts.models import District
from gyms.models import Gym


# the query string filters for /api/gyms/, e.g. ?name=team&district=d08&price_max=90
class GymFilter(filters.FilterSet):
    # part of the name, any case
    name = filters.CharFilter(lookup_expr="icontains", max_length=30)
    # a district code or name, handled by filter_district below
    district = filters.CharFilter(method="filter_district", help_text="District code or name, e.g. D08")
    # one or more levels, e.g. ?level=beginner&level=all
    level = filters.MultipleChoiceFilter(choices=Gym.LEVEL_CHOICES)
    # monthly price range
    price_min = filters.NumberFilter(field_name="price_per_month", lookup_expr="gte")
    price_max = filters.NumberFilter(field_name="price_per_month", lookup_expr="lte")

    # plain true or false filter on beginner_friendly
    class Meta:
        model = Gym
        fields = ["beginner_friendly"]

    # containment query: gyms whose point lies within the district polygon
    def filter_district(self, queryset, name, value):
        district = District.objects.filter(Q(code__iexact=value) | Q(name__iexact=value)).first()
        if district is None:
            return queryset.none()
        return queryset.filter(location__within=district.boundary)
