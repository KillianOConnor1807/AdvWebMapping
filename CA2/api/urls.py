# ------------------------------------------------------------
# api urls
# ------------------------------------------------------------

from django.urls import path, include
from rest_framework.routers import DefaultRouter

from .views import DistrictViewSet, GymViewSet, TransitLineViewSet, TransitStopViewSet, route_between

# the router makes the list and detail urls for each viewset, e.g. /api/gyms/ and /api/gyms/3/
router = DefaultRouter()
router.register(r'gyms', GymViewSet, basename='gym')
router.register(r'transit/lines', TransitLineViewSet, basename='transit-line')
router.register(r'transit/stops', TransitStopViewSet, basename='transit-stop')
router.register(r'districts', DistrictViewSet, basename='district')

urlpatterns = [
    # walking, cycling or driving directions from our own routing servers
    path('route/<str:mode>/', route_between, name='route'),
    # everything the router made
    path('', include(router.urls)),
]
