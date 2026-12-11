"""HTTP-ответы liveness и readiness."""

from django.http import JsonResponse
from django.views.decorators.cache import never_cache

from .services import check_readiness


@never_cache
def live(request):
    return JsonResponse({"status": "ok"})


@never_cache
def ready(request):
    healthy, checks = check_readiness()
    return JsonResponse(
        {"status": "ok" if healthy else "degraded", "checks": checks},
        status=200 if healthy else 503,
    )
