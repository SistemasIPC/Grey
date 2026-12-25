"""Vistas de notificaciones: bandeja, detalle, mensaje interno, enviados (reglas en notificaciones.py)."""
from urllib.parse import urlencode

from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.http import Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from . import notificaciones as reglas
from .forms import MensajeInternoForm
from .models import Notificacion
from .utils import paginar
from .views_calendario import protegido_para
from .views_eventos import _org

N = Notificacion
protegido = protegido_para("Notificaciones")


def _mia(request, pk):
    presbiterio = _org(request)
    n = get_object_or_404(N.objects.select_related("remitente", "respuesta_a"), pk=pk, organizacion=presbiterio)
    if not reglas.puede_leer(request.user, n):
        raise Http404
    return n


@protegido
def notificaciones(request):
    presbiterio = _org(request)
    reglas.generar_si_corresponde(request, presbiterio)
    tipo, estado = request.GET.get("tipo", ""), request.GET.get("estado", "")
    qs = reglas.bandeja(request.user, presbiterio).select_related("remitente")
    if tipo in dict(N.TIPOS):
        qs = qs.filter(tipo=tipo)
    if estado == "sin_leer":
        qs = qs.filter(leida=False)
    pagina = paginar(request, qs)
    totales = {t: reglas.bandeja(request.user, presbiterio).filter(tipo=t, leida=False).count() for t, _ in N.TIPOS}
    nombres = {}
    for n in pagina:
        n.icono = reglas.ICONOS.get(n.tipo, "•")
        if n.remitente_id and n.remitente_id not in nombres:
            nombres[n.remitente_id] = reglas.nombre_de(n.remitente)
        n.remitente_nombre = nombres.get(n.remitente_id, "")
    return render(request, "presbiterio/notificaciones/bandeja.html", {
        "pagina": pagina, "f": request.GET, "tipos": N.TIPOS, "totales": totales,
        "sin_leer": sum(totales.values()), "tipo": tipo, "estado": estado})


@protegido
def notificacion_detalle(request, pk):
    n = _mia(request, pk)
    reglas.marcar(n, True)
    form = None
    if n.tipo == N.INTERNO and n.remitente_id:
        titulo = n.titulo if n.titulo.lower().startswith("re:") else f"Re: {n.titulo}"
        form = MensajeInternoForm(initial={"para": [str(n.remitente_id)], "titulo": titulo},
                                  opciones=[(n.remitente_id, reglas.nombre_de(n.remitente))])
    hilo = []
    actual = n.respuesta_a
    while actual is not None and len(hilo) < 20:          # mensajes anteriores de la conversación
        hilo.append(actual)
        actual = actual.respuesta_a
    return render(request, "presbiterio/notificaciones/detalle.html", {
        "n": n, "icono": reglas.ICONOS.get(n.tipo, "•"), "form": form, "hilo": hilo,
        "remitente_nombre": reglas.nombre_de(n.remitente) if n.remitente_id else ""})


@protegido
@require_POST
def notificacion_marcar(request, pk):
    n = _mia(request, pk)
    reglas.marcar(n, request.POST.get("leida") != "0")
    if request.headers.get("X-Requested-With") == "fetch":
        return JsonResponse({"status": "ok", "sin_leer": reglas.sin_leer(request.user, n.organizacion)})
    return redirect(request.POST.get("volver") or "notificaciones")


@protegido
@require_POST
def notificacion_eliminar(request, pk):
    n = _mia(request, pk)
    n.delete()
    messages.success(request, "Notificación eliminada.")
    return redirect("notificaciones")


@protegido
@require_POST
def notificaciones_leer_todas(request):
    presbiterio = _org(request)
    n = reglas.marcar_todas(request.user, presbiterio, request.POST.get("tipo", ""))
    messages.success(request, f"{n} notificación{'es' if n != 1 else ''} marcada{'s' if n != 1 else ''} como leída{'s' if n != 1 else ''}.")
    return redirect(reverse("notificaciones") + ("?" + urlencode({"tipo": request.POST["tipo"]}) if request.POST.get("tipo") else ""))


@protegido
def notificacion_nueva(request):
    """Mensaje interno a otros usuarios de la organización (o a los miembros de un órgano)."""
    presbiterio = _org(request)
    opciones = reglas.destinatarios_posibles(presbiterio, excluir=request.user)
    respuesta_a = None
    if request.GET.get("respuesta") or request.POST.get("respuesta"):
        respuesta_a = _mia(request, request.GET.get("respuesta") or request.POST.get("respuesta"))
    inicial = {}
    if request.GET.get("para"):
        inicial["para"] = [p for p in request.GET.getlist("para") if p.isdigit()]
    form = MensajeInternoForm(request.POST or None, initial=inicial, opciones=opciones)
    if request.method == "POST" and form.is_valid():
        ids = [int(i) for i in form.cleaned_data["para"]]
        creadas, correos = reglas.enviar_interno(presbiterio, request.user, ids, form.cleaned_data["titulo"],
                                                 form.cleaned_data["texto"], form.cleaned_data["copia_correo"],
                                                 respuesta_a=respuesta_a, request=request)
        texto = f"Mensaje enviado a {len(creadas)} persona{'s' if len(creadas) != 1 else ''}."
        if form.cleaned_data["copia_correo"]:
            texto += f" Copia por correo a {correos}."
        messages.success(request, texto)
        return redirect("notificaciones_enviadas")
    posibles = {i for i, _ in opciones}            # solo quienes están en la lista (activos, sin uno mismo)
    grupos = [{"id": oid, "nombre": g["nombre"], "usuarios": sorted(set(g["usuarios"]) & posibles)}
              for oid, g in reglas.grupos_por_organo(presbiterio).items()]
    return render(request, "presbiterio/notificaciones/nueva.html", {
        "form": form, "grupos": [g for g in grupos if g["usuarios"]], "respuesta_a": respuesta_a})


@protegido
@require_POST
def notificacion_responder(request, pk):
    n = _mia(request, pk)
    if n.tipo != N.INTERNO or not n.remitente_id:
        raise PermissionDenied("Esta notificación no se puede responder.")
    form = MensajeInternoForm(request.POST, opciones=[(n.remitente_id, reglas.nombre_de(n.remitente))])
    if form.is_valid():
        reglas.enviar_interno(n.organizacion, request.user, [n.remitente_id], form.cleaned_data["titulo"],
                              form.cleaned_data["texto"], form.cleaned_data["copia_correo"], respuesta_a=n, request=request)
        messages.success(request, "Respuesta enviada.")
    else:
        messages.error(request, "Escriba el asunto y el mensaje de la respuesta.")
    return redirect("notificacion_detalle", pk=n.pk)


@protegido
def notificaciones_enviadas(request):
    presbiterio = _org(request)
    pagina = paginar(request, reglas.enviados(request.user, presbiterio))
    detalle = None
    clave = request.GET.get("envio", "")
    if clave:
        detalle = [{"nombre": reglas.nombre_de(x.usuario), "leida": x.leida, "leida_en": x.leida_en}
                   for x in reglas.destinatarios_de_envio(request.user, clave)]
    return render(request, "presbiterio/notificaciones/enviadas.html", {"pagina": pagina, "detalle": detalle, "clave": clave})
