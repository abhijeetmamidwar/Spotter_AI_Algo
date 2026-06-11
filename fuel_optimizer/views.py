"""API endpoints for the fuel-optimal route service.

  POST /api/optimize/      JSON in, JSON out (route + fuel stops + total cost)
  GET  /api/optimize/      same, via ?start_location=&finish_location= query params
  GET  /api/optimize/map/  the same result rendered as an HTML Leaflet map
"""
from django.http import HttpResponse
from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from .serializers import RouteRequestSerializer
from .services.fueling import InfeasibleRoute
from .services.maps import render_route_map
from .services.optimizer import optimize_route
from .services.routing import GeocodingError, RoutingError


def _validated_inputs(request):
    """Pull start/finish from JSON body (POST) or query params (GET)."""
    source = request.data if request.method == 'POST' else request.query_params
    serializer = RouteRequestSerializer(data=source)
    serializer.is_valid(raise_exception=True)
    return (serializer.validated_data['start_location'],
            serializer.validated_data['finish_location'])


def _run(start, finish):
    """Run the optimizer, mapping domain errors to (payload, http_status)."""
    try:
        return optimize_route(start, finish), status.HTTP_200_OK
    except GeocodingError as exc:
        return {'error': str(exc)}, status.HTTP_400_BAD_REQUEST
    except InfeasibleRoute as exc:
        return {'error': str(exc)}, status.HTTP_422_UNPROCESSABLE_ENTITY
    except RoutingError as exc:
        return {'error': str(exc)}, status.HTTP_502_BAD_GATEWAY


class RouteOptimizerView(APIView):
    """Cost-optimal fueling route between two US locations."""

    def post(self, request):
        start, finish = _validated_inputs(request)
        payload, code = _run(start, finish)
        return Response(payload, status=code)

    def get(self, request):
        start, finish = _validated_inputs(request)
        payload, code = _run(start, finish)
        return Response(payload, status=code)


class RouteMapView(APIView):
    """Render the optimized route as a standalone HTML map (demo convenience)."""

    def get(self, request):
        start, finish = _validated_inputs(request)
        payload, code = _run(start, finish)
        if code != status.HTTP_200_OK:
            return Response(payload, status=code)
        return HttpResponse(render_route_map(payload), content_type='text/html')
