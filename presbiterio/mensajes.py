"""
Mensajes por correo y WhatsApp.

Procedencia:
  - Asamblea (programada o abierta): a sus asistentes, o solo a los asociados al quórum de la sesión activa.
  - Evento (activo: no cancelado y sin terminar): a sus inscritos. Solo eventos del órgano de quien envía
    (secretario/moderador), salvo que tenga el módulo «eventos» (administrador).
  - General (interno): a los miembros de la organización, por tipo y estado de miembro.
En todos los casos: a todos o a algunos seleccionados.

Canales: el correo sale por el servidor configurado en settings.py (EMAIL_*), con el nombre del remitente y el
correo de respuesta de la configuración de la organización. WhatsApp es la opción gratuita: un enlace wa.me por
destinatario, con el mensaje ya escrito, que quien envía abre y manda desde su propio WhatsApp.

El texto admite variables que se reemplazan por cada persona: {nombre}, {apellido}, {nombre_completo},
{organizacion}, {asamblea}, {evento}, {fecha}, {lugar}, {enlace}, {codigo}.
"""
from urllib.parse import quote

from django.conf import settings
from django.core.mail import EmailMessage, get_connection
from django.db import transaction
from django.urls import reverse
from django.utils import timezone

from . import accesos
from . import eventos as reglas_eventos
from .asistencia import asociados_sesion, normalizar
from .models import (Asamblea, Asistente, ConfiPresbiterio, Evento, Mensaje, MensajeDestinatario, Miembro, Sesion)

ESTADOS_ASAMBLEA = ("programada", "abierta")
ALCANCE_TODOS, ALCANCE_SESION = "todos", "sesion"
SELECCION_TODOS, SELECCION_ALGUNOS = "todos", "algunos"
VARIABLES = ("nombre", "apellido", "nombre_completo", "organizacion", "asamblea", "evento", "fecha", "lugar", "enlace",
             "codigo", "encuesta", "organo")
MAX_CORREOS_INMEDIATOS = 300          # más que esto se deja programado para el comando (evita esperas largas)


# ---------- Permisos ----------
def procedencias_permitidas(request, presbiterio):
    """Con el módulo «mensajes»: todas. Sin él, el secretario/moderador de un órgano: a los miembros de su órgano
    y, si su órgano organiza eventos, a sus inscritos."""
    if accesos.puede(request, "mensajes"):
        return [Mensaje.ASAMBLEA, Mensaje.EVENTO, Mensaje.ORGANO, Mensaje.GENERAL]
    permitidas = []
    if reglas_eventos.tiene_eventos(request, presbiterio.id):
        permitidas.append(Mensaje.EVENTO)
    if organos_disponibles(request, presbiterio).exists():
        permitidas.append(Mensaje.ORGANO)
    return permitidas


def organos_disponibles(request, presbiterio):
    from .models import Organo
    from . import actas as reglas_acta
    qs = Organo.objects.filter(organizacion=presbiterio)
    if not accesos.puede(request, "mensajes"):
        qs = qs.filter(pk__in=reglas_acta.cargos_del_usuario(request.user).keys())
    return qs.order_by("descripcion")


def ve_todo_el_historial(request):
    return accesos.puede(request, "mensajes_historial")


def _filtro_visibles(request, presbiterio):
    """Lo propio y, de los avisos automáticos: todos con el módulo «mensajes»; los de sus eventos para el órgano."""
    from django.db.models import Q
    q = Q(creado_por=request.user)
    if accesos.puede(request, "mensajes"):
        q |= Q(automatico=True)
    else:
        q |= Q(automatico=True, evento__general__organo__in=reglas_eventos.organos_gestionables(request, presbiterio))
    return q


def historial(request, presbiterio):
    qs = Mensaje.objects.filter(organizacion=presbiterio)
    return qs if ve_todo_el_historial(request) else qs.filter(_filtro_visibles(request, presbiterio))


def puede_ver(request, mensaje):
    return ve_todo_el_historial(request) or historial(request, mensaje.organizacion).filter(pk=mensaje.pk).exists()


# ---------- Orígenes ----------
def asambleas_disponibles(presbiterio):
    asambleas = Asamblea.objects.filter(organizacion=presbiterio, finalizada=False).select_related("id_estado", "id_tipo")
    return [a for a in asambleas.order_by("-fecha_inicio")
            if a.id_estado_id and normalizar(a.id_estado.descripcion) in ESTADOS_ASAMBLEA]


def eventos_disponibles(request, presbiterio):
    organos = reglas_eventos.organos_gestionables(request, presbiterio)
    return (Evento.objects.filter(general__organizacion=presbiterio, general__organo__in=organos)
            .filter(reglas_eventos.filtro_activos())
            .select_related("general__organo").order_by("fecha_inicio"))


def sesion_activa(asamblea):
    return Sesion.objects.filter(asamblea=asamblea, estado__in=Sesion.ESTADOS_ACTIVOS).first()


# ---------- Candidatos ----------
def _correo_de_miembro(miembro):
    return (getattr(miembro.id_usuario, "email", "") or "") if miembro.id_usuario_id else ""


def candidatos(procedencia, presbiterio, filtros, request=None, asambleas=None):
    """Personas posibles según la procedencia y los filtros: lista de dicts con clave, datos y detalle.
    asambleas: las que se pueden elegir (por defecto, las programadas o abiertas)."""
    filas = []
    if procedencia == Mensaje.ASAMBLEA:
        asambleas = asambleas_disponibles(presbiterio) if asambleas is None else asambleas
        asamblea = next((a for a in asambleas if str(a.id) == str(filtros.get("asamblea"))), None)
        if not asamblea:
            return []
        qs = Asistente.objects.filter(id_asamblea=asamblea).select_related("id_miembro__id_usuario", "id_tipo")
        if filtros.get("alcance") == ALCANCE_SESION:
            sesion = sesion_activa(asamblea)
            qs = qs.filter(pk__in=list(asociados_sesion(sesion))) if sesion else qs.none()
        for a in qs.order_by("id_miembro__apellido", "id_miembro__nombre"):
            m = a.id_miembro
            filas.append({"clave": f"a{a.id}", "nombre": m.nombre, "apellido": m.apellido, "correo": _correo_de_miembro(m),
                          "celular": m.celular or "", "miembro": m, "inscripcion": None,
                          "detalle": a.id_tipo.descripcion if a.id_tipo_id else ""})
    elif procedencia == Mensaje.EVENTO:
        eventos = eventos_disponibles(request, presbiterio) if request else Evento.objects.none()
        evento = eventos.filter(pk=filtros.get("evento")).first() if str(filtros.get("evento") or "").isdigit() else None
        if not evento:
            return []
        for i in reglas_eventos.inscritos_activos(evento).select_related("miembro__id_usuario").order_by("apellido", "nombre"):
            filas.append({"clave": f"i{i.id}", "nombre": i.nombre, "apellido": i.apellido,
                          "correo": i.correo or (_correo_de_miembro(i.miembro) if i.miembro else ""),
                          "celular": i.celular or (i.miembro.celular if i.miembro else ""),
                          "miembro": i.miembro, "inscripcion": i, "detalle": "Particular" if i.es_particular else "Miembro"})
    elif procedencia == Mensaje.ORGANO:
        from . import organos as reglas_organo
        organo = organos_disponibles(request, presbiterio).filter(pk=filtros.get("organo")).first() \
            if request and str(filtros.get("organo") or "").isdigit() else None
        if not organo:
            return []
        vistos = set()
        for mo in (reglas_organo.vigentes(organo).select_related("id_miembro__id_usuario", "id_cargo")
                   .order_by("id_miembro__apellido", "id_miembro__nombre")):
            m = mo.id_miembro
            if m.id in vistos:
                continue
            vistos.add(m.id)
            filas.append({"clave": f"o{m.id}", "nombre": m.nombre, "apellido": m.apellido, "correo": _correo_de_miembro(m),
                          "celular": m.celular or "", "miembro": m, "inscripcion": None,
                          "detalle": str(mo.id_cargo or "")})
    elif procedencia == Mensaje.GENERAL:
        qs = Miembro.objects.filter(organizacion=presbiterio).select_related("id_usuario", "id_tipo", "id_estado")
        if str(filtros.get("tipo") or "").isdigit():
            qs = qs.filter(id_tipo_id=filtros["tipo"])
        if str(filtros.get("estado") or "").isdigit():
            qs = qs.filter(id_estado_id=filtros["estado"])
        for m in qs.order_by("apellido", "nombre"):
            filas.append({"clave": f"m{m.id}", "nombre": m.nombre, "apellido": m.apellido, "correo": _correo_de_miembro(m),
                          "celular": m.celular or "", "miembro": m, "inscripcion": None,
                          "detalle": " · ".join(x for x in (str(m.id_tipo or ""), str(m.id_estado or "")) if x)})
    return filas


def seleccionados(filas, seleccion, claves):
    if seleccion == SELECCION_ALGUNOS:
        claves = set(claves or [])
        return [f for f in filas if f["clave"] in claves]
    return filas


# ---------- Texto ----------
def configuracion(presbiterio):
    return ConfiPresbiterio.objects.filter(presbiterio=presbiterio).first()


def contexto_variables(mensaje, request=None):
    """Valores comunes del mensaje (los de la persona se agregan en personalizar)."""
    org = mensaje.organizacion
    valores = {"organizacion": org.nombre, "asamblea": "", "evento": "", "fecha": "", "lugar": "", "enlace": "", "codigo": "",
               "encuesta": "", "organo": mensaje.organo.descripcion if mensaje.organo_id else ""}
    if mensaje.asamblea_id:
        a = mensaje.asamblea
        valores.update(asamblea=f"N.º {a.numero} · {a.titulo}", fecha=a.fecha_inicio.strftime("%d/%m/%Y") if a.fecha_inicio else "",
                       enlace=_absoluta(request, reverse("inscripcion_asamblea_token", args=[a.token])) if a.token else "")
    if mensaje.evento_id:
        e = mensaje.evento
        fecha = e.fecha_inicio.strftime("%d/%m/%Y") + (f" al {e.fecha_fin:%d/%m/%Y}" if e.fecha_fin != e.fecha_inicio else "")
        valores.update(evento=e.nombre, fecha=fecha, lugar=e.lugar, codigo=e.codigo or "",
                       enlace=_absoluta(request, reverse("evento_inscripcion_token", args=[e.token])))
    if mensaje.encuesta_id:                       # invitación a una encuesta: {enlace} es el de la encuesta
        valores.update(encuesta=mensaje.encuesta.titulo, codigo=mensaje.encuesta.codigo,
                       enlace=_absoluta(request, reverse("encuesta_responder", args=[mensaje.encuesta.token])))
    return valores


def _absoluta(request, ruta):
    if request is not None:
        return request.build_absolute_uri(ruta)
    base = getattr(settings, "URL_BASE_SITIO", "").rstrip("/")
    return f"{base}{ruta}" if base else ruta


def personalizar(texto, destinatario, comunes):
    valores = {**comunes, "nombre": destinatario.nombre, "apellido": destinatario.apellido,
               "nombre_completo": destinatario.nombre_completo}
    for clave in VARIABLES:
        texto = texto.replace("{" + clave + "}", str(valores.get(clave, "")))
    return texto


# ---------- Crear ----------
def crear(presbiterio, usuario, datos, filas, programado_para=None):
    """Crea el mensaje con sus destinatarios (datos: canal, procedencia, asamblea, evento, asunto, cuerpo, descripción)."""
    canal = datos["canal"]
    usa_correo, usa_wa = canal in (Mensaje.CORREO, Mensaje.AMBOS), canal in (Mensaje.WHATSAPP, Mensaje.AMBOS)
    with transaction.atomic():
        mensaje = Mensaje.objects.create(
            organizacion=presbiterio, canal=canal, procedencia=datos["procedencia"], asamblea=datos.get("asamblea"),
            evento=datos.get("evento"), organo=datos.get("organo"), encuesta=datos.get("encuesta"), asunto=datos.get("asunto", ""), cuerpo=datos["cuerpo"],
            destinatarios_descripcion=datos.get("descripcion", "")[:300], creado_por=usuario,
            programado_para=programado_para, estado=Mensaje.PROGRAMADO if programado_para else Mensaje.ENVIADO)
        MensajeDestinatario.objects.bulk_create([MensajeDestinatario(
            mensaje=mensaje, miembro=f["miembro"], inscripcion=f["inscripcion"], nombre=f["nombre"][:100],
            apellido=(f["apellido"] or "")[:100], correo=f["correo"][:254], celular=(f["celular"] or "")[:20],
            estado_correo=(MensajeDestinatario.PENDIENTE if f["correo"] else MensajeDestinatario.SIN_DATO) if usa_correo
            else MensajeDestinatario.NO_APLICA,
            estado_whatsapp=(MensajeDestinatario.PENDIENTE if celular_whatsapp(f["celular"], "57") else MensajeDestinatario.SIN_DATO)
            if usa_wa else MensajeDestinatario.NO_APLICA) for f in filas])
    return mensaje


# ---------- Correo ----------
def remitente(presbiterio):
    conf = configuracion(presbiterio)
    nombre = (conf.remitente_nombre if conf and conf.remitente_nombre else presbiterio.nombre).replace('"', "")
    correo = getattr(settings, "DEFAULT_FROM_EMAIL", "") or "webmaster@localhost"
    if "<" in correo:
        correo = correo.split("<", 1)[1].rstrip(">")
    respuesta = [conf.correo_respuesta] if conf and conf.correo_respuesta else []
    return f'"{nombre}" <{correo}>', respuesta


def enviar_correos(mensaje, request=None, solo_fallidos=False):
    """Envía los correos pendientes (o los fallidos). Devuelve (enviados, fallidos)."""
    estados = [MensajeDestinatario.FALLIDO] if solo_fallidos else [MensajeDestinatario.PENDIENTE]
    pendientes = list(mensaje.destinatarios.filter(estado_correo__in=estados))
    if not pendientes:
        return 0, 0
    de, responder_a = remitente(mensaje.organizacion)
    comunes = contexto_variables(mensaje, request)
    enviados = fallidos = 0
    try:
        conexion = get_connection()
        conexion.open()
    except Exception as error:                      # servidor de correo no disponible: todos fallan con el motivo
        mensaje.destinatarios.filter(pk__in=[d.pk for d in pendientes]).update(
            estado_correo=MensajeDestinatario.FALLIDO, error_correo=f"No se pudo conectar al servidor de correo: {error}"[:300])
        return 0, len(pendientes)
    try:
        for d in pendientes:
            asunto = personalizar(mensaje.asunto or f"Mensaje de {mensaje.organizacion.nombre}", d, comunes)
            correo = EmailMessage(asunto, personalizar(mensaje.cuerpo, d, comunes), de, [d.correo],
                                  reply_to=responder_a, connection=conexion)
            try:
                correo.send(fail_silently=False)
                d.estado_correo, d.error_correo, d.correo_enviado_en = MensajeDestinatario.ENVIADO, "", timezone.now()
                enviados += 1
            except Exception as error:
                d.estado_correo, d.error_correo = MensajeDestinatario.FALLIDO, str(error)[:300]
                fallidos += 1
            d.save(update_fields=["estado_correo", "error_correo", "correo_enviado_en"])
    finally:
        conexion.close()
    return enviados, fallidos


def despachar(mensaje, request=None):
    """Envía la parte de correo y deja el mensaje como enviado (WhatsApp queda para enviar uno a uno)."""
    resultado = enviar_correos(mensaje, request) if mensaje.usa_correo else (0, 0)
    mensaje.estado, mensaje.enviado_en = Mensaje.ENVIADO, timezone.now()
    mensaje.save(update_fields=["estado", "enviado_en"])
    from . import notificaciones                  # copia en la bandeja de cada destinatario con usuario
    notificaciones.copiar_seguro(mensaje, request)
    return resultado


def enviar_programados(ahora=None):
    """Mensajes programados cuya hora llegó (lo llama el comando enviar_mensajes_programados)."""
    ahora = ahora or timezone.now()
    resultados = []
    for mensaje in Mensaje.objects.filter(estado=Mensaje.PROGRAMADO, programado_para__lte=ahora).select_related(
            "organizacion", "asamblea", "evento"):
        resultados.append((mensaje, *despachar(mensaje)))
    return resultados


# ---------- WhatsApp (gratuito: enlaces wa.me) ----------
def celular_whatsapp(celular, indicativo):
    """Número internacional solo con dígitos. Un número local (≤ 10 dígitos) recibe el indicativo del país."""
    digitos = "".join(c for c in (celular or "") if c.isdigit())
    if digitos.startswith("00"):
        digitos = digitos[2:]
    if len(digitos) < 7:
        return ""
    if len(digitos) <= 10:
        digitos = (indicativo or "57").lstrip("+") + digitos.lstrip("0")
    return digitos


def enlace_whatsapp(destinatario, mensaje, comunes, indicativo):
    numero = celular_whatsapp(destinatario.celular, indicativo)
    if not numero:
        return ""
    texto = personalizar(mensaje.cuerpo, destinatario, comunes)
    if mensaje.asunto:
        texto = f"*{personalizar(mensaje.asunto, destinatario, comunes)}*\n\n{texto}"
    return f"https://wa.me/{numero}?text={quote(texto)}"


def indicativo(presbiterio):
    conf = configuracion(presbiterio)
    return (conf.indicativo_whatsapp if conf and conf.indicativo_whatsapp else "57").lstrip("+")


def marcar_whatsapp(destinatario, estado):
    if destinatario.estado_whatsapp in (MensajeDestinatario.NO_APLICA, MensajeDestinatario.SIN_DATO):
        return False
    if estado == MensajeDestinatario.ABIERTO and destinatario.estado_whatsapp == MensajeDestinatario.ENVIADO:
        return False                                  # abrirlo de nuevo no deshace el «enviado»
    destinatario.estado_whatsapp, destinatario.whatsapp_en = estado, timezone.now()
    destinatario.save(update_fields=["estado_whatsapp", "whatsapp_en"])
    return True


# ---------- Cifras ----------
def totales(mensaje):
    dest = list(mensaje.destinatarios.all())
    contar = lambda campo, estado: sum(getattr(d, campo) == estado for d in dest)
    D = MensajeDestinatario
    return {
        "total": len(dest),
        "correo": {"enviados": contar("estado_correo", D.ENVIADO), "fallidos": contar("estado_correo", D.FALLIDO),
                   "pendientes": contar("estado_correo", D.PENDIENTE), "sin_dato": contar("estado_correo", D.SIN_DATO)},
        "whatsapp": {"enviados": contar("estado_whatsapp", D.ENVIADO), "abiertos": contar("estado_whatsapp", D.ABIERTO),
                     "pendientes": contar("estado_whatsapp", D.PENDIENTE), "sin_dato": contar("estado_whatsapp", D.SIN_DATO)},
    }



# ---------- Aviso automático al inscribirse ----------
AVISO_EVENTO_ASUNTO = "Inscripción confirmada: {evento}"
AVISO_EVENTO_TEXTO = ("Hola {nombre}, tu inscripción al evento {evento} (código {codigo}) quedó registrada.\n\n"
                      "Fecha: {fecha}\nHorario: {horario}\nLugar: {lugar}\n\n"
                      "Al llegar, da tu número de identificación para registrar tu asistencia.\n\n{organizacion}")
AVISO_ASAMBLEA_ASUNTO = "Inscripción confirmada: asamblea {asamblea}"
AVISO_ASAMBLEA_TEXTO = ("Hola {nombre}, tu inscripción a la asamblea {asamblea} quedó registrada.\n\n"
                        "Días a los que asistirás: {dias}\n\n{organizacion}")
VARIABLES_AVISO = ("dias", "horario")       # además de VARIABLES: solo en los avisos de inscripción


def textos_aviso(conf, tipo):
    """(asunto, texto) del aviso, los de la configuración o los predeterminados."""
    if tipo == Mensaje.EVENTO:
        return ((conf.aviso_evento_asunto if conf and conf.aviso_evento_asunto else AVISO_EVENTO_ASUNTO),
                (conf.aviso_evento_texto if conf and conf.aviso_evento_texto else AVISO_EVENTO_TEXTO))
    return ((conf.aviso_asamblea_asunto if conf and conf.aviso_asamblea_asunto else AVISO_ASAMBLEA_ASUNTO),
            (conf.aviso_asamblea_texto if conf and conf.aviso_asamblea_texto else AVISO_ASAMBLEA_TEXTO))


def _canal_aviso(conf):
    correo = conf.aviso_inscripcion_correo if conf else True
    whatsapp = conf.aviso_inscripcion_whatsapp if conf else True
    if correo and whatsapp:
        return Mensaje.AMBOS
    return Mensaje.CORREO if correo else (Mensaje.WHATSAPP if whatsapp else None)


def _dias_texto(fechas):
    from .forms import DIAS_SEMANA, MESES_ES
    return ", ".join(f"{DIAS_SEMANA[f.weekday()]} {f.day} de {MESES_ES[f.month - 1]}" for f in fechas) or "—"


def _crear_aviso(presbiterio, tipo, fila, extras, request, asamblea=None, evento=None):
    conf = configuracion(presbiterio)
    canal = _canal_aviso(conf)
    if canal is None:
        return None
    asunto, texto = textos_aviso(conf, tipo)
    for clave, valor in extras.items():          # {dias} y {horario} se dejan escritos en el mensaje
        asunto, texto = asunto.replace("{" + clave + "}", valor), texto.replace("{" + clave + "}", valor)
    mensaje = crear(presbiterio, None, {
        "canal": canal, "procedencia": tipo, "asamblea": asamblea, "evento": evento, "asunto": asunto, "cuerpo": texto,
        "descripcion": f"Aviso automático de inscripción · {fila['nombre']} {fila['apellido']}".strip()}, [fila])
    Mensaje.objects.filter(pk=mensaje.pk).update(automatico=True)
    mensaje.automatico = True
    try:
        despachar(mensaje, request)
    except Exception:                            # el aviso nunca impide la inscripción
        pass
    return mensaje


def aviso_inscripcion_evento(inscripcion, request=None):
    """Confirmación al inscrito: el correo sale ya; el WhatsApp queda en «WhatsApp por enviar»."""
    evento = inscripcion.evento
    miembro = inscripcion.miembro
    fila = {"nombre": inscripcion.nombre, "apellido": inscripcion.apellido, "miembro": miembro, "inscripcion": inscripcion,
            "correo": inscripcion.correo or (_correo_de_miembro(miembro) if miembro else ""),
            "celular": inscripcion.celular or (miembro.celular if miembro else "")}
    horarios = []
    for d in evento.dias.all():
        hora = f" {d.hora_inicio:%H:%M}" + (f"–{d.hora_fin:%H:%M}" if d.hora_fin else "") if d.hora_inicio else ""
        horarios.append(f"{_dias_texto([d.fecha])}{hora}")
    return _crear_aviso(evento.general.organizacion, Mensaje.EVENTO, fila,
                        {"horario": "; ".join(horarios) or "—", "dias": _dias_texto([d.fecha for d in evento.dias.all()])},
                        request, evento=evento)


def aviso_inscripcion_asamblea(inscripcion, request=None):
    import datetime as _dt
    asistente = inscripcion.asistente
    m = asistente.id_miembro
    fila = {"nombre": m.nombre, "apellido": m.apellido, "miembro": m, "inscripcion": None,
            "correo": _correo_de_miembro(m), "celular": m.celular or ""}
    fechas = sorted(_dt.date.fromisoformat(f) for f in inscripcion.dias)
    return _crear_aviso(asistente.id_asamblea.organizacion, Mensaje.ASAMBLEA, fila, {"dias": _dias_texto(fechas), "horario": ""},
                        request, asamblea=asistente.id_asamblea)


def avisar_seguro(funcion, objeto, request=None):
    """Llama al aviso sin dejar que un error lo propague a la inscripción."""
    try:
        return funcion(objeto, request)
    except Exception:
        import logging
        logging.getLogger(__name__).exception("No se pudo crear el aviso de inscripción")
        return None


def whatsapp_pendientes(request, presbiterio):
    """Destinatarios de WhatsApp por enviar en los mensajes que el usuario puede ver (ya enviados, no programados)."""
    return (MensajeDestinatario.objects
            .filter(mensaje__in=historial(request, presbiterio).filter(estado=Mensaje.ENVIADO),
                    estado_whatsapp__in=[MensajeDestinatario.PENDIENTE, MensajeDestinatario.ABIERTO])
            .select_related("mensaje__evento", "mensaje__asamblea", "mensaje__organizacion")
            .order_by("-mensaje__creado", "id"))
