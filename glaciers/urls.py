from django.urls import path, re_path

from . import network, timelapse_jobs, videos, views

app_name = 'glaciers'

urlpatterns = [
    path('', views.home, name='home'),
    path('pairs/', views.pairs, name='pairs'),
    re_path(r'^data/(?P<name>[A-Za-z0-9_-]+\.(?:json|bin))$', views.tracer_data,
            name='tracer_data'),
    # Retreat histories (glaciers/sources.py)
    re_path(r'^tiles/(?P<z>\d{1,2})/(?P<x>\d{1,6})/(?P<y>\d{1,6})\.pbf$', views.extent_tile,
            name='extent_tile'),
    path('api/sources/', views.api_sources, name='api_sources'),
    path('api/search/', views.api_search, name='api_search'),
    re_path(r'^api/glacier/(?P<gid>RGI2000-v7\.0-G-\d\d-\d{5})/$', views.api_glacier, name='api_glacier'),
    re_path(r'^api/obs/(?P<obs_id>\d{1,12})/$', views.api_obs, name='api_obs'),
    path('api/face/reject/', views.api_face_reject, name='api_face_reject'),
    path('api/face/rejected/', views.api_face_rejected, name='api_face_rejected'),
    # The flow network and our face lines (glaciers/network.py). The
    # api/scarps/ paths are the landform-trace editor's contract, which is
    # mounted on this table from /glaciers/ with api = '/glaciers/lines/'.
    path('lines/api/scarps/', network.api_lines, name='lines'),
    path('lines/api/scarps/create/', network.api_line_create, name='line_create'),
    re_path(r'^lines/api/scarps/(?P<line_id>\d+)/$', network.api_line_update, name='line_update'),
    path('lines/api/adopt/', network.api_adopt, name='line_adopt'),
    path('lines/api/draft/', network.api_draft_extension, name='line_draft'),
    path('lines/api/import/', network.api_import_faces, name='line_import'),
    path('lines/api/nodes/', network.api_nodes, name='line_nodes'),
    re_path(r'^lines/api/path/(?P<line_id>\d+)/$', network.api_path, name='line_path'),
    # Timelapse videos attached to segments of the network (glaciers/videos.py).
    path('lines/api/videos/', videos.api_videos, name='videos'),
    path('lines/api/videos/save/', videos.api_video_save, name='video_save'),
    path('lines/api/segment/', videos.api_segment, name='segment'),
    re_path(r'^video/georef/(?P<name>[a-f0-9]{16}_[a-z]+\.webp)$', videos.serve_georef, name='video_georef'),
    re_path(r'^video/(?P<name>[a-f0-9]{16}\.(?:mp4|webm|gif))$', videos.serve_video, name='video'),
    # Tiled timelapse rough-out (glaciers/videos.py, the last section)
    path('timelapse/', videos.timelapse, name='timelapse'),
    path('timelapse/manifest.json', videos.tile_manifest, name='tile_manifest'),
    re_path(r'^timelapse/t/(?P<d>[ad])/(?P<z>\d{1,2})/(?P<x>\d{1,6})/(?P<y>\d{1,6}(?:-\d{1,2})?)\.mp4$', videos.serve_tile, name='tile_video'),
    # "Create timelapse": builds asked for from the map (glaciers/timelapse_jobs.py)
    path('timelapse/jobs/', timelapse_jobs.api_jobs, name='timelapse_jobs'),
    path('timelapse/jobs/create/', timelapse_jobs.api_create, name='timelapse_create'),
    re_path(r'^timelapse/jobs/(?P<jid>\d{14}_[0-9a-f]{4})/cancel/$', timelapse_jobs.api_cancel, name='timelapse_cancel'),
    # NISAR (L-band), its own tile set and clock (tools/glaciers/nisar_build/)
    path('timelapse/nisar/manifest.json', videos.tile_manifest, {'layer': 'nisar'}, name='tile_manifest_nisar'),
    re_path(r'^timelapse/nisar/t/(?P<d>[ad])/(?P<z>\d{1,2})/(?P<x>\d{1,6})/(?P<y>\d{1,6}(?:-\d{1,2})?)\.mp4$', videos.serve_tile,
            {'layer': 'nisar'}, name='tile_video_nisar'),
    re_path(r'^g/(?P<gid>RGI2000-v7\.0-G-\d\d-\d{5})/$', views.glacier_redirect, name='glacier'),
]
