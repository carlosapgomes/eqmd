from django.urls import path

from . import views

app_name = "labresults"

urlpatterns = [
    path("release/<uuid:pk>/", views.release_detail, name="release_detail"),
]
