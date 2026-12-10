from datetime import timedelta
from math import ceil

from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.http import Http404
from django.utils import timezone
from django.views.decorators.http import require_http_methods

from apps.core.date_fields import PastOrTodayDatesMixin
from apps.core.ui_text import localize_ui, ui_lazy
from .models import ChallengeTask, SavingChallenge, UserChallenge


class ChallengeStartForm(PastOrTodayDatesMixin, forms.Form):
    start_date = forms.DateField(label=ui_lazy("Start date"), initial=timezone.localdate,
                                 widget=forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"}))


@transaction.atomic
def challenge_action(request):
    action = request.POST.get("challenge_action")
    id_fields = (("challenge_id",) if action == "start" else
                 ("enrollment_id", "task_id") if action == "task" else ("enrollment_id",))
    for field in id_fields:
        value = request.POST.get(field, "")
        if not (value.isascii() and value.isdigit() and len(value) <= 19 and 0 < int(value) <= 9223372036854775807):
            raise Http404
    if action == "start":
        challenge = get_object_or_404(SavingChallenge, pk=request.POST.get("challenge_id"), is_active=True)
        form = ChallengeStartForm(request.POST)
        if not form.is_valid():
            messages.error(request, localize_ui("Choose a valid start date no later than today."))
        else:
            entry, created = UserChallenge.objects.get_or_create(user=request.user, challenge=challenge, defaults={
                "start_date": form.cleaned_data["start_date"], "task_frequency": challenge.task_frequency,
                "total_tasks": max(1, ceil(challenge.duration_days / (7 if challenge.task_frequency == "weekly" else 1))),
            })
            if created:
                ChallengeTask.objects.bulk_create([ChallengeTask(enrollment=entry, position=i) for i in range(1, entry.total_tasks + 1)])
                messages.success(request, localize_ui("You joined the {title} challenge.", title=challenge.title))
    elif action in ("task", "complete"):
        # The previous whole-challenge action now completes only the next eligible task.
        entry = get_object_or_404(UserChallenge.objects.select_for_update(), pk=request.POST.get("enrollment_id"), user=request.user)
        tasks = entry.tasks.filter(completed_at__isnull=True)
        task = get_object_or_404(entry.tasks, pk=request.POST.get("task_id")) if action == "task" else tasks.first()
        if task and not task.completed_at and not entry.completed_at:
            available = entry.start_date + timedelta(days=(task.position - 1) * (7 if entry.task_frequency == "weekly" else 1))
            if available > timezone.localdate():
                messages.error(request, localize_ui("This task is not available yet."))
            else:
                task.completed_at = timezone.now()
                task.save(update_fields=["completed_at"])
                if not entry.tasks.filter(completed_at__isnull=True).exists():
                    entry.completed_at = timezone.now()
                    entry.save(update_fields=["completed_at"])
                    messages.success(request, localize_ui("You completed the {title} challenge.", title=entry.challenge.title))
    return redirect("/dashboard/#saving-challenges")


def prepare_entries(user):
    entries = list(UserChallenge.objects.filter(user=user).select_related("challenge").prefetch_related("tasks"))
    today = timezone.localdate()
    for entry in entries:
        tasks = list(entry.tasks.all())
        entry.completed_tasks = sum(task.completed_at is not None for task in tasks)
        entry.progress_percent = min(100, round(entry.completed_tasks / entry.total_tasks * 100)) if entry.total_tasks else 0
        for task in tasks:
            task.available_date = entry.start_date + timedelta(days=(task.position - 1) * (7 if entry.task_frequency == "weekly" else 1))
            task.available = task.available_date <= today and not entry.completed_at
        entry.task_list = tasks
    return entries


@login_required
@require_http_methods(["GET", "POST"])
@transaction.atomic
def reset_challenges(request):
    if request.method == "POST" and request.POST.get("confirm") == "yes":
        UserChallenge.objects.filter(user=request.user).delete()
        messages.success(request, localize_ui("Your saving challenges have been reset."))
        return redirect("/dashboard/#saving-challenges")
    return render(request, "finance/challenges_confirm_reset.html",
                  status=400 if request.method == "POST" else 200)
