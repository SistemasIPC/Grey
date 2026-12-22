"""Fechas en español sin depender del idioma configurado: {% load eventos_tags %}{{ fecha|dia_corto }}."""
from django import template

from presbiterio.forms import DIAS_SEMANA, MESES_ES, fecha_larga

register = template.Library()


@register.filter
def dia_corto(f):
    """Jue 17/12"""
    return f"{DIAS_SEMANA[f.weekday()][:3].capitalize()} {f:%d/%m}" if f else ""


@register.filter
def dia_medio(f):
    """Jueves 17/12/2026"""
    return f"{DIAS_SEMANA[f.weekday()].capitalize()} {f:%d/%m/%Y}" if f else ""


@register.filter
def dia_largo(f):
    """Jueves 17 de diciembre de 2026"""
    return fecha_larga(f) if f else ""


@register.filter
def dia_sin_anio(f):
    """Jueves 17 de diciembre"""
    return f"{DIAS_SEMANA[f.weekday()].capitalize()} {f.day} de {MESES_ES[f.month - 1]}" if f else ""
