from django import template

register = template.Library()


@register.filter
def duracion(td):
    """timedelta -> 'HH:MM:SS'. Uso: {{ sesion.duracion_efectiva|duracion }}"""
    if td is None or td == "":
        return "—"
    if callable(td):
        td = td()
    total = max(int(td.total_seconds()), 0)
    h, resto = divmod(total, 3600)
    m, s = divmod(resto, 60)
    return f"{h:02d}:{m:02d}:{s:02d}"
