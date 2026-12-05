# ------------------------------------------------------------
# dashboard urls
# ------------------------------------------------------------

from django.urls import path
from . import pwa, views

urlpatterns = [
    # the map page
    path('', views.index, name='dashboard_index'),
    # the statistics page
    path('analytics/', views.analytics, name='dashboard_analytics'),

    # ------------------------------------------------------------
    # progressive web app files
    # ------------------------------------------------------------

    # served from the site root so the service worker can control every page
    path('manifest.webmanifest', pwa.manifest, name='pwa_manifest'),
    path('sw.js', pwa.service_worker, name='pwa_service_worker'),
    # the page shown when there's no connection
    path('offline/', pwa.offline, name='pwa_offline'),
]
