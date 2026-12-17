from django.urls import path

from . import views

urlpatterns = [
    path("health", views.health),
    path("auth/signup", views.signup),
    path("auth/login", views.login),
    path("itineraries", views.itineraries),  # GET = list mine, POST = generate a new one
    path("itineraries/<uuid:itinerary_id>", views.itinerary_detail),
    path("recent", views.recent),
    path("demo/stream", views.demo_stream),  # public guest demo, streams agent events
]
