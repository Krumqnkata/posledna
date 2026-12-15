from django.urls import path

from . import account_views, views

urlpatterns = [
    path("", views.home, name="home"),
    path("api/rooms/", views.create_room, name="create_room"),
    path("api/quick/", views.quick_play, name="quick_play"),
    path("api/public-rooms/", views.public_rooms, name="public_rooms"),
    path("api/rooms/<str:code>/", views.room_status, name="room_status"),
    path("api/prefs/", account_views.prefs_api, name="prefs_api"),
    path("room/<str:code>/", views.room, name="room"),
    path("klasaciya/", views.leaderboard, name="leaderboard"),
    path("pravila/", views.rules, name="rules"),
    path("nastroyki/", account_views.settings_page, name="settings"),
    path("vhod/", account_views.LoginView.as_view(), name="login"),
    path("izhod/", account_views.logout_view, name="logout"),
    path("registraciya/", account_views.signup, name="signup"),
    path("profil/", account_views.my_profile, name="profile"),
    path("profil/redaktirai/", account_views.edit_profile, name="edit_profile"),
    path("profil/parola/", account_views.PasswordChangeView.as_view(), name="password_change"),
    path("profil/iztrii/", account_views.delete_account, name="delete_account"),
    path("igrach/<int:user_id>/", account_views.public_profile, name="public_profile"),
]
