from django.urls import path

from . import views

urlpatterns = [
    path('', views.home, name='home'),
    path('contact/', views.contact, name='contact'),
    path('tracyarm2025/', views.tracyarm2025, name='tracyarm2025'),
]
