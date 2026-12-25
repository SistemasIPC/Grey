"""Vistas del calendario de actividades (reglas en calendario.py)."""
import datetime
from functools import wraps
from urllib.parse import urlencode

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.db.models import Q
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.text import slugify
from django.views.decorators.http import require_POST

from . import calendario as reglas
from .forms import ActividadCalendarioForm
from .models import ActividadCalendario, Mensaje, Organo
from .utils import paginar
from .views_eventos import _org

LOGIN = "/presbiterio/login/"


def protegido_para(modulo):
    """login_required + una negativa de permiso se muestra como la página «sin acceso» (o JSON en fetch)."""
    def decorador(vista):
        @login_required(login_url=LOGIN)
        @wraps(vista)
        def envoltura(request, *args, **kwargs):
            try:
                return vista(request, *args, **kwargs)
            except PermissionDenied as error:
                mensaje = str(error) or "No tiene acceso a esta opción."
                if request.headers.get("Sec-Fetch-Mode") not in (None, "navigate"):
                    return JsonResponse({"status": "error", "message": mensaje}, status=403)
                return render(request, "presbiterio/accesos/sin_acceso.html", {"modulo": modulo, "mensaje": mensaje},
                              status=403)
        return envoltura
    return decorador


protegido = protegido_para("Calendario")


def _actividad(request, pk, gestionar=False):
    presbiterio = _org(request)
    actividad = get_object_or_404(ActividadCalendario.objects.select_related("organo", "creado_por", "organizacion"),
                                  pk=pk, organizacion=presbiterio)
    if gestionar and not reglas.puede_gestionar(request, actividad):
        raise PermissionDenied("Solo quien gestiona este calendario puede modificar la actividad.")
    if not gestionar and not reglas.puede_ver(request, actividad):
        raise PermissionDenied("Esta actividad no está publicada para usted.")
    return actividad


def _fecha(texto):
    try:
        return datetime.date.fromisoformat(texto or "")
    except ValueError:
        return None


# ---------- Ver el calendario ----------
@protegido
def calendario(request):
    presbiterio = _org(request)
    primero = reglas.mes_de(request.GET.get("mes"))
    desde, hasta = reglas.rango_mes(primero)
    filtro_cal, categoria = request.GET.get("calendario", ""), request.GET.get("categoria", "")
    con_otros = request.GET.get("asambleas", "1") != "0"
    vista = "lista" if request.GET.get("vista") == "lista" else "mes"
    lista = reglas.elementos(request, presbiterio, desde, hasta, filtro_cal, categoria, con_otros)
    ultimo = reglas.sumar_meses(primero, 1) - datetime.timedelta(days=1)
    del_mes = [e for e in lista if e["fecha_fin"] >= primero and e["fecha"] <= ultimo]
    params = {k: v for k, v in request.GET.items() if k != "mes"}
    anterior = reglas.sumar_meses(primero, -1)
    siguiente = reglas.sumar_meses(primero, 1)
    return render(request, "presbiterio/calendario/mes.html", {
        "primero": primero, "titulo_mes": reglas.nombre_mes(primero), "semanas": reglas.cuadricula(primero, lista),
        "dias_semana": reglas.DIAS_CORTOS, "lista": del_mes, "vista": vista, "con_otros": con_otros,
        "f": request.GET, "calendarios": reglas.calendarios_visibles(request, presbiterio),
        "categorias": ActividadCalendario.CATEGORIAS, "hoy": reglas.hoy(),
        "url_anterior": "?" + urlencode({**params, "mes": f"{anterior:%Y-%m}"}),
        "url_siguiente": "?" + urlencode({**params, "mes": f"{siguiente:%Y-%m}"}),
        "url_hoy": "?" + urlencode(params),
        "puede_publicar": reglas.puede_gestionar_algo(request, presbiterio),
        "colores": [("Calendario general", reglas.COLOR_GENERAL)] + ([("Asambleas", reglas.COLOR_ASAMBLEA),
                                                                     ("Eventos", reglas.COLOR_EVENTO)] if con_otros else []),
    })


@protegido
def calendario_ics_mes(request):
    """Las actividades visibles del mes en un archivo .ics (para importarlas en Google Calendar, Outlook, etc.)."""
    presbiterio = _org(request)
    primero = reglas.mes_de(request.GET.get("mes"))
    ultimo = reglas.sumar_meses(primero, 1) - datetime.timedelta(days=1)
    actividades = reglas.visibles(request, presbiterio, primero, ultimo, request.GET.get("calendario", ""),
                                  request.GET.get("categoria", ""))
    return _respuesta_ics(request, actividades, f"calendario-{primero:%Y-%m}", presbiterio.descripcion)


def _respuesta_ics(request, actividades, nombre, calendario_nombre):
    contenido = reglas.ics(actividades, dominio=request.get_host().split(":")[0] or "lagrey",
                           nombre_calendario=calendario_nombre)
    respuesta = HttpResponse(contenido, content_type="text/calendar; charset=utf-8")
    respuesta["Content-Disposition"] = f'attachment; filename="{slugify(nombre) or "actividad"}.ics"'
    return respuesta


@protegido
def calendario_actividad(request, pk):
    actividad = _actividad(request, pk)
    presbiterio = actividad.organizacion
    gestiona = reglas.puede_gestionar(request, actividad)
    fechas_serie = list(ActividadCalendario.objects.filter(serie=actividad.serie, organizacion=presbiterio)
                        .order_by("fecha").values_list("fecha", flat=True)) if actividad.serie else []
    return render(request, "presbiterio/calendario/actividad.html", {
        "a": actividad, "gestiona": gestiona, "color": reglas.color(actividad.organo_id),
        "serie_total": len(fechas_serie), "serie_desde": fechas_serie[0] if fechas_serie else None,
        "serie_hasta": fechas_serie[-1] if fechas_serie else None,
        "siguientes": reglas.siguientes_de_serie(actividad).count() if gestiona else 0,
        "invitados": actividad.organos_invitados.order_by("descripcion"),
        "url_mensaje": _url_mensaje(request, presbiterio, actividad) if gestiona else "",
        "volver": "?" + urlencode({"mes": f"{actividad.fecha:%Y-%m}"}),
    })


def _url_mensaje(request, presbiterio, actividad):
    """Enlace a «Nuevo mensaje» con el aviso de la actividad escrito (si el usuario puede escribir a ese público)."""
    from . import mensajes as reglas_mensajes
    procedencias = reglas_mensajes.procedencias_permitidas(request, presbiterio)
    cuando = actividad.fecha.strftime("%d/%m/%Y") + (f" a las {actividad.hora_inicio:%H:%M}" if actividad.hora_inicio else "")
    datos = {"asunto": actividad.titulo,
             "cuerpo": f"Hola {{nombre}}, le recordamos «{actividad.titulo}» el {cuando}"
                       + (f" en {actividad.lugar}" if actividad.lugar else "") + "."
                       + (f"\n\n{actividad.descripcion}" if actividad.descripcion else "")
                       + (f"\n\n{actividad.enlace}" if actividad.enlace else "")}
    if actividad.organo_id and Mensaje.ORGANO in procedencias and \
            reglas_mensajes.organos_disponibles(request, presbiterio).filter(pk=actividad.organo_id).exists():
        datos.update(procedencia=Mensaje.ORGANO, organo=actividad.organo_id)
    elif Mensaje.GENERAL in procedencias:
        datos["procedencia"] = Mensaje.GENERAL
    else:
        return ""
    return reverse("mensaje_nuevo") + "?" + urlencode(datos)


@protegido
def calendario_actividad_ics(request, pk):
    actividad = _actividad(request, pk)
    return _respuesta_ics(request, [actividad], actividad.titulo, actividad.organizacion.descripcion)


# ---------- Gestionar ----------
@protegido
def calendario_gestion(request):
    presbiterio = _org(request)
    calendarios = reglas.calendarios_gestionables(request, presbiterio)
    if not calendarios:
        raise PermissionDenied("No gestiona ningún calendario. El calendario de un órgano lo gestionan su secretario y "
                               "su moderador; el general, quien tenga el módulo «Calendario general».")
    g = request.GET
    qs = ActividadCalendario.objects.filter(organizacion=presbiterio).select_related("organo")
    permitidos = [v for v, _ in calendarios]
    organos = [int(v) for v in permitidos if v != reglas.GENERAL]
    filtro = Q_organos(reglas.GENERAL in permitidos, organos)
    qs = qs.filter(filtro)
    if g.get("calendario") in permitidos:
        qs = qs.filter(organo__isnull=True) if g["calendario"] == reglas.GENERAL else qs.filter(organo_id=int(g["calendario"]))
    if g.get("q"):
        for palabra in g["q"].split():
            qs = qs.filter(Q(titulo__icontains=palabra) | Q(lugar__icontains=palabra) | Q(descripcion__icontains=palabra))
    ver = g.get("ver", "proximas")
    if ver == "pasadas":
        qs = qs.filter(fecha__lt=reglas.hoy()).order_by("-fecha", "-hora_inicio")
    elif ver == "todas":
        qs = qs.order_by("-fecha", "-hora_inicio")
    else:
        qs = qs.filter(reglas.en_rango(reglas.hoy(), datetime.date.max)).order_by("fecha", "hora_inicio")
    pagina = paginar(request, qs.distinct())
    for a in pagina:
        a.color = reglas.color(a.organo_id)
    return render(request, "presbiterio/calendario/gestion.html", {
        "pagina": pagina, "calendarios": calendarios, "f": g, "ver": ver})


def Q_organos(general, organos):
    q = Q(organo_id__in=organos)
    if general:
        q |= Q(organo__isnull=True)
    return q


def _organos_invitables(presbiterio):
    return Organo.objects.filter(organizacion=presbiterio).filter(reglas.filtro_organo_activo()).order_by("descripcion")


@protegido
def calendario_crear(request):
    presbiterio = _org(request)
    calendarios = reglas.calendarios_gestionables(request, presbiterio)
    if not calendarios:
        raise PermissionDenied("No gestiona ningún calendario.")
    inicial = {"visibilidad": ActividadCalendario.PUBLICA}
    if _fecha(request.GET.get("fecha")):
        inicial["fecha"] = request.GET["fecha"]
    if request.GET.get("calendario") in dict(calendarios):
        inicial["calendario"] = request.GET["calendario"]
    form = ActividadCalendarioForm(request.POST or None, initial=inicial, calendarios=calendarios,
                                   organos=_organos_invitables(presbiterio))
    if request.method == "POST" and form.is_valid():
        actividad = form.save(commit=False)
        actividad.organizacion, actividad.creado_por = presbiterio, request.user
        cal = form.cleaned_data["calendario"]
        actividad.organo = None if cal == reglas.GENERAL else get_object_or_404(Organo, pk=int(cal), organizacion=presbiterio)
        try:
            creadas = reglas.crear(actividad, form.cleaned_data["organos_invitados"], form.cleaned_data.get("repetir"),
                                   form.cleaned_data.get("repetir_hasta"))
        except ValidationError as error:
            _errores_al_form(form, error)
        else:
            messages.success(request, "Actividad publicada." if len(creadas) == 1 else
                             f"Se publicaron {len(creadas)} actividades de la serie.")
            return redirect("calendario_actividad", pk=creadas[0].pk)
    return render(request, "presbiterio/calendario/form.html", {"form": form, "nueva": True})


def _errores_al_form(form, error):
    if hasattr(error, "error_dict"):
        for campo, errores in error.message_dict.items():
            form.add_error(campo if campo in form.fields else None, errores)
    else:
        form.add_error(None, error.messages)


@protegido
def calendario_editar(request, pk):
    actividad = _actividad(request, pk, gestionar=True)
    presbiterio = actividad.organizacion
    calendarios = [(reglas.GENERAL, "Calendario general")] if actividad.organo_id is None else \
        [(str(actividad.organo_id), actividad.organo.descripcion)]
    form = ActividadCalendarioForm(request.POST or None, instance=actividad, calendarios=calendarios,
                                   organos=_organos_invitables(presbiterio))
    if request.method == "POST" and form.is_valid():
        actividad = form.save(commit=False)
        try:
            reglas.guardar(actividad, form.cleaned_data["organos_invitados"], form.cleaned_data.get("aplicar_siguientes"))
        except ValidationError as error:
            _errores_al_form(form, error)
        else:
            messages.success(request, "Actividad actualizada.")
            return redirect("calendario_actividad", pk=actividad.pk)
    return render(request, "presbiterio/calendario/form.html", {"form": form, "nueva": False, "a": actividad})


@protegido
@require_POST
def calendario_eliminar(request, pk):
    actividad = _actividad(request, pk, gestionar=True)
    mes = f"{actividad.fecha:%Y-%m}"
    n = reglas.eliminar(actividad, con_siguientes=request.POST.get("alcance") == "siguientes")
    messages.success(request, "Actividad eliminada." if n == 1 else f"Se eliminaron {n} actividades de la serie.")
    return redirect(reverse("calendario_gestion") if request.POST.get("volver") == "gestion"
                    else reverse("calendario") + f"?mes={mes}")
