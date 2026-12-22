"""
Archivos de /media/.

Solo se sirven directamente las imágenes y estilos públicos de cada organización
(media/presbiterios/<código>/img/... y .../css/...): banner, logo e imágenes de eventos, que
también se ven en las páginas públicas de inscripción, registro y encuestas.

Todo lo demás (actas, informes, documentos de asamblea, reportes de moderación) responde 404 por
esta ruta. Esos archivos se entregan solo por sus vistas protegidas, que revisan la sesión, la
organización y el permiso: acta_archivo, reporte_acta_archivo, informe_archivo,
documento_asamblea, moderacion_archivo y buscar_archivo_*.
"""
import posixpath
import re

from django.conf import settings
from django.http import Http404
from django.views.static import serve

# presbiterios/<código>/img/... o presbiterios/<código>/css/...
RUTA_PUBLICA = re.compile(r"^presbiterios/[A-Za-z0-9_-]+/(img|css)/[^/].*$")


def es_ruta_publica(ruta):
    """True si la ruta relativa a MEDIA_ROOT es pública. Rechaza '..', rutas absolutas y barras invertidas."""
    if not ruta or "\\" in ruta or "\x00" in ruta or ruta.startswith("/"):
        return False
    normal = posixpath.normpath(ruta)
    if normal != ruta.rstrip("/") or normal.startswith("..") or "/../" in f"/{normal}/":
        return False
    return bool(RUTA_PUBLICA.match(normal))


def media_publica(request, ruta):
    if not es_ruta_publica(ruta):
        raise Http404("Archivo no disponible.")
    return serve(request, ruta, document_root=settings.MEDIA_ROOT)
