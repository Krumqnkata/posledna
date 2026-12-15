from django import template
from django.utils.html import format_html

register = template.Library()


@register.filter
def initials(name: str) -> str:
    parts = [p for p in str(name or "").replace("_", " ").split() if p]
    if not parts:
        return "?"
    if len(parts) == 1:
        return parts[0][:2].upper()
    return (parts[0][0] + parts[1][0]).upper()


@register.simple_tag
def avatar(profile=None, name="", size_class=""):
    """Аватар: цвят и емоджи от профила, иначе инициали на неутрален фон."""
    if profile is not None:
        label = profile.avatar_emoji or initials(profile.display_name)
        cls = "avatar emoji" if profile.avatar_emoji else "avatar"
        return format_html('<span class="{} {}" style="--av:{}" aria-hidden="true">{}</span>', cls, size_class, profile.avatar_color, label)
    return format_html('<span class="avatar {}" style="--av:var(--panel-2);color:var(--text)" aria-hidden="true">{}</span>', size_class, initials(name))
