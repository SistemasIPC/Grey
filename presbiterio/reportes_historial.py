"""
Reportes de historial (solo lectura).

1. Asambleas: búsqueda por fecha, número, texto y estado; asistentes (sesiones a las que asistió y votaciones en
   que participó), acta y soportes, informes.
2. Asistentes: búsqueda por nombre, apellido o tipo de miembro; por cada miembro, las asambleas a las que asistió.
3. Mociones: búsqueda por número de asamblea, texto, clase y resultado.
4. Órganos: búsqueda por estado (activo por defecto) y nombre; miembros vigentes con su cargo y actas confirmadas (un borrador no se publica).
5. Moderadores: solo para miembros vigentes del órgano de evangelismo; moderadores con iglesias a cargo y
   sus reportes, filtrados por fecha.

"Asistió a una sesión" = fue asociado en alguna verificación de quórum de esa sesión.
"Participó en una votación" = registró su voto en el módulo de asistente de votación (modalidad sistema).
Las votaciones registradas manualmente en la mesa no dejan voto individual.
"""
import datetime

from django.db.models import Count, Prefetch, Q

from . import organos as reglas_organo
from . import mociones as reglas_mocion
from .asistencia import normalizar
from .models import (Acta, Asamblea, Asistente, Clase_mocion, Estado_organo, InformeAsamblea, Miembro, Miembro_organo,
                     ModeracionIglesia, Mocion, Organo, ReporteModeracion, Sesion, Tipo_miembro, VerificacionQuorum, VotoAsistente,
                     VotoPostulacion)


def fecha(valor):
    try:
        return datetime.date.fromisoformat(valor) if valor else None
    except ValueError:
        return None


# ---------- Participación de un asistente ----------
def participacion(asistentes):
    """{id_asistente: {"sesiones": [Sesion], "votos": [dict]}} para una lista de asistentes."""
    ids = [a.id for a in asistentes]
    datos = {i: {"sesiones": [], "votos": []} for i in ids}
    vistos = set()
    pasa = VerificacionQuorum.asistentes.through.objects.filter(asistente_id__in=ids)
    for s_id, a_id in pasa.values_list("verificacionquorum__sesion_id", "asistente_id"):
        vistos.add((s_id, a_id))
    sesiones = {s.id: s for s in Sesion.objects.filter(id__in={s for s, _ in vistos}).order_by("numero")}
    for s_id, a_id in sorted(vistos, key=lambda x: sesiones[x[0]].numero):
        datos[a_id]["sesiones"].append(sesiones[s_id])
    for v in (VotoAsistente.objects.filter(asistente_id__in=ids)
              .select_related("proceso__mocion", "proceso__informe__organo", "proceso__informe__miembro")
              .order_by("creado")):
        p = v.proceso
        opcion = "A favor" if v.a_favor else "En contra" if v.en_contra else "En blanco"
        datos[v.asistente_id]["votos"].append({
            "tipo": "Moción" if p.mocion_id else "Informe", "asunto": p.mocion.titulo if p.mocion_id else p.informe.nombre,
            "intento": p.intento, "estado": p.estado_display, "voto": opcion, "fecha": v.creado})
    for v in (VotoPostulacion.objects.filter(asistente_id__in=ids)
              .select_related("proceso__eleccion__organo", "proceso__eleccion__cargo").order_by("creado")):
        p = v.proceso
        datos[v.asistente_id]["votos"].append({
            "tipo": "Postulación", "asunto": p.eleccion.nombre, "intento": p.intento, "estado": p.estado_display,
            "voto": "Voto secreto", "fecha": v.creado})
    return datos


# ---------- 1. Asambleas ----------
def asambleas(presbiterio, filtros):
    qs = (Asamblea.objects.filter(organizacion=presbiterio).select_related("id_estado", "id_tipo")
          .annotate(num_sesiones=Count("sesiones", distinct=True), num_asistentes=Count("asistente", distinct=True))
          .prefetch_related("documentos", Prefetch("informes", queryset=InformeAsamblea.objects
                                                   .select_related("organo", "miembro").prefetch_related("archivos")))
          .order_by("-fecha_inicio", "-numero"))
    if fecha(filtros.get("desde")):
        qs = qs.filter(fecha_fin__gte=fecha(filtros.get("desde")))
    if fecha(filtros.get("hasta")):
        qs = qs.filter(fecha_inicio__lte=fecha(filtros.get("hasta")))
    if (filtros.get("numero") or "").strip().isdigit():
        qs = qs.filter(numero=int(filtros["numero"]))
    q = (filtros.get("q") or "").strip()
    if q:
        qs = qs.filter(Q(titulo__icontains=q) | Q(descripcion__icontains=q))
    if filtros.get("estado"):
        qs = qs.filter(id_estado_id=filtros["estado"])
    if (filtros.get("tipo") or "").isdigit():
        qs = qs.filter(id_tipo_id=int(filtros["tipo"]))
    return qs


def asistentes_de_asamblea(asamblea):
    lista = list(Asistente.objects.filter(id_asamblea=asamblea)
                 .select_related("id_miembro__id_tipo", "id_tipo", "id_estado")
                 .order_by("id_miembro__apellido", "id_miembro__nombre"))
    datos = participacion(lista)
    return [{"asistente": a, **datos[a.id]} for a in lista]


# ---------- 2. Asistentes ----------
def miembros_asistentes(presbiterio, filtros):
    qs = (Miembro.objects.filter(organizacion=presbiterio, asistente__isnull=False).select_related("id_tipo")
          .annotate(num_asambleas=Count("asistente__id_asamblea", distinct=True)).order_by("apellido", "nombre"))
    for campo in ("nombre", "apellido"):
        valor = (filtros.get(campo) or "").strip()
        if valor:
            qs = qs.filter(**{f"{campo}__icontains": valor})
    if filtros.get("tipo"):
        qs = qs.filter(id_tipo_id=filtros["tipo"])
    return qs


def asistencias_de_miembro(miembro):
    lista = list(Asistente.objects.filter(id_miembro=miembro)
                 .select_related("id_asamblea", "id_tipo", "id_estado").order_by("-id_asamblea__fecha_inicio"))
    datos = participacion(lista)
    return [{"asistente": a, **datos[a.id]} for a in lista]


def tipos_miembro():
    return Tipo_miembro.objects.order_by("descripcion")


# ---------- 3. Mociones ----------
RESULTADOS = (("aprobada", "Aprobadas"), ("no_aprobada", "No aprobadas"), ("retirada", "Retiradas"),
              ("pendiente", "Sin votar"))


def mociones(presbiterio, filtros):
    qs = (Mocion.objects.filter(id_asamblea__organizacion=presbiterio)
          .select_related("id_asamblea", "id_tipo__clase", "id_estado", "mocion_padre", "id_organo_presenta",
                          "id_asistente_presenta__id_miembro")
          .order_by("-id_asamblea__fecha_inicio", "id"))
    if (filtros.get("numero") or "").strip().isdigit():
        qs = qs.filter(id_asamblea__numero=int(filtros["numero"]))
    q = (filtros.get("q") or "").strip()
    if q:
        qs = qs.filter(Q(titulo__icontains=q) | Q(mocion__icontains=q))
    if filtros.get("clase"):
        qs = qs.filter(id_tipo__clase_id=filtros["clase"])
    r = filtros.get("resultado")
    if r == "aprobada":
        qs = qs.filter(votada=True, id_estado=reglas_mocion.estado(("Aprobada", "AP")))
    elif r == "no_aprobada":
        qs = qs.filter(votada=True).exclude(id_estado=reglas_mocion.estado(("Aprobada", "AP")))
    elif r == "retirada":
        qs = qs.filter(id_estado=reglas_mocion.estado(reglas_mocion.ESTADO_RETIRADA))
    elif r == "pendiente":
        qs = qs.filter(votada=False).exclude(id_estado=reglas_mocion.estado(reglas_mocion.ESTADO_RETIRADA))
    return qs


def clases_mocion():
    return Clase_mocion.objects.order_by("orden", "descripcion")


# ---------- 4. Órganos ----------
def estado_activo():
    return next((e for e in Estado_organo.objects.all()
                 if (e.codigo or "").upper() == "AC" or normalizar(e.descripcion).startswith("activ")), None)


def organos(presbiterio, filtros):
    qs = Organo.objects.filter(organizacion=presbiterio).select_related("id_estado", "id_tipo").order_by("descripcion")
    estado = filtros.get("estado", "activo")
    if estado == "activo":
        activo = estado_activo()
        qs = qs.filter(id_estado=activo) if activo else qs
    elif estado:
        qs = qs.filter(id_estado_id=estado)
    q = (filtros.get("q") or "").strip()
    if q:
        qs = qs.filter(descripcion__icontains=q)
    return qs.prefetch_related(
        Prefetch("miembro_organo_set", to_attr="vigentes",
                 queryset=Miembro_organo.objects.filter(reglas_organo.filtro_vigentes())
                 .select_related("id_miembro__id_tipo", "id_cargo").order_by("id_cargo__descripcion", "id_miembro__apellido")),
        Prefetch("acta_set", to_attr="actas", queryset=Acta.objects.filter(confirmada=True).prefetch_related("archivos").order_by("-numero")))


# ---------- 5. Moderadores (comité de evangelismo) ----------
def es_de_evangelismo(usuario):
    if not usuario.is_authenticated:
        return False
    if usuario.is_superuser:
        return True
    return any("evangelism" in normalizar(mo.id_organo.descripcion)
               for mo in Miembro_organo.objects.filter(id_miembro__id_usuario=usuario)
               .filter(reglas_organo.filtro_vigentes()).select_related("id_organo"))


def presbiterio_de_evangelismo(usuario):
    """Presbiterio del órgano de evangelismo del usuario."""
    mo = next((mo for mo in Miembro_organo.objects.filter(id_miembro__id_usuario=usuario)
               .filter(reglas_organo.filtro_vigentes()).select_related("id_organo")
               if "evangelism" in normalizar(mo.id_organo.descripcion)), None)
    return mo.id_organo.organizacion_id if mo else None


def _reportes_filtrados(filtros):
    qs = ReporteModeracion.objects.all()
    if fecha(filtros.get("desde")):
        qs = qs.filter(fecha__gte=fecha(filtros["desde"]))
    if fecha(filtros.get("hasta")):
        qs = qs.filter(fecha__lte=fecha(filtros["hasta"]))
    return qs


def moderadores(presbiterio_id, filtros):
    """Miembros que hoy moderan al menos una iglesia, con sus iglesias y cuántos reportes (en el rango) hicieron."""
    vigentes = (ModeracionIglesia.objects.filter(fecha_fin__isnull=True, iglesia__presbiterio_id=presbiterio_id)
                .select_related("iglesia", "moderador__id_tipo"))
    q = normalizar((filtros.get("q") or "").strip())
    por_miembro = {}
    for m in vigentes:
        if q and q not in normalizar(m.moderador.nombre_completo):
            continue
        por_miembro.setdefault(m.moderador_id, {"miembro": m.moderador, "iglesias": []})["iglesias"].append(m.iglesia)
    conteo = dict(_reportes_filtrados(filtros).filter(moderacion__moderador_id__in=por_miembro.keys())
                  .values_list("moderacion__moderador_id").annotate(n=Count("id")))
    filas = sorted(por_miembro.values(), key=lambda f: normalizar(f["miembro"].nombre_completo))
    for f in filas:
        f["num_reportes"] = conteo.get(f["miembro"].id, 0)
    return filas


def reportes_de_moderador(miembro, presbiterio_id, filtros):
    return (_reportes_filtrados(filtros)
            .filter(moderacion__moderador=miembro, moderacion__iglesia__presbiterio_id=presbiterio_id)
            .select_related("moderacion__iglesia").prefetch_related("archivos").order_by("-fecha", "-id"))


# ---------- 6. Postulados y elegidos ----------
def asambleas_con_postulaciones(presbiterio):
    return (Asamblea.objects.filter(organizacion=presbiterio, elecciones_postulacion__isnull=False)
            .distinct().order_by("-fecha_inicio", "-numero"))


def postulaciones(presbiterio, filtros):
    """
    [{"asamblea", "elecciones": [{"eleccion", "puestos", "candidatos", "proceso", "estado"}], totales}] por asamblea.
    Filtros: asamblea, órgano y solo elegidos.
    """
    from . import postulaciones as reglas_post
    from .models import Candidato, EleccionPostulacion, ProcesoVotacionPostulacion
    qs = (EleccionPostulacion.objects.filter(asamblea__organizacion=presbiterio)
          .select_related("asamblea", "organo", "cargo")
          .prefetch_related(Prefetch("candidatos", queryset=Candidato.objects.select_related("miembro__id_tipo")
                                     .order_by("-elegido", "-votos", "miembro__apellido")),
                            Prefetch("procesos", to_attr="cerrados", queryset=ProcesoVotacionPostulacion.objects
                                     .filter(abierta=False, cancelada=False, reiniciada=False)))
          .order_by("-asamblea__fecha_inicio", "organo__descripcion", "cargo__descripcion"))
    if filtros.get("asamblea"):
        qs = qs.filter(asamblea_id=filtros["asamblea"])
    if filtros.get("organo"):
        qs = qs.filter(organo_id=filtros["organo"])
    solo_elegidos = filtros.get("elegidos") == "1"
    grupos = {}
    for e in qs:
        proceso = e.cerrados[0] if e.cerrados else None
        candidatos = [c for c in e.candidatos.all() if c.elegido or not solo_elegidos]
        if solo_elegidos and not candidatos:
            continue
        g = grupos.setdefault(e.asamblea_id, {"asamblea": e.asamblea, "elecciones": [], "postulados": 0, "elegidos": 0})
        g["elecciones"].append({
            "eleccion": e, "puestos": proceso.puestos if proceso else reglas_post.puestos(e),
            "candidatos": candidatos, "proceso": proceso,
            "estado": "Votada" if e.votada else "En votación" if e.activa else "Postulación"})
        g["postulados"] += sum(1 for c in e.candidatos.all())
        g["elegidos"] += sum(1 for c in e.candidatos.all() if c.elegido)
    return list(grupos.values())
