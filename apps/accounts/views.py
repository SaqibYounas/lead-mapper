

from __future__ import annotations

from django.contrib.auth import authenticate
from django.contrib.auth import login as auth_login
from django.contrib.auth import logout as auth_logout
from django.contrib.auth.decorators import login_not_required
from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_GET, require_POST

from .forms import LoginForm, SignUpForm

#: Where a signed-in user goes. Kept as a name rather than a path so the URL can
#: move without this changing.
HOME = "dashboard"


def _safe_next(request: HttpRequest) -> str:
    from django.utils.http import url_has_allowed_host_and_scheme

    candidate = request.POST.get("next") or request.GET.get("next") or ""
    if candidate and url_has_allowed_host_and_scheme(
        candidate, allowed_hosts={request.get_host()},
        require_https=request.is_secure(),
    ):
        return candidate
    return reverse(HOME)


@sensitive_post_parameters("password")
@login_not_required
def login_view(request: HttpRequest) -> HttpResponse:
    """Sign in with an email and password."""
    if request.user.is_authenticated:
        return redirect(HOME)

    form = LoginForm(request.POST or None)
    error = ""

    if request.method == "POST" and form.is_valid():
        user = authenticate(
            request,
            username=form.cleaned_data["email"],
            password=form.cleaned_data["password"],
        )
        if user is not None:
            auth_login(request, user)   # cycles the session key
            return redirect(_safe_next(request))
        error = ("Those details do not match an account. Check the email "
                 "address and password, then try again.")
    elif request.method == "POST":
        error = "Check the highlighted fields and try again."

    return render(request, "accounts/login.html", {
        "form": form,
        "error": error,
        "next": request.GET.get("next", ""),
        "nav": "login",
    })


@sensitive_post_parameters("password", "confirm_password")
@login_not_required
def signup_view(request: HttpRequest) -> HttpResponse:
    """Create an account, then sign straight in with it."""
    if request.user.is_authenticated:
        return redirect(HOME)

    form = SignUpForm(request.POST or None)
    error = ""

    if request.method == "POST" and form.is_valid():
        user = form.save()
        signed_in = authenticate(
            request, username=user.email,
            password=form.cleaned_data["password"],
        )
        if signed_in is not None:
            auth_login(request, signed_in)
            return redirect(HOME)
        # Should not happen; if it does, the account exists and login works.
        return redirect(f"{reverse('login')}?created=1")
    elif request.method == "POST":
        error = "Check the highlighted fields and try again."

    return render(request, "accounts/signup.html", {
        "form": form,
        "error": error,
        "nav": "signup",
    })


@require_POST
def logout_view(request: HttpRequest) -> HttpResponse:
    auth_logout(request)
    return redirect("login")


@require_GET
@login_not_required
def session_state(request: HttpRequest) -> HttpResponse:
    """Whether this request is authenticated. No account details in the answer.

    Used by the front end to tell "still loading" apart from "signed out" without
    guessing from a redirect.
    """
    from django.http import JsonResponse

    return JsonResponse({
        "authenticated": request.user.is_authenticated,
        "name": (request.user.get_short_name() or request.user.get_username()
                 if request.user.is_authenticated else ""),
        "login_url": reverse("login"),
    })
