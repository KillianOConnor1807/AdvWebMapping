# ------------------------------------------------------------
# site urls
# ------------------------------------------------------------

from django.contrib import admin
from django.urls import path, include

from dashboard import views as dashboard_views

urlpatterns = [
    # django admin
    path('admin/', admin.site.urls),
    # login and logout for the browsable api
    path('api-auth/', include('rest_framework.urls')),
    # create a normal (non-admin) account
    path('accounts/signup/', dashboard_views.signup, name='signup'),
    # site login and logout
    path('accounts/', include('django.contrib.auth.urls')),
    # the rest api
    path('api/', include('api.urls')),
    # the map, analytics and pwa pages
    path('', include('dashboard.urls')),
]

# ------------------------------------------------------------
# error pages
# ------------------------------------------------------------

# json for /api/ paths, a friendly html page elsewhere (see european_mapping/views.py)
handler400 = 'european_mapping.views.bad_request'
handler403 = 'european_mapping.views.permission_denied'
handler404 = 'european_mapping.views.not_found'
handler500 = 'european_mapping.views.server_error'
