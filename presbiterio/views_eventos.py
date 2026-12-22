"""Vistas de eventos (reglas en eventos.py)."""
import json
import os

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Count, Prefetch, Q
from django.http import Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from . import buscadores as reglas_buscar
from . import eventos as reglas
from .forms import (EventoForm, EventoGeneralForm, IdentificacionEventoForm, ParticularEventoForm, TipoEventoForm,
                    fecha_larga)
from .models import (AsistenciaEvento, DiaEvento, Evento, EventoGeneral, InscripcionEvento, Miembro, Organo,
                     TipoEvento)
from .utils import paginar
from .views import _banner, _presbiterio_en_sesion

LOGIN = "/presbiterio/login/"


def protegido(vista):
    """login_required + una negativa de permiso se muestra como la página «sin acceso» (o JSON en las llamadas fetch)."""
    from functools import wraps

    @login_required(login_url=LOGIN)
    @wraps(vista)
    def envoltura(request, *args, **kwargs):
        try:
            return vista(request, *args, **kwargs)
        except PermissionDenied as error:
            mensaje = str(error) or "No tiene acceso a esta opción."
            if request.headers.get("Sec-Fetch-Mode") not in (None, "navigate") or request.content_type == "application/json":
                return JsonResponse({"status": "error", "message": mensaje}, status=403)
            return render(request, "presbiterio/accesos/sin_acceso.html", {"modulo": "Eventos", "mensaje": mensaje},
                          status=403)
    return envoltura


def _org(request):
    presbiterio = _presbiterio_en_sesion(request)
    if not presbiterio or not reglas_buscar.puede_consultar(request.user, presbiterio.id):
        raise PermissionDenied("Su usuario no está asociado a esta organización.")
    return presbiterio


def _evento(request, pk, gestionar=True):
    presbiterio = _org(request)
    evento = get_object_or_404(Evento.objects.select_related("general__organo", "general__tipo", "general__organizacion"),
                               pk=pk, general__organizacion=presbiterio)
    if gestionar and not reglas.puede_gestionar(request, evento):
        raise PermissionDenied("Solo el secretario o el moderador del órgano organizador gestiona este evento.")
    return evento


def _guardar_imagen(evento, form):
    """Reemplaza la imagen (borra el archivo anterior) o la quita."""
    nueva = form.cleaned_data.get("imagen")
    anterior = Evento.objects.filter(pk=evento.pk).values_list("imagen", flat=True).first() if evento.pk else None
    if form.cleaned_data.get("quitar_imagen") and not hasattr(nueva, "content_type"):
        evento.imagen = None
    elif hasattr(nueva, "content_type"):
        evento.imagen = None
        if anterior:
            evento.imagen.storage.delete(anterior)
            anterior = None
        evento.save()
        evento.imagen.save(nueva.name, nueva, save=False)
    if anterior and (not evento.imagen or evento.imagen.name != anterior):
        evento.imagen.storage.delete(anterior)


# =========================================================
#  CONFIGURACIÓN GENERAL (módulo «eventos_config»)
# =========================================================
@protegido
def eventos_config(request):
    presbiterio = _org(request)
    form_tipo = TipoEventoForm(request.POST if request.POST.get("accion") == "tipo" else None, organizacion=presbiterio)
    if request.method == "POST":
        accion = request.POST.get("accion")
        if accion == "tipo" and form_tipo.is_valid():
            tipo = form_tipo.save(commit=False)
            tipo.organizacion = presbiterio
            tipo.save()
            messages.success(request, f"Tipo de evento «{tipo}» creado.")
            return redirect("eventos_config")
        if accion in ("tipo_activar", "tipo_desactivar", "tipo_eliminar"):
            tipo = get_object_or_404(TipoEvento, pk=request.POST.get("tipo"), organizacion=presbiterio)
            if accion == "tipo_eliminar":
                if tipo.eventos_generales.exists():
                    messages.error(request, f"«{tipo}» tiene eventos generales: desactívelo en lugar de eliminarlo.")
                else:
                    tipo.delete()
                    messages.success(request, f"Tipo de evento «{tipo}» eliminado.")
            else:
                tipo.activo = accion == "tipo_activar"
                tipo.save(update_fields=["activo"])
            return redirect("eventos_config")
    generales = (EventoGeneral.objects.filter(organizacion=presbiterio)
                 .select_related("tipo", "organo").prefetch_related("eventos", "tipos_miembro", "condiciones"))
    filas = [{"general": g, **reglas.avance(g)} for g in generales]
    tipos = TipoEvento.objects.filter(organizacion=presbiterio).annotate(n=Count("eventos_generales"))
    return render(request, "presbiterio/eventos/config.html", {
        "filas": filas, "tipos": tipos, "form_tipo": form_tipo, "presbiterio": presbiterio})


def _form_general(request, presbiterio, general=None):
    form = EventoGeneralForm(request.POST or None, instance=general, organizacion=presbiterio)
    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            g = form.save(commit=False)
            g.organizacion = presbiterio
            g.save()
            form.save_m2m()
            if g.publico:
                g.tipos_miembro.clear()
            reglas.sincronizar_condiciones(form.cleaned_data["condiciones_texto"], general=g)
        messages.success(request, f"Evento general «{g.nombre}» guardado con el código {g.codigo}.")
        return redirect("eventos_config")
    if not TipoEvento.objects.filter(organizacion=presbiterio, activo=True).exists():
        messages.info(request, "Primero cree al menos un tipo de evento en la configuración de eventos.")
    return render(request, "presbiterio/eventos/general_form.html", {"form": form, "general": general})


@protegido
def evento_general_crear(request):
    return _form_general(request, _org(request))


@protegido
def evento_general_editar(request, pk):
    presbiterio = _org(request)
    return _form_general(request, presbiterio, get_object_or_404(EventoGeneral, pk=pk, organizacion=presbiterio))


@protegido
@require_POST
def evento_general_eliminar(request, pk):
    presbiterio = _org(request)
    general = get_object_or_404(EventoGeneral, pk=pk, organizacion=presbiterio)
    if general.eventos.exists():
        messages.error(request, f"«{general}» ya tiene eventos: desactívelo en lugar de eliminarlo.")
    else:
        general.delete()
        messages.success(request, f"Evento general «{general}» eliminado.")
    return redirect("eventos_config")


# =========================================================
#  EVENTOS DEL ÓRGANO (secretario/moderador o módulo «eventos»)
# =========================================================
def _generales_disponibles(request, presbiterio):
    organos = reglas.organos_gestionables(request, presbiterio)
    return (EventoGeneral.objects.filter(organizacion=presbiterio, organo__in=organos, activo=True)
            .filter(Q(fecha_fin__isnull=True) | Q(fecha_fin__gte=reglas.hoy()))
            .select_related("tipo", "organo").order_by("codigo"))


@protegido
def eventos_lista(request):
    presbiterio = _org(request)
    organos = reglas.organos_gestionables(request, presbiterio)
    if not reglas.gestiona_todos(request) and not organos.exists():
        raise PermissionDenied("Solo el secretario o el moderador de un órgano gestiona sus eventos.")
    qs = (Evento.objects.filter(general__organizacion=presbiterio, general__organo__in=organos)
          .select_related("general__tipo", "general__organo")
          .annotate(n_inscritos=Count("inscripciones", filter=Q(inscripciones__cancelada=False))))
    f = request.GET
    if f.get("organo", "").isdigit():
        qs = qs.filter(general__organo_id=f["organo"])
    if f.get("general", "").isdigit():
        qs = qs.filter(general_id=f["general"])
    if f.get("estado"):
        qs = qs.filter(reglas.filtro_estado(f["estado"]))
    for palabra in (f.get("q") or "").split():
        qs = qs.filter(Q(nombre__icontains=palabra) | Q(general__nombre__icontains=palabra) | Q(codigo__icontains=palabra)
                       | Q(general__codigo__icontains=palabra) | Q(lugar__icontains=palabra))
    pagina = paginar(request, qs)
    for e in pagina:
        e.estado = reglas.estado(e)
        e.estado_display = dict(reglas.ESTADOS)[e.estado]
    return render(request, "presbiterio/eventos/lista.html", {
        "pagina": pagina, "f": f, "organos": organos, "estados": reglas.ESTADOS,
        "generales": EventoGeneral.objects.filter(organizacion=presbiterio, organo__in=organos).order_by("codigo"),
        "puede_crear": _generales_disponibles(request, presbiterio).exists()})


def _form_evento(request, presbiterio, evento=None):
    generales = _generales_disponibles(request, presbiterio)
    if evento:
        generales = EventoGeneral.objects.filter(pk=evento.general_id)
    inicial = {"general": request.GET.get("general")} if not evento else {}
    form = EventoForm(request.POST or None, request.FILES or None, instance=evento, generales=generales, initial=inicial)
    if request.method == "POST" and request.POST.get("accion") != "elegir" and form.is_valid():
        try:
            with transaction.atomic():
                e = form.save(commit=False)
                e.nombre = form.cleaned_data["nombre"]
                if not e.pk:
                    e.creado_por = request.user
                    imagen = e.imagen
                    e.imagen = None
                    e.save()
                    e.imagen = imagen
                _guardar_imagen(e, form)
                e.save()
                e.condiciones.set(form.cleaned_data["condiciones"])
                reglas.sincronizar_condiciones(form.cleaned_data["condiciones_propias_texto"], evento=e)
                reglas.sincronizar_dias(e, form.cleaned_data.get("hora_inicio"), form.cleaned_data.get("hora_fin"))
                if form.cleaned_data.get("hora_inicio") or form.cleaned_data.get("hora_fin"):
                    if evento is None or "hora_inicio" in form.changed_data or "hora_fin" in form.changed_data:
                        e.dias.update(hora_inicio=form.cleaned_data.get("hora_inicio"), hora_fin=form.cleaned_data.get("hora_fin"))
        except ValidationError as error:
            form.add_error(None, error.messages)
        else:
            messages.success(request, f"Evento {e.codigo} «{e}» guardado. Ajuste el horario de cada día si es distinto.")
            return redirect("evento_detalle", pk=e.pk)
    return render(request, "presbiterio/eventos/evento_form.html", {"form": form, "evento": evento,
                                                                     "general": form.general_elegido})


@protegido
def evento_crear(request):
    presbiterio = _org(request)
    if not _generales_disponibles(request, presbiterio).exists():
        messages.error(request, "No hay eventos generales vigentes para sus órganos.")
        return redirect("eventos_lista")
    return _form_evento(request, presbiterio)


@protegido
def evento_editar(request, pk):
    evento = _evento(request, pk)
    return _form_evento(request, evento.general.organizacion, evento)


@protegido
def evento_detalle(request, pk):
    evento = _evento(request, pk)
    if request.method == "POST":
        accion = request.POST.get("accion")
        if accion == "horario":
            errores = 0
            for dia in evento.dias.all():
                ini, fin = request.POST.get(f"ini_{dia.id}") or None, request.POST.get(f"fin_{dia.id}") or None
                if ini and fin and fin <= ini:
                    errores += 1
                    continue
                dia.hora_inicio, dia.hora_fin = ini, fin
                dia.save(update_fields=["hora_inicio", "hora_fin"])
            if errores:
                messages.error(request, f"{errores} día(s) no se guardaron: la hora de fin debe ser posterior a la de inicio.")
            else:
                messages.success(request, "Horario guardado.")
        elif accion in ("cancelar", "reactivar"):
            if accion == "reactivar":
                try:
                    evento.cancelado = False
                    reglas.validar_evento(evento, evento.general)
                except ValidationError as error:
                    evento.cancelado = True
                    messages.error(request, " ".join(error.messages))
                    return redirect("evento_detalle", pk=pk)
            evento.cancelado = accion == "cancelar"
            evento.save(update_fields=["cancelado"])
            messages.success(request, "Evento cancelado." if evento.cancelado else "Evento reactivado.")
        elif accion in ("abrir", "cerrar"):
            evento.inscripcion_abierta = accion == "abrir"
            evento.save(update_fields=["inscripcion_abierta"])
        elif accion in ("activar", "desactivar"):
            evento.activo = accion == "activar"
            evento.save(update_fields=["activo"])
            messages.success(request, "Evento activado." if evento.activo else
                             "Evento desactivado: no recibe inscripciones ni aparece para mensajes ni encuestas.")
        return redirect("evento_detalle", pk=pk)
    enlace = request.build_absolute_uri(reverse("evento_inscripcion_token", args=[evento.token]))
    return render(request, "presbiterio/eventos/detalle.html", {
        "evento": evento, "estado": reglas.estado_display(evento), "enlace": enlace,
        "condiciones": reglas.condiciones_de(evento), "dias": evento.dias.all(), "resumen": reglas.resumen(evento),
        "motivo_cierre": reglas.motivo_cierre(evento)})


@protegido
@require_POST
def evento_eliminar(request, pk):
    evento = _evento(request, pk)
    if evento.inscripciones.exists():
        messages.error(request, "El evento tiene inscritos: cancélelo en lugar de eliminarlo.")
        return redirect("evento_detalle", pk=pk)
    if evento.imagen:
        evento.imagen.delete(save=False)
    evento.delete()
    messages.success(request, f"Evento «{evento}» eliminado.")
    return redirect("eventos_lista")


# ---------- Dashboard ----------
@protegido
def evento_dashboard(request, pk):
    evento = _evento(request, pk)
    if request.method == "POST" and request.POST.get("accion") == "cancelar_inscripcion":
        inscripcion = get_object_or_404(InscripcionEvento, pk=request.POST.get("inscripcion"), evento=evento)
        if inscripcion.asistencias.exists():
            messages.error(request, f"{inscripcion} ya tiene asistencias registradas: no se puede cancelar su inscripción.")
        else:
            inscripcion.cancelada = True
            inscripcion.save(update_fields=["cancelada"])
            messages.success(request, f"Inscripción de {inscripcion} cancelada.")
        return redirect("evento_dashboard", pk=pk)
    datos = reglas.resumen(evento)
    filas = datos["filas"]
    texto = request.GET.get("q", "")
    if texto:
        ids = {f["inscripcion"].id for f in reglas.inscritos_con_dias(evento, texto)}
        filas = [f for f in filas if f["inscripcion"].id in ids]
    return render(request, "presbiterio/eventos/dashboard.html", {
        "evento": evento, "r": datos, "pagina": paginar(request, filas), "q": texto,
        "estado": reglas.estado_display(evento)})


# ---------- Panel de check-in ----------
def _dia(evento, valor):
    if valor and str(valor).isdigit():
        dia = evento.dias.filter(pk=valor).first()
        if dia:
            return dia
    return reglas.dia_sugerido(evento)


@protegido
def evento_panel(request, pk):
    evento = _evento(request, pk)
    dia = _dia(evento, request.GET.get("dia"))
    return render(request, "presbiterio/eventos/panel.html", {
        "evento": evento, "dias": evento.dias.all(), "dia": dia, "vivo": reglas.estado_en_vivo(evento, dia),
        "form_particular": ParticularEventoForm(), "es_hoy": dia and dia.fecha == reglas.hoy()})


@protegido
def evento_panel_buscar(request, pk):
    evento = _evento(request, pk)
    dia = _dia(evento, request.GET.get("dia"))
    texto = (request.GET.get("q") or "").strip()
    filas = reglas.inscritos_con_dias(evento, texto)[:40] if texto or request.GET.get("todos") else []
    return JsonResponse({"resultados": [{
        "id": f["inscripcion"].id, "nombre": f["inscripcion"].nombre_completo,
        "identificacion": f["inscripcion"].identificacion,
        "tipo": "Particular" if f["inscripcion"].es_particular else (f["inscripcion"].miembro.id_tipo.descripcion
                                                                       if f["inscripcion"].miembro.id_tipo_id else "Miembro"),
        "presente": bool(dia and dia.id in f["dias"]), "asistidos": f["asistidos"]} for f in filas],
        "vivo": reglas.estado_en_vivo(evento, dia)})


def _json(request):
    try:
        return json.loads(request.body or "{}")
    except ValueError:
        return {}


@protegido
@require_POST
def evento_checkin(request, pk):
    evento = _evento(request, pk)
    datos = _json(request)
    dia = evento.dias.filter(pk=datos.get("dia")).first()
    inscripcion = evento.inscripciones.filter(pk=datos.get("inscripcion")).first()
    if not dia or not inscripcion:
        return JsonResponse({"status": "error", "message": "Datos incompletos."}, status=400)
    try:
        if datos.get("quitar"):
            reglas.quitar_asistencia(inscripcion, dia)
            mensaje = f"Se quitó la asistencia de {inscripcion}."
        else:
            _, creada = reglas.registrar_asistencia(inscripcion, dia, request.user)
            mensaje = f"✔ {inscripcion} registrado(a)." if creada else f"{inscripcion} ya tenía asistencia este día."
    except ValidationError as error:
        return JsonResponse({"status": "error", "message": " ".join(error.messages)}, status=400)
    return JsonResponse({"status": "ok", "message": mensaje, "vivo": reglas.estado_en_vivo(evento, dia)})


@protegido
@require_POST
def evento_inscribir_panel(request, pk):
    """Inscribe en el momento (y, si se pide, registra la asistencia del día)."""
    evento = _evento(request, pk)
    datos = _json(request)
    ident = reglas.normalizar_identificacion(datos.get("identificacion"))
    if not ident:
        return JsonResponse({"status": "error", "message": "Digite la identificación."}, status=400)
    miembro = reglas.buscar_miembro(evento, ident)
    existente = reglas.inscripcion_de(evento, ident)
    if not miembro and not (existente and not existente.cancelada):
        form = ParticularEventoForm(datos)
        if not evento.general.publico:
            return JsonResponse({"status": "error", "message": reglas.motivo_no_elegible(evento, None)}, status=400)
        if not form.is_valid():
            return JsonResponse({"status": "particular", "message": "No es miembro: complete sus datos para inscribirlo.",
                                 "errores": {k: v[0] for k, v in form.errors.items()}}, status=200 if not datos.get("nombre") else 400)
        datos_particular = form.cleaned_data
    else:
        datos_particular = None
    try:
        if existente and not existente.cancelada:
            inscripcion = existente
        else:
            inscripcion = reglas.inscribir(evento, ident, miembro=miembro, datos=datos_particular,
                                           origen=InscripcionEvento.PANEL, validar_cierre=False)
        dia = evento.dias.filter(pk=datos.get("dia")).first()
        if dia and datos.get("checkin"):
            reglas.registrar_asistencia(inscripcion, dia, request.user)
    except ValidationError as error:
        return JsonResponse({"status": "error", "message": " ".join(error.messages)}, status=400)
    return JsonResponse({"status": "ok", "message": f"✔ {inscripcion} inscrito(a)"
                         + (" y registrado(a) hoy." if datos.get("checkin") else "."),
                         "vivo": reglas.estado_en_vivo(evento, evento.dias.filter(pk=datos.get("dia")).first())})


# ---------- Pantalla ----------
@protegido
def evento_pantalla(request, pk):
    evento = _evento(request, pk)
    dia = _dia(evento, request.GET.get("dia"))
    return render(request, "presbiterio/eventos/pantalla.html", {
        "evento": evento, "dia": dia, "vivo": reglas.estado_en_vivo(evento, dia), "banner": _banner(evento.general.organizacion)})


@protegido
def evento_estado(request, pk):
    evento = _evento(request, pk)
    return JsonResponse(reglas.estado_en_vivo(evento, _dia(evento, request.GET.get("dia"))))


# =========================================================
#  INSCRIPCIÓN PÚBLICA POR ENLACE (token)
# =========================================================
def evento_inscripcion_token(request, token):
    evento = get_object_or_404(Evento.objects.select_related("general__organizacion", "general__tipo", "general__organo"),
                               token=token)
    org = evento.general.organizacion
    dias = list(evento.dias.all())
    ctx = {"evento": evento, "org": org, "banner": evento.imagen.url if evento.imagen else _banner(org),
           "dias": dias, "condiciones": reglas.condiciones_de(evento), "cupos": reglas.cupos_disponibles(evento)}
    clave, clave_ok = f"evento_ident_{evento.id}", f"evento_hecho_{evento.id}"
    plantilla = "presbiterio/eventos/publico_inscripcion.html"

    hecha = request.session.pop(clave_ok, None)
    if hecha and (inscripcion := InscripcionEvento.objects.filter(pk=hecha, evento=evento).first()):
        aviso = inscripcion.mensajes_recibidos.filter(mensaje__automatico=True).order_by("-id").first()
        return render(request, plantilla, {**ctx, "paso": "listo", "inscripcion": inscripcion,
                                           "correo_aviso": aviso.correo if aviso and aviso.estado_correo == "E" else ""})
    if motivo := reglas.motivo_cierre(evento):
        return render(request, plantilla, {**ctx, "paso": "cerrada", "motivo": motivo})

    accion = request.POST.get("accion") if request.method == "POST" else None
    if accion == "identificar":
        form = IdentificacionEventoForm(request.POST)
        if form.is_valid():
            request.session[clave] = reglas.normalizar_identificacion(form.cleaned_data["identificacion"])
        else:
            messages.error(request, "Digite su número de identificación.")
        return redirect("evento_inscripcion_token", token=token)
    if accion == "cambiar":
        request.session.pop(clave, None)
        return redirect("evento_inscripcion_token", token=token)

    ident = request.session.get(clave)
    if not ident:
        return render(request, plantilla, {**ctx, "paso": "identificar"})
    miembro = reglas.buscar_miembro(evento, ident)
    existente = reglas.inscripcion_de(evento, ident)
    if existente and not existente.cancelada:
        request.session.pop(clave, None)
        return render(request, plantilla, {**ctx, "paso": "ya_inscrito", "nombre": existente.nombre})
    if motivo := reglas.motivo_no_elegible(evento, miembro):
        request.session.pop(clave, None)
        return render(request, plantilla, {**ctx, "paso": "no_elegible", "motivo": motivo})

    datos = request.POST if accion == "inscribir" else None
    form = None if miembro else ParticularEventoForm(datos)
    error_condiciones = ""
    if accion == "inscribir":
        acepto = request.POST.get("acepto") == "1"
        if ctx["condiciones"] and not acepto:
            error_condiciones = "Debe aceptar las condiciones del evento para inscribirse."
        elif form is None or form.is_valid():
            try:
                inscripcion = reglas.inscribir(evento, ident, miembro=miembro, datos=form.cleaned_data if form else None,
                                               acepto=acepto or not ctx["condiciones"])
            except ValidationError as error:
                messages.error(request, " ".join(error.messages))
                return redirect("evento_inscripcion_token", token=token)
            from . import mensajes as reglas_mensajes
            reglas_mensajes.avisar_seguro(reglas_mensajes.aviso_inscripcion_evento, inscripcion, request)
            request.session.pop(clave, None)
            request.session[clave_ok] = inscripcion.id
            return redirect("evento_inscripcion_token", token=token)
    return render(request, plantilla, {**ctx, "paso": "datos", "miembro": miembro, "form": form, "identificacion": ident,
                                       "nombre": miembro.nombre if miembro else "", "error_condiciones": error_condiciones})


# =========================================================
#  REPORTES (módulo «eventos_reportes») Y MIS EVENTOS
# =========================================================
@protegido
def reporte_eventos_realizados(request):
    """Cantidad de eventos por tipo de evento y órgano (realizados frente a los esperados)."""
    presbiterio = _org(request)
    f = request.GET
    generales = (EventoGeneral.objects.filter(organizacion=presbiterio).select_related("tipo", "organo")
                 .order_by("tipo__nombre", "organo__descripcion", "codigo"))
    if f.get("tipo", "").isdigit():
        generales = generales.filter(tipo_id=f["tipo"])
    if f.get("organo", "").isdigit():
        generales = generales.filter(organo_id=f["organo"])
    eventos = Evento.objects.filter(general__in=generales)
    desde, hasta = reglas_buscar._fecha(f, "desde"), reglas_buscar._fecha(f, "hasta")
    if desde:
        eventos = eventos.filter(fecha_fin__gte=desde)
    if hasta:
        eventos = eventos.filter(fecha_inicio__lte=hasta)
    por_general = {}
    for e in eventos:
        por_general.setdefault(e.general_id, []).append(e)
    filas, grupos = [], {}
    for g in generales:
        lista = por_general.get(g.id, [])
        fila = {"general": g, "esperados": reglas.esperados(g, hasta),
                **{clave: sum(reglas.estado(e) == clave for e in lista) for clave, _ in reglas.ESTADOS}}
        filas.append(fila)
        grupo = grupos.setdefault((g.tipo.nombre, g.organo.descripcion), {"tipo": g.tipo.nombre, "organo": g.organo.descripcion,
                                                                          "realizado": 0, "esperados": 0, "en_curso": 0,
                                                                          "programado": 0, "cancelado": 0})
        for clave in ("realizado", "esperados", "en_curso", "programado", "cancelado"):
            grupo[clave] += fila[clave]
    return render(request, "presbiterio/eventos/reporte_realizados.html", {
        "filas": filas, "grupos": list(grupos.values()), "f": f,
        "tipos": TipoEvento.objects.filter(organizacion=presbiterio),
        "organos": Organo.objects.filter(organizacion=presbiterio).order_by("descripcion"),
        "total_realizados": sum(x["realizado"] for x in filas), "total_esperados": sum(x["esperados"] for x in filas)})


@protegido
def reporte_evento_asistencia(request):
    """Inscritos/asistentes de un evento: a cuántos de los días programados asistió cada uno."""
    presbiterio = _org(request)
    eventos = (Evento.objects.filter(general__organizacion=presbiterio).select_related("general__organo")
               .order_by("-fecha_inicio"))
    evento = eventos.filter(pk=request.GET.get("evento")).first() if request.GET.get("evento", "").isdigit() else None
    datos, pagina, dias = None, None, []
    if evento:
        datos = reglas.resumen(evento)
        dias = [d["dia"] for d in datos["dias"]]
        filas = datos["filas"]
        if request.GET.get("asistencia") == "ninguna":
            filas = [x for x in filas if not x["asistidos"]]
        elif request.GET.get("asistencia") == "todos":
            filas = [x for x in filas if dias and x["asistidos"] == len(dias)]
        pagina = paginar(request, filas)
    return render(request, "presbiterio/eventos/reporte_asistencia.html", {
        "eventos": eventos, "evento": evento, "r": datos, "pagina": pagina, "dias": dias, "f": request.GET})


def _asistencias_por_persona(presbiterio, texto):
    """Personas (por identificación) con cuántos eventos asistió (al menos un día) e inscritos."""
    qs = (InscripcionEvento.objects.filter(evento__general__organizacion=presbiterio, cancelada=False)
          .annotate(dias_asistidos=Count("asistencias")))
    for palabra in (texto or "").split():
        qs = qs.filter(Q(nombre__icontains=palabra) | Q(apellido__icontains=palabra) | Q(identificacion__icontains=palabra))
    personas = {}
    for i in qs.select_related("miembro"):
        p = personas.setdefault(i.identificacion.upper(), {"nombre": i.nombre_completo, "identificacion": i.identificacion,
                                                           "particular": i.es_particular, "inscrito": 0, "asistio": 0,
                                                           "dias": 0})
        p["inscrito"] += 1
        p["asistio"] += 1 if i.dias_asistidos else 0
        p["dias"] += i.dias_asistidos
    return sorted(personas.values(), key=lambda p: (-p["asistio"], p["nombre"].lower()))


@protegido
def reporte_asistencia_personas(request):
    presbiterio = _org(request)
    texto = (request.GET.get("q") or "").strip()
    personas = _asistencias_por_persona(presbiterio, texto)
    detalle_de = (request.GET.get("persona") or "").strip()
    detalle = _eventos_de(presbiterio, identificacion=detalle_de) if detalle_de else None
    return render(request, "presbiterio/eventos/reporte_personas.html", {
        "pagina": paginar(request, personas), "q": texto, "detalle": detalle, "persona": detalle_de,
        "nombre_persona": next((p["nombre"] for p in personas if p["identificacion"].upper() == detalle_de.upper()), detalle_de)})


def _eventos_de(presbiterio, identificacion=None, usuario=None):
    qs = InscripcionEvento.objects.filter(evento__general__organizacion=presbiterio, cancelada=False)
    if usuario is not None:
        miembros = Miembro.objects.filter(id_usuario=usuario, organizacion=presbiterio)
        idents = list(miembros.values_list("identificacion", flat=True))
        qs = qs.filter(Q(miembro__in=miembros) | Q(identificacion__in=idents))
    else:
        qs = qs.filter(identificacion__iexact=identificacion)
    qs = (qs.select_related("evento__general__tipo", "evento__general__organo")
          .prefetch_related("asistencias__dia", "evento__dias").order_by("-evento__fecha_inicio"))
    filas = []
    for i in qs:
        dias = list(i.evento.dias.all())
        asistidos = sorted((a.dia for a in i.asistencias.all()), key=lambda d: d.fecha)
        filas.append({"inscripcion": i, "evento": i.evento, "estado": reglas.estado_display(i.evento),
                      "dias": len(dias), "asistidos": asistidos})
    return filas


@protegido
def mis_eventos(request):
    presbiterio = _org(request)
    filas = _eventos_de(presbiterio, usuario=request.user)
    solo = request.GET.get("ver")
    if solo == "asistidos":
        filas = [x for x in filas if x["asistidos"]]
    return render(request, "presbiterio/eventos/mis_eventos.html", {
        "pagina": paginar(request, filas), "ver": solo,
        "total_asistidos": sum(1 for x in _eventos_de(presbiterio, usuario=request.user) if x["asistidos"])})
