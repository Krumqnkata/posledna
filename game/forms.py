from django import forms
from django.conf import settings
from django.contrib.auth import get_user_model, password_validation
from django.contrib.auth.forms import AuthenticationForm, PasswordChangeForm, UserCreationForm

from . import services
from .models import Profile
from .prefs import AVATAR_COLORS, AVATAR_EMOJIS, clean_prefs


def _check_display_name(value: str, exclude_user=None) -> str:
    try:
        name = services.clean_name(value, services.banned_words())
    except services.InvalidInput as exc:
        raise forms.ValidationError(exc.message)
    qs = Profile.objects.filter(name_key=Profile.key_for(name))
    if exclude_user is not None:
        qs = qs.exclude(user=exclude_user)
    if qs.exists():
        raise forms.ValidationError("Това име вече е заето.")
    return name


class StyledMixin:
    """Добавя класа на полетата от дизайна към всички текстови полета."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            if not isinstance(field.widget, (forms.RadioSelect, forms.CheckboxInput)):
                field.widget.attrs["class"] = (field.widget.attrs.get("class", "") + " input").strip()


class LoginForm(StyledMixin, AuthenticationForm):
    pass


class StyledPasswordChangeForm(StyledMixin, PasswordChangeForm):
    pass


class SignupForm(StyledMixin, UserCreationForm):
    username = forms.CharField(
        label="Потребителско име",
        max_length=settings.GAME_NAME_MAX,
        help_text=f"До {settings.GAME_NAME_MAX} символа. С него влизаш и така те виждат в играта.",
        widget=forms.TextInput(attrs={"autocomplete": "username", "autofocus": True}),
    )

    class Meta(UserCreationForm.Meta):
        model = get_user_model()
        fields = ("username",)

    def clean_username(self):
        # Профилите пазят името с малки букви (name_key), така че „Мария“ и „мария“ се засичат
        # и на SQLite, където iexact работи само за латиница.
        name = _check_display_name(self.cleaned_data["username"])
        if get_user_model().objects.filter(username__iexact=name).exists():
            raise forms.ValidationError("Това потребителско име вече е заето.")
        return name

    def save(self, commit=True):
        user = super().save(commit=commit)
        if commit:
            Profile.objects.create(
                user=user,
                display_name=user.username,
                avatar_color=AVATAR_COLORS[user.pk % len(AVATAR_COLORS)],
                prefs=clean_prefs({}),
            )
        return user


class ProfileForm(StyledMixin, forms.ModelForm):
    avatar_color = forms.ChoiceField(
        label="Цвят на аватара", choices=[(c, c) for c in AVATAR_COLORS], widget=forms.RadioSelect
    )
    avatar_emoji = forms.ChoiceField(
        label="Емоджи", choices=[(e, e or "Инициали") for e in AVATAR_EMOJIS], widget=forms.RadioSelect, required=False
    )

    class Meta:
        model = Profile
        fields = ("display_name", "avatar_color", "avatar_emoji")
        labels = {"display_name": "Име в играта"}

    def clean_display_name(self):
        return _check_display_name(self.cleaned_data["display_name"], exclude_user=self.instance.user)


class DeleteAccountForm(StyledMixin, forms.Form):
    password = forms.CharField(label="Парола за потвърждение", widget=forms.PasswordInput(attrs={"autocomplete": "current-password"}))

    def __init__(self, user, *args, **kwargs):
        self.user = user
        super().__init__(*args, **kwargs)

    def clean_password(self):
        password = self.cleaned_data["password"]
        if not self.user.check_password(password):
            raise forms.ValidationError("Грешна парола.")
        return password


__all__ = ["SignupForm", "ProfileForm", "DeleteAccountForm", "LoginForm", "StyledPasswordChangeForm", "password_validation"]
