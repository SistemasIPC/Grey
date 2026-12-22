"""Vistas de mensajes por correo y WhatsApp (reglas en mensajes.py)."""
import datetime
import json

from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.db.models import Count, Q
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from . import buscadores as reglas_buscar
from . import mensajes as reglas
from .models import Estado_miembro, Mensaje, MensajeDestinatario, Tipo_miembro
from .utils import paginar
from .views_eventos import _org, protegido

D = MensajeDestinatario


def _permitidas(request, presbiterio):
    procedencias = reglas.procedencias_permitidas(request, presbiterio)
    if not procedencias:
        raise PermissionDenied("Para enviar mensajes necesita el módulo «Mensajes» o ser secretario o moderador "
                               "de un órgano que organiza eventos.")
    return procedencias


def _mensaje(request, pk):
    presbiterio = _org(request)
    mensaje = get_object_or_404(Mensaje.objects.select_related("asamblea", "evento", "creado_por", "organizacion"),
                                pk=pk, organizacion=presbiterio)
    if not reglas.puede_ver(request, mensaje):
        raise PermissionDenied("Solo ve los mensajes que usted envió.")
    return mensaje


def _filtros(datos):
    """Filtros de destinatarios de un GET o POST."""
    return {k: datos.get(k, "") for k in ("asamblea", "alcance", "evento", "organo", "tipo", "estado")}


def _encuesta_de(request, presbiterio, valor):
    """Encuesta a la que invita el mensaje (si quien envía la gestiona)."""
    from . import encuestas as reglas_encuestas
    from .models import Encuesta
    if not str(valor or "").isdigit():
        return None
    e = Encuesta.objects.filter(pk=valor, organizacion=presbiterio).select_related("asamblea", "evento", "organo").first()
    return e if e and reglas_encuestas.puede_gestionar(request, e) else None


def _asambleas(presbiterio, encuesta=None):
    """Las programadas o abiertas; si se invita a una encuesta de asamblea, también esa (aunque ya haya pasado)."""
    asambleas = reglas.asambleas_disponibles(presbiterio)
    if encuesta and encuesta.asamblea_id and encuesta.asamblea not in asambleas:
        asambleas = [encuesta.asamblea] + list(asambleas)
    return asambleas


def _descripcion(procedencia, filtros, filas, seleccion, presbiterio, request):
    if procedencia == Mensaje.ASAMBLEA:
        a = next((x for x in reglas.asambleas_disponibles(presbiterio) if str(x.id) == str(filtros["asamblea"])), None)
        base = f"Asamblea N.º {a.numero}" if a else "Asamblea"
        base += " · sesión activa" if filtros["alcance"] == reglas.ALCANCE_SESION else " · asistentes"
    elif procedencia == Mensaje.EVENTO:
        e = reglas.eventos_disponibles(request, presbiterio).filter(pk=filtros["evento"]).first() \
            if str(filtros["evento"]).isdigit() else None
        base = f"Evento {e.codigo} · inscritos" if e else "Evento"
    elif procedencia == Mensaje.ORGANO:
        o = reglas.organos_disponibles(request, presbiterio).filter(pk=filtros["organo"]).first() \
            if str(filtros["organo"]).isdigit() else None
        base = f"Órgano {o.descripcion}" if o else "Órgano"
    else:
        tipo = Tipo_miembro.objects.filter(pk=filtros["tipo"]).first() if str(filtros["tipo"]).isdigit() else None
        estado = Estado_miembro.objects.filter(pk=filtros["estado"]).first() if str(filtros["estado"]).isdigit() else None
        base = f"Miembros · {tipo or 'todos los tipos'} · {estado or 'todos los estados'}"
    return f"{base} · {'seleccionados' if seleccion == reglas.SELECCION_ALGUNOS else 'todos'} ({len(filas)})"


@protegido
def mensaje_destinatarios(request):
    """JSON: candidatos según procedencia y filtros (para marcar a quién enviar)."""
    presbiterio = _org(request)
    procedencia = request.GET.get("procedencia")
    if procedencia not in _permitidas(request, presbiterio):
        return JsonResponse({"candidatos": [], "aviso": "Procedencia no permitida."}, status=403)
    filtros = _filtros(request.GET)
    aviso = ""
    if procedencia == Mensaje.ASAMBLEA and filtros["alcance"] == reglas.ALCANCE_SESION and filtros["asamblea"]:
        a = next((x for x in reglas.asambleas_disponibles(presbiterio) if str(x.id) == filtros["asamblea"]), None)
        if a and not reglas.sesion_activa(a):
            aviso = "La asamblea no tiene una sesión activa en este momento."
    encuesta = _encuesta_de(request, presbiterio, request.GET.get("encuesta"))
    filas = reglas.candidatos(procedencia, presbiterio, filtros, request, asambleas=_asambleas(presbiterio, encuesta))
    return JsonResponse({"aviso": aviso, "candidatos": [{
        "clave": f["clave"], "nombre": f"{f['nombre']} {f['apellido']}".strip(), "detalle": f["detalle"],
        "correo": bool(f["correo"]), "celular": bool(reglas.celular_whatsapp(f["celular"], "57"))} for f in filas]})


@protegido
def mensaje_nuevo(request):
    presbiterio = _org(request)
    procedencias = _permitidas(request, presbiterio)
    datos = request.POST if request.method == "POST" else request.GET
    encuesta = _encuesta_de(request, presbiterio, datos.get("encuesta"))
    asambleas = _asambleas(presbiterio, encuesta) if Mensaje.ASAMBLEA in procedencias else []
    eventos = reglas.eventos_disponibles(request, presbiterio)
    organos = reglas.organos_disponibles(request, presbiterio) if Mensaje.ORGANO in procedencias else []
    inicial = {"canal": Mensaje.CORREO, "procedencia": procedencias[0], "alcance": reglas.ALCANCE_TODOS,
               "seleccion": reglas.SELECCION_TODOS, "cuando": "ahora"}
    base = None
    if request.GET.get("reutilizar", "").isdigit():
        base = Mensaje.objects.filter(pk=request.GET["reutilizar"], organizacion=presbiterio).first()
        if base and reglas.puede_ver(request, base) and base.procedencia in procedencias:
            inicial.update(canal=base.canal, procedencia=base.procedencia, asunto=base.asunto, cuerpo=base.cuerpo,
                           asamblea=str(base.asamblea_id or ""), evento=str(base.evento_id or ""))
    if request.GET.get("evento", "").isdigit():
        inicial.update(procedencia=Mensaje.EVENTO, evento=request.GET["evento"])
    if encuesta and request.method == "GET":
        por_ambito = {"A": (Mensaje.ASAMBLEA, "asamblea", encuesta.asamblea_id), "E": (Mensaje.EVENTO, "evento", encuesta.evento_id),
                      "O": (Mensaje.ORGANO, "organo", encuesta.organo_id), "G": (Mensaje.GENERAL, None, None)}
        proc, campo, valor = por_ambito[encuesta.ambito]
        if proc in procedencias:
            inicial["procedencia"] = proc
            if campo:
                inicial[campo] = str(valor or "")
        inicial.update(asunto="Encuesta: {encuesta}", encuesta=str(encuesta.id), canal=Mensaje.AMBOS,
                       cuerpo="Hola {nombre}, te invitamos a responder la encuesta «{encuesta}».\n\n"
                              "Respóndela aquí: {enlace}\n\nGracias,\n{organizacion}")
    valores = {**inicial, **{k: v for k, v in datos.items() if k not in ("reutilizar", "csrfmiddlewaretoken")}}
    valores["claves"] = datos.getlist("claves") if hasattr(datos, "getlist") else []
    errores = {}

    if request.method == "POST":
        canal, procedencia = valores.get("canal"), valores.get("procedencia")
        cuerpo, asunto = (valores.get("cuerpo") or "").strip(), (valores.get("asunto") or "").strip()
        filtros, seleccion = _filtros(request.POST), valores.get("seleccion")
        if canal not in dict(Mensaje.CANALES):
            errores["canal"] = "Elija por dónde enviar."
        if procedencia not in procedencias:
            errores["procedencia"] = "Elija la procedencia."
        elif procedencia == Mensaje.ASAMBLEA and not any(str(a.id) == filtros["asamblea"] for a in asambleas):
            errores["asamblea"] = "Elija una asamblea programada o abierta."
        elif procedencia == Mensaje.EVENTO and not eventos.filter(pk=filtros["evento"] or 0).exists():
            errores["evento"] = "Elija un evento activo de su órgano."
        elif procedencia == Mensaje.ORGANO and not organos.filter(pk=filtros["organo"] or 0).exists():
            errores["organo"] = "Elija el órgano."
        if not cuerpo:
            errores["cuerpo"] = "Escriba el mensaje."
        if canal in (Mensaje.CORREO, Mensaje.AMBOS) and not asunto:
            errores["asunto"] = "El correo necesita un asunto."
        programado = None
        if valores.get("cuando") == "programar":
            try:
                programado = timezone.make_aware(datetime.datetime.fromisoformat(valores.get("programado_para", "")))
                if programado <= timezone.now():
                    errores["programado_para"] = "La fecha y hora deben ser futuras."
            except ValueError:
                errores["programado_para"] = "Indique la fecha y hora del envío."
        filas = []
        if not errores:
            filas = reglas.seleccionados(reglas.candidatos(procedencia, presbiterio, filtros, request, asambleas=asambleas),
                                         seleccion, valores["claves"])
            if not filas:
                errores["claves"] = ("Marque al menos una persona." if seleccion == reglas.SELECCION_ALGUNOS
                                     else "No hay destinatarios con esos criterios.")
        if not errores:
            evento = eventos.filter(pk=filtros["evento"]).first() if procedencia == Mensaje.EVENTO else None
            asamblea = next((a for a in asambleas if str(a.id) == filtros["asamblea"]), None) \
                if procedencia == Mensaje.ASAMBLEA else None
            organo = organos.filter(pk=filtros["organo"]).first() if procedencia == Mensaje.ORGANO else None
            muchos = canal != Mensaje.WHATSAPP and not programado and len(filas) > reglas.MAX_CORREOS_INMEDIATOS
            mensaje = reglas.crear(presbiterio, request.user, {
                "canal": canal, "procedencia": procedencia, "asamblea": asamblea, "evento": evento, "organo": organo,
                "encuesta": encuesta, "asunto": asunto,
                "cuerpo": cuerpo, "descripcion": _descripcion(procedencia, filtros, filas, seleccion, presbiterio, request)},
                filas, programado_para=programado or (timezone.now() if muchos else None))
            if programado:
                messages.success(request, f"Mensaje programado para el {timezone.localtime(programado):%d/%m/%Y %H:%M} "
                                          f"({len(filas)} destinatario(s)).")
            elif muchos:
                messages.info(request, f"Son {len(filas)} destinatarios: los correos se enviarán en unos minutos "
                                       "(los envía la tarea programada).")
            else:
                enviados, fallidos = reglas.despachar(mensaje, request)
                if mensaje.usa_correo:
                    sin_correo = mensaje.destinatarios.filter(estado_correo=D.SIN_DATO).count()
                    if not enviados and not fallidos:
                        messages.warning(request, "No se envió ningún correo: los destinatarios no tienen correo registrado.")
                    else:
                        texto = f"Correos enviados: {enviados}."
                        if fallidos:
                            texto += f" Fallaron {fallidos}: revise el detalle."
                        if sin_correo:
                            texto += f" {sin_correo} sin correo registrado."
                        (messages.warning if fallidos else messages.success)(request, texto)
            if mensaje.usa_whatsapp and mensaje.estado == Mensaje.ENVIADO:
                return redirect("mensaje_whatsapp", pk=mensaje.pk)
            return redirect("mensaje_detalle", pk=mensaje.pk)

    return render(request, "presbiterio/mensajes/nuevo.html", {
        "v": valores, "errores": errores, "procedencias": [(c, t) for c, t in Mensaje.PROCEDENCIAS if c in procedencias],
        "canales": Mensaje.CANALES, "asambleas": asambleas, "eventos": eventos, "organos": organos, "encuesta": encuesta,
        "tipos": Tipo_miembro.objects.order_by("descripcion"), "estados": Estado_miembro.objects.order_by("descripcion"),
        "variables": reglas.VARIABLES, "conf": reglas.configuracion(presbiterio), "presbiterio": presbiterio,
        "ahora_min": timezone.localtime().strftime("%Y-%m-%dT%H:%M"),
        "claves_json": json.dumps([c for c in valores["claves"] if c.isalnum()])})


@protegido
def mensajes_historial(request):
    presbiterio = _org(request)
    if not reglas.procedencias_permitidas(request, presbiterio) and not reglas.ve_todo_el_historial(request):
        _permitidas(request, presbiterio)
    f = request.GET
    qs = (reglas.historial(request, presbiterio).select_related("asamblea", "evento", "creado_por")
          .annotate(n_dest=Count("destinatarios"),
                    n_correo=Count("destinatarios", filter=Q(destinatarios__estado_correo=D.ENVIADO)),
                    n_fallo=Count("destinatarios", filter=Q(destinatarios__estado_correo=D.FALLIDO)),
                    n_wa=Count("destinatarios", filter=Q(destinatarios__estado_whatsapp=D.ENVIADO)),
                    n_wa_pend=Count("destinatarios", filter=Q(destinatarios__estado_whatsapp__in=[D.PENDIENTE, D.ABIERTO]))))
    if f.get("canal") in dict(Mensaje.CANALES):
        qs = qs.filter(canal=f["canal"])
    if f.get("procedencia") in dict(Mensaje.PROCEDENCIAS):
        qs = qs.filter(procedencia=f["procedencia"])
    if f.get("estado") in dict(Mensaje.ESTADOS):
        qs = qs.filter(estado=f["estado"])
    if f.get("origen") in ("auto", "manual"):
        qs = qs.filter(automatico=f["origen"] == "auto")
    if desde := reglas_buscar._fecha(f, "desde"):
        qs = qs.filter(creado__date__gte=desde)
    if hasta := reglas_buscar._fecha(f, "hasta"):
        qs = qs.filter(creado__date__lte=hasta)
    for palabra in (f.get("q") or "").split():
        qs = qs.filter(Q(asunto__icontains=palabra) | Q(cuerpo__icontains=palabra)
                       | Q(destinatarios__nombre__icontains=palabra) | Q(destinatarios__apellido__icontains=palabra))
    return render(request, "presbiterio/mensajes/historial.html", {
        "pagina": paginar(request, qs.distinct()), "f": f, "canales": Mensaje.CANALES, "procedencias": Mensaje.PROCEDENCIAS,
        "estados": Mensaje.ESTADOS, "todo": reglas.ve_todo_el_historial(request),
        "puede_enviar": bool(reglas.procedencias_permitidas(request, presbiterio))})


@protegido
def mensaje_detalle(request, pk):
    mensaje = _mensaje(request, pk)
    if request.method == "POST":
        accion = request.POST.get("accion")
        if accion == "reenviar":
            enviados, fallidos = reglas.enviar_correos(mensaje, request, solo_fallidos=True)
            (messages.warning if fallidos else messages.success)(
                request, f"Reenvío: {enviados} enviado(s){f', {fallidos} volvieron a fallar' if fallidos else ''}.")
        elif accion == "cancelar" and mensaje.estado == Mensaje.PROGRAMADO:
            mensaje.estado = Mensaje.CANCELADO
            mensaje.save(update_fields=["estado"])
            messages.success(request, "Envío programado cancelado.")
        elif accion == "enviar_ahora" and mensaje.estado in (Mensaje.PROGRAMADO, Mensaje.CANCELADO):
            enviados, fallidos = reglas.despachar(mensaje, request)
            messages.success(request, f"Mensaje enviado. Correos: {enviados}{f' · fallaron {fallidos}' if fallidos else ''}.")
        elif accion == "eliminar":
            mensaje.delete()
            messages.success(request, "Mensaje eliminado del historial.")
            return redirect("mensajes_historial")
        return redirect("mensaje_detalle", pk=pk)
    dest = mensaje.destinatarios.all()
    filtro = request.GET.get("ver")
    if filtro == "fallidos":
        dest = dest.filter(estado_correo=D.FALLIDO)
    elif filtro == "sin_dato":
        dest = dest.filter(Q(estado_correo=D.SIN_DATO) | Q(estado_whatsapp=D.SIN_DATO))
    elif filtro == "wa_pendientes":
        dest = dest.filter(estado_whatsapp__in=[D.PENDIENTE, D.ABIERTO])
    comunes = reglas.contexto_variables(mensaje, request)
    primero = mensaje.destinatarios.first()
    return render(request, "presbiterio/mensajes/detalle.html", {
        "m": mensaje, "t": reglas.totales(mensaje), "pagina": paginar(request, dest), "ver": filtro,
        "vista_cuerpo": reglas.personalizar(mensaje.cuerpo, primero, comunes) if primero else mensaje.cuerpo,
        "vista_asunto": reglas.personalizar(mensaje.asunto, primero, comunes) if primero else mensaje.asunto,
        "primero": primero})


@protegido
def mensaje_whatsapp(request, pk):
    mensaje = _mensaje(request, pk)
    if not mensaje.usa_whatsapp:
        return redirect("mensaje_detalle", pk=pk)
    comunes = reglas.contexto_variables(mensaje, request)
    ind = reglas.indicativo(mensaje.organizacion)
    dest = mensaje.destinatarios.exclude(estado_whatsapp=D.NO_APLICA)
    if request.GET.get("ver") != "todos":
        dest = dest.exclude(estado_whatsapp=D.ENVIADO)
    filas = [{"d": d, "enlace": reglas.enlace_whatsapp(d, mensaje, comunes, ind)} for d in dest]
    return render(request, "presbiterio/mensajes/whatsapp.html", {
        "m": mensaje, "filas": filas, "t": reglas.totales(mensaje), "ver": request.GET.get("ver"),
        "programado": mensaje.estado == Mensaje.PROGRAMADO})


@protegido
@require_POST
def mensaje_whatsapp_marcar(request, pk):
    mensaje = _mensaje(request, pk)
    try:
        datos = json.loads(request.body or "{}")
    except ValueError:
        datos = {}
    destinatario = mensaje.destinatarios.filter(pk=datos.get("destinatario")).first()
    estado = {"abierto": D.ABIERTO, "enviado": D.ENVIADO, "pendiente": D.PENDIENTE}.get(datos.get("estado"))
    if not destinatario or not estado:
        return JsonResponse({"status": "error", "message": "Datos incompletos."}, status=400)
    if estado == D.PENDIENTE:
        if destinatario.estado_whatsapp in (D.ABIERTO, D.ENVIADO):
            destinatario.estado_whatsapp, destinatario.whatsapp_en = D.PENDIENTE, None
            destinatario.save(update_fields=["estado_whatsapp", "whatsapp_en"])
    else:
        reglas.marcar_whatsapp(destinatario, estado)
    t = reglas.totales(mensaje)["whatsapp"]
    return JsonResponse({"status": "ok", "codigo": destinatario.estado_whatsapp,
                         "estado": destinatario.get_estado_whatsapp_display(), "totales": t})


@protegido
def mensajes_whatsapp_pendientes(request):
    """Todos los WhatsApp por enviar (incluidos los avisos automáticos de inscripción) en una sola lista."""
    presbiterio = _org(request)
    if not reglas.procedencias_permitidas(request, presbiterio) and not reglas.ve_todo_el_historial(request):
        _permitidas(request, presbiterio)
    pendientes = reglas.whatsapp_pendientes(request, presbiterio)
    f = request.GET
    if f.get("tipo") == "auto":
        pendientes = pendientes.filter(mensaje__automatico=True)
    elif f.get("tipo") == "manual":
        pendientes = pendientes.filter(mensaje__automatico=False)
    pagina = paginar(request, pendientes)
    ind, comunes = reglas.indicativo(presbiterio), {}
    filas = []
    for d in pagina:
        if d.mensaje_id not in comunes:
            comunes[d.mensaje_id] = reglas.contexto_variables(d.mensaje, request)
        filas.append({"d": d, "m": d.mensaje, "enlace": reglas.enlace_whatsapp(d, d.mensaje, comunes[d.mensaje_id], ind)})
    return render(request, "presbiterio/mensajes/whatsapp_pendientes.html", {
        "pagina": pagina, "filas": filas, "f": f, "total": reglas.whatsapp_pendientes(request, presbiterio).count()})
