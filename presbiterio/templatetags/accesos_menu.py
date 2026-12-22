"""{% menu_usuario as menu %}: menú de la barra superior, solo con los módulos a los que el usuario tiene acceso."""
from django import template
from django.urls import NoReverseMatch, reverse

from presbiterio import accesos

register = template.Library()


def _url(nombre, *args):
    try:
        return reverse(nombre, args=args)
    except NoReverseMatch:
        return None


@register.simple_tag(takes_context=True)
def menu_usuario(context):
    request = context.get("request")
    if not request or not request.user.is_authenticated:
        return []
    from presbiterio import actas as reglas_acta, consistorios as reglas_consistorio, asistencia
    from presbiterio.models import Asamblea
    user, pid = request.user, request.session.get("presbiterio_id")
    secciones = {s: [] for s in accesos.SECCIONES}

    def agregar(seccion, texto, url):
        if url:
            secciones[seccion].append({"texto": texto, "url": url, "activo": request.path == url})

    # Asamblea vigente (abierta) del presbiterio: accesos directos
    vigente = None
    if pid:
        vigente = next((a for a in Asamblea.objects.filter(organizacion_id=pid, finalizada=False).select_related("id_estado")
                        .order_by("-fecha_inicio") if a.id_estado_id
                        and asistencia.normalizar(a.id_estado.descripcion).startswith("abiert")), None)
    if vigente and accesos.puede(request, "asambleas"):
        agregar("Asamblea", "Asamblea vigente", _url("asamblea", vigente.id))
    for clave, (_, seccion, enlaces, _) in accesos.MODULOS.items():
        if clave == "consistorios" or not accesos.puede(request, clave):
            continue
        for texto, ruta in enlaces:
            agregar(seccion, texto, _url(ruta))
        if clave == "mociones" and vigente:
            agregar(seccion, "Mociones de la asamblea vigente", _url("mociones", vigente.id))
        if clave == "informes" and vigente:
            agregar(seccion, "Informes de la asamblea vigente", _url("informes_asamblea", vigente.id))
    organo = context.get("organo")   # «ver última votación» (página de inicio)
    if organo and accesos.puede(request, "postulaciones"):
        agregar("Asamblea", "Ver última votación", _url("grafica_votos", organo.id))

    # Opciones con regla propia
    if reglas_acta.cargos_del_usuario(user):
        agregar("Organización", "Actas de órganos", _url("organo_acta_list"))
    from presbiterio import eventos as reglas_eventos
    if not accesos.puede(request, "eventos") and reglas_eventos.tiene_eventos(request, pid):
        agregar("Eventos", "Eventos de mis órganos", _url("eventos_lista"))
        if not accesos.puede(request, "mensajes"):
            agregar("Mensajes", "Nuevo mensaje", _url("mensaje_nuevo"))
            agregar("Mensajes", "WhatsApp por enviar", _url("mensajes_whatsapp_pendientes"))
            agregar("Mensajes", "Historial de mensajes", _url("mensajes_historial"))
    if not accesos.puede(request, "encuestas") and (reglas_acta.cargos_del_usuario(user) or accesos.puede(request, "asambleas")):
        agregar("Encuestas", "Encuestas", _url("encuestas_lista"))
    modera = reglas_consistorio.mis_moderaciones(user).exists()
    if modera:
        agregar("Iglesias", "Seguimiento del moderador", _url("mis_iglesias_moderadas"))
    if modera or accesos.puede(request, "consistorios"):
        agregar("Iglesias", "Consistorios", _url("consistorios"))

    # Administración
    if pid and accesos.es_superusuario_org(user, pid):
        agregar("Administración", "Usuarios y accesos", _url("usuarios_presbiterio"))
        agregar("Administración", "Perfiles de usuario", _url("perfiles_usuario"))
        agregar("Administración", "Accesos por órgano y cargo", _url("accesos_cargo"))
    if user.is_superuser:
        agregar("Administración", "Organizaciones", _url("organizaciones"))
    return [{"seccion": s, "items": items, "activa": any(i["activo"] for i in items)} for s, items in secciones.items() if items]



@register.simple_tag(takes_context=True)
def tiene_modulo(context, clave):
    """{% tiene_modulo 'mis_votaciones' as puede %}: el usuario puede usar el módulo en la organización en sesión."""
    request = context.get("request")
    return bool(request) and accesos.puede(request, clave)


@register.simple_tag(takes_context=True)
def url_pagina(context, numero):
    """?…&page=N conservando los filtros de la búsqueda actual."""
    params = context["request"].GET.copy()
    params["page"] = numero
    return "?" + params.urlencode()


@register.simple_tag
def paginas_cercanas(pagina):
    """Números de página para el paginador, con «…» donde hay saltos: 1 … 4 5 6 … 20."""
    return list(pagina.paginator.get_elided_page_range(pagina.number, on_each_side=1, on_ends=1))
