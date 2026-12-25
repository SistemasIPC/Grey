"""
Calendario de actividades: el general de la organización y uno por órgano.

Quién publica:
  - Calendario general: quien tenga el módulo «calendario_general» (el administrador lo asigna).
  - Calendario de un órgano: su secretario o moderador vigente (regla propia, sin módulo) o quien tenga
    «calendario_organos» (gestiona los de todos los órganos).

Quién ve una actividad (además de quien la gestiona y de quien la creó):
  - Pública: todos los usuarios de la organización con el módulo «calendario».
  - Órganos: los miembros vigentes de los órganos invitados y los del órgano dueño.
    Así el administrador publica en el general actividades que solo ven ciertos órganos, y un órgano comparte
    las suyas con otros.
  - Interna: solo el calendario dueño (miembros vigentes del órgano; en el general, quienes lo gestionan).

El calendario también muestra, de solo lectura, las asambleas y los eventos activos de la organización.
"""
import calendar as _cal
import datetime
import uuid

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Q
from django.urls import reverse
from django.utils import timezone

from . import accesos
from . import actas as reglas_acta
from . import organos as reglas_organo
from .models import ActividadCalendario, Asamblea, Evento, Miembro_organo, Organo

A = ActividadCalendario
MODULO_VER, MODULO_GENERAL, MODULO_ORGANOS = "calendario", "calendario_general", "calendario_organos"
GENERAL = "general"                       # valor del filtro «calendario» para el calendario general
FRECUENCIAS = (("", "No se repite"), ("S", "Cada semana"), ("Q", "Cada dos semanas"), ("M", "Cada mes"))
MAX_REPETICIONES = 60
COLOR_GENERAL = "#7c3aed"
COLORES = ("#2563eb", "#0d9488", "#db2777", "#16a34a", "#dc2626", "#0891b2", "#65a30d", "#be185d", "#4f46e5", "#0f766e")
COLOR_ASAMBLEA, COLOR_EVENTO = "#334155", "#ea580c"
DIAS_CORTOS = ("Lun", "Mar", "Mié", "Jue", "Vie", "Sáb", "Dom")
MESES = ("enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre",
         "noviembre", "diciembre")


def hoy():
    return timezone.localdate()


# ---------- Permisos ----------
def puede_ver_calendario(request):
    return accesos.puede(request, MODULO_VER)


def gestiona_general(request):
    return accesos.puede(request, MODULO_GENERAL)


def gestiona_organos(request):
    return accesos.puede(request, MODULO_ORGANOS)


def organos_del_usuario(usuario, presbiterio_id):
    """Ids de los órganos de la organización donde el usuario es miembro vigente (con o sin cargo)."""
    if not usuario.is_authenticated:
        return set()
    return set(Miembro_organo.objects.filter(reglas_organo.filtro_vigentes(), id_miembro__id_usuario=usuario,
                                             id_organo__organizacion_id=presbiterio_id)
               .values_list("id_organo_id", flat=True))


def filtro_organo_activo():
    return Q(id_estado__codigo=reglas_organo.CODIGO_ORGANO_ACTIVO) | Q(id_estado__descripcion__iexact="Activo")


def organos_gestionables(request, presbiterio):
    """Órganos cuyo calendario puede gestionar el usuario."""
    qs = Organo.objects.filter(organizacion=presbiterio)
    if not gestiona_organos(request):
        qs = qs.filter(pk__in=reglas_acta.cargos_del_usuario(request.user).keys())
    return qs.order_by("descripcion")


def calendarios_gestionables(request, presbiterio):
    """[(valor, nombre)] de los calendarios donde el usuario publica: «general» y/o ids de órganos."""
    opciones = [(GENERAL, "Calendario general")] if gestiona_general(request) else []
    return opciones + [(str(o.id), o.descripcion) for o in organos_gestionables(request, presbiterio)]


def puede_gestionar_algo(request, presbiterio):
    return gestiona_general(request) or organos_gestionables(request, presbiterio).exists()


def puede_gestionar(request, actividad):
    if actividad.organo_id is None:
        return gestiona_general(request)
    return gestiona_organos(request) or reglas_acta.puede_gestionar(request.user, actividad.organo)


def filtro_visibles(request, presbiterio):
    """Q de las actividades que el usuario puede ver (usar con .distinct() por los órganos invitados)."""
    if gestiona_general(request) and gestiona_organos(request):
        return Q()
    mios = organos_del_usuario(request.user, presbiterio.id)
    q = Q(visibilidad=A.PUBLICA) | Q(creado_por=request.user)
    if mios:
        q |= Q(organo_id__in=mios) | Q(visibilidad=A.ORGANOS, organos_invitados__in=mios)
    if gestiona_general(request):
        q |= Q(organo__isnull=True)
    if gestiona_organos(request):
        q |= Q(organo__isnull=False)
    else:
        gestiona = set(reglas_acta.cargos_del_usuario(request.user))
        if gestiona:
            q |= Q(organo_id__in=gestiona)
    return q


def en_rango(desde, hasta):
    """Actividades que tocan el rango [desde, hasta] (las de varios días cuentan en cada día)."""
    return Q(fecha__lte=hasta) & (Q(fecha_fin__gte=desde) | Q(fecha_fin__isnull=True, fecha__gte=desde))


def visibles(request, presbiterio, desde=None, hasta=None, calendario="", categoria=""):
    qs = (A.objects.filter(organizacion=presbiterio).filter(filtro_visibles(request, presbiterio))
          .select_related("organo").prefetch_related("organos_invitados"))
    if desde and hasta:
        qs = qs.filter(en_rango(desde, hasta))
    if calendario == GENERAL:
        qs = qs.filter(organo__isnull=True)
    elif str(calendario).isdigit():
        qs = qs.filter(organo_id=int(calendario))
    if categoria:
        qs = qs.filter(categoria=categoria)
    return qs.distinct().order_by("fecha", "hora_inicio", "id")


def puede_ver(request, actividad):
    if actividad.creado_por_id == request.user.id or puede_gestionar(request, actividad):
        return True
    return A.objects.filter(pk=actividad.pk).filter(filtro_visibles(request, actividad.organizacion)).exists()


def calendarios_visibles(request, presbiterio):
    """Opciones del filtro: el general y los órganos con actividades visibles."""
    ids = set(A.objects.filter(organizacion=presbiterio, organo__isnull=False)
              .filter(filtro_visibles(request, presbiterio)).values_list("organo_id", flat=True))
    ids |= {int(v) for v, _ in calendarios_gestionables(request, presbiterio) if v != GENERAL}
    organos = Organo.objects.filter(pk__in=ids).order_by("descripcion")
    return [(GENERAL, "Calendario general")] + [(str(o.id), o.descripcion) for o in organos]


# ---------- Colores ----------
def color(organo_id):
    return COLOR_GENERAL if organo_id is None else COLORES[organo_id % len(COLORES)]


# ---------- Repetición ----------
def sumar_meses(fecha, n):
    mes = fecha.month - 1 + n
    anio, mes = fecha.year + mes // 12, mes % 12 + 1
    return datetime.date(anio, mes, min(fecha.day, _cal.monthrange(anio, mes)[1]))


def fechas_repeticion(inicio, frecuencia, hasta):
    """Fechas de las ocurrencias (incluye la primera). Máximo MAX_REPETICIONES."""
    if not frecuencia:
        return [inicio]
    if not hasta or hasta < inicio:
        raise ValidationError({"repetir_hasta": "Indique hasta qué fecha se repite (posterior a la fecha de inicio)."})
    fechas, i = [], 0
    while True:
        fecha = (inicio + datetime.timedelta(days=7 * i if frecuencia == "S" else 14 * i) if frecuencia in ("S", "Q")
                 else sumar_meses(inicio, i))
        if fecha > hasta:
            break
        fechas.append(fecha)
        i += 1
        if len(fechas) > MAX_REPETICIONES:
            raise ValidationError({"repetir_hasta": f"Se pueden crear como máximo {MAX_REPETICIONES} repeticiones."})
    return fechas


# ---------- Crear, editar, eliminar ----------
def _validar_invitados(actividad, invitados):
    if actividad.visibilidad == A.ORGANOS and not invitados:
        raise ValidationError({"organos_invitados": "Elija al menos un órgano que pueda ver la actividad."})


def crear(actividad, invitados, frecuencia="", hasta=None):
    """Guarda la actividad y, si se repite, una copia por fecha con la misma serie. Devuelve la lista creada."""
    _validar_invitados(actividad, invitados)
    actividad.full_clean(exclude=["organos_invitados"])
    fechas = fechas_repeticion(actividad.fecha, frecuencia, hasta)
    duracion = (actividad.fecha_fin - actividad.fecha) if actividad.fecha_fin else None
    invitados = list(invitados) if actividad.visibilidad == A.ORGANOS else []
    creadas = []
    with transaction.atomic():
        serie = uuid.uuid4() if len(fechas) > 1 else None
        for fecha in fechas:
            copia = A(**{f.attname: getattr(actividad, f.attname) for f in A._meta.concrete_fields if f.name != "id"})
            copia.fecha, copia.fecha_fin, copia.serie = fecha, (fecha + duracion if duracion else None), serie
            copia.save()
            copia.organos_invitados.set(invitados)
            creadas.append(copia)
    return creadas


CAMPOS_SERIE = ("titulo", "descripcion", "categoria", "lugar", "enlace", "hora_inicio", "hora_fin", "visibilidad",
                "cancelada", "dias_recordatorio")


def guardar(actividad, invitados, aplicar_siguientes=False):
    """Guarda una actividad existente; con aplicar_siguientes copia los datos (no las fechas) a las siguientes de la serie."""
    _validar_invitados(actividad, invitados)
    actividad.full_clean(exclude=["organos_invitados"])
    invitados = list(invitados) if actividad.visibilidad == A.ORGANOS else []
    with transaction.atomic():
        actividad.save()
        actividad.organos_invitados.set(invitados)
        otras = siguientes_de_serie(actividad) if aplicar_siguientes else A.objects.none()
        otras.update(**{c: getattr(actividad, c) for c in CAMPOS_SERIE})
        for otra in otras:
            otra.organos_invitados.set(invitados)
    return actividad


def siguientes_de_serie(actividad):
    """Ocurrencias posteriores de la misma serie (sin incluirla)."""
    if not actividad.serie:
        return A.objects.none()
    return A.objects.filter(serie=actividad.serie, organizacion_id=actividad.organizacion_id,
                            fecha__gt=actividad.fecha).exclude(pk=actividad.pk)


def eliminar(actividad, con_siguientes=False):
    with transaction.atomic():
        n = 1
        if con_siguientes:
            n += siguientes_de_serie(actividad).delete()[1].get(A._meta.label, 0)
        actividad.delete()
    return n


# ---------- Elementos del calendario (actividades + asambleas + eventos) ----------
def _hora(h):
    return h.strftime("%H:%M") if h else ""


def elemento_actividad(a):
    return {"tipo": "actividad", "id": a.id, "titulo": a.titulo, "fecha": a.fecha, "fecha_fin": a.ultimo_dia,
            "hora": _hora(a.hora_inicio), "hora_fin": _hora(a.hora_fin), "color": color(a.organo_id),
            "calendario": a.calendario_nombre, "lugar": a.lugar, "cancelada": a.cancelada,
            "categoria": a.get_categoria_display(), "visibilidad": a.visibilidad,
            "url": reverse("calendario_actividad", args=[a.id])}


def elementos_asambleas(request, presbiterio, desde, hasta):
    puede_abrir = accesos.puede(request, "asambleas")
    qs = (Asamblea.objects.filter(organizacion=presbiterio, fecha_inicio__lte=hasta, fecha_fin__gte=desde)
          .select_related("id_estado").order_by("fecha_inicio"))
    return [{"tipo": "asamblea", "id": a.id, "titulo": f"Asamblea {a.numero}: {a.titulo}" if a.numero else a.titulo,
             "fecha": a.fecha_inicio, "fecha_fin": a.fecha_fin, "hora": _hora(a.hora_inicio), "hora_fin": _hora(a.hora_fin),
             "color": COLOR_ASAMBLEA, "calendario": "Asambleas", "lugar": "", "cancelada": False,
             "categoria": a.id_estado.descripcion if a.id_estado_id else "", "visibilidad": A.PUBLICA,
             "url": reverse("asamblea", args=[a.id]) if puede_abrir else ""} for a in qs]


def elementos_eventos(request, presbiterio, desde, hasta):
    from . import eventos as reglas_eventos
    qs = (Evento.objects.filter(general__organizacion=presbiterio, activo=True, cancelado=False, general__activo=True,
                                fecha_inicio__lte=hasta, fecha_fin__gte=desde)
          .select_related("general__organo", "general__tipo").prefetch_related("dias").order_by("fecha_inicio"))
    elementos = []
    for e in qs:
        if reglas_eventos.puede_gestionar(request, e):
            url = reverse("evento_detalle", args=[e.id])
        elif e.inscripcion_abierta:
            url = reverse("evento_inscripcion_token", args=[e.token])
        else:
            url = ""
        primero = min(e.dias.all(), key=lambda d: d.fecha, default=None)
        elementos.append({"tipo": "evento", "id": e.id, "titulo": e.nombre, "fecha": e.fecha_inicio, "fecha_fin": e.fecha_fin,
                          "hora": _hora(primero.hora_inicio) if primero else "", "hora_fin": "", "color": COLOR_EVENTO,
                          "calendario": e.general.organo.descripcion if e.general.organo_id else "Eventos",
                          "lugar": e.lugar, "cancelada": False, "categoria": str(e.general.tipo),
                          "visibilidad": A.PUBLICA, "url": url})
    return elementos


def elementos(request, presbiterio, desde, hasta, calendario="", categoria="", con_asambleas_eventos=True):
    lista = [elemento_actividad(a) for a in visibles(request, presbiterio, desde, hasta, calendario, categoria)]
    if con_asambleas_eventos and not calendario and not categoria:
        lista += elementos_asambleas(request, presbiterio, desde, hasta) + elementos_eventos(request, presbiterio, desde, hasta)
    return sorted(lista, key=lambda x: (x["fecha"], x["hora"] or "00:00", x["titulo"]))


# ---------- Vista de mes ----------
def mes_de(texto):
    """'2026-12' → date(2026, 12, 1); inválido o vacío → el mes actual."""
    try:
        anio, mes = (int(p) for p in (texto or "").split("-"))
        return datetime.date(anio, mes, 1)
    except (ValueError, TypeError):
        return hoy().replace(day=1)


def rango_mes(primero):
    """Lunes antes del día 1 y domingo después del último día: la cuadrícula completa."""
    ultimo = primero.replace(day=_cal.monthrange(primero.year, primero.month)[1])
    return primero - datetime.timedelta(days=primero.weekday()), ultimo + datetime.timedelta(days=6 - ultimo.weekday())


def cuadricula(primero, lista):
    """Semanas de la cuadrícula: [[{fecha, del_mes, hoy, elementos}, ...7], ...]."""
    desde, hasta = rango_mes(primero)
    por_dia = {}
    for el in lista:
        dia = max(el["fecha"], desde)
        while dia <= min(el["fecha_fin"], hasta):
            por_dia.setdefault(dia, []).append(el)
            dia += datetime.timedelta(days=1)
    semanas, dia, actual = [], desde, hoy()
    while dia <= hasta:
        semanas.append([{"fecha": dia + datetime.timedelta(days=i), "del_mes": (dia + datetime.timedelta(days=i)).month == primero.month,
                         "hoy": dia + datetime.timedelta(days=i) == actual,
                         "elementos": por_dia.get(dia + datetime.timedelta(days=i), [])} for i in range(7)])
        dia += datetime.timedelta(days=7)
    return semanas


def nombre_mes(primero):
    return f"{MESES[primero.month - 1].capitalize()} de {primero.year}"


# ---------- Exportar (iCalendar, RFC 5545) ----------
def _ics_texto(valor):
    return (str(valor or "").replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,")
            .replace("\r\n", "\\n").replace("\n", "\\n"))


def _ics_doblar(linea):
    """Líneas de máximo 75 octetos; las siguientes empiezan con un espacio."""
    datos, partes = linea.encode("utf-8"), []
    while len(datos) > 75:
        corte = 75 if not partes else 74
        while corte > 0 and (datos[corte] & 0xC0) == 0x80:   # no partir un carácter UTF-8
            corte -= 1
        partes.append(datos[:corte])
        datos = datos[corte:]
    partes.append(datos)
    return "\r\n ".join(p.decode("utf-8") for p in partes)


def _utc(fecha, hora):
    local = timezone.make_aware(datetime.datetime.combine(fecha, hora), timezone.get_current_timezone())
    return local.astimezone(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def ics(actividades, dominio="lagrey", nombre_calendario="La Grey"):
    lineas = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//La Grey//Calendario//ES", "CALSCALE:GREGORIAN",
              "METHOD:PUBLISH", f"X-WR-CALNAME:{_ics_texto(nombre_calendario)}"]
    sello = timezone.now().astimezone(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    for a in actividades:
        lineas += ["BEGIN:VEVENT", f"UID:actividad-{a.id}@{dominio}", f"DTSTAMP:{sello}"]
        if a.hora_inicio:
            fin_dia = a.fecha_fin or a.fecha
            fin = a.hora_fin or (datetime.datetime.combine(a.fecha, a.hora_inicio) + datetime.timedelta(hours=1)).time()
            lineas += [f"DTSTART:{_utc(a.fecha, a.hora_inicio)}", f"DTEND:{_utc(fin_dia, fin)}"]
        else:
            lineas += [f"DTSTART;VALUE=DATE:{a.fecha:%Y%m%d}",
                       f"DTEND;VALUE=DATE:{(a.ultimo_dia + datetime.timedelta(days=1)):%Y%m%d}"]
        lineas.append(f"SUMMARY:{_ics_texto(a.titulo)}")
        descripcion = a.descripcion + (f"\n{a.enlace}" if a.enlace else "")
        if descripcion.strip():
            lineas.append(f"DESCRIPTION:{_ics_texto(descripcion.strip())}")
        if a.lugar:
            lineas.append(f"LOCATION:{_ics_texto(a.lugar)}")
        if a.enlace:
            lineas.append(f"URL:{a.enlace}")
        lineas.append(f"CATEGORIES:{_ics_texto(a.get_categoria_display())}")
        if a.cancelada:
            lineas.append("STATUS:CANCELLED")
        lineas.append("END:VEVENT")
    lineas.append("END:VCALENDAR")
    return "\r\n".join(_ics_doblar(l) for l in lineas) + "\r\n"


# ---------- Para la página de inicio ----------
def proximas(request, presbiterio, cantidad=5, dias=30):
    desde = hoy()
    return [elemento_actividad(a) for a in
            visibles(request, presbiterio, desde, desde + datetime.timedelta(days=dias)).filter(cancelada=False)[:cantidad]]
