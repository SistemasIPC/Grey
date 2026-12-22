"""
Gestión de organizaciones (General, Sínodo, Presbiterio) y de sus carpetas.

Al crear un Presbiterio el modelo genera:
- media/presbiterios/<codigo>/{img,css}/{reportes,logos,banner}
- base/templates/plantillas/presbiterio_<codigo>  (copia de plantilla_general)
Aquí se revisa su estado, se crean las que falten y se eliminan al borrar la organización (si se pide).
"""
import os
import shutil

from django.conf import settings
from django.core.exceptions import ValidationError

from . import models as modelos
from .models import (CARPETAS_PRESBITERIO, SUBCARPETAS_PRESBITERIO, Asamblea, Miembro, Organo, Presbiterio,
                     Usuario_presbiterio)


def ruta_media(codigo):
    return os.path.join(settings.MEDIA_ROOT, "presbiterios", codigo)


def ruta_plantillas():
    return os.path.join(settings.BASE_DIR, "base", "templates", "plantillas")


def ruta_plantilla(codigo):
    return os.path.join(ruta_plantillas(), f"presbiterio_{codigo}")


def estado_carpetas(presbiterio):
    """Lista de carpetas esperadas con si existen. Rutas relativas para mostrar."""
    c = presbiterio.codigo
    filas = [(f"media/presbiterios/{c}", ruta_media(c))]
    for carpeta in CARPETAS_PRESBITERIO:
        filas.append((f"media/presbiterios/{c}/{carpeta}", os.path.join(ruta_media(c), carpeta)))
        for sub in SUBCARPETAS_PRESBITERIO:
            filas.append((f"media/presbiterios/{c}/{carpeta}/{sub}", os.path.join(ruta_media(c), carpeta, sub)))
    filas.append((f"base/templates/plantillas/presbiterio_{c}", ruta_plantilla(c)))
    carpetas = [{"ruta": r, "existe": os.path.isdir(a)} for r, a in filas]
    faltan = sum(1 for x in carpetas if not x["existe"])
    return {"carpetas": carpetas, "faltan": faltan, "completas": faltan == 0,
            "plantilla_general": os.path.isdir(os.path.join(ruta_plantillas(), "plantilla_general"))}


def crear_carpetas(presbiterio):
    """Crea las carpetas que falten (no toca las que ya existen ni su contenido)."""
    if not os.path.isdir(os.path.join(ruta_plantillas(), "plantilla_general")):
        raise ValidationError("No existe la plantilla general (base/templates/plantillas/plantilla_general): "
                              "no se puede crear la plantilla del presbiterio.")
    try:
        modelos.generar_carpetas_presbiterios(presbiterio.codigo)
    except OSError as e:
        raise ValidationError(f"No se pudieron crear las carpetas: {e}")


def _borrar_dentro(ruta, base):
    ruta, base = os.path.realpath(ruta), os.path.realpath(base)
    if os.path.commonpath([ruta, base]) == base and ruta != base and os.path.isdir(ruta):
        shutil.rmtree(ruta)
        return True
    return False


def eliminar_carpetas(codigo):
    """Borra la carpeta de media y la plantilla del presbiterio. Devuelve cuántas borró."""
    if not codigo or not codigo.isalnum():
        return 0
    return (int(_borrar_dentro(ruta_media(codigo), os.path.join(settings.MEDIA_ROOT, "presbiterios")))
            + int(_borrar_dentro(ruta_plantilla(codigo), ruta_plantillas())))


def uso(presbiterio):
    """Registros que dependen de la organización (se borrarían en cascada)."""
    from base.models import Iglesia
    datos = {
        "dependencias": presbiterio.dependencias.count(),
        "asambleas": Asamblea.objects.filter(organizacion=presbiterio).count(),
        "miembros": Miembro.objects.filter(organizacion=presbiterio).count(),
        "organos": Organo.objects.filter(organizacion=presbiterio).count(),
        "iglesias": Iglesia.objects.filter(presbiterio=presbiterio).count(),
        "usuarios": Usuario_presbiterio.objects.filter(presbiterio=presbiterio).count(),
    }
    datos["total"] = sum(datos.values())
    return datos


def puede_eliminarse(presbiterio):
    return uso(presbiterio)["total"] == 0


def eliminar(presbiterio, borrar_carpetas=False):
    if not puede_eliminarse(presbiterio):
        raise ValidationError("La organización tiene información asociada: desactívela en lugar de eliminarla.")
    codigo = presbiterio.codigo
    presbiterio.delete()
    return eliminar_carpetas(codigo) if borrar_carpetas else 0


def padres_validos(tipo):
    """Organizaciones que pueden ser padre según el tipo (Sínodo → General, Presbiterio → Sínodo)."""
    tipo_padre = {"S": "G", "P": "S"}.get(tipo)
    return Presbiterio.objects.filter(tipo=tipo_padre) if tipo_padre else Presbiterio.objects.none()


def es_admin_del_presbiterio(user, presbiterio):
    """Superusuario del sistema o superusuario (Usuario_presbiterio) de ese presbiterio."""
    return user.is_superuser or Usuario_presbiterio.objects.filter(
        usuario=user, presbiterio=presbiterio, superusuario=True, activo=True).exists()


# ---------- Usuarios de la organización y su superusuario (uno solo) ----------
def superusuario_de(presbiterio):
    return Usuario_presbiterio.objects.filter(presbiterio=presbiterio, superusuario=True).select_related("usuario").first()


def usuarios_de(presbiterio):
    return (Usuario_presbiterio.objects.filter(presbiterio=presbiterio).select_related("usuario")
            .order_by("-superusuario", "-activo", "usuario__first_name", "usuario__last_name", "usuario__username"))


def nombre_usuario(up):
    return up.usuario.get_full_name() or up.usuario.username


def hacer_superusuario(up):
    """Nombra superusuario a 'up'. Devuelve el superusuario anterior (o None). El anterior deja de serlo."""
    if not up.activo:
        raise ValidationError(f"{nombre_usuario(up)} está inactivo en la organización: actívelo antes de nombrarlo superusuario.")
    if not up.usuario.is_active:
        raise ValidationError(f"La cuenta de {nombre_usuario(up)} está deshabilitada en el sistema.")
    if up.superusuario:
        raise ValidationError(f"{nombre_usuario(up)} ya es el superusuario.")
    anterior = superusuario_de(up.presbiterio_id)
    up.superusuario = True
    up.save()   # el modelo quita el rol al anterior en la misma transacción
    return anterior


def quitar_superusuario(up):
    if not up.superusuario:
        raise ValidationError(f"{nombre_usuario(up)} no es superusuario.")
    up.superusuario = False
    up.save()


def cambiar_activo(up, activo):
    """Activa o desactiva al usuario en la organización. Desactivar al superusuario le quita el rol."""
    era_super = up.superusuario
    up.activo = activo
    up.save()   # si queda inactivo, el modelo le quita el rol
    return era_super and not activo


def otras_organizaciones(up):
    return list(Usuario_presbiterio.objects.filter(usuario_id=up.usuario_id).exclude(pk=up.pk)
                .select_related("presbiterio").order_by("presbiterio__nombre"))


def cerrar_sesiones(usuario_id, presbiterio_id):
    """Cierra las sesiones abiertas del usuario en esa organización (sesiones guardadas en la base de datos)."""
    from django.conf import settings as ajustes
    from django.contrib.sessions.models import Session
    from django.utils import timezone
    if ajustes.SESSION_ENGINE not in ("django.contrib.sessions.backends.db", "django.contrib.sessions.backends.cached_db"):
        return 0
    cerradas = 0
    for s in Session.objects.filter(expire_date__gt=timezone.now()).iterator():
        datos = s.get_decoded()
        if str(datos.get("_auth_user_id")) == str(usuario_id) and datos.get("presbiterio_id") == presbiterio_id:
            s.delete()
            cerradas += 1
    return cerradas


def eliminar_usuario(up):
    """
    Quita al usuario de la organización (borra el vínculo Usuario_presbiterio). La cuenta del usuario NO se borra:
    puede pertenecer a otras organizaciones o estar asociada a un miembro. Sus sesiones abiertas en la organización
    se cierran, para que no siga trabajando en ella. Devuelve (era_superusuario, sesiones_cerradas).
    """
    era_super, usuario_id, org_id = up.superusuario, up.usuario_id, up.presbiterio_id
    up.delete()
    return era_super, cerrar_sesiones(usuario_id, org_id)


# ---------- Miembros ↔ usuarios de la organización ----------
def vincular_miembro(miembro, correo=None):
    """
    Asegura que el usuario de acceso del miembro esté asociado a su organización (Usuario_presbiterio).
    Si ya lo estaba no lo cambia (por ejemplo, si un superusuario lo había desactivado, sigue desactivado).
    Devuelve (usuario_presbiterio, creado).
    """
    if not miembro.id_usuario_id or not miembro.organizacion_id:
        return None, False
    up = Usuario_presbiterio.objects.filter(presbiterio_id=miembro.organizacion_id, usuario_id=miembro.id_usuario_id).first()
    if up:
        return up, False
    return Usuario_presbiterio.objects.create(presbiterio_id=miembro.organizacion_id, usuario_id=miembro.id_usuario_id,
                                              correo=correo or miembro.id_usuario.email or None), True
