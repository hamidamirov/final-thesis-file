import csv
from datetime import date, timedelta
from decimal import Decimal
from secrets import randbelow

from django.contrib import messages
from django.conf import settings
from django.contrib.auth import get_user_model, login as auth_login, update_session_auth_hash
from django.contrib.auth.decorators import login_required
from django.contrib.auth.forms import PasswordChangeForm
from django.contrib.auth.hashers import check_password, make_password
from apps.core.emailing import send_transactional_mail
from apps.core.numeric_fields import MAX_MONEY, MONEY_LIMIT
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.http import FileResponse, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters

from apps.core.ui_text import localize_ui, translate_ui

from .account_verification import issue_code
from .account_views import latest_deletion_request
from .date_ranges import DateRangeForm
from .forms import (
    AccountDetailsForm,
    BudgetForm,
    GoalContributionForm,
    RegistrationCodeForm,
    RegistrationForm,
    SavingsGoalForm,
    StudentProfileForm,
    TransactionForm,
)
from .models import (
    AccountVerification,
    Budget,
    FinancialTip,
    PendingRegistration,
    SavingChallenge,
    SavingsGoal,
    StudentProfile,
    StudentOffer,
    Transaction,
    UserChallenge,
    first_day_of_current_month,
)
from .report_export import monthly_workbook
from .savings_plans import savings_plan
from .calculations import totals as financial_totals, category_totals
from .categories import budget_matches
from .challenges import ChallengeStartForm, challenge_action, prepare_entries
from .student_verification import can_access_student_offers, latest_student_request


REGISTRATION_CODE_LIFETIME = timedelta(minutes=2)
REGISTRATION_LOCKOUT = timedelta(minutes=15)
REGISTRATION_RESEND_LIMIT = 3


def _send_registration_code(email, code):
    return send_transactional_mail(
        localize_ui("Verify your StudentBudget email"),
        localize_ui("Your StudentBudget verification code is {code}.", code=code)
        + "\n\n" + localize_ui("It expires in 2 minutes. If you did not request this, ignore this email."),
        email,
        verification_code=code,
    )


@transaction.atomic
def _resend_registration_code(pending_id):
    pending = PendingRegistration.objects.select_for_update().filter(pk=pending_id).first()
    if pending is None:
        return "This registration session has expired."

    now = timezone.now()
    if pending.blocked_until and pending.blocked_until > now:
        return "Too many incorrect codes. Wait until the lockout ends."
    if pending.expires_at > now:
        return "Wait for the current code to expire before requesting another."
    if pending.resend_count >= REGISTRATION_RESEND_LIMIT:
        return "You have reached the limit of three new codes."

    code = f"{randbelow(1_000_000):06d}"
    while check_password(code, pending.code_hash):
        code = f"{randbelow(1_000_000):06d}"
    code_hash = make_password(code)
    if not _send_registration_code(pending.email, code):
        return "The new code could not be sent. Please try again."

    pending.code_hash = code_hash
    pending.expires_at = timezone.now() + REGISTRATION_CODE_LIFETIME
    pending.resend_count += 1
    if pending.blocked_until is not None:
        pending.attempts_left = PendingRegistration.ATTEMPT_LIMIT
        pending.blocked_until = None
    pending.save(update_fields=["code_hash", "expires_at", "resend_count", "attempts_left", "blocked_until"])
    return None


def signup(request):
    if request.user.is_authenticated:
        return redirect("home")
    form = RegistrationForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        user = form.save(commit=False)
        now = timezone.now()
        cleanup_before = now - REGISTRATION_LOCKOUT
        PendingRegistration.objects.filter(expires_at__lte=cleanup_before).filter(
            Q(blocked_until__isnull=True) | Q(blocked_until__lte=cleanup_before)
        ).delete()
        code = f"{randbelow(1_000_000):06d}"
        try:
            pending, created = PendingRegistration.objects.get_or_create(
                email=user.email,
                defaults={
                    "username": user.username,
                    "terms_accepted_at": now,
                    "terms_version": settings.LEGAL_VERSION,
                    "password_hash": user.password,
                    "code_hash": make_password(code),
                    "expires_at": now + REGISTRATION_CODE_LIFETIME,
                },
            )
        except IntegrityError:
            form.add_error(None, localize_ui("Registration could not be started. Please try again."))
        else:
            if not created:
                if request.session.get("pending_registration_id") == pending.pk:
                    return redirect("signup_verify")
                if pending.blocked_until and pending.blocked_until > now:
                    form.add_error("email", localize_ui("Too many incorrect codes. Request a new code after the 15-minute lockout."))
                else:
                    form.add_error("email", localize_ui("A registration is already in progress. Use the original verification page or try again later."))
            else:
                if _send_registration_code(pending.email, code):
                    request.session["pending_registration_id"] = pending.pk
                    return redirect("signup_verify")
                pending.delete()
                form.add_error(None, localize_ui("The verification email could not be sent. Please try again."))
    return render(request, "registration/signup.html", {"form": form})


@never_cache
def signup_verify(request):
    if request.user.is_authenticated:
        return redirect("home")

    pending_id = request.session.get("pending_registration_id")
    pending = PendingRegistration.objects.filter(pk=pending_id).first()
    if pending is None:
        request.session.pop("pending_registration_id", None)
        return redirect("signup")

    is_resend = request.method == "POST" and request.POST.get("action") == "resend"
    resend_error = None
    if is_resend:
        resend_error = _resend_registration_code(pending_id)
        if resend_error is None:
            return redirect("signup_verify")
        pending = PendingRegistration.objects.filter(pk=pending_id).first()
        if pending is None:
            return redirect("signup")

    form = RegistrationCodeForm(request.POST if request.method == "POST" and not is_resend else None)
    user = None
    if request.method == "POST" and not is_resend and form.is_valid():
        user_model = get_user_model()
        try:
            with transaction.atomic():
                pending = PendingRegistration.objects.select_for_update().filter(pk=pending_id).first()
                if pending is None:
                    return redirect("signup")
                now = timezone.now()
                if pending.expires_at <= now or not pending.attempts_left:
                    form.add_error("code", localize_ui("This code is no longer valid."))
                elif not check_password(form.cleaned_data["code"], pending.code_hash):
                    pending.attempts_left -= 1
                    if pending.attempts_left == 0:
                        pending.blocked_until = now + REGISTRATION_LOCKOUT
                    pending.save(update_fields=["attempts_left", "blocked_until"])
                    form.add_error("code", localize_ui("The verification code is incorrect."))
                elif user_model.objects.filter(
                    Q(username=pending.username) | Q(email__iexact=pending.email)
                ).exists():
                    pending.delete()
                    request.session.pop("pending_registration_id", None)
                    return redirect("signup")
                else:
                    user = user_model.objects.create(
                        username=pending.username,
                        email=pending.email,
                        password=pending.password_hash,
                    )
                    StudentProfile.objects.create(user=user, terms_accepted_at=pending.terms_accepted_at, terms_version=pending.terms_version)
                    pending.delete()
        except IntegrityError:
            user = None
            form.add_error(None, localize_ui("The account could not be created. Start registration again."))

    if user is not None:
        request.session.pop("pending_registration_id", None)
        auth_login(request, user, backend="django.contrib.auth.backends.ModelBackend")
        return redirect("home")

    now = timezone.now()
    is_blocked = pending.blocked_until is not None and pending.blocked_until > now
    available_at = pending.blocked_until if is_blocked else pending.expires_at
    return render(
        request,
        "registration/signup_verify.html",
        {
            "form": form,
            "email": pending.email,
            "can_verify": pending.expires_at > now and pending.attempts_left > 0,
            "is_blocked": is_blocked,
            "remaining_ms": max(0, int((available_at - now).total_seconds() * 1000)),
            "resends_left": REGISTRATION_RESEND_LIMIT - pending.resend_count,
            "can_resend": (
                not is_blocked and pending.expires_at <= now
                and pending.resend_count < REGISTRATION_RESEND_LIMIT
            ),
            "resend_error": resend_error,
        },
    )


def past_or_current_month(value, current_month):
    try:
        year, month = value.split("-", maxsplit=1)
        selected_month = date(int(year), int(month), 1)
    except ValueError:
        return None
    return selected_month if selected_month <= current_month else None


@sensitive_post_parameters("amount", "target_amount", "note", "category", "name")
@login_required
def dashboard(request):
    language = request.session.get("site_language", "en")
    profile, _ = StudentProfile.objects.get_or_create(user=request.user)
    student_request = latest_student_request(request.user)
    student_offers_allowed = can_access_student_offers(profile, student_request)
    profile_form = StudentProfileForm(instance=profile)
    account_details_form = AccountDetailsForm(instance=request.user)
    password_change_form = PasswordChangeForm(user=request.user)

    if request.method == "POST" and request.POST.get("form_type") == "profile":
        profile_form = StudentProfileForm(
            request.POST, request.FILES, instance=profile
        )
        with transaction.atomic():
            account = get_user_model().objects.select_for_update().get(pk=request.user.pk)
            current_email = account.email
            account_details_form = AccountDetailsForm(request.POST, instance=account)
            if profile_form.is_valid() and account_details_form.is_valid():
                confirm_email = current_email and current_email.casefold() != account.email.casefold()
                if confirm_email:
                    error = issue_code(request, request.user, AccountVerification.Purpose.EMAIL)
                    if error:
                        messages.error(request, localize_ui(error))
                        return redirect("/dashboard/#my-profile")
                    request.session["pending_profile_email"] = account.email
                fields = ["first_name", "last_name"]
                if not current_email:
                    fields.append("email")
                account.save(update_fields=fields)
                profile_form.save()
                if confirm_email:
                    return redirect("verify_email_change")
                request.session.pop("pending_profile_email", None)
                messages.success(request, translate_ui("Profile updated successfully.", language))
                return redirect("/dashboard/#my-profile")

    if request.method == "POST" and request.POST.get("form_type") == "password_change":
        password_change_form = PasswordChangeForm(user=request.user, data=request.POST)
        if password_change_form.is_valid():
            updated_user = password_change_form.save()
            update_session_auth_hash(request, updated_user)
            messages.success(request, translate_ui("Password changed successfully.", language))
            return redirect("/dashboard/#my-profile")

    if request.method == "POST" and request.POST.get("challenge_action"):
        return challenge_action(request)

    form_type = request.POST.get("form_type") if request.method == "POST" else ""
    user_transactions = Transaction.objects.filter(user=request.user)
    categories = list(user_transactions.order_by("type", "category").values_list("type", "category").distinct())
    form = TransactionForm(
        request.POST if form_type == "transaction" else None, language=language, categories=categories,
    )
    contribution_goal_id = None
    if form_type == "budget":
        budget_form = BudgetForm(request.POST)
        if budget_form.is_valid():
            budget = budget_form.save(commit=False)
            Budget.objects.update_or_create(
                user=request.user,
                category=budget.category,
                month=budget.month,
                defaults={"amount": budget.amount},
            )
            messages.success(request, translate_ui("Monthly budget saved successfully.", language))
            return redirect(f"{reverse('dashboard')}#monthly-budgets")
    elif form_type == "savings_goal":
        budget_form = BudgetForm(initial={"month": first_day_of_current_month()})
        goal_form = SavingsGoalForm(request.POST)
        if goal_form.is_valid():
            goal = goal_form.save(commit=False)
            goal.user = request.user
            goal.save()
            messages.success(request, translate_ui("Savings goal created successfully.", language))
            return redirect(f"{reverse('dashboard')}#savings-goals")
    elif form_type == "goal_contribution":
        budget_form = BudgetForm(initial={"month": first_day_of_current_month()})
        goal_form = SavingsGoalForm()
        goal = get_object_or_404(
            SavingsGoal, pk=request.POST.get("goal_id"), user=request.user
        )
        contribution_goal_id = goal.pk
        contribution_form = GoalContributionForm(request.POST, auto_id=f"id_goal_{goal.pk}_%s")
        if contribution_form.is_valid():
            with transaction.atomic():
                goal = SavingsGoal.objects.select_for_update().get(pk=goal.pk, user=request.user)
                updated_amount = goal.saved_amount + contribution_form.cleaned_data["amount"]
                if updated_amount > MAX_MONEY:
                    contribution_form.add_error("amount", localize_ui(MONEY_LIMIT))
                else:
                    goal.saved_amount = updated_amount
                    goal.save(update_fields=["saved_amount"])
            if contribution_form.errors:
                messages.error(request, localize_ui(MONEY_LIMIT))
                return redirect("/dashboard/#savings-goals")
            messages.success(
                request,
                translate_ui("Progress updated for {name}.", language, name=goal.name),
            )
            return redirect(f"{reverse('dashboard')}#savings-goals")
    elif form_type == "transaction":
        budget_form = BudgetForm(initial={"month": first_day_of_current_month()})
        goal_form = SavingsGoalForm()
        if form.is_valid():
            new_transaction = form.save(commit=False)
            new_transaction.user = request.user
            new_transaction.save()
            messages.success(request, translate_ui("Transaction added successfully.", language))
            return redirect("home")
    else:
        budget_form = BudgetForm(initial={"month": first_day_of_current_month()})
        goal_form = SavingsGoalForm()

    if "goal_form" not in locals():
        goal_form = SavingsGoalForm()

    transaction_list = user_transactions
    search_query = request.GET.get("q", "").strip()
    selected_type = request.GET.get("type", "")
    transaction_range = DateRangeForm(request.GET, prefix="transaction", month_key="transaction_month")
    month_start = first_day_of_current_month()
    if selected_type in Transaction.Type.values:
        transaction_list = transaction_list.filter(type=selected_type)
    transaction_list = transaction_range.filter(transaction_list)
    if search_query:
        needle = search_query.casefold()
        transaction_list = [entry for entry in transaction_list if needle in entry.category.casefold()
                            or needle in entry.note.casefold() or needle in entry.subcategory.casefold()
                            or needle in translate_ui(entry.subcategory, language).casefold()
                            or needle in translate_ui(TransactionForm.CATEGORY_ALIASES.get(entry.category.casefold(), entry.category), language).casefold()]
    income, expenses = financial_totals(list(user_transactions))
    budgets = Budget.objects.filter(user=request.user, month=month_start)
    for budget in budgets:
        budget.spent = sum((entry.amount for entry in user_transactions
            if entry.type == Transaction.Type.EXPENSE and budget_matches(budget, entry)
            and entry.date.year == month_start.year and entry.date.month == month_start.month), Decimal("0.00"))
        budget.remaining = budget.amount - budget.spent
        budget.spent_percent = round(budget.spent / budget.amount * 100) if budget.amount > 0 else 0
        budget.progress_percent = min(100, max(0, budget.spent_percent))

    savings_goals = SavingsGoal.objects.filter(user=request.user)
    for goal in savings_goals:
        goal.contribution_form = (
            contribution_form if goal.pk == contribution_goal_id
            else GoalContributionForm(auto_id=f"id_goal_{goal.pk}_%s")
        )
        for name, value in savings_plan(goal).items():
            setattr(goal, name, value)
    financial_tips = FinancialTip.objects.filter(is_active=True)
    available_offers = StudentOffer.objects.filter(is_active=True).filter(
        Q(valid_until__isnull=True) | Q(valid_until__gte=timezone.localdate())
    ) if student_offers_allowed else StudentOffer.objects.none()
    offer_categories = list(
        available_offers.order_by("category")
        .values_list("category", flat=True)
        .distinct()
    )
    selected_offer_category = request.GET.get("offer_category", "").strip()
    if selected_offer_category in offer_categories:
        available_offers = available_offers.filter(category=selected_offer_category)
    else:
        selected_offer_category = ""
    challenge_entries = prepare_entries(request.user)
    joined_ids = {entry.challenge_id for entry in challenge_entries}
    saving_challenges = SavingChallenge.objects.filter(is_active=True).exclude(pk__in=joined_ids)

    report_range = DateRangeForm(request.GET, month_key="month", default_month=True)
    report_transactions = list(report_range.filter(user_transactions))
    report_income, report_expenses = financial_totals(report_transactions)
    report_income_categories = category_totals(report_transactions, Transaction.Type.INCOME)
    report_expense_categories = category_totals(report_transactions, Transaction.Type.EXPENSE)

    return render(
        request,
        "finance/dashboard.html",
        {
            "deletion_request": latest_deletion_request(request.user) if not request.user.is_staff and not request.user.is_superuser else None,
            "form": form,
            "transactions": transaction_list,
            "recent_transactions": user_transactions[:5],
            "profile": profile,
            "profile_form": profile_form,
            "account_details_form": account_details_form,
            "password_change_form": password_change_form,
            "search_query": search_query,
            "selected_type": selected_type,
            "transaction_range": transaction_range,
            "transaction_types": Transaction.Type.choices,
            # The headline cards use the same interval as Finance Report so
            # changing a report filter never leaves two different totals on
            # the same dashboard.
            "income_total": report_income,
            "expense_total": report_expenses,
            "balance": report_income - report_expenses,
            "budget_form": budget_form,
            "budgets": budgets,
            "goal_form": goal_form,
            "contribution_goal_id": contribution_goal_id,
            "savings_goals": savings_goals,
            "financial_tips": financial_tips,
            "student_offers": available_offers,
            "student_offers_allowed": student_offers_allowed,
            "student_request": student_request,
            "offer_categories": offer_categories,
            "selected_offer_category": selected_offer_category,
            "saving_challenges": saving_challenges,
            "active_challenges": [entry for entry in challenge_entries if not entry.completed_at],
            "completed_challenges": [entry for entry in challenge_entries if entry.completed_at],
            "challenge_history": challenge_entries,
            "challenge_start_form": ChallengeStartForm(),
            "current_month": month_start,
            "report_range": report_range,
            "report_income": report_income,
            "report_expenses": report_expenses,
            "report_balance": report_income - report_expenses,
            "report_income_categories": report_income_categories,
            "report_expense_categories": report_expense_categories,
        },
    )


def monthly_report_data(request):
    report_range = DateRangeForm(request.GET, month_key="month", default_month=True)
    transactions = list(report_range.filter(Transaction.objects.filter(user=request.user)).order_by("date", "created_at"))
    income, expenses = financial_totals(transactions)
    return report_range, transactions, income, expenses


@login_required
def monthly_report_xlsx(request):
    report_range, transactions, income, expenses = monthly_report_data(request)
    if not report_range.is_valid():
        return HttpResponse(report_range.errors.as_text(), status=400, content_type="text/plain; charset=utf-8")
    start, end = report_range.cleaned_data["start_date"], report_range.cleaned_data["end_date"]
    period = f"{start:%Y-%m-%d}-to-{end:%Y-%m-%d}" if start else "all"
    return FileResponse(
        monthly_workbook(
            start, iter(transactions), income, expenses,
            request.session.get("site_language", "en"),
            end_date=end,
        ),
        as_attachment=True,
        filename=f"finance-report-{period}.xlsx",
    )


@login_required
def monthly_report_csv(request):
    report_range, transactions, income, expenses = monthly_report_data(request)
    if not report_range.is_valid():
        return HttpResponse(report_range.errors.as_text(), status=400, content_type="text/plain; charset=utf-8")
    start, end = report_range.cleaned_data["start_date"], report_range.cleaned_data["end_date"]
    period = f"{start:%Y-%m-%d}-to-{end:%Y-%m-%d}" if start else "all"
    response = HttpResponse(content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = (
        f'attachment; filename="finance-report-{period}.csv"'
    )
    response.write("\ufeff")  # Excel recognizes UTF-8 correctly with this marker.
    writer = csv.writer(response)
    writer.writerow(["Finance Report", start.isoformat() if start else "", end.isoformat() if end else ""])
    writer.writerow(["Total income", income])
    writer.writerow(["Total expenses", expenses])
    writer.writerow(["Monthly balance", income - expenses])
    writer.writerow([])
    writer.writerow(["Date", "Type", "Category", "Amount", "Note"])

    def safe_text(value):
        value = str(value or "")
        if value.startswith(("=", "+", "-", "@", "\t", "\r")):
            return "'" + value
        return value

    for transaction in transactions:
        writer.writerow(
            [
                transaction.date.isoformat(),
                transaction.get_type_display(),
                safe_text(transaction.category + (" / " + transaction.subcategory if transaction.subcategory else "")),
                transaction.amount,
                safe_text(transaction.note),
            ]
        )
    return response


@login_required
def budget_delete(request, pk):
    budget = get_object_or_404(Budget, pk=pk, user=request.user)
    if request.method == "POST":
        budget.delete()
        messages.success(
            request,
            translate_ui(
                "Monthly budget deleted successfully.",
                request.session.get("site_language", "en"),
            ),
        )
        return redirect(f"{reverse('dashboard')}#monthly-budgets")
    return render(request, "finance/budget_confirm_delete.html", {"budget": budget})


@login_required
def savings_goal_edit(request, pk):
    goal = get_object_or_404(SavingsGoal, pk=pk, user=request.user)
    return_url = f"{reverse('dashboard')}#savings-goals"
    form = SavingsGoalForm(
        request.POST if request.method == "POST" else None, instance=goal
    )
    if request.method == "POST" and form.is_valid():
        goal = form.save(commit=False)
        goal.save(update_fields=form.changed_data)
        messages.success(
            request,
            translate_ui("Savings goal updated successfully.", request.session.get("site_language", "en")),
        )
        return redirect(return_url)
    return render(request, "finance/transaction_form.html", {
        "form": form,
        "title": "Edit savings goal",
        "button_label": "Save changes",
        "return_url": return_url,
    })


@login_required
def savings_goal_delete(request, pk):
    goal = get_object_or_404(SavingsGoal, pk=pk, user=request.user)
    if request.method == "POST":
        goal.delete()
        messages.success(
            request,
            translate_ui("Savings goal deleted successfully.", request.session.get("site_language", "en")),
        )
        return redirect(f"{reverse('dashboard')}#savings-goals")
    return render(request, "finance/savings_goal_confirm_delete.html", {"goal": goal})


@sensitive_post_parameters("amount", "note", "category")
@login_required
def transaction_edit(request, pk):
    transaction = get_object_or_404(Transaction, pk=pk, user=request.user)
    categories = Transaction.objects.filter(user=request.user).order_by("type", "category").values_list("type", "category").distinct()
    language = request.session.get("site_language", "en")
    if request.method == "POST":
        form = TransactionForm(request.POST, instance=transaction, language=language, categories=categories)
        if form.is_valid():
            form.save()
            messages.success(
                request,
                translate_ui("Transaction updated successfully.", language),
            )
            return redirect("home")
    else:
        form = TransactionForm(instance=transaction, language=language, categories=categories)
    return render(
        request,
        "finance/transaction_form.html",
        {"form": form, "title": "Edit transaction", "button_label": "Save changes"},
    )


@login_required
def transaction_delete(request, pk):
    transaction = get_object_or_404(Transaction, pk=pk, user=request.user)
    if request.method == "POST":
        transaction.delete()
        messages.success(
            request,
            translate_ui(
                "Transaction deleted successfully.",
                request.session.get("site_language", "en"),
            ),
        )
        return redirect("home")
    return render(request, "finance/transaction_confirm_delete.html", {"transaction": transaction})


@login_required
def transaction_delete_all(request):
    """Show a confirmation page, then remove only the signed-in user's transactions."""
    transactions = Transaction.objects.filter(user=request.user)
    if request.method == "POST":
        deleted_count, _ = transactions.delete()
        language = request.session.get("site_language", "en")
        messages.success(
            request,
            translate_ui(
                "All transactions deleted successfully.",
                language,
                count=deleted_count,
            ),
        )
        return redirect("home")
    return render(
        request,
        "finance/transaction_confirm_delete_all.html",
        {"transaction_count": transactions.count()},
    )
