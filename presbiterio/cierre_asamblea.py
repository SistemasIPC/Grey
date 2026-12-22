"""
Cierre de la asamblea desde el tablero.

Se cierra solo si no hay sesión en curso o pausada ni una votación abierta. Al cerrar, la asamblea queda en
estado «Cerrada» y finalizada, con la votación deshabilitada; deja de aparecer en el tablero y sus módulos
quedan en modo consulta. El resumen avisa lo que queda pendiente (sesiones sin realizar, mociones, informes
y postulaciones sin votar) para que la mesa lo confirme.
"""
from django.core.exceptions import ValidationError
from django.db import transaction

from .asistencia import ESTADOS_ASAMBLEA_CERRADA, normalizar
from .models import (Asamblea, EleccionPostulacion, Estado_asamblea, InformeAsamblea, Mocion, ProcesoVotacion,
                     ProcesoVotacionPostulacion, Sesion)


def estado_cerrada():
    """Estado «Cerrada» del catálogo (se crea si no existe)."""
    for e in Estado_asamblea.objects.all():
        if normalizar(e.descripcion) in ESTADOS_ASAMBLEA_CERRADA:
            return e
    return Estado_asamblea.objects.create(codigo="CE", descripcion="Cerrada")


def resumen(asamblea):
    sesiones = list(asamblea.sesiones.all())
    pendientes_mocion = Mocion.objects.filter(id_asamblea=asamblea, votada=False).exclude(
        id_estado__descripcion__iexact="Retirada").count()
    return {
        "sesiones_total": len(sesiones),
        "sesiones_activas": sum(1 for s in sesiones if s.estado in Sesion.ESTADOS_ACTIVOS),
        "sesiones_sin_realizar": sum(1 for s in sesiones if s.estado == Sesion.PROGRAMADA),
        "votacion_abierta": ProcesoVotacion.de_asamblea(asamblea.id).filter(abierta=True).exists()
                            or ProcesoVotacionPostulacion.objects.filter(eleccion__asamblea=asamblea, abierta=True).exists(),
        "mociones_pendientes": pendientes_mocion,
        "informes_sin_votar": InformeAsamblea.objects.filter(asamblea=asamblea, votada=False).count(),
        "postulaciones_sin_votar": EleccionPostulacion.objects.filter(asamblea=asamblea, votada=False).count(),
    }


def cerrar(asamblea, usuario):
    r = resumen(asamblea)
    if r["sesiones_activas"]:
        raise ValidationError("Cierre la sesión en curso antes de cerrar la asamblea.")
    if r["votacion_abierta"]:
        raise ValidationError("Hay una votación abierta: regístrela o deshabilítela antes de cerrar la asamblea.")
    with transaction.atomic():
        a = Asamblea.objects.select_for_update().get(pk=asamblea.pk)
        a.id_estado = estado_cerrada()
        a.finalizada = True
        a.habilita_votacion = False
        a.save(update_fields=["id_estado", "finalizada", "habilita_votacion"])
        # nada queda "en tratamiento" en una asamblea cerrada
        Mocion.objects.filter(id_asamblea=a, activa=True).update(activa=False, encurso=False)
        InformeAsamblea.objects.filter(asamblea=a, activa=True).update(activa=False)
        EleccionPostulacion.objects.filter(asamblea=a, activa=True).update(activa=False)
    return a
