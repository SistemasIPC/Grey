from django import template

from presbiterio import accesos
from presbiterio.votacion import asistente_habilitado

register = template.Library()


@register.inclusion_tag("presbiterio/votacion/_boton_votacion.html", takes_context=True)
def boton_votacion(context):
    """
    Botón de acceso al módulo de asistente de votación.
    Se muestra a usuarios autenticados con el módulo «Mi votación» y solo se habilita si el usuario está
    asociado al quórum de la sesión activa.  Uso: {% load votacion_tags %}{% boton_votacion %}
    """
    request = context.get("request")
    usuario = getattr(request, "user", None)
    if not usuario or not usuario.is_authenticated or not accesos.puede(request, "mi_votacion"):
        return {"mostrar": False}
    asistente, _, motivo = asistente_habilitado(usuario)
    return {"mostrar": True, "habilitado": bool(asistente), "motivo": motivo}
