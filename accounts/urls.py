from django.urls import path
from django.views.generic import RedirectView

from . import sso, views

app_name = "accounts"

urlpatterns = [
    path("", views.landing, name="landing"),
    path("privacy/", views.privacy, name="privacy"),
    path("signup/", views.signup, name="signup"),
    path("signup/setup/", views.setup, name="setup"),
    path("signup/continue/", views.continue_after_google, name="continue"),
    path("google/", sso.google_owner, name="google"),
    # The old owner pages now live in the owner's Account section (owner/account/...).
    path("owner-details/", RedirectView.as_view(pattern_name="owner:account_details"), name="details"),
    path("owner-social/", RedirectView.as_view(pattern_name="owner:account_details"), name="social"),
    path("owner-password/", RedirectView.as_view(url="/owner/account/credentials/?open=password"), name="password"),
]
