from django.urls import path

from .views import RouteMapView, RouteOptimizerView

urlpatterns = [
    path('optimize/', RouteOptimizerView.as_view(), name='route-optimize'),
    path('optimize/map/', RouteMapView.as_view(), name='route-optimize-map'),
]
