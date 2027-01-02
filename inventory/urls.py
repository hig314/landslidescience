from django.urls import path, re_path

from . import (analysis, bcortho, bracket, dist, external, insar, opera, permafrost, photos, review, scarps, soundings, susc_dggs, table_data,
               trace_views, views)

app_name = 'inventory'

urlpatterns = [
    path('', views.home, name='home'),
    # Collaborator sign-in. NOT the Django admin login: that one requires
    # is_staff and so can never admit a view-only account.
    path('login/', views.site_login, name='login'),
    path('logout/', views.site_logout, name='logout'),
    path('methods/', views.methods, name='methods'),
    # The slope demand methods page with its interactive figures (three files,
    # kept beside the code that makes them). The trailing slash is required:
    # the page loads data.js and figures.js by relative address.
    path('methods/slope-demand/', views.methods_slope_demand, name='methods_slope_demand'),
    # The layers built for all land (slope demand, glacier contact, permafrost, extreme precipitation), side by side.
    path('methods/global-layers/', views.methods_global, name='methods_global'),
    re_path(r'^methods/slope-demand/(?P<name>data\.js|figures\.js|audit/[a-z0-9_]+\.(?:png|json))$', views.methods_slope_demand),
    path('howto/', views.howto, name='howto'),
    path('naming/', views.naming, name='naming'),
    # Inventory explorer — spreadsheet-style filter/sort/pivot page.
    # Its payload endpoint is the whole visible table, columnar (see
    # inventory/table_data.py).
    path('table/', table_data.table_page, name='table'),
    path('api/table/', table_data.api_table, name='api_table'),
    path('api/features/', views.api_features, name='api_features'),
    path('api/polygons/', views.api_polygons, name='api_polygons'),
    path('api/provisional/', views.api_provisional, name='api_provisional'),
    path('api/landslide/<int:landslide_id>/', views.api_detail, name='api_detail'),
    path('api/landslide/<int:landslide_id>/polygons/', views.api_landslide_polygons,
         name='api_landslide_polygons'),
    path('api/settings/', views.api_settings, name='api_settings'),
    # Colour ramps for the high-res PNG export legend (inventory/views.py).
    path('api/ramps/', views.api_ramps, name='api_ramps'),
    # OPERA DISP-S1 point time-series proxy (inventory/insar.py) — backs the
    # map's "InSAR" click tool.
    path('api/insar_timeseries/', insar.timeseries, name='insar_timeseries'),
    path('api/qms/', views.api_qms_search, name='api_qms_search'),
    path('api/qms/promoted/', views.api_qms_promoted, name='api_qms_promoted'),
    path('api/qms/promote/', views.api_qms_promote, name='api_qms_promote'),
    path('api/features/vocab/add/', views.api_feature_vocab_add, name='api_feature_vocab_add'),
    path('api/qms/<int:qms_id>/', views.api_qms_detail, name='api_qms_detail'),
    path('api/qms/<int:qms_id>/unpromote/', views.api_qms_unpromote, name='api_qms_unpromote'),
    path('api/qms/<int:qms_id>/scope/', views.api_qms_set_scope, name='api_qms_set_scope'),
    # Trace rasters — editor-uploaded GeoTIFF overlays (all editor-gated,
    # incl. tiles; see inventory/trace_views.py).
    path('api/trace_rasters/', trace_views.trace_list, name='trace_list'),
    path('api/trace_rasters/upload/', trace_views.trace_upload, name='trace_upload'),
    path('api/sentinel/search/', trace_views.sentinel_search, name='sentinel_search'),
    path('api/sentinel/add/', trace_views.sentinel_add, name='sentinel_add'),
    # Bracketing an event in time across Landsat + Sentinel-2 (inventory/bracket.py).
    path('api/bracket/scenes/', bracket.scenes, name='bracket_scenes'),
    path('api/bracket/chip/', bracket.chip, name='bracket_chip'),
    path('api/bracket/add/', bracket.landsat_add, name='bracket_add'),
    path('api/bracket/survey/', bracket.survey, name='bracket_survey'),
    path('api/bracket/survey/status/', bracket.survey_status, name='bracket_survey_status'),
    path('api/trace_rasters/<int:raster_id>/status/', trace_views.trace_status,
         name='trace_status'),
    path('api/trace_rasters/<int:raster_id>/rebuild/', trace_views.trace_rebuild,
         name='trace_rebuild'),
    path('api/trace_rasters/<int:raster_id>/delete/', trace_views.trace_delete,
         name='trace_delete'),
    path('api/trace_rasters/<int:raster_id>/link/', trace_views.trace_link,
         name='trace_link'),
    # Imagery review history (inventory/review.py): signed-in users only;
    # each user's own history, or one they have been shown by opt-in.
    path('tiles/review/<int:z>/<int:x>/<int:y>.png', review.review_tile, name='review_tile'),
    path('api/review/log/', review.api_review_log, name='api_review_log'),
    path('api/review/meta/', review.api_review_meta, name='api_review_meta'),
    path('api/review/share/', review.api_review_share, name='api_review_share'),
    path('api/review/point/', review.api_review_point, name='api_review_point'),
    re_path(r'^tiles/trace/(?P<raster_id>\d+)/(?P<z>\d+)/(?P<x>\d+)/(?P<y>\d+)\.png$',
            trace_views.trace_tile, name='trace_tile'),
    re_path(r'^tiles/trace/(?P<raster_id>\d+)/(?P<render>nrg|rgb|gray)\.pmtiles$',
            trace_views.trace_pmtiles, name='trace_pmtiles'),
    # OPERA velocity value-tile proxy (public; see inventory/opera.py).
    re_path(r'^tiles/opera/(?P<track>asc|desc)/(?P<z>\d+)/(?P<x>\d+)/(?P<y>\d+)\.png$',
            opera.opera_tile, name='opera_tile'),
    # BC orthophoto mosaic 1995-2004, proxied+cached from GeoBC's WMS
    # (public; see inventory/bcortho.py — their CORS is broken).
    re_path(r'^tiles/bcortho/(?P<z>\d+)/(?P<x>\d+)/(?P<y>\d+)\.png$',
            bcortho.bcortho_tile, name='bcortho_tile'),
    # OPERA DIST disturbance tiles, proxied+cached from NASA GIBS (public;
    # see inventory/dist.py). z/x/y here; the GIBS y/x swap happens in there.
    re_path(r'^tiles/dist/(?P<layer>alert|ann)/(?P<date>\d{4}-\d{2}-\d{2}|all)'
            r'/(?P<z>\d+)/(?P<x>\d+)/(?P<y>\d+)\.png$',
            dist.dist_tile, name='dist_tile'),
    # Alaska DGGS deep-seated landslide susceptibility (PIR 2025-3), proxied
    # and disk-cached from their dynamic MapServer (public; see
    # inventory/susc_dggs.py for why it is proxied rather than linked).
    re_path(r'^tiles/dggs_susc/(?P<z>\d+)/(?P<x>\d+)/(?P<y>\d+)\.png$',
            susc_dggs.dggs_susc_tile, name='dggs_susc_tile'),
    # Third-party landslide inventories, mirrored verbatim into their own
    # tables (see inventory/external.py). Public reads: these are published
    # datasets whose licences require that we name them, so hiding them behind
    # a login would be odd as well as unhelpful. The mirror itself has no write
    # route (it is refreshed by management command, never from the browser);
    # promote/ and review/ are editor-only and write OUR tables. The fixed
    # review/categories/ path must precede the <sid>/<layer>/ pattern, which
    # would otherwise read it as source "review", layer "categories".
    path('api/external/', external.api_external_sources, name='api_external_sources'),
    re_path(r'^api/external/(?P<sid>[a-z0-9_]+)/explore/$', external.api_external_explore,
            name='api_external_explore'),
    path('api/external/links/<int:landslide_id>/', external.api_landslide_links,
         name='api_landslide_links'),
    path('api/external/review/categories/', external.api_external_review_categories,
         name='api_external_review_categories'),
    re_path(r'^api/external/(?P<sid>[a-z0-9_]+)/(?P<layer>[a-z0-9_]+)/$',
            external.api_external, name='api_external'),
    re_path(r'^api/external/(?P<sid>[a-z0-9_]+)/(?P<layer>[a-z0-9_]+)/overview/$',
            external.api_external_overview, name='api_external_overview'),
    re_path(r'^api/external/(?P<sid>[a-z0-9_]+)/(?P<layer>[a-z0-9_]+)/record/'
            r'(?P<ext_id>[^/]+)/$',
            external.api_external_record, name='api_external_record'),
    re_path(r'^api/external/(?P<sid>[a-z0-9_]+)/(?P<layer>[a-z0-9_]+)/reviews/$',
            external.api_external_reviews, name='api_external_reviews'),
    re_path(r'^api/external/(?P<sid>[a-z0-9_]+)/(?P<layer>[a-z0-9_]+)/review/'
            r'(?P<ext_id>[^/]+)/$',
            external.api_external_review, name='api_external_review'),
    re_path(r'^api/external/(?P<sid>[a-z0-9_]+)/(?P<layer>[a-z0-9_]+)/promote/'
            r'(?P<ext_id>[^/]+)/$',
            external.api_external_promote, name='api_external_promote'),
    re_path(r'^api/external/(?P<sid>[a-z0-9_]+)/(?P<layer>[a-z0-9_]+)/link/'
            r'(?P<ext_id>[^/]+)/$',
            external.api_external_link, name='api_external_link'),
    re_path(r'^api/external/(?P<sid>[a-z0-9_]+)/(?P<layer>[a-z0-9_]+)/unlink/'
            r'(?P<ext_id>[^/]+)/$',
            external.api_external_unlink, name='api_external_unlink'),
    re_path(r'^api/external/(?P<sid>[a-z0-9_]+)/(?P<layer>[a-z0-9_]+)/nearby/'
            r'(?P<ext_id>[^/]+)/$',
            external.api_external_nearby, name='api_external_nearby'),
    # Scarp traces: public reads, editor-only writes (see inventory/scarps.py).
    path('api/scarps/', scarps.api_scarps, name='api_scarps'),
    # Bathymetric soundings: reads only; gated surveys for data users (inventory/soundings.py).
    path('api/soundings/', soundings.api_soundings, name='api_soundings'),
    path('api/soundings/types/', soundings.api_point_types, name='api_sounding_types'),
    path('api/soundings/types/create/', soundings.api_point_type_create, name='api_sounding_type_create'),
    path('api/soundings/points/create/', soundings.api_point_create, name='api_sounding_point_create'),
    path('api/soundings/points/<int:point_id>/', soundings.api_point_update, name='api_sounding_point_update'),
    # Permafrost patch detail (the analysis panel's permafrost preset); grids in data/permafrost/.
    path('api/permafrost/patch/', permafrost.api_patch, name='api_permafrost_patch'),
    # The analysis panel's quantity cube (inventory/analysis.py; data/quantities/).
    path('api/analysis/quantities/', analysis.api_quantities, name='api_analysis_quantities'),
    path('api/analysis/density/', analysis.api_density, name='api_analysis_density'),
    path('api/analysis/sample/', analysis.api_sample, name='api_analysis_sample'),
    path('api/analysis/reviewed/', analysis.api_reviewed, name='api_analysis_reviewed'),
    path('api/scarps/create/', scarps.api_scarp_create, name='api_scarp_create'),
    re_path(r'^api/scarps/(?P<scarp_id>\d+)/$', scarps.api_scarp_update,
            name='api_scarp_update'),
    # Trace groups (one glaciation / fault / lake stand); listed with the traces.
    path('api/scarps/groups/create/', scarps.api_group_create, name='api_trace_group_create'),
    re_path(r'^api/scarps/groups/(?P<group_id>\d+)/$', scarps.api_group_update,
            name='api_trace_group_update'),
    path('api/dist_dates/', dist.dist_dates, name='dist_dates'),
    path('api/dist_coverage/', dist.dist_coverage, name='dist_coverage'),
    path('api/timed_events/', views.api_timed_events, name='api_timed_events'),
    path('api/timeline_events/', views.api_timeline_events, name='api_timeline_events'),
    path('api/survey_circles/',  views.api_survey_circles,  name='api_survey_circles'),
    # Stable serving URL for archived Planet Story MP4s. Snapshot bundles
    # reference this URL — its shape must not change without redirects.
    re_path(r'^planet/(?P<slug>[A-Za-z0-9_-]+)\.mp4$',
            views.serve_planet_mp4, name='planet_mp4'),
    # Field-photo derivatives + originals (inventory/photos.py). Same
    # stability contract as /planet/ — snapshots will reference these URLs.
    re_path(r'^photo/(?P<photo_id>\d+)/(?P<name>thumb\.jpg|web\.jpg|original\.[a-z0-9]{2,5})$',
            photos.photo_serve, name='photo_serve'),
    # Snapshot listings + bundles.
    #   /inventory/archive/                  → snapshots index (public list)
    #   /inventory/archive/<slug>/           → snapshot bundle root
    #   /inventory/archive/<slug>/<rest>     → file inside the bundle
    # The trailing slash on <slug>/ is REQUIRED so that the HTML's
    # `./static/...` relative paths resolve correctly. Without it, the
    # browser treats the slug as a filename and the relative paths
    # resolve one level too shallow. Django's APPEND_SLASH middleware
    # 301-redirects the no-slash form to the slashed form.
    path('archive/', views.snapshot_index, name='snapshot_index'),
    re_path(r'^archive/(?P<slug>[a-z0-9][a-z0-9-]*)/$',
            views.snapshot_serve, name='snapshot_root'),
    re_path(r'^archive/(?P<slug>[a-z0-9][a-z0-9-]*)/(?P<rest>.+)$',
            views.snapshot_serve, name='snapshot_path'),
    path('export/', views.export_download, name='export'),
    # Rules pages — list and detail are public (view-only); only the apply
    # endpoint requires editor permissions.
    path('rules/',               views.manage_rules,        name='rules'),
    path('rules/<str:name>/',    views.manage_rule_detail,  name='rule_detail'),
    path('manage/', views.manage_list, name='manage_list'),
    path('manage/settings/', views.manage_settings, name='manage_settings'),
    path('manage/subsets/', views.manage_subsets, name='manage_subsets'),
    path('manage/subsets/<slug:slug>/', views.manage_subset_edit, name='manage_subset_edit'),
    path('manage/subsets/<slug:slug>/delete/', views.manage_subset_delete, name='manage_subset_delete'),
    path('manage/rules/<str:name>/apply/', views.manage_rule_apply, name='rule_apply'),
    path('manage/import/', views.manage_import, name='manage_import'),
    path('manage/import/apply/', views.manage_import_apply, name='manage_import_apply'),
    path('manage/new/', views.manage_new, name='manage_new'),
    path('manage/draw/stage/', views.manage_draw_stage, name='manage_draw_stage'),
    path('manage/draw/list/', views.manage_draw_list, name='manage_draw_list'),
    path('manage/draw/delete/', views.manage_draw_delete, name='manage_draw_delete'),
    path('manage/draw/rename/', views.manage_draw_rename, name='manage_draw_rename'),
    path('manage/draw/preview/', views.manage_draw_preview, name='manage_draw_preview'),
    path('manage/draw/commit/', views.manage_draw_commit, name='manage_draw_commit'),
    path('manage/<int:landslide_id>/', views.manage_edit, name='manage_edit'),
    path('manage/<int:landslide_id>/delete/', views.manage_delete, name='manage_delete'),
    path('manage/<int:landslide_id>/review/', views.manage_review, name='manage_review'),
    path('manage/<int:landslide_id>/polygons/', views.manage_polygons_save,
         name='manage_polygons_save'),
    path('manage/<int:landslide_id>/polygons/detach/', views.manage_polygon_detach,
         name='manage_polygon_detach'),
    path('manage/<int:landslide_id>/field/', views.manage_edit_field,
         name='manage_edit_field'),
    path('manage/<int:landslide_id>/polygon/', views.manage_polygon_role,
         name='manage_polygon_role'),
    path('manage/<int:landslide_id>/fetch_planet/', views.manage_edit_fetch_planet,
         name='manage_edit_fetch_planet'),
    # Field photos — editor-gated management endpoints (inventory/photos.py).
    path('manage/<int:landslide_id>/photos/upload/', photos.photo_upload,
         name='photo_upload'),
    path('manage/<int:landslide_id>/photos/order/', photos.photo_order,
         name='photo_order'),
    path('manage/photo/<int:photo_id>/edit/', photos.photo_edit,
         name='photo_edit'),
    path('manage/photo/<int:photo_id>/link/', photos.photo_link,
         name='photo_link'),
    path('manage/photo/<int:photo_id>/unlink/', photos.photo_unlink,
         name='photo_unlink'),
    # Catchall slug deep-link — must be LAST so named routes resolve first.
    # Trailing slash optional. The regex matches only slug-shaped tokens.
    re_path(r'^(?P<slug>[a-z0-9][a-z0-9-]*)/?$', views.slug_redirect, name='slug_redirect'),
]
