"""
Recibir informes en la asamblea.

- Presentan informe los órganos del presbiterio y los miembros activos que son ministros o que tienen
  'presenta_informe' marcado.
- Cada órgano o miembro puede tener uno o más informes por asamblea; cada informe tiene uno o más archivos.
  Los archivos se guardan en una carpeta por presbiterio, asamblea, tipo (órganos/miembros) y presentador
  (ver models.ruta_archivo_informe).
- Con al menos un archivo, el informe se puede "recibir": queda activo (uno por asamblea) y, con la actividad
  de informes en curso, se habilita su votación (a favor, en contra o en blanco) desde el tablero.
"""
import os

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Q

from . import asistencia
from . import organos as reglas_organo
from .asistencia import normalizar
from .models import (Asamblea, ArchivoInforme, InformeAsamblea, Miembro, Organo, ProcesoVotacion, Sesion)

EXTENSIONES_PERMITIDAS = {".pdf", ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx", ".odt", ".ods", ".odp",
                          ".txt", ".rtf", ".csv", ".jpg", ".jpeg", ".png"}
TAMANO_MAXIMO_MB = 20


def es_actividad_informe(actividad):
    return bool(actividad) and "informe" in normalizar(actividad.descripcion)


# ---------- Quiénes presentan ----------
def organos_que_informan(asamblea):
    return Organo.objects.filter(organizacion_id=asamblea.organizacion_id).order_by("descripcion")


def miembros_que_informan(asamblea):
    """Miembros activos del presbiterio que son ministros o tienen 'presenta_informe'."""
    activos = Miembro.objects.filter(organizacion_id=asamblea.organizacion_id,
                                     id_estado__codigo=asistencia.CODIGO_MIEMBRO_ACTIVO).select_related("id_tipo")
    return sorted((m for m in activos if m.presenta_informe or reglas_organo.es_ministro(m)),
                  key=lambda m: (normalizar(m.apellido), normalizar(m.nombre)))


# ---------- Validaciones ----------
def _validar_editable(asamblea):
    if asistencia.esta_cerrada(asamblea):
        raise ValidationError("La asamblea está cerrada: los informes solo se pueden consultar.")


def votacion_abierta(asamblea):
    from .postulaciones import votacion_abierta as abierta_total
    return abierta_total(asamblea)


def _validar_modificable(informe):
    _validar_editable(informe.asamblea)
    if informe.votada:
        raise ValidationError("El informe ya fue votado: no se puede modificar.")
    if informe.procesos_votacion.filter(abierta=True).exists():
        raise ValidationError("El informe está en votación: regístrela o deshabilítela primero.")


def _validar_archivos(archivos):
    if not archivos:
        raise ValidationError("Cargue al menos un archivo.")
    for f in archivos:
        ext = os.path.splitext(f.name)[1].lower()
        if ext not in EXTENSIONES_PERMITIDAS:
            raise ValidationError(f"«{f.name}»: tipo de archivo no permitido. Use: "
                                  + ", ".join(sorted(e[1:] for e in EXTENSIONES_PERMITIDAS)) + ".")
        if f.size > TAMANO_MAXIMO_MB * 1024 * 1024:
            raise ValidationError(f"«{f.name}» supera el tamaño máximo de {TAMANO_MAXIMO_MB} MB.")


def _guardar_archivos(informe, archivos, usuario):
    for f in archivos:
        a = ArchivoInforme(informe=informe, nombre_original=os.path.basename(f.name)[:255], tamano=f.size,
                           subido_por=usuario)
        a.archivo.save(f.name, f, save=True)   # la ruta la arma models.ruta_archivo_informe


# ---------- Acciones ----------
def crear_informe(asamblea, tipo, presentador_id, titulo, archivos, usuario):
    """tipo: 'organo' | 'miembro'. Requiere al menos un archivo."""
    _validar_editable(asamblea)
    if tipo == "organo":
        presentador = organos_que_informan(asamblea).filter(pk=presentador_id or 0).first()
        campos = {"organo": presentador}
    elif tipo == "miembro":
        presentador = next((m for m in miembros_que_informan(asamblea) if m.id == _entero(presentador_id)), None)
        campos = {"miembro": presentador}
    else:
        raise ValidationError("Tipo de presentador no válido.")
    if not presentador:
        raise ValidationError("Seleccione un órgano o un miembro que presente informe en este presbiterio.")
    _validar_archivos(archivos)
    with transaction.atomic():
        informe = InformeAsamblea.objects.create(asamblea=asamblea, titulo=(titulo or "").strip()[:200],
                                                 registrado_por=usuario, **campos)
        _guardar_archivos(informe, archivos, usuario)
    return informe


def _entero(v):
    try:
        return int(v)
    except (TypeError, ValueError):
        return 0


def agregar_archivos(informe, archivos, usuario):
    _validar_modificable(informe)
    _validar_archivos(archivos)
    with transaction.atomic():
        _guardar_archivos(informe, archivos, usuario)
    return informe


def eliminar_archivo(archivo):
    informe = archivo.informe
    _validar_modificable(informe)
    if informe.archivos.count() <= 1:
        raise ValidationError("Un informe debe tener al menos un archivo: cargue otro antes, o elimine el informe.")
    archivo.archivo.delete(save=False)
    archivo.delete()


def eliminar_informe(informe):
    _validar_modificable(informe)
    if informe.activa:
        raise ValidationError("El informe se está recibiendo: desactívelo primero.")
    if informe.procesos_votacion.exists():
        raise ValidationError("El informe ya tuvo votaciones: no se puede eliminar.")
    for a in informe.archivos.all():
        a.archivo.delete(save=False)
    informe.delete()


def activar(informe):
    """Recibir el informe: queda activo en el tablero (uno por asamblea) para habilitar su votación."""
    asamblea = informe.asamblea
    _validar_editable(asamblea)
    if informe.votada:
        raise ValidationError("El informe ya fue votado.")
    if not informe.archivos.exists():
        raise ValidationError("Cargue al menos un archivo del informe antes de recibirlo.")
    if votacion_abierta(asamblea):
        raise ValidationError("Hay una votación en curso: regístrela o deshabilítela en el tablero de la asamblea.")
    sesion = Sesion.objects.filter(asamblea=asamblea, estado=Sesion.EN_CURSO).first()
    if not sesion:
        raise ValidationError("Para recibir un informe debe haber una sesión en curso.")
    if not sesion.quorum_aprobado:
        raise ValidationError("Para recibir un informe la sesión debe tener quórum.")
    with transaction.atomic():
        Asamblea.objects.select_for_update().filter(pk=asamblea.pk).first()
        InformeAsamblea.objects.filter(asamblea=asamblea, activa=True).exclude(pk=informe.pk).update(activa=False)
        informe.activa = True
        informe.save(update_fields=["activa"])
    return informe


def desactivar(informe):
    _validar_editable(informe.asamblea)
    if not informe.activa:
        raise ValidationError("El informe no se está recibiendo.")
    if informe.procesos_votacion.filter(abierta=True).exists():
        raise ValidationError("El informe está en votación: regístrela o deshabilítela primero.")
    informe.activa = False
    informe.save(update_fields=["activa"])
    return informe


def informe_activo(asamblea):
    return (InformeAsamblea.objects.filter(asamblea=asamblea, activa=True)
            .select_related("organo", "miembro__id_tipo").first())


# ---------- Serialización ----------
def _tamano(n):
    return f"{n / 1024 / 1024:.1f} MB" if n >= 1024 * 1024 else f"{max(1, n // 1024)} KB"


def archivo_json(a):
    from django.urls import reverse
    return {"id": a.id, "nombre": a.nombre_original, "tamano": _tamano(a.tamano),
            "url": reverse("informe_archivo", args=[a.id])}


def informe_json(i):
    proceso = i.procesos_votacion.filter(abierta=False, cancelada=False, reiniciada=False).first()
    return {
        "id": i.id, "titulo": i.titulo, "nombre": i.nombre, "activa": i.activa, "votada": i.votada,
        "aprobada": i.aprobada, "resultado": i.resultado,
        "en_votacion": i.procesos_votacion.filter(abierta=True).exists(),
        "archivos": [archivo_json(a) for a in i.archivos.all()],
        "editable": not (i.votada or i.activa),
        "puede_eliminar": not (i.votada or i.activa or i.procesos_votacion.exists()),
        "votos": {"a_favor": proceso.a_favor, "en_contra": proceso.en_contra, "en_blanco": proceso.en_blanco}
                 if proceso and not proceso.unanimidad else None,
    }


def datos_informes(asamblea):
    informes = list(InformeAsamblea.objects.filter(asamblea=asamblea).prefetch_related("archivos", "procesos_votacion"))
    por_organo, por_miembro = {}, {}
    for i in informes:
        (por_organo if i.organo_id else por_miembro).setdefault(i.organo_id or i.miembro_id, []).append(informe_json(i))
    sesion = Sesion.objects.filter(asamblea=asamblea, estado=Sesion.EN_CURSO).first()
    activo = next((i for i in informes if i.activa), None)
    return {
        "editable": not asistencia.esta_cerrada(asamblea),
        "sesion_en_curso": bool(sesion), "quorum": bool(sesion and sesion.quorum_aprobado),
        "votacion_abierta": votacion_abierta(asamblea),
        "activo": {"id": activo.id, "nombre": activo.nombre} if activo else None,
        "extensiones": sorted(e[1:] for e in EXTENSIONES_PERMITIDAS), "tamano_maximo_mb": TAMANO_MAXIMO_MB,
        "organos": [{"id": o.id, "nombre": str(o), "detalle": str(o.id_tipo) if o.id_tipo_id else "",
                     "informes": por_organo.get(o.id, [])} for o in organos_que_informan(asamblea)],
        "miembros": [{"id": m.id, "nombre": m.nombre_completo, "detalle": str(m.id_tipo) if m.id_tipo_id else "",
                      "informes": por_miembro.get(m.id, [])} for m in miembros_que_informan(asamblea)],
        "total_informes": len(informes),
    }


def activo_json(asamblea):
    """Para el tablero: informe que se está recibiendo."""
    i = informe_activo(asamblea)
    if not i:
        return None
    return {"id": i.id, "nombre": i.nombre, "presentador": str(i.presentador),
            "tipo": "Órgano" if i.organo_id else "Miembro", "titulo": i.titulo,
            "archivos": [archivo_json(a) for a in i.archivos.all()]}


def asunto_votacion_json(i):
    """Datos del informe con la forma que usan las pantallas de votación (las mismas de mociones)."""
    return {"id": i.id, "titulo": i.nombre, "descripcion": ", ".join(a.nombre_original for a in i.archivos.all()),
            "tipo": "Informe de " + ("órgano" if i.organo_id else "miembro"), "principal": True,
            "caracteristicas": {"votacion": "Mayoría simple",
                                "detalle_votacion": "se aprueba si los votos a favor superan a los votos en contra"}}
