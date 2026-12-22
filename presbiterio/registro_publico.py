"""
Registro público por enlace (sin iniciar sesión).

1. Registro de miembros de una organización: /presbiterio/registro-miembro/<token de la organización>/
   La persona crea su usuario y su ficha de miembro indicando su tipo (ministro, anciano, ...). Queda activa y
   asociada a la organización (Usuario_presbiterio).

2. Inscripción a una asamblea: /presbiterio/asamblea/inscripcion/<token de la asamblea>/
   Solo mientras la asamblea está en estado «Programada». Se pide la identificación:
   - si ya es miembro de la organización, se inscribe como asistente;
   - si no, se registra como miembro (con su usuario y su vínculo con la organización) y se inscribe.
   En ambos casos indica a qué días de la asamblea asistirá, contraindicaciones de asistencia y recomendaciones.
"""
import datetime

from django.core.exceptions import ValidationError
from django.db import transaction

from . import asistencia
from .models import Asistente, InscripcionAsamblea, Miembro

ESTADO_PROGRAMADA = "programad"   # descripción del estado de asamblea que permite inscribirse («Programada»)


# ---------- Asamblea ----------
def esta_programada(asamblea):
    return bool(asamblea.id_estado_id) and asistencia.normalizar(asamblea.id_estado.descripcion).startswith(ESTADO_PROGRAMADA)


def dias(asamblea):
    """Fechas de la asamblea (de la fecha de inicio a la de fin)."""
    inicio, fin = asamblea.fecha_inicio, max(asamblea.fecha_fin, asamblea.fecha_inicio)
    return [inicio + datetime.timedelta(days=i) for i in range((fin - inicio).days + 1)]


def normalizar_identificacion(valor):
    return "".join(c for c in (valor or "").upper() if c.isalnum())


def buscar_miembro(asamblea, identificacion):
    ident = normalizar_identificacion(identificacion)
    if not ident:
        return None
    return (Miembro.objects.filter(organizacion_id=asamblea.organizacion_id, identificacion=ident)
            .select_related("id_tipo", "id_estado").first())


def es_de_otro_presbiterio(asamblea, identificacion):
    """La identificación pertenece a un miembro de otra organización (y no a uno del presbiterio de la asamblea)."""
    ident = normalizar_identificacion(identificacion)
    return bool(ident) and Miembro.objects.filter(identificacion=ident).exclude(organizacion_id=asamblea.organizacion_id).exists() \
        and not Miembro.objects.filter(identificacion=ident, organizacion_id=asamblea.organizacion_id).exists()


MENSAJE_OTRO_PRESBITERIO = ("Esta identificación está registrada en otro presbiterio. Solo pueden inscribirse los miembros de "
                            "{org}: si cambió de presbiterio, comuníquese con la secretaría.")


def nombre_parcial(miembro):
    """Nombre y la inicial del apellido: confirma a la persona sin exponer el nombre completo en una página pública."""
    return f"{miembro.nombre} {miembro.apellido[:1]}." if miembro.apellido else miembro.nombre


def inscripcion_de(asamblea, miembro):
    asistente = Asistente.objects.filter(id_asamblea=asamblea, id_miembro=miembro).first()
    return asistente, getattr(asistente, "inscripcion", None) if asistente else None


# ---------- Inscripción ----------
def inscribir(asamblea, miembro, fechas, contraindicaciones="", recomendaciones="", miembro_nuevo=False):
    """Registra al miembro como asistente de la asamblea con los días y observaciones indicados."""
    if not esta_programada(asamblea):
        raise ValidationError("La inscripción a esta asamblea ya no está disponible.")
    validos = set(dias(asamblea))
    elegidos = sorted({f for f in fechas if f in validos})
    if not elegidos:
        raise ValidationError("Indique al menos un día de la asamblea al que asistirá.")
    if not miembro.id_estado or miembro.id_estado.codigo != asistencia.CODIGO_MIEMBRO_ACTIVO:
        raise ValidationError("Su ficha de miembro no está activa: comuníquese con la secretaría del presbiterio.")
    with transaction.atomic():
        if Asistente.objects.filter(id_asamblea=asamblea, id_miembro=miembro).exists():
            raise ValidationError("Ya está inscrito en esta asamblea.")
        asistencia.agregar(asamblea, [miembro.id])   # mismas reglas que el módulo de asistentes
        asistente = Asistente.objects.get(id_asamblea=asamblea, id_miembro=miembro)
        return InscripcionAsamblea.objects.create(
            asistente=asistente, dias=[f.isoformat() for f in elegidos],
            contraindicaciones=(contraindicaciones or "").strip(), recomendaciones=(recomendaciones or "").strip(),
            miembro_nuevo=miembro_nuevo)


def registrar_e_inscribir(asamblea, form_miembro, fechas, contraindicaciones="", recomendaciones=""):
    """Crea el miembro (usuario y vínculo con la organización incluidos) y lo inscribe. Todo o nada."""
    if es_de_otro_presbiterio(asamblea, form_miembro.cleaned_data.get("identificacion")):
        raise ValidationError(MENSAJE_OTRO_PRESBITERIO.format(org=asamblea.organizacion.nombre))
    with transaction.atomic():
        miembro = form_miembro.save()
        return inscribir(asamblea, miembro, fechas, contraindicaciones, recomendaciones, miembro_nuevo=True)


# ---------- Reporte para la secretaría ----------
def inscripciones(asamblea):
    filas = list(InscripcionAsamblea.objects.filter(asistente__id_asamblea=asamblea)
                 .select_related("asistente__id_miembro__id_tipo").order_by("asistente__id_miembro__apellido"))
    por_dia = {d: 0 for d in dias(asamblea)}
    for i in filas:
        for f in i.fechas:
            if f in por_dia:
                por_dia[f] += 1
    return {"filas": filas, "por_dia": list(por_dia.items()), "nuevos": sum(1 for i in filas if i.miembro_nuevo),
            "con_contraindicaciones": sum(1 for i in filas if i.contraindicaciones)}
