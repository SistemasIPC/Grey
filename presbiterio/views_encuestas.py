"""Vistas de encuestas (reglas en encuestas.py)."""
import json

from django.contrib import messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.db.models import Count, Q
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from . import encuestas as reglas
from .forms import EncuestaForm
from .models import Encuesta, PreguntaEncuesta
from .utils import paginar
from .views import _banner
from .views_eventos import _org, protegido


def _encuesta(request, pk, resultados=False):
    presbiterio = _org(request)
    encuesta = get_object_or_404(Encuesta.objects.select_related("asamblea", "evento__general__organo", "organo",
                                                                 "organizacion", "creado_por"),
                                 pk=pk, organizacion=presbiterio)
    permitido = reglas.puede_ver_resultados(request, encuesta) if resultados else reglas.puede_gestionar(request, encuesta)
    if not permitido:
        raise PermissionDenied("Solo el administrador, quien creó la encuesta o el órgano respectivo puede verla.")
    return encuesta


def _ambitos(request, presbiterio):
    ambitos = reglas.ambitos_permitidos(request, presbiterio)
    if not ambitos:
        raise PermissionDenied("Para programar encuestas necesita el módulo «Encuestas» o ser secretario o moderador "
                               "de un órgano.")
    return ambitos


@protegido
def encuestas_lista(request):
    presbiterio = _org(request)
    puede_crear = bool(reglas.ambitos_permitidos(request, presbiterio))
    qs = reglas.visibles_resultados(request, presbiterio) if not puede_crear else \
        (reglas.gestionables(request, presbiterio) | reglas.visibles_resultados(request, presbiterio)).distinct()
    if not puede_crear and not qs.exists() and not reglas.es_admin(request):
        _ambitos(request, presbiterio)
    f = request.GET
    if f.get("estado") in dict(Encuesta.ESTADOS):
        qs = qs.filter(estado=f["estado"])
    if f.get("ambito") in dict(Encuesta.AMBITOS):
        qs = qs.filter(ambito=f["ambito"])
    for palabra in (f.get("q") or "").split():
        qs = qs.filter(Q(titulo__icontains=palabra) | Q(codigo__icontains=palabra) | Q(descripcion__icontains=palabra))
    qs = qs.select_related("asamblea", "evento", "organo").annotate(n_resp=Count("respuestas", distinct=True),
                                                                   n_preg=Count("preguntas", distinct=True))
    pagina = paginar(request, qs)
    for e in pagina:
        e.estado_txt, e.destino = reglas.estado_display(e), reglas.destino_display(e)
        e.gestiona = reglas.puede_gestionar(request, e)
    return render(request, "presbiterio/encuestas/lista.html", {
        "pagina": pagina, "f": f, "estados": Encuesta.ESTADOS, "ambitos": Encuesta.AMBITOS, "puede_crear": puede_crear})


def _formulario(request, presbiterio, encuesta=None):
    ambitos = _ambitos(request, presbiterio)
    inicial = {}
    if not encuesta:
        for campo, ambito in (("asamblea", Encuesta.ASAMBLEA), ("evento", Encuesta.EVENTO), ("organo", Encuesta.ORGANO)):
            if request.GET.get(campo, "").isdigit() and ambito in ambitos:
                inicial.update(ambito=ambito, **{campo: request.GET[campo]})
    form = EncuestaForm(request.POST or None, instance=encuesta, initial=inicial, ambitos=ambitos,
                        asambleas=reglas.asambleas_para(request, presbiterio, encuesta and encuesta.asamblea_id),
                        eventos=reglas.eventos_para(request, presbiterio, encuesta and encuesta.evento_id),
                        organos=reglas.organos_para(request, presbiterio, encuesta and encuesta.organo_id))
    bloqueada = bool(encuesta and encuesta.respuestas.exists())
    if request.method == "POST" and form.is_valid():
        e = form.save(commit=False)
        nueva = e.pk is None
        if nueva:
            e.organizacion, e.creado_por = presbiterio, request.user
        try:
            from django.db import transaction
            with transaction.atomic():
                e.save()
                if not bloqueada:
                    reglas.guardar_preguntas(e, form.cleaned_data["preguntas"])
        except ValidationError as error:
            for m in error.messages:
                form.add_error(None, m)
            if nueva:
                e.pk = None
        else:
            if request.POST.get("publicar") and e.estado == Encuesta.BORRADOR:
                e.estado = Encuesta.PUBLICADA
                e.save(update_fields=["estado"])
            messages.success(request, f"Encuesta {e.codigo} guardada" + (" y publicada." if e.estado == Encuesta.PUBLICADA
                                                                           and request.POST.get("publicar") else "."))
            return redirect("encuesta_detalle", pk=e.pk)
    preguntas = request.POST.get("preguntas_json") if request.method == "POST" else \
        json.dumps(reglas.preguntas_json(encuesta) if encuesta else [])
    try:
        lista = json.loads(preguntas or "[]")
    except ValueError:
        lista = []
    return render(request, "presbiterio/encuestas/form.html", {
        "form": form, "encuesta": encuesta, "bloqueada": bloqueada, "preguntas_lista": lista if isinstance(lista, list) else [],
        "tipos": PreguntaEncuesta.TIPOS, "tipos_dict": dict(PreguntaEncuesta.TIPOS)})


@protegido
def encuesta_crear(request):
    return _formulario(request, _org(request))


@protegido
def encuesta_editar(request, pk):
    encuesta = _encuesta(request, pk)
    return _formulario(request, encuesta.organizacion, encuesta)


@protegido
def encuesta_detalle(request, pk):
    encuesta = _encuesta(request, pk)
    if request.method == "POST":
        accion = request.POST.get("accion")
        if accion == "publicar":
            if not encuesta.preguntas.exists():
                messages.error(request, "Agregue preguntas antes de publicarla.")
            else:
                encuesta.estado = Encuesta.PUBLICADA
                encuesta.save(update_fields=["estado"])
                messages.success(request, "Encuesta publicada: ya se puede responder por el enlace.")
        elif accion == "cerrar":
            encuesta.estado = Encuesta.CERRADA
            encuesta.save(update_fields=["estado"])
            messages.success(request, "Encuesta cerrada.")
        elif accion == "reabrir":
            encuesta.estado = Encuesta.PUBLICADA
            encuesta.save(update_fields=["estado"])
            messages.success(request, "Encuesta abierta de nuevo.")
        elif accion == "duplicar":
            copia = reglas.duplicar(encuesta, request.user)
            messages.success(request, f"Se creó la copia {copia.codigo} (en borrador).")
            return redirect("encuesta_editar", pk=copia.pk)
        elif accion == "eliminar":
            encuesta.delete()
            messages.success(request, "Encuesta eliminada.")
            return redirect("encuestas_lista")
        return redirect("encuesta_detalle", pk=pk)
    enlace = request.build_absolute_uri(reverse("encuesta_responder", args=[encuesta.token]))
    from . import mensajes as reglas_mensajes
    procedencias = reglas_mensajes.procedencias_permitidas(request, encuesta.organizacion)
    return render(request, "presbiterio/encuestas/detalle.html", {
        "e": encuesta, "enlace": enlace, "estado": reglas.estado_display(encuesta), "destino": reglas.destino_display(encuesta),
        "motivo": reglas.motivo_cierre(encuesta), "preguntas": encuesta.preguntas.all(),
        "n_resp": encuesta.respuestas.count(), "puede_invitar": encuesta.audiencia != Encuesta.PUBLICA or bool(procedencias),
        "invitar_con": procedencias, "mensajes_enviados": encuesta.mensajes.order_by("-creado")[:5]})


@protegido
def encuesta_resultados(request, pk):
    encuesta = _encuesta(request, pk, resultados=True)
    if request.GET.get("formato") == "csv":
        respuesta = HttpResponse(reglas.exportar_csv(encuesta), content_type="text/csv; charset=utf-8")
        respuesta["Content-Disposition"] = f'attachment; filename="encuesta_{encuesta.codigo}.csv"'
        return respuesta
    quienes = request.GET.get("quienes", "")
    return render(request, "presbiterio/encuestas/resultados.html", {
        "e": encuesta, "r": reglas.resultados(encuesta, quienes), "quienes": quienes,
        "destino": reglas.destino_display(encuesta), "estado": reglas.estado_display(encuesta),
        "gestiona": reglas.puede_gestionar(request, encuesta), "publico": False})


@protegido
def mis_encuestas(request):
    presbiterio = _org(request)


    filas = reglas.de_mi_interes(request.user, presbiterio)

    return render(request, "presbiterio/encuestas/mis_encuestas.html", {
        "pendientes": [x for x in filas if x["abierta"] and not x["respondio"]],
        "respondidas": [x for x in filas if x["respondio"]]})


# =========================================================
#  RESPONDER POR EL ENLACE PÚBLICO (token)
# =========================================================
def encuesta_responder(request, token):
    encuesta = get_object_or_404(Encuesta.objects.select_related("organizacion", "asamblea", "evento", "organo"), token=token)
    org = encuesta.organizacion
    plantilla = "presbiterio/encuestas/responder.html"
    sesion_ident, sesion_hecha = f"encuesta_ident_{encuesta.id}", f"encuesta_hecha_{encuesta.id}"
    ctx = {"e": encuesta, "org": org, "banner": _banner(org), "destino": reglas.destino_display(encuesta),
           "grupo": reglas.nombre_grupo(encuesta)}

    hecha = request.session.get(sesion_hecha)
    if not hecha and request.GET.get("ver") == "resultados":
        miembro_sesion = reglas.miembro_del_usuario(encuesta, request.user)
        hecha = bool(miembro_sesion) and reglas.ya_respondio(encuesta, reglas.huella(encuesta, f"m{miembro_sesion.id}"))
    if request.GET.get("ver") == "resultados" and hecha and encuesta.resultados_participantes:
        return render(request, "presbiterio/encuestas/resultados.html", {
            **ctx, "r": reglas.resultados(encuesta), "publico": True, "estado": reglas.estado_display(encuesta)})
    if request.session.pop(f"encuesta_listo_{encuesta.id}", None):
        return render(request, plantilla, {**ctx, "paso": "listo"})
    if motivo := reglas.motivo_cierre(encuesta):
        return render(request, plantilla, {**ctx, "paso": "cerrada", "motivo": motivo})

    accion = request.POST.get("accion") if request.method == "POST" else None
    if accion == "identificar":
        ident = reglas.normalizar_identificacion(request.POST.get("identificacion"))
        if ident:
            request.session[sesion_ident] = ident
        elif encuesta.audiencia == Encuesta.MIXTA and request.POST.get("como_publico"):
            request.session[sesion_ident] = "-"
        else:
            messages.error(request, "Digite su número de identificación.")
        return redirect("encuesta_responder", token=token)
    if accion == "cambiar":
        request.session.pop(sesion_ident, None)
        return redirect("encuesta_responder", token=token)

    # ¿Quién responde?
    miembro = reglas.miembro_del_usuario(encuesta, request.user)
    if miembro and not reglas.es_del_grupo(encuesta, miembro):
        miembro = None
    if encuesta.audiencia != Encuesta.PUBLICA and not miembro:
        ident = request.session.get(sesion_ident)
        if not ident:
            return render(request, plantilla, {**ctx, "paso": "identificar"})
        if ident != "-":
            candidato = reglas.miembro_por_identificacion(encuesta, ident)
            if candidato and reglas.es_del_grupo(encuesta, candidato):
                miembro = candidato
            elif encuesta.audiencia == Encuesta.PRIVADA:
                request.session.pop(sesion_ident, None)
                return render(request, plantilla, {**ctx, "paso": "no_elegible"})
    if miembro:
        clave_huella = reglas.huella(encuesta, f"m{miembro.id}")
    else:                                  # público: una respuesta por navegador (identificador guardado en la sesión)
        import uuid
        visitante = request.session.setdefault("encuesta_visitante", uuid.uuid4().hex)
        clave_huella = reglas.huella(encuesta, f"s{visitante}")
    if reglas.ya_respondio(encuesta, clave_huella):
        request.session[sesion_hecha] = True
        return render(request, plantilla, {**ctx, "paso": "ya_respondio"})

    errores, valores_previos = {}, {}
    if accion == "responder":
        valores, errores = reglas.validar_respuestas(encuesta, request.POST)
        nombre = (request.POST.get("nombre") or "").strip()[:200]
        if not errores:
            try:
                reglas.registrar(encuesta, valores, miembro=miembro, nombre=nombre, clave_huella=clave_huella)
            except ValidationError as error:
                messages.error(request, " ".join(error.messages))
                return redirect("encuesta_responder", token=token)
            request.session.pop(sesion_ident, None)
            request.session[sesion_hecha] = True
            request.session[f"encuesta_listo_{encuesta.id}"] = True
            return redirect("encuesta_responder", token=token)
        valores_previos = {k: request.POST.getlist(k) for k in request.POST if k.startswith("p")}
    preguntas = []
    for p in encuesta.preguntas.all():
        previo = valores_previos.get(f"p{p.id}", [])
        preguntas.append({"p": p, "error": errores.get(p.id, ""), "previo": previo[0] if previo else "", "previos": previo,
                          "escala": range(1, p.escala_max + 1)})
    return render(request, plantilla, {**ctx, "paso": "responder", "miembro": miembro, "preguntas": preguntas,
                                       "hay_errores": bool(errores), "nombre_previo": request.POST.get("nombre", "")})
