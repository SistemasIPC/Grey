"""
Moderadores de las iglesias (comité de evangelismo).

1. Asignación: cada iglesia (categoría "Iglesia") tiene un moderador, que debe ser un ministro activo del
   presbiterio. Asignar, cambiar o quitar cierra la asignación vigente (fecha_fin) y, si corresponde, abre
   otra: nada se borra, así queda el historial de moderadores de cada iglesia.
2. Seguimiento: el usuario que es moderador vigente de una o varias iglesias registra reportes con fecha,
   descripción, el archivo del informe (obligatorio) y archivos de soporte.
"""
import datetime
import os

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Count, Prefetch

from base.models import Iglesia, Categoria_iglesia
from . import asistencia
from . import organos as reglas_organo
from .asistencia import normalizar
from .informes import EXTENSIONES_PERMITIDAS, TAMANO_MAXIMO_MB, _tamano, _validar_archivos
from .models import ArchivoReporteModeracion, Miembro, ModeracionIglesia, ReporteModeracion

CATEGORIA_IGLESIA = "iglesia"   # descripción de la categoría (sin tildes ni mayúsculas)
EXTENSIONES = ", ".join(sorted(e[1:] for e in EXTENSIONES_PERMITIDAS))
ACEPTA = ",".join(sorted(EXTENSIONES_PERMITIDAS))


def hoy():
    return reglas_organo.hoy()


# ---------- 1. Asignación ----------
def categorias_iglesia(presbiterio):
    """Categorías del presbiterio cuya descripción es "Iglesia" (sin importar tildes ni mayúsculas)."""
    return [c.id for c in Categoria_iglesia.objects.filter(presbiterio=presbiterio)
            if normalizar(c.descripcion) == CATEGORIA_IGLESIA]


def iglesias(presbiterio):
    """Iglesias activas del presbiterio cuya categoría es "Iglesia"."""
    return list(Iglesia.objects.filter(presbiterio=presbiterio, activa=True,
                                       categoria_id__in=categorias_iglesia(presbiterio)).order_by("nombre"))


def ministros(presbiterio):
    activos = (Miembro.objects.filter(organizacion=presbiterio, id_estado__codigo=asistencia.CODIGO_MIEMBRO_ACTIVO)
               .select_related("id_tipo").order_by("apellido", "nombre"))
    return [m for m in activos if reglas_organo.es_ministro(m)]


def vigente(iglesia):
    return ModeracionIglesia.objects.filter(iglesia=iglesia, fecha_fin__isnull=True).select_related("moderador").first()


def _cerrar(moderacion, usuario, motivo):
    # una asignación que empezó hoy se cierra hoy (no puede terminar antes de empezar)
    moderacion.fecha_fin = max(hoy(), moderacion.fecha_inicio)
    moderacion.finalizado_por = usuario
    moderacion.motivo_fin = (motivo or "").strip()[:200]
    moderacion.save(update_fields=["fecha_fin", "finalizado_por", "motivo_fin"])


def asignar(presbiterio, iglesia, miembro_id, usuario, motivo=""):
    """Asigna o cambia el moderador. El anterior queda en el historial con fecha de fin hoy."""
    if iglesia.presbiterio_id != presbiterio.id or iglesia not in iglesias(presbiterio):
        raise ValidationError("La iglesia no pertenece al presbiterio o no es de categoría «Iglesia».")
    miembro = next((m for m in ministros(presbiterio) if str(m.id) == str(miembro_id)), None)
    if not miembro:
        raise ValidationError("Seleccione un ministro activo del presbiterio.")
    with transaction.atomic():
        Iglesia.objects.select_for_update().filter(pk=iglesia.pk).first()
        actual = vigente(iglesia)
        if actual and actual.moderador_id == miembro.id:
            raise ValidationError(f"{miembro.nombre_completo} ya es el moderador de {iglesia.nombre}.")
        if actual:
            _cerrar(actual, usuario, motivo or f"Cambio de moderador a {miembro.nombre_completo}")
        return ModeracionIglesia.objects.create(iglesia=iglesia, moderador=miembro, fecha_inicio=hoy(),
                                                asignado_por=usuario)


def quitar(presbiterio, iglesia, usuario, motivo=""):
    if iglesia.presbiterio_id != presbiterio.id:
        raise ValidationError("La iglesia no pertenece al presbiterio.")
    actual = vigente(iglesia)
    if not actual:
        raise ValidationError(f"{iglesia.nombre} no tiene moderador asignado.")
    _cerrar(actual, usuario, motivo or "Moderador retirado")
    return actual


def resumen_asignacion(presbiterio):
    lista = iglesias(presbiterio)
    ids = [i.id for i in lista]
    vigentes = {m.iglesia_id: m for m in ModeracionIglesia.objects.filter(iglesia_id__in=ids, fecha_fin__isnull=True)
                .select_related("moderador")}
    conteo = dict(ModeracionIglesia.objects.filter(iglesia_id__in=ids).values_list("iglesia_id")
                  .annotate(n=Count("id")).values_list("iglesia_id", "n"))
    reportes = dict(ReporteModeracion.objects.filter(moderacion__iglesia_id__in=ids).values_list("moderacion__iglesia_id")
                    .annotate(n=Count("id")).values_list("moderacion__iglesia_id", "n"))
    return [{"iglesia": i, "actual": vigentes.get(i.id), "num_moderadores": conteo.get(i.id, 0),
             "num_reportes": reportes.get(i.id, 0)} for i in lista]


def historial(iglesia):
    return (ModeracionIglesia.objects.filter(iglesia=iglesia).select_related("moderador", "asignado_por", "finalizado_por")
            .prefetch_related(Prefetch("reportes", queryset=ReporteModeracion.objects.prefetch_related("archivos"))))


# ---------- 2. Seguimiento (moderador) ----------
def mis_moderaciones(usuario):
    """Iglesias que el usuario modera actualmente."""
    if not usuario.is_authenticated:
        return ModeracionIglesia.objects.none()
    return (ModeracionIglesia.objects.filter(moderador__id_usuario=usuario, fecha_fin__isnull=True)
            .select_related("iglesia", "moderador")
            .prefetch_related(Prefetch("reportes", queryset=ReporteModeracion.objects.prefetch_related("archivos")))
            .order_by("iglesia__nombre"))


def _guardar_archivo(reporte, f, principal, usuario):
    a = ArchivoReporteModeracion(reporte=reporte, principal=principal, nombre_original=os.path.basename(f.name)[:255],
                                 tamano=f.size, subido_por=usuario)
    a.archivo.save(f.name, f, save=True)
    return a


def crear_reporte(moderacion, fecha, descripcion, informe, soportes, usuario):
    if not moderacion.vigente:
        raise ValidationError("Ya no es el moderador de esta iglesia.")
    try:
        fecha = datetime.date.fromisoformat(fecha or "")
    except ValueError:
        raise ValidationError("Indique la fecha del reporte.")
    if fecha > hoy():
        raise ValidationError("La fecha del reporte no puede ser futura.")
    descripcion = (descripcion or "").strip()
    if not descripcion:
        raise ValidationError("Escriba la descripción del reporte.")
    if not informe:
        raise ValidationError("Cargue el archivo del informe.")
    _validar_archivos([informe] + list(soportes))
    with transaction.atomic():
        reporte = ReporteModeracion.objects.create(moderacion=moderacion, fecha=fecha, descripcion=descripcion,
                                                   registrado_por=usuario)
        _guardar_archivo(reporte, informe, True, usuario)
        for f in soportes:
            _guardar_archivo(reporte, f, False, usuario)
    return reporte


def agregar_soportes(reporte, soportes, usuario):
    if not reporte.moderacion.vigente:
        raise ValidationError("Ya no es el moderador de esta iglesia.")
    _validar_archivos(soportes)
    with transaction.atomic():
        return [_guardar_archivo(reporte, f, False, usuario) for f in soportes]


def eliminar_reporte(reporte):
    if not reporte.moderacion.vigente:
        raise ValidationError("Ya no es el moderador de esta iglesia: el reporte queda en el historial.")
    for a in reporte.archivos.all():
        a.archivo.delete(save=False)
    reporte.delete()


def puede_ver_archivo(usuario, archivo, presbiterio_id):
    """El moderador que hizo el reporte, un usuario del presbiterio o un miembro del órgano de evangelismo."""
    ig = archivo.reporte.moderacion.iglesia
    if archivo.reporte.moderacion.moderador.id_usuario_id == usuario.id or ig.presbiterio_id == presbiterio_id:
        return True
    from .reportes_historial import es_de_evangelismo, presbiterio_de_evangelismo   # comité de evangelismo
    return es_de_evangelismo(usuario) and (usuario.is_superuser or presbiterio_de_evangelismo(usuario) == ig.presbiterio_id)


def tamano(n):
    return _tamano(n) if n else ""
