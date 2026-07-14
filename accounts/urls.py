from django.urls import path

from . import views

urlpatterns = [
    path("register/", views.RegisterView.as_view(), name="register"),
    path("verify-email/", views.VerifyEmailView.as_view(), name="verify-email"),
    path("login/", views.LoginView.as_view(), name="login"),
    path("logout/", views.LogoutView.as_view(), name="logout"),
    path("me/", views.MeView.as_view(), name="me"),
    path(
        "stores/<int:store_id>/features/",
        views.StoreFeaturesView.as_view(),
        name="store-features",
    ),
    path(
        "stores/<int:store_id>/branding/",
        views.BrandingView.as_view(),
        name="store-branding",
    ),
    path(
        "stores/<int:store_id>/",
        views.StoreDeleteView.as_view(),
        name="store-delete",
    ),
]
