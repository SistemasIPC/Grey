"""{% load calendario_tags %}{% proximas_actividades %}: tarjeta con las próximas actividades visibles para el usuario
(para la página de inicio). No muestra nada si el usuario no tiene el módulo «calendario»."""
from django import template

register = template.Library()


@register.inclusion_tag("presbiterio/calendario/_proximas.html", takes_context=True)
def proximas_actividades(context, cantidad=5):
    request = context.get("request")
    vacio = {"mostrar": False}
    if not request or not request.user.is_authenticated or not request.session.get("presbiterio_id"):
        return vacio
    from presbiterio import calendario as reglas
    from presbiterio.models import Presbiterio
    if not reglas.puede_ver_calendario(request):
        return vacio
    presbiterio = Presbiterio.objects.filter(pk=request.session["presbiterio_id"]).first()
    if not presbiterio:
        return vacio
    return {"mostrar": True, "actividades": reglas.proximas(request, presbiterio, cantidad)}


@register.filter
def mes_corto(fecha):
    """dic, ene… (independiente del idioma configurado)."""
    from presbiterio.calendario import MESES
    return MESES[fecha.month - 1][:3] if fecha else ""
