from django.conf import settings
from django.shortcuts import render
from django.views.decorators.http import require_GET

@require_GET
def privacy_policy(request):
    return render(request, "core/legal.html", {"legal_kind": "privacy", "legal_version": settings.LEGAL_VERSION})

@require_GET
def terms(request):
    return render(request, "core/legal.html", {"legal_kind": "terms", "legal_version": settings.LEGAL_VERSION})
