"""
Notificaciones: la bandeja de cada usuario dentro del sistema.

Qué llega a la bandeja:
  1. Correo y 2. WhatsApp: cuando el módulo Mensajes envía un mensaje (también los avisos automáticos de inscripción),
     cada destinatario que es miembro con usuario recibe una copia con el texto ya personalizado. Así lo puede leer
     aunque no revise su correo o el WhatsApp no le llegue.
  3. Mensajes internos: un usuario escribe a otros de su organización (o a los miembros vigentes de un órgano),
     con copia opcional por correo; el destinatario puede responder.
  4. Recordatorios: actividades del calendario que el usuario puede ver, eventos en los que está inscrito y asambleas
     en las que es asistente, los días antes que fije la organización (Configuración → «Días de anticipación…»,
     por ejemplo «3,1») o la propia actividad.

Los recordatorios se generan sin tareas programadas: al entrar al sistema, una vez al día por sesión, se crean los que
correspondan. Si la persona no entró el día exacto, recibe el recordatorio más cercano que aún aplique.
"""
import datetime
import uuid

from django.core.mail import EmailMessage
from django.db import transaction
from django.db.models import Count, Max, Q
from django.urls import reverse
from django.utils import timezone

from . import accesos
from .models import (Asistente, InscripcionEvento, Miembro, Miembro_organo, Mensaje, Notificacion, Organo,
                     Usuario_presbiterio)

N = Notificacion
MODULO = "notificaciones"
MAX_DIAS = 60
CLAVE_SESION = "notificaciones_recordatorios"
DIAS_PREDETERMINADOS = "3,1"


def puede_usar(request):
    return accesos.puede(request, MODULO)


def bandeja(usuario, presbiterio):
    return N.objects.filter(usuario=usuario, organizacion=presbiterio)


def sin_leer(usuario, presbiterio):
    return bandeja(usuario, presbiterio).filter(leida=False).count()


def marcar(notificacion, leida=True):
    if notificacion.leida != leida:
        notificacion.leida, notificacion.leida_en = leida, (timezone.now() if leida else None)
        notificacion.save(update_fields=["leida", "leida_en"])


def marcar_todas(usuario, presbiterio, tipo=""):
    qs = bandeja(usuario, presbiterio).filter(leida=False)
    if tipo:
        qs = qs.filter(tipo=tipo)
    return qs.update(leida=True, leida_en=timezone.now())


# ---------- 1 y 2: copia de los mensajes de correo y WhatsApp ----------
def desde_mensaje(mensaje, request=None):
    """Copia el mensaje en la bandeja de cada destinatario que tiene usuario. Devuelve cuántas creó."""
    from . import mensajes as reglas_mensajes
    tipo = N.CORREO if mensaje.usa_correo else N.WHATSAPP
    comunes = reglas_mensajes.contexto_variables(mensaje, request)
    nuevas, vistos = [], set()
    for d in mensaje.destinatarios.select_related("miembro__id_usuario").filter(miembro__id_usuario__isnull=False):
        usuario = d.miembro.id_usuario
        if usuario.id in vistos:
            continue
        vistos.add(usuario.id)
        titulo = reglas_mensajes.personalizar(mensaje.asunto or f"Mensaje de {mensaje.organizacion.nombre}", d, comunes)
        nuevas.append(N(organizacion=mensaje.organizacion, usuario=usuario, tipo=tipo, titulo=titulo[:200],
                        texto=reglas_mensajes.personalizar(mensaje.cuerpo, d, comunes), mensaje=mensaje,
                        remitente=mensaje.creado_por, clave=f"msj-{mensaje.id}"))
    N.objects.bulk_create(nuevas, ignore_conflicts=True)
    return len(nuevas)


def copiar_seguro(mensaje, request=None):
    """Como desde_mensaje, pero un error nunca interrumpe el envío del mensaje."""
    try:
        return desde_mensaje(mensaje, request)
    except Exception:
        import logging
        logging.getLogger(__name__).exception("No se pudo copiar el mensaje %s a las notificaciones", mensaje.pk)
        return 0


# ---------- 3: mensajes internos ----------
def nombre_de(usuario):
    miembro = Miembro.objects.filter(id_usuario=usuario).only("nombre", "apellido").first()
    if miembro:
        return f"{miembro.nombre} {miembro.apellido}".strip()
    return usuario.get_full_name() or usuario.username


def destinatarios_posibles(presbiterio, excluir=None):
    """[(user_id, nombre)] de los usuarios activos de la organización, por nombre."""
    vinculos = (Usuario_presbiterio.objects.filter(presbiterio=presbiterio, activo=True, usuario__is_active=True)
                .select_related("usuario"))
    if excluir is not None:
        vinculos = vinculos.exclude(usuario=excluir)
    ids = [v.usuario_id for v in vinculos]
    nombres = {m.id_usuario_id: f"{m.nombre} {m.apellido}".strip()
               for m in Miembro.objects.filter(id_usuario_id__in=ids, organizacion=presbiterio).only("nombre", "apellido", "id_usuario")}
    filas = [(v.usuario_id, nombres.get(v.usuario_id) or v.usuario.get_full_name() or v.usuario.username) for v in vinculos]
    return sorted(filas, key=lambda f: f[1].casefold())


def grupos_por_organo(presbiterio):
    """{organo_id: {"nombre", "usuarios": [ids]}} de los órganos con miembros vigentes que tienen usuario."""
    from . import organos as reglas_organo
    grupos = {}
    filas = (Miembro_organo.objects.filter(reglas_organo.filtro_vigentes(), id_organo__organizacion=presbiterio,
                                           id_miembro__id_usuario__isnull=False)
             .values_list("id_organo_id", "id_organo__descripcion", "id_miembro__id_usuario_id"))
    for organo_id, nombre, user_id in filas:
        grupos.setdefault(organo_id, {"nombre": nombre, "usuarios": []})["usuarios"].append(user_id)
    return dict(sorted(grupos.items(), key=lambda kv: kv[1]["nombre"].casefold()))


def enviar_interno(presbiterio, remitente, usuarios, titulo, texto, copia_correo=False, respuesta_a=None, request=None):
    """Crea una notificación por destinatario (misma clave de envío). Devuelve (creadas, correos_enviados)."""
    validos = list(Usuario_presbiterio.objects.filter(presbiterio=presbiterio, activo=True, usuario__in=usuarios)
                   .exclude(usuario=remitente).select_related("usuario"))
    envio = f"int-{uuid.uuid4().hex}"
    with transaction.atomic():
        creadas = N.objects.bulk_create([N(organizacion=presbiterio, usuario=v.usuario, tipo=N.INTERNO, titulo=titulo[:200],
                                           texto=texto, remitente=remitente, respuesta_a=respuesta_a, clave=envio)
                                         for v in validos])
    correos = 0
    if copia_correo:
        from . import mensajes as reglas_mensajes
        de, responder_a = reglas_mensajes.remitente(presbiterio)
        responder_a = [remitente.email] if remitente.email else responder_a
        ruta = reverse("notificaciones")
        enlace = request.build_absolute_uri(ruta) if request else ruta
        for v in validos:
            if not v.usuario.email:
                continue
            cuerpo = f"{texto}\n\n— {nombre_de(remitente)}\n\nTambién puede leerlo y responder en sus notificaciones: {enlace}"
            try:
                EmailMessage(titulo, cuerpo, de, [v.usuario.email], reply_to=responder_a).send(fail_silently=False)
                correos += 1
            except Exception:
                pass
    return creadas, correos


def enviados(remitente, presbiterio):
    """Mensajes internos enviados por el usuario, uno por envío, con cuántos lo leyeron."""
    return (N.objects.filter(remitente=remitente, organizacion=presbiterio, tipo=N.INTERNO)
            .values("clave", "titulo").annotate(destinatarios=Count("id"), leidos=Count("id", filter=Q(leida=True)),
                                                fecha=Max("creada"))
            .order_by("-fecha"))


def puede_leer(usuario, notificacion):
    return notificacion.usuario_id == usuario.id


def destinatarios_de_envio(remitente, clave):
    return (N.objects.filter(remitente=remitente, clave=clave, tipo=N.INTERNO).select_related("usuario")
            .order_by("usuario__first_name", "usuario__username"))


# ---------- 4: recordatorios ----------
def dias_de(texto):
    """'3,1' → [3, 1]. Valores inválidos o fuera de 0–60 se ignoran; '0' significa «el mismo día»."""
    dias = set()
    for parte in str(texto or "").replace(";", ",").split(","):
        parte = parte.strip()
        if parte.isdigit() and int(parte) <= MAX_DIAS:
            dias.add(int(parte))
    return sorted(dias, reverse=True)


def validar_dias(texto):
    from django.core.exceptions import ValidationError
    partes = [p.strip() for p in str(texto or "").replace(";", ",").split(",") if p.strip()]
    if any(not p.isdigit() or int(p) > MAX_DIAS for p in partes):
        raise ValidationError(f"Escriba números de días entre 0 y {MAX_DIAS} separados por coma, por ejemplo 7,1.")
    return ",".join(str(d) for d in sorted({int(p) for p in partes}, reverse=True))


def dias_organizacion(presbiterio):
    from .models import ConfiPresbiterio
    conf = ConfiPresbiterio.objects.filter(presbiterio=presbiterio).only("dias_recordatorio").first()
    return dias_de(conf.dias_recordatorio if conf else DIAS_PREDETERMINADOS)


def umbral(fecha, dias, hoy):
    """Recordatorio que toca hoy: el menor de los días configurados que ya se alcanzó (None si ninguno o ya pasó)."""
    falta = (fecha - hoy).days
    if falta < 0:
        return None
    alcanzados = [d for d in dias if d >= falta]
    return min(alcanzados) if alcanzados else None


def cuando(fecha, hoy):
    falta = (fecha - hoy).days
    return "hoy" if falta == 0 else "mañana" if falta == 1 else f"en {falta} días ({fecha:%d/%m/%Y})"


def _recordatorio(presbiterio, usuario, clave, titulo, texto, url, fecha):
    return N(organizacion=presbiterio, usuario=usuario, tipo=N.RECORDATORIO, titulo=titulo[:200], texto=texto, url=url,
             clave=clave, fecha_aviso=fecha)


def generar_recordatorios(request, presbiterio, hoy=None):
    """Crea los recordatorios pendientes del usuario. Devuelve cuántos creó."""
    from . import calendario as reglas_cal
    hoy = hoy or timezone.localdate()
    usuario = request.user
    dias_org = dias_organizacion(presbiterio)
    horizonte = hoy + datetime.timedelta(days=MAX_DIAS)
    nuevas = []

    if reglas_cal.puede_ver_calendario(request) or reglas_cal.puede_gestionar_algo(request, presbiterio):
        for a in reglas_cal.visibles(request, presbiterio).filter(cancelada=False, fecha__gte=hoy, fecha__lte=horizonte):
            dias = dias_de(a.dias_recordatorio) if a.dias_recordatorio.strip() else dias_org
            d = umbral(a.fecha, dias, hoy)
            if d is None:
                continue
            hora = f" a las {a.hora_inicio:%H:%M}" if a.hora_inicio else ""
            nuevas.append(_recordatorio(
                presbiterio, usuario, f"rec-act-{a.id}-{d}", f"{a.titulo}: {cuando(a.fecha, hoy)}",
                f"{a.calendario_nombre} · {a.get_categoria_display()}. {a.fecha:%d/%m/%Y}{hora}"
                + (f" · {a.lugar}" if a.lugar else "") + "." + (f"\n\n{a.descripcion}" if a.descripcion else ""),
                reverse("calendario_actividad", args=[a.id]), a.fecha))

    if dias_org:
        inscripciones = (InscripcionEvento.objects.filter(miembro__id_usuario=usuario, cancelada=False,
                                                          evento__general__organizacion=presbiterio, evento__activo=True,
                                                          evento__cancelado=False, evento__fecha_inicio__gte=hoy,
                                                          evento__fecha_inicio__lte=horizonte).select_related("evento"))
        for i in inscripciones:
            e = i.evento
            d = umbral(e.fecha_inicio, dias_org, hoy)
            if d is not None:
                nuevas.append(_recordatorio(
                    presbiterio, usuario, f"rec-ev-{e.id}-{d}", f"Evento {e.nombre}: {cuando(e.fecha_inicio, hoy)}",
                    f"Usted está inscrito. {e.fecha_inicio:%d/%m/%Y}" + (f" · {e.lugar}" if e.lugar else "") + ".",
                    reverse("mis_eventos") if accesos.puede(request, "mis_eventos") else "", e.fecha_inicio))
        asistencias = (Asistente.objects.filter(id_miembro__id_usuario=usuario, id_asamblea__organizacion=presbiterio,
                                                id_asamblea__fecha_inicio__gte=hoy, id_asamblea__fecha_inicio__lte=horizonte)
                       .select_related("id_asamblea"))
        for asis in asistencias:
            a = asis.id_asamblea
            d = umbral(a.fecha_inicio, dias_org, hoy)
            if d is not None:
                hora = f" a las {a.hora_inicio:%H:%M}" if a.hora_inicio else ""
                nuevas.append(_recordatorio(
                    presbiterio, usuario, f"rec-as-{a.id}-{d}", f"Asamblea {a.numero}: {cuando(a.fecha_inicio, hoy)}",
                    f"{a.titulo}. Usted está registrado como asistente. Comienza el {a.fecha_inicio:%d/%m/%Y}{hora}.",
                    reverse("mi_votacion") if accesos.puede(request, "mi_votacion") else "", a.fecha_inicio))

    if not nuevas:
        return 0
    existentes = set(N.objects.filter(usuario=usuario, clave__in=[n.clave for n in nuevas]).values_list("clave", flat=True))
    nuevas = [n for n in nuevas if n.clave not in existentes]
    N.objects.bulk_create(nuevas, ignore_conflicts=True)
    return len(nuevas)


def generar_si_corresponde(request, presbiterio):
    """Una vez al día por sesión (lo llama la campana del menú)."""
    hoy = timezone.localdate().isoformat()
    marca = f"{presbiterio.id}:{hoy}"
    if request.session.get(CLAVE_SESION) == marca:
        return 0
    try:
        creadas = generar_recordatorios(request, presbiterio)
    except Exception:
        import logging
        logging.getLogger(__name__).exception("No se pudieron generar los recordatorios")
        return 0
    request.session[CLAVE_SESION] = marca
    return creadas


ICONOS = {N.CORREO: "✉️", N.WHATSAPP: "💬", N.INTERNO: "👤", N.RECORDATORIO: "⏰", N.SISTEMA: "ℹ️"}
