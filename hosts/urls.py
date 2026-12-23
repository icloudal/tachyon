from django.urls import path

from . import views

app_name = "hosts"
urlpatterns = [
    path("<slug:slug>/hosts/", views.host_list, name="list"),
    path("<slug:slug>/updates/", views.patch_list, name="patches"),
    path("<slug:slug>/hosts/host", views.host_detail, name="detail"),
]
