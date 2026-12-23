import hashlib
import logging

from django.conf import settings
from django.core.cache import cache
from rest_framework import serializers
from rest_framework.decorators import api_view, permission_classes, throttle_classes
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle

from . import llm, rules

logger = logging.getLogger(__name__)


class SearchThrottle(ScopedRateThrottle):
    def allow_request(self, request, view):
        view.throttle_scope = "search"
        return super().allow_request(request, view)


def understand(query):
    """Return (filters, "ai" or "rules")."""
    text = " ".join(query.lower().split())
    digest = hashlib.sha256(f"{settings.GROQ_MODEL}|{llm.prompt_version()}|{text}".encode())
    key = f"search:{digest.hexdigest()}"
    # Filters use names like "this_weekend", not dates, so they stay valid.
    filters = cache.get(key)
    if filters is not None:
        return filters, "ai"
    try:
        filters = llm.parse(query)
    except llm.LLMUnavailable as error:
        logger.warning("Search fell back to rules: %s", error)
        return rules.parse(query), "rules"
    cache.set(key, filters, 3600)
    return filters, "ai"


@api_view(["POST"])
@permission_classes([AllowAny])
@throttle_classes([SearchThrottle])
def search(request):
    query = serializers.CharField(max_length=200).run_validation(request.data.get("query"))
    filters, parsed_by = understand(query)
    return Response({"filters": filters, "parsed_by": parsed_by})
