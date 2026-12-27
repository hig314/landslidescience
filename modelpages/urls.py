from django.urls import path, re_path

from . import views

app_name = 'modelpages'

urlpatterns = [
    path('', views.index, name='index'),
    re_path(r'^(?P<name>[a-z0-9][a-z0-9-]{0,60})$', views.slash),
    re_path(r'^(?P<name>[a-z0-9][a-z0-9-]{0,60})/(?P<rest>.*)$', views.serve, name='model'),
]
