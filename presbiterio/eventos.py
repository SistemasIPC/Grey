"""
Eventos de la organización.

Nivel general (módulo «eventos_config»): el administrador define tipos de evento y eventos generales: código de
6 caracteres, órgano que organiza, capacidad (vacía = sin límite), condiciones, cantidad a realizar, público o
privado (tipos de miembro) y vigencia (fechas o recurrente con frecuencia).

Nivel del órgano: el secretario o moderador del órgano (o quien tenga el módulo «eventos») crea los eventos de los
eventos generales de su órgano: fechas, horario por día, imagen, capacidad (≤ la general), condiciones (las
generales que se cumplirán + propias) y enlace público de inscripción con token.
  - Privado: solo miembros de la organización (de los tipos de miembro indicados, si hay).
  - Público: miembros o particulares.

Un evento cuenta como realizado cuando su fecha de fin ya pasó y no se canceló.
"""
import datetime

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models import Count, Q
from django.utils import timezone

from . import accesos
from . import actas as reglas_acta
from .models import (AsistenciaEvento, CondicionEvento, DiaEvento, Evento, EventoGeneral, InscripcionEvento, Miembro,
                     Organo)

PROGRAMADO, EN_CURSO, REALIZADO, CANCELADO = "programado", "en_curso", "realizado", "cancelado"
ESTADOS = ((PROGRAMADO, "Programado"), (EN_CURSO, "En curso"), (REALIZADO, "Realizado"), (CANCELADO, "Cancelado"))
MESES_POR_FRECUENCIA = {"M": 1, "T": 3, "E": 6, "A": 12}
DIAS_POR_FRECUENCIA = {"S": 7, "Q": 15}
MAX_DIAS = 60


def hoy():
    return timezone.localdate()


# ---------- Permisos ----------
def puede_configurar(request):
    return accesos.puede(request, "eventos_config")


def gestiona_todos(request):
    return accesos.puede(request, "eventos")


def organos_gestionables(request, presbiterio):
    qs = Organo.objects.filter(organizacion=presbiterio)
    if not gestiona_todos(request):
        qs = qs.filter(pk__in=reglas_acta.cargos_del_usuario(request.user).keys())
    return qs.order_by("descripcion")


def puede_gestionar(request, evento_o_general):
    organo = evento_o_general.organo
    return gestiona_todos(request) or reglas_acta.puede_gestionar(request.user, organo)


def tiene_eventos(request, presbiterio_id):
    """Para el menú: gestiona todos o es secretario/moderador de un órgano que organiza eventos generales."""
    if gestiona_todos(request):
        return True
    cargos = reglas_acta.cargos_del_usuario(request.user)
    return bool(cargos) and EventoGeneral.objects.filter(organizacion_id=presbiterio_id, organo_id__in=cargos.keys()).exists()


# ---------- Estado y vigencia ----------
def estado(evento, dia=None):
    dia = dia or hoy()
    if evento.cancelado:
        return CANCELADO
    if evento.fecha_fin < dia:
        return REALIZADO
    if evento.fecha_inicio <= dia:
        return EN_CURSO
    return PROGRAMADO


def estado_display(evento):
    return dict(ESTADOS)[estado(evento)]


def filtro_estado(clave, dia=None):
    dia = dia or hoy()
    return {
        CANCELADO: Q(cancelado=True),
        REALIZADO: Q(cancelado=False, fecha_fin__lt=dia),
        EN_CURSO: Q(cancelado=False, fecha_inicio__lte=dia, fecha_fin__gte=dia),
        PROGRAMADO: Q(cancelado=False, fecha_inicio__gt=dia),
    }.get(clave, Q())


def periodo(general, fecha):
    """Número de periodo (desde 0) de una fecha en un evento general recurrente; 0 si no es recurrente."""
    if not general.recurrente or fecha < general.fecha_inicio:
        return 0
    if general.frecuencia in DIAS_POR_FRECUENCIA:
        return (fecha - general.fecha_inicio).days // DIAS_POR_FRECUENCIA[general.frecuencia]
    meses = MESES_POR_FRECUENCIA.get(general.frecuencia, 12)
    diferencia = (fecha.year - general.fecha_inicio.year) * 12 + fecha.month - general.fecha_inicio.month
    return diferencia // meses


def limites_periodo(general, numero):
    """(desde, hasta) del periodo número 'numero' de un evento general recurrente."""
    inicio = general.fecha_inicio
    if general.frecuencia in DIAS_POR_FRECUENCIA:
        n = DIAS_POR_FRECUENCIA[general.frecuencia]
        desde = inicio + datetime.timedelta(days=n * numero)
        return desde, desde + datetime.timedelta(days=n - 1)
    meses = MESES_POR_FRECUENCIA.get(general.frecuencia, 12)

    def sumar(meses_mas):
        total = inicio.year * 12 + inicio.month - 1 + meses_mas
        return datetime.date(total // 12, total % 12 + 1, 1)
    desde = sumar(numero * meses) if numero else inicio
    hasta = sumar((numero + 1) * meses) - datetime.timedelta(days=1)
    return desde, hasta


def esperados(general, hasta=None):
    """Cuántos eventos se esperan hasta la fecha: la cantidad, o cantidad × periodos transcurridos si es recurrente."""
    if not general.recurrente:
        return general.cantidad
    hasta = min(hasta or hoy(), general.fecha_fin or datetime.date.max)
    if hasta < general.fecha_inicio:
        return 0
    return general.cantidad * (periodo(general, hasta) + 1)


def filtro_activos(dia=None):
    """Eventos activos: marcados como activos, sin cancelar y sin terminar (de un evento general activo)."""
    return Q(activo=True, cancelado=False, fecha_fin__gte=dia or hoy(), general__activo=True)


def vigente(general, dia=None):
    dia = dia or hoy()
    return general.activo and (general.fecha_fin is None or general.fecha_fin >= dia)


def avance(general):
    """Cifras del evento general para la configuración y los reportes."""
    eventos = list(general.eventos.all())
    realizados = sum(estado(e) == REALIZADO for e in eventos)
    return {"realizados": realizados, "esperados": esperados(general),
            "en_curso": sum(estado(e) == EN_CURSO for e in eventos),
            "programados": sum(estado(e) == PROGRAMADO for e in eventos),
            "cancelados": sum(e.cancelado for e in eventos), "total": len(eventos)}


# ---------- Validación de un evento ----------
def validar_evento(evento, general):
    """Reglas del evento frente a su evento general. Lanza ValidationError con los errores por campo."""
    errores = {}
    if evento.fecha_inicio and evento.fecha_fin:
        if evento.fecha_fin < evento.fecha_inicio:
            errores["fecha_fin"] = "La fecha de fin no puede ser anterior a la de inicio."
        elif (evento.fecha_fin - evento.fecha_inicio).days + 1 > MAX_DIAS:
            errores["fecha_fin"] = f"Un evento puede tener como máximo {MAX_DIAS} días."
        if evento.fecha_inicio < general.fecha_inicio or (general.fecha_fin and evento.fecha_fin > general.fecha_fin):
            hasta = general.fecha_fin.strftime("%d/%m/%Y") if general.fecha_fin else "sin fecha fin"
            errores["fecha_inicio"] = (f"Las fechas deben estar dentro de la vigencia del evento general "
                                       f"({general.fecha_inicio:%d/%m/%Y} – {hasta}).")
    if general.capacidad is not None and evento.capacidad is not None and evento.capacidad > general.capacidad:
        errores["capacidad"] = f"La capacidad no puede superar la del evento general ({general.capacidad})."
    if evento.capacidad is not None and evento.pk:
        inscritos = evento.inscripciones.filter(cancelada=False).count()
        if evento.capacidad < inscritos:
            errores["capacidad"] = f"Ya hay {inscritos} inscritos: la capacidad no puede ser menor."
    if evento.fecha_inicio and not evento.cancelado and "fecha_inicio" not in errores:
        otros = general.eventos.filter(cancelado=False).exclude(pk=evento.pk)
        if general.recurrente:
            numero = periodo(general, evento.fecha_inicio)
            desde, hasta = limites_periodo(general, numero)
            otros = otros.filter(fecha_inicio__gte=desde, fecha_inicio__lte=hasta)
            if otros.count() >= general.cantidad:
                errores["fecha_inicio"] = (f"Ya se programaron los {general.cantidad} evento(s) de este periodo "
                                           f"({desde:%d/%m/%Y} – {hasta:%d/%m/%Y}).")
        elif otros.count() >= general.cantidad:
            errores["general"] = f"Ya se programaron los {general.cantidad} evento(s) previstos para este evento general."
    if errores:
        raise ValidationError(errores)


def sincronizar_dias(evento, hora_inicio=None, hora_fin=None):
    """Un DiaEvento por cada fecha del rango. Quita los que quedan fuera (si no tienen asistencias)."""
    fechas = [evento.fecha_inicio + datetime.timedelta(days=i) for i in range((evento.fecha_fin - evento.fecha_inicio).days + 1)]
    sobrantes = evento.dias.exclude(fecha__in=fechas)
    con_asistencia = sobrantes.filter(asistencias__isnull=False).distinct()
    if con_asistencia.exists():
        raise ValidationError(f"No se pueden quitar días con asistencias registradas: "
                              f"{', '.join(str(d) for d in con_asistencia)}.")
    sobrantes.delete()
    existentes = set(evento.dias.values_list("fecha", flat=True))
    DiaEvento.objects.bulk_create([DiaEvento(evento=evento, fecha=f, hora_inicio=hora_inicio, hora_fin=hora_fin)
                                   for f in fechas if f not in existentes])


def sincronizar_condiciones(texto, **dueño):
    """Condiciones (una por línea) de un evento general (general=…) o propias de un evento (evento=…).
    Conserva las que no cambian (así no se pierde lo que los eventos ya marcaron)."""
    lineas = []
    for linea in (texto or "").splitlines():
        linea = linea.strip(" \t-•")
        if linea and linea.lower() not in [l.lower() for l in lineas]:
            lineas.append(linea[:300])
    actuales = {c.texto.lower(): c for c in CondicionEvento.objects.filter(**dueño)}
    for orden, linea in enumerate(lineas):
        c = actuales.pop(linea.lower(), None)
        if c:
            if c.orden != orden or c.texto != linea:
                c.orden, c.texto = orden, linea
                c.save(update_fields=["orden", "texto"])
        else:
            CondicionEvento.objects.create(texto=linea, orden=orden, **dueño)
    for c in actuales.values():
        c.delete()


def condiciones_de(evento):
    """Las condiciones que rigen el evento: las generales marcadas y las propias."""
    return list(evento.condiciones.order_by("orden", "id")) + list(evento.condiciones_propias.all())


# ---------- Inscripción ----------
def normalizar_identificacion(valor):
    return "".join((valor or "").split()).upper()[:20]


def inscritos_activos(evento):
    return evento.inscripciones.filter(cancelada=False)


def cupos_disponibles(evento):
    """None si no hay límite."""
    capacidad = evento.capacidad_efectiva
    if capacidad is None:
        return None
    return max(capacidad - inscritos_activos(evento).count(), 0)


def motivo_cierre(evento):
    """Por qué no se puede inscribir por el enlace (o "" si se puede)."""
    if evento.cancelado:
        return "El evento fue cancelado."
    if not evento.activo:
        return "El evento no está activo."
    if evento.fecha_fin < hoy():
        return "El evento ya terminó."
    if not evento.inscripcion_abierta:
        return "Los organizadores cerraron la inscripción."
    if cupos_disponibles(evento) == 0:
        return "No quedan cupos disponibles."
    if not evento.general.organizacion.activo:
        return "La organización no está activa."
    return ""


def buscar_miembro(evento, identificacion):
    return (Miembro.objects.filter(organizacion=evento.general.organizacion, identificacion__iexact=identificacion)
            .select_related("id_tipo").first())


def motivo_no_elegible(evento, miembro):
    """Por qué esta persona no puede inscribirse ("" si puede). miembro=None: particular."""
    general = evento.general
    if general.publico:
        return ""
    if miembro is None:
        return f"Este evento es privado: solo pueden inscribirse miembros de {general.organizacion.nombre}."
    tipos = list(general.tipos_miembro.all())
    if tipos and miembro.id_tipo_id not in {t.id for t in tipos}:
        return f"Este evento es solo para: {', '.join(t.descripcion for t in tipos)}."
    return ""


def inscripcion_de(evento, identificacion):
    return evento.inscripciones.filter(identificacion__iexact=identificacion).first()


def inscribir(evento, identificacion, miembro=None, datos=None, origen=InscripcionEvento.ENLACE, acepto=True,
              validar_cierre=True):
    """Inscribe a un miembro o particular cuidando el cupo. Reactiva una inscripción cancelada."""
    datos = datos or {}
    with transaction.atomic():
        evento = Evento.objects.select_for_update().select_related("general__organizacion").get(pk=evento.pk)
        if validar_cierre and (motivo := motivo_cierre(evento)):
            raise ValidationError(motivo)
        if cupos_disponibles(evento) == 0:
            raise ValidationError("No quedan cupos disponibles.")
        if motivo := motivo_no_elegible(evento, miembro):
            raise ValidationError(motivo)
        existente = inscripcion_de(evento, identificacion)
        if existente and not existente.cancelada:
            raise ValidationError("Esta persona ya está inscrita en el evento.")
        valores = {"miembro": miembro, "origen": origen, "acepto_condiciones": acepto, "cancelada": False}
        if miembro:
            valores.update(nombre=miembro.nombre, apellido=miembro.apellido, celular=miembro.celular or "",
                           correo=getattr(miembro.id_usuario, "email", "") or "")
        else:
            valores.update({k: (datos.get(k) or "").strip() for k in ("nombre", "apellido", "celular", "correo")})
        if existente:
            for k, v in valores.items():
                setattr(existente, k, v)
            existente.save()
            return existente
        try:
            return InscripcionEvento.objects.create(evento=evento, identificacion=identificacion, **valores)
        except IntegrityError:
            raise ValidationError("Esta persona ya está inscrita en el evento.")


# ---------- Asistencia (check-in) ----------
def dia_de_hoy(evento):
    return evento.dias.filter(fecha=hoy()).first()


def dia_sugerido(evento):
    """El día de hoy si es del evento; si no, el primero (antes de empezar) o el último (si ya pasó)."""
    dias = list(evento.dias.all())
    if not dias:
        return None
    for d in dias:
        if d.fecha == hoy():
            return d
    return dias[0] if dias[0].fecha > hoy() else dias[-1]


def registrar_asistencia(inscripcion, dia, usuario=None):
    """(asistencia, creada). La inscripción debe estar activa y el día ser del evento."""
    if inscripcion.cancelada:
        raise ValidationError("La inscripción está cancelada.")
    if dia.evento_id != inscripcion.evento_id:
        raise ValidationError("El día no corresponde al evento.")
    return AsistenciaEvento.objects.get_or_create(inscripcion=inscripcion, dia=dia, defaults={"registrado_por": usuario})


def quitar_asistencia(inscripcion, dia):
    return AsistenciaEvento.objects.filter(inscripcion=inscripcion, dia=dia).delete()[0] > 0


# ---------- Cifras ----------
def inscritos_con_dias(evento, texto=""):
    """Inscritos activos con los días a los que asistieron (ids) y el total."""
    qs = inscritos_activos(evento).select_related("miembro__id_tipo").prefetch_related("asistencias")
    for palabra in (texto or "").split():
        qs = qs.filter(Q(nombre__icontains=palabra) | Q(apellido__icontains=palabra) | Q(identificacion__icontains=palabra))
    filas = []
    for i in qs:
        dias = {a.dia_id for a in i.asistencias.all()}
        filas.append({"inscripcion": i, "dias": dias, "asistidos": len(dias)})
    return filas


def resumen(evento):
    dias = list(evento.dias.annotate(n=Count("asistencias")))
    filas = inscritos_con_dias(evento)
    total = len(filas)
    capacidad = evento.capacidad_efectiva
    return {
        "inscritos": total, "capacidad": capacidad, "cupos": None if capacidad is None else max(capacidad - total, 0),
        "miembros": sum(not f["inscripcion"].es_particular for f in filas),
        "particulares": sum(f["inscripcion"].es_particular for f in filas),
        "asistieron": sum(f["asistidos"] > 0 for f in filas),
        "todos_los_dias": sum(f["asistidos"] == len(dias) for f in filas) if dias else 0,
        "dias": [{"dia": d, "asistentes": d.n, "porcentaje": round(d.n * 100 / total) if total else 0} for d in dias],
        "filas": filas, "num_dias": len(dias),
    }


def estado_en_vivo(evento, dia):
    """Datos para la pantalla y el panel (se piden cada pocos segundos)."""
    inscritos = inscritos_activos(evento).count()
    asistentes = AsistenciaEvento.objects.filter(dia=dia).count() if dia else 0
    ultimos = (AsistenciaEvento.objects.filter(dia=dia).select_related("inscripcion").order_by("-hora")[:8]
               if dia else [])
    return {
        "inscritos": inscritos, "asistentes": asistentes,
        "porcentaje": round(asistentes * 100 / inscritos) if inscritos else 0,
        "capacidad": evento.capacidad_efectiva,
        "dia": dia.fecha.strftime("%d/%m/%Y") if dia else "",
        "ultimos": [{"nombre": a.inscripcion.nombre_completo, "hora": timezone.localtime(a.hora).strftime("%H:%M")}
                    for a in ultimos],
    }
