"""Serve the signed-in user's profile photo independently of DEBUG media routes."""
from django.contrib.auth.decorators import login_required
from django.http import FileResponse, Http404
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_safe

from .models import StudentProfile


@login_required
@require_safe
@never_cache
def profile_picture(request):
    profile = StudentProfile.objects.filter(user=request.user).first()
    if profile is None or not profile.profile_picture:
        raise Http404
    try:
        picture = profile.profile_picture.open("rb")
    except OSError:
        raise Http404 from None
    response = FileResponse(picture)
    if not response["Content-Type"].startswith("image/"):
        response["Content-Type"] = "application/octet-stream"
    return response
