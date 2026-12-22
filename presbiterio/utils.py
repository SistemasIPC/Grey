from django.shortcuts import get_object_or_404
from .models import Usuario_presbiterio,ConfiPresbiterio



def cargar_sesion_usuario(request, user,usuario_presbiterio=None):



    request.session.cycle_key()

    request.session["es_superusuario"] = (
        user.is_superuser
    )

    request.session["is_authenticated"] = user.is_authenticated
    request.session["user_id"] = user.id

    request.session["username"] = user.username
    request.session["nombre_completo"] = (user.get_full_name())

    if not user.is_superuser:

        if usuario_presbiterio:
            request.session["usuario_presbiterio_id"] = (
                usuario_presbiterio.id
            )

            #request.session["presbiterio_codigo"] = (
            #    usuario_presbiterio.id_presbiterio.codigo
            #)


            request.session["presbiterio_id"] = (
                usuario_presbiterio.presbiterio.id
            )

            request.session["presbiterio_activo"] = (
                usuario_presbiterio.presbiterio.activo
            )

            request.session["presbiterio_nombre"] = (
                usuario_presbiterio.presbiterio.nombre
            )

            request.session["presbiterio_correo"] = (
                usuario_presbiterio.correo
            )

            request.session["presbiterio_superusuario"] = (
                usuario_presbiterio.superusuario
            )

            request.session["tipo_organizacion"] = (
                usuario_presbiterio.presbiterio.tipo
            )
            request.session["des_organizacion"] = (
                usuario_presbiterio.presbiterio.get_tipo_display()
                if usuario_presbiterio.presbiterio
                else ""
            )
            request.session["token_registro"] = str(
                usuario_presbiterio.presbiterio.token
            )

            config  = ConfiPresbiterio.objects.filter(presbiterio=usuario_presbiterio.presbiterio ).first()
            guardar_banner_en_sesion(request, config)


def guardar_banner_en_sesion(request, config):
    """
    Deja en la sesión la ruta del banner (la usa principal.html). Se llama al iniciar sesión y cada vez que
    se guarda la configuración, para que un banner nuevo o quitado se vea sin volver a iniciar sesión.
    'version_banner' evita que el navegador muestre la imagen anterior (el archivo conserva el mismo nombre).
    """
    request.session["altura_banner"] = config.altura_banner if config else ConfiPresbiterio.ALTURA_BANNER_PREDETERMINADA
    request.session["registros_por_pagina"] = (config.registros_por_pagina if config
                                               else ConfiPresbiterio.REGISTROS_POR_PAGINA_PREDETERMINADO)
    logo = config.logo_presbiterio if config else None
    if logo:
        try:
            version = int(logo.storage.get_modified_time(logo.name).timestamp())
        except (OSError, NotImplementedError):
            version = ""
        request.session["ruta_logo_presbiterio"] = f"{logo.name}?v={version}"
    else:
        request.session.pop("ruta_logo_presbiterio", None)
    imagen = config.imagen_banner_presbiterio if config else None
    if imagen:
        request.session["ruta_imagen_banner_presbiterio"] = imagen.name
        try:
            request.session["version_banner"] = int(imagen.storage.get_modified_time(imagen.name).timestamp())
        except (OSError, NotImplementedError):
            request.session["version_banner"] = ""
    else:
        request.session.pop("ruta_imagen_banner_presbiterio", None)
        request.session.pop("version_banner", None)






def obtener_presbiterio(request):


    usuario_presbiterio = get_object_or_404(
        Usuario_presbiterio,
        usuario=request.user,
        presbiterio__activo=True
    )

    return usuario_presbiterio.presbiterio


def obtener_usuario_presbiterio(request):

    usuario_presbiterio = get_object_or_404(
        Usuario_presbiterio,
        usuario=request.user,
        presbiterio__activo=True
    )

    return usuario_presbiterio



# Datos del presbiterio que se guardan en la sesión (los usa principal.html y los módulos)
CLAVES_SESION_PRESBITERIO = ("presbiterio_id", "presbiterio_activo", "presbiterio_nombre", "tipo_organizacion",
                             "des_organizacion", "token_registro", "ruta_imagen_banner_presbiterio", "version_banner",
                             "tablero_asamblea_id", "importar_mociones", "altura_banner",
                             "ruta_logo_presbiterio", "registros_por_pagina")


def cargar_presbiterio_en_sesion(request, presbiterio):
    """El superusuario del sistema trabaja en una organización: se carga en su sesión como a sus usuarios."""
    salir_de_presbiterio(request)
    request.session["presbiterio_id"] = presbiterio.id
    request.session["presbiterio_activo"] = presbiterio.activo
    request.session["presbiterio_nombre"] = presbiterio.nombre
    request.session["tipo_organizacion"] = presbiterio.tipo
    request.session["des_organizacion"] = presbiterio.get_tipo_display()
    request.session["token_registro"] = str(presbiterio.token)
    guardar_banner_en_sesion(request, ConfiPresbiterio.objects.filter(presbiterio=presbiterio).first())


def salir_de_presbiterio(request):
    for clave in CLAVES_SESION_PRESBITERIO:
        request.session.pop(clave, None)



# ---------- Paginación de los listados ----------
def registros_por_pagina(request):
    """Registros por página de la organización en sesión (Configuración → Registros por página; por defecto 25)."""
    n = request.session.get("registros_por_pagina")
    if not n and request.session.get("presbiterio_id"):
        config = ConfiPresbiterio.objects.filter(presbiterio_id=request.session["presbiterio_id"]).first()
        n = config.registros_por_pagina if config else None
        request.session["registros_por_pagina"] = n or ConfiPresbiterio.REGISTROS_POR_PAGINA_PREDETERMINADO
    return int(n or ConfiPresbiterio.REGISTROS_POR_PAGINA_PREDETERMINADO)


def paginar(request, registros, por_pagina=None):
    """Página pedida (?page=) del listado; acepta un queryset o una lista. Una página fuera de rango da la última."""
    from django.core.paginator import Paginator
    return Paginator(registros, por_pagina or registros_por_pagina(request)).get_page(request.GET.get("page"))
