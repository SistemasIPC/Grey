from django.shortcuts import render

# Create your views here.
from itertools import count

from django.shortcuts import render

from django.http import HttpResponse

from django.shortcuts import get_object_or_404
from django.shortcuts import render, redirect
from django.views.generic.list import ListView
from django.contrib.auth.forms import UserCreationForm
from django.contrib.auth import login
from django.views.generic.detail import DetailView
from django.views.generic.edit import CreateView, UpdateView, DeleteView, FormView
from django.contrib.auth.views import LoginView
from django.views.generic import TemplateView
from django.contrib.auth.mixins import LoginRequiredMixin
from django import forms
from django.urls import  reverse_lazy
from .forms import VotacionMocionForm,ActaForm,ArchivoActaForm,AsambleaForm

from .models import Asamblea, Asistente, Miembro, Mocion, Votacion_mocion, Opcion_votacion_mocion, Estado_asamblea
from .models import Acta, ArchivoActa,Organo
from .models import VotacionPostulado, Miembro_organo
from django.urls import reverse
from django.views import View
from django.forms import modelform_factory
from django.db import models
import os
from django.http import HttpResponseRedirect
from django.db.models import Sum,Count
from .models import Postulado
import json
from django.http import JsonResponse, HttpResponseBadRequest
from django.views.decorators.clickjacking import xframe_options_exempt
from .models import Sesion_asamblea
from django.views.decorators.csrf import csrf_exempt
from django.contrib.auth.mixins import LoginRequiredMixin

from django.contrib.auth.decorators import login_required

from .models import Presbiterio, Usuario_presbiterio, ReporteAnualIglesia, ConfiPresbiterio
from .models import EleccionPostulacion, Candidato
from . import postulaciones as reglas_post
from . import votacion_postulacion as reglas_vpost
from . import informes as reglas_informe
from . import cierre_asamblea as reglas_cierre
from . import tipos_asamblea
from datetime import date
from base.models import Iglesia, Categoria_iglesia
from .forms import ReporteAnualForm
from reportlab.platypus import SimpleDocTemplate, Paragraph, Table
from reportlab.lib.styles import getSampleStyleSheet
from openpyxl import Workbook
from django.http import HttpResponse
from django.core.mail import EmailMessage
from .models import MensajeDestinatario
from .forms import IglesiaForm
from .forms import RegistroUsuarioForm
from django.db.models import Q
from django.core.exceptions import PermissionDenied
from django.http import FileResponse, Http404
from django.utils import timezone
from .utils import *

#-----------------------------------------------------------------
#                       LOGIN
#----------------------------------------------------------------

class LoginPresbiterioView (LoginView):
    template_name = "login/login_presbiterios.html"
    field = '__all__'
    redirect_authenticated_user = True
    extra_context = {"banner": "/media/header.jpg"}   # imagen general del ingreso (la misma de antes)

    def get_form_class(self):
        from .forms import IngresoForm
        return IngresoForm


    def form_valid(self, form):

        response = super().form_valid(form)

        user = self.request.user

        usuario_presbiterio = None


        if not user.is_superuser:

            usuario_presbiterio = ( Usuario_presbiterio.objects.select_related("presbiterio") .filter(
                    usuario=user, activo=True, presbiterio__activo=True
                ).first()
            )

        cargar_sesion_usuario(self.request, user,  usuario_presbiterio   )

        return response





    def get_success_url(self):
        # Si venía de un enlace a otra página (?next=), vuelve a ella (Django valida que sea de este sitio)
        return self.get_redirect_url() or reverse_lazy('menu_principal_presbiterio')

class PaginaRegistro(FormView):
    template_name = 'login/registro_presb.html'
    extra_context = {"banner": "/media/header.jpg"}
    #form_class = UserCreationForm
    form_class = RegistroUsuarioForm
    redirect_authenticated_user = True #una vez que esté autenticado se puede redireccionar
    success_url = reverse_lazy('asambleas') #Una vez se registrado se redireccion a esta session

    def form_valid(self, form):
        usuario = form.save() # Guarda lo que está en el formulario
        if usuario is not None: # que si efectivamente se creó un usuario
            login(self.request,usuario)

        return super(PaginaRegistro, self).form_valid(form)

    def get(self,*args,**kwargs): # Para que deje entrar al registro sy ya esta registros si no que vaya a las tareas
        if self.request.user.is_authenticated:
            return redirect('menu_principal_presbiterio')
        return super(PaginaRegistro,self).get(*args,**kwargs)



class PaginaRegistroPresbiterio(FormView):
    template_name = 'login/registro_presb.html'



    form_class = RegistroUsuarioForm
    redirect_authenticated_user = True #una vez que esté autenticado se puede redireccionar
    success_url = reverse_lazy('menu_principal_presbiterio') #Una vez registrado (y con sesión iniciada) va al menú

    def dispatch(self, request, *args, **kwargs):

        self.presbiterio = get_object_or_404(
            Presbiterio,
            token=kwargs["token"],
            activo=True
        )


        return super().dispatch(
            request,
            *args,
            **kwargs
        )
    def form_valid(self, form):
        usuario = form.save() # Guarda lo que está en el formulario
        if usuario is not None: # que si efectivamente se creó un usuario
            usuario_presbiterio = Usuario_presbiterio.objects.create(
                presbiterio=self.presbiterio,
                usuario=usuario,
                correo=usuario.email
            )

            login(self.request,usuario)
            # Igual que al iniciar sesión: deja el presbiterio en la sesión (sin esto los módulos
            # responden «Su usuario no está asociado a un presbiterio»)
            cargar_sesion_usuario(self.request, usuario, usuario_presbiterio)
        else:
            print("⚠ Error: No se pudo crear el usuario")
            return super(PaginaRegistroPresbiterio, self ).form_valid(form)


        return super(PaginaRegistroPresbiterio, self).form_valid(form)

    def get(self,*args,**kwargs): # Para que deje entrar al registro sy ya esta registros si no que vaya a las tareas

        if self.request.user.is_authenticated:
            return redirect('menu_principal_presbiterio')
        return super(PaginaRegistroPresbiterio,self).get(*args,**kwargs)

    def get_context_data(self, **kwargs):

        context = super().get_context_data(**kwargs)

        ruta_imagen_banner_presbiterio = ""
        config = ConfiPresbiterio.objects.filter(presbiterio=self.presbiterio).first()
        if config:
            ruta_imagen_banner_presbiterio = str(config.imagen_banner_presbiterio)

        context["ruta_imagen_banner_presbiterio"] = ruta_imagen_banner_presbiterio
        context["presbiterio"] = self.presbiterio
        context["org"] = self.presbiterio      # encabezado de la página (nombre y banner de la organización)
        context["banner"] = _banner(self.presbiterio)



        return context



#-----------------------------------------------------------------
#                       MENU PRINCIPAL
#----------------------------------------------------------------

class Menu_principal(LoginRequiredMixin, ListView):
    model = Asamblea
    context_object_name = 'asamblea'
    template_name = 'presbiterio/menu/inicio.html'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['asamblea'] = context['asamblea'].filter(finalizada=False).first()
        context['organo'] = Organo.objects.filter(estado_postulacion=1).first()


        return context


#-----------------------------------------------------------------
#                       ASAMBLE
#----------------------------------------------------------------


class PaginadoConfigurable:
    """ListView paginado con los registros por pagina de la configuracion de la organizacion."""
    def get_paginate_by(self, queryset):
        return registros_por_pagina(self.request)


class ListaAsambleas(LoginRequiredMixin, PaginadoConfigurable, ListView):
    model = Asamblea
    context_object_name = 'asambleas'
    template_name = 'presbiterio/asamblea/asamblea_list.html'

    def get_queryset(self):
        # mismas asambleas que antes (las del usuario), con estado, modalidad y conteos
        qs = (Asamblea.objects.filter(id_usuario=self.request.user).select_related("id_estado", "id_modalidad", "id_tipo")
              .annotate(num_sesiones=Count('sesiones', distinct=True), num_mociones=Count('mocion', distinct=True),
                        num_asistentes=Count('asistente', distinct=True),
                        num_actas=Count('documentos', filter=Q(documentos__tipo="A"), distinct=True))
              .order_by('-fecha_inicio', '-numero'))
        self.total = qs.count()
        g = self.request.GET
        if g.get('numero-buscar'):
            qs = qs.filter(numero__icontains=g['numero-buscar'].strip())
        if g.get('titulo-buscar'):
            qs = qs.filter(titulo__icontains=g['titulo-buscar'].strip())
        if g.get('fecha-buscar'):
            qs = qs.filter(fecha_inicio__icontains=g['fecha-buscar'].strip())
        if (g.get('tipo-buscar') or '').isdigit():
            qs = qs.filter(id_tipo_id=int(g['tipo-buscar']))
        return qs

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        for a in context['asambleas']:
            a.cerrada = asistencia.esta_cerrada(a)
        context.update({
            'count': self.total,
            'numero_buscado': self.request.GET.get('numero-buscar') or '',
            'titulo_buscado': self.request.GET.get('titulo-buscar') or '',
            'fecha_buscado': self.request.GET.get('fecha-buscar') or '',
            'tipo_buscado': self.request.GET.get('tipo-buscar') or '',
            'tipos_asamblea': tipos_asamblea.asegurar(),
        })
        return context


class DetalleAsamblea(LoginRequiredMixin,DetailView):
    model = Asamblea
    context_object_name = 'asamblea'
    template_name = 'presbiterio/asamblea/asamblea.html'

    def get_queryset(self):
        # solo asambleas del presbiterio del usuario
        return _asambleas_del_presbiterio(self.request)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        a = self.object
        sesiones = list(a.sesiones.all())
        documentos = list(a.documentos.all())
        mociones = Mocion.objects.filter(id_asamblea=a)
        context.update({
            "cerrada": asistencia.esta_cerrada(a),
            "en_tablero": any(x.id == a.id for x in _asambleas_abiertas_tablero(self.request)),
            "num_sesiones": len(sesiones),
            "sesiones_realizadas": sum(1 for x in sesiones if x.estado == Sesion.CERRADA),
            "sesion_activa": next((x for x in sesiones if x.estado in Sesion.ESTADOS_ACTIVOS), None),
            "num_asistentes": Asistente.objects.filter(id_asamblea=a).count(),
            "num_mociones": mociones.count(),
            "mociones_votadas": mociones.filter(votada=True).count(),
            "num_informes": a.informes.count(),
            "num_postulaciones": a.elecciones_postulacion.count(),
            "acta": next((d for d in documentos if d.tipo == "A"), None),
            "inscripcion_abierta": reglas_registro.esta_programada(a),
            "num_inscritos": InscripcionAsamblea.objects.filter(asistente__id_asamblea=a).count(),
            "num_soportes": sum(1 for d in documentos if d.tipo != "A"),
        })
        return context


class CrearAsamblea(LoginRequiredMixin,CreateView):
    model = Asamblea
    template_name = 'presbiterio/asamblea/asamblea_form.html'
    form_class = AsambleaForm
    success_url = reverse_lazy('asambleas')

    def form_valid(self, form):
        form.instance.id_usuario=self.request.user
        presbiterio = Presbiterio.objects.get(pk=self.request.session.get("presbiterio_id"))
        form.instance.organizacion = presbiterio


        return super(CrearAsamblea, self).form_valid(form)

class EditarAsamblea(LoginRequiredMixin,UpdateView):
    model = Asamblea
    template_name = 'presbiterio/asamblea/asamblea_form.html'
    form_class = AsambleaForm
    success_url = reverse_lazy('asambleas')

    def get_queryset(self):
        return _asambleas_del_presbiterio(self.request)


class EliminarAsamblea(LoginRequiredMixin,DeleteView):
    model = Asamblea
    context_object_name = 'asamblea'
    template_name = 'presbiterio/asamblea/asamblea_confirm_delete.html'
    success_url = reverse_lazy('asambleas')

    def get_queryset(self):
        return _asambleas_del_presbiterio(self.request)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        a = self.object
        # lo que se borra junto con la asamblea
        context["borrara"] = [f"{n} {etiqueta.split('|')[n != 1]}" for n, etiqueta in (
            (a.sesiones.count(), "sesión|sesiones"), (Asistente.objects.filter(id_asamblea=a).count(), "asistente|asistentes"),
            (Mocion.objects.filter(id_asamblea=a).count(), "moción|mociones"), (a.informes.count(), "informe|informes"),
            (a.elecciones_postulacion.count(), "postulación|postulaciones"), (a.documentos.count(), "documento|documentos"),
        ) if n]
        return context



#-----------------------------------------------------------------
#                       ASISTENTES
#----------------------------------------------------------------


from django.contrib import messages
from django.core.exceptions import ValidationError
from django.views.decorators.http import require_POST
from . import asistencia
from .models import Estado_asistente, Tipo_asistente, Tipo_miembro


def _asambleas_del_presbiterio(request):
    qs = Asamblea.objects.select_related("id_estado", "id_modalidad")
    presbiterio_id = request.session.get("presbiterio_id")
    if presbiterio_id:
        return qs.filter(organizacion_id=presbiterio_id)
    return qs if request.user.is_superuser else qs.none()


def _asambleas_del_presbiterio2(request):
    qs = Asamblea.objects.select_related("id_estado", "id_modalidad").exclude(
        id_estado__descripcion="Cerrada"
    )
    presbiterio_id = request.session.get("presbiterio_id")
    if presbiterio_id:
        return qs.filter(organizacion_id=presbiterio_id)
    return qs if request.user.is_superuser else qs.none()



class ListaAsistente(LoginRequiredMixin, TemplateView):
    """Módulo de registro de asistentes: selector de asamblea + dos columnas."""
    template_name = 'presbiterio/asistente/asistentes_asamblea.html'

    def get(self, request, *args, **kwargs):
        if "pkasamblea" not in kwargs:
            # Sin asamblea elegida: abrir la asamblea en curso, si existe
            activa = _asambleas_del_presbiterio2(request).filter(finalizada=False).order_by("id_estado__descripcion").first()
            if activa:
                return redirect("asistentes", pkasamblea=activa.pk)
        return super().get(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        asambleas = _asambleas_del_presbiterio2(self.request).order_by("id_estado__descripcion")



        context["asambleas"] = asambleas
        if "pkasamblea" not in self.kwargs:
            return context

        # El selector no lista las cerradas, pero se pueden abrir por su enlace en modo consulta
        asamblea = get_object_or_404(_asambleas_del_presbiterio(self.request), pk=self.kwargs["pkasamblea"])
        context["asamblea"] = asamblea
        context["asamblea_fuera_del_selector"] = not asambleas.filter(pk=asamblea.pk).exists()
        context["modalidad"] = asistencia.modalidad(asamblea)
        context["cerrada"] = asistencia.esta_cerrada(asamblea)
        context["estados"] = Estado_asistente.objects.all()
        context["tipos"] = Tipo_asistente.objects.all()
        context["tipos_miembro"] = Tipo_miembro.objects.all()
        try:
            forzado = asistencia.tipo_forzado(asamblea)
            context["tipo_forzado"] = forzado
            asistencia.tipo_por_defecto(asamblea)
        except ValidationError as e:
            context["error_config"] = " ".join(e.messages)
        context["datos"] = asistencia.estado_json(asamblea)
        return context


def _asamblea_para_asistencia(request, pkasamblea):
    return get_object_or_404(_asambleas_del_presbiterio(request), pk=pkasamblea)


def _respuesta_ok(asamblea, mensaje):
    return JsonResponse({"status": "success", "message": mensaje, **asistencia.estado_json(asamblea)})


def _respuesta_error(e):
    mensaje = " ".join(e.messages) if isinstance(e, ValidationError) else str(e)
    return JsonResponse({"status": "error", "message": mensaje}, status=400)


@login_required(login_url='/presbiterio/login/')
@require_POST
def asistentes_agregar(request, pkasamblea):
    asamblea = _asamblea_para_asistencia(request, pkasamblea)
    try:
        ids = [int(i) for i in json.loads(request.body or "{}").get("miembros", [])]
    except (ValueError, TypeError, AttributeError):
        return _respuesta_error(ValueError("Datos inválidos."))
    if not ids:
        return _respuesta_error(ValueError("Seleccione al menos un miembro."))
    try:
        n = asistencia.agregar(asamblea, ids)
    except ValidationError as e:
        return _respuesta_error(e)
    return _respuesta_ok(asamblea, f"{n} asistente{'s' if n != 1 else ''} agregado{'s' if n != 1 else ''}.")


@login_required(login_url='/presbiterio/login/')
@require_POST
def asistentes_actualizar(request, pkasamblea, pk):
    asamblea = _asamblea_para_asistencia(request, pkasamblea)
    asistente = get_object_or_404(Asistente, pk=pk, id_asamblea=asamblea)
    try:
        datos = json.loads(request.body or "{}")
        asistencia.actualizar(asistente, id_estado=datos.get("id_estado"), id_tipo=datos.get("id_tipo"))
    except (Estado_asistente.DoesNotExist, Tipo_asistente.DoesNotExist, ValueError, TypeError, AttributeError):
        return _respuesta_error(ValueError("Datos inválidos."))
    except ValidationError as e:
        return _respuesta_error(e)
    return JsonResponse({"status": "success", "message": "Guardado", "asistente": asistencia.asistente_json(asistente)})


@login_required(login_url='/presbiterio/login/')
@require_POST
def asistentes_quitar(request, pkasamblea, pk):
    asamblea = _asamblea_para_asistencia(request, pkasamblea)
    asistente = get_object_or_404(Asistente, pk=pk, id_asamblea=asamblea)
    nombre = str(asistente)
    try:
        asistencia.quitar(asistente)
    except ValidationError as e:
        return _respuesta_error(e)
    return _respuesta_ok(asamblea, f"{nombre} fue quitado de la asamblea.")


class DetalleAsistente(LoginRequiredMixin,DetailView):
    model = Asistente
    context_object_name = 'asistente'
    template_name = 'asistente/asistente.html'

class CrearAsistente(LoginRequiredMixin,CreateView):
    """Obsoleta: el registro de asistentes se hace en el módulo 'asistentes'."""
    model = Asistente
    template_name = 'asistente/asistente_form.html'

    def dispatch(self, request, *args, **kwargs):
        return redirect("asistentes", pkasamblea=self.kwargs["pkasamblea"])

    fields = ['id_miembro','id_estado','observacion']


    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        asamblea= Asamblea.objects.filter(id=self.kwargs["pkasamblea"]).first()

        # Obtener IDs de miembros que ya están en Asistente para esta asamblea
        miembros_relacionados = Asistente.objects.filter(id_asamblea=asamblea).values_list('id_miembro', flat=True)

        # Filtrar solo los miembros que NO están en la lista de relacionados
        context["miembros_disponibles"] = Miembro.objects.filter(
            id_estado__codigo='A', organizacion_id=asamblea.organizacion_id if asamblea else None
        ).exclude(id__in=miembros_relacionados)

        context["asamblea"] = asamblea

        return context

    def form_valid(self, form):
        asamblea = get_object_or_404(Asamblea, id=self.kwargs["pkasamblea"])
        form.instance.id_asamblea=asamblea

        return  super(CrearAsistente, self).form_valid(form)

    def get_success_url(self):
        return reverse_lazy('asistentes', kwargs={'pkasamblea': self.kwargs.get('pkasamblea')})

class EditarAsistente(LoginRequiredMixin,UpdateView):
    model = Asistente
    template_name = 'asistente/asistente_form.html'
    #fields = '__all__' Estos cuando se quiere mostrar todos los campos
    fields = ['id_estado','observacion' ]

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        bdasistente = Asistente.objects.filter(id=self.kwargs["pk"]).first()
        context["asamblea"] = Asamblea.objects.get(id=bdasistente.id_asamblea.id)
        return context


    def get_success_url(self):
        bdasistente=Asistente.objects.filter(id=self.kwargs["pk"]).first()
        return reverse_lazy('asistentes', kwargs={'pkasamblea': bdasistente.id_asamblea.id})

class EliminarAsistente(LoginRequiredMixin,DeleteView):
    model = Asistente
    template_name = 'asistente/asistente_confirm_delete.html'
    context_object_name = 'asistente'
    fields = '__all__'
    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        bdasistente = Asistente.objects.filter(id=self.kwargs["pk"]).first()
        context["asamblea"] = Asamblea.objects.get(id=bdasistente.id_asamblea.id)
        return context

    def get_success_url(self):
        bdasistente=Asistente.objects.filter(id=self.kwargs["pk"]).first()
        return reverse_lazy('asistentes', kwargs={'pkasamblea': bdasistente.id_asamblea.id})



#-----------------------------------------------------------------
#                       MIEMBROS
#----------------------------------------------------------------
from django.contrib import messages
from django.db import transaction
from .forms import MiembroForm
from .models import Estado_miembro, Tipo_miembro


def _miembros_permitidos(request):
    """Miembros del presbiterio en sesión; el superusuario sin presbiterio ve todos."""
    qs = Miembro.objects.select_related("id_tipo", "id_estado", "id_usuario", "organizacion")
    presbiterio_id = request.session.get("presbiterio_id")
    if presbiterio_id:
        return qs.filter(organizacion_id=presbiterio_id)
    return qs if request.user.is_superuser else qs.none()


def relaciones_miembro(miembro):
    """Registros que se borrarían en cascada si se elimina el miembro."""
    conteos = {
        "asistencias a asambleas": Asistente.objects.filter(id_miembro=miembro).count(),
        "cargos en órganos": Miembro_organo.objects.filter(id_miembro=miembro).count(),
        "postulaciones": Postulado.objects.filter(id_miembro=miembro).count(),
        "actas registradas": Acta.objects.filter(id_miembro=miembro).count(),
    }
    return {k: v for k, v in conteos.items() if v}


class MiembroListView(LoginRequiredMixin, PaginadoConfigurable, ListView):
    model = Miembro
    template_name = "presbiterio/miembro/miembro_list.html"
    context_object_name = "miembros"

    def get_queryset(self):
        qs = _miembros_permitidos(self.request).order_by("apellido", "nombre")
        q = self.request.GET.get("q", "").strip()
        if q:
            qs = qs.filter(
                Q(nombre__icontains=q) | Q(apellido__icontains=q) |
                Q(identificacion__icontains=q) | Q(celular__icontains=q)
            )
        if self.request.GET.get("estado"):
            qs = qs.filter(id_estado_id=self.request.GET["estado"])
        if self.request.GET.get("tipo"):
            qs = qs.filter(id_tipo_id=self.request.GET["tipo"])
        return qs

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        filtros = self.request.GET.copy()
        filtros.pop("page", None)
        context.update({
            "q": self.request.GET.get("q", ""),
            "estado_sel": self.request.GET.get("estado", ""),
            "tipo_sel": self.request.GET.get("tipo", ""),
            "estados": Estado_miembro.objects.all(),
            "tipos": Tipo_miembro.objects.all(),
            "filtros_url": filtros.urlencode(),  # para conservar filtros al paginar
            "total": context["paginator"].count,
        })
        return context


class MiembroDetailView(LoginRequiredMixin, DetailView):
    model = Miembro
    template_name = "presbiterio/miembro/miembro_detail.html"
    context_object_name = "miembro"

    def get_queryset(self):
        return _miembros_permitidos(self.request)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        m = self.object
        context["organos"] = Miembro_organo.objects.filter(id_miembro=m).select_related("id_organo", "id_cargo", "id_estado")
        context["asistencias"] = Asistente.objects.filter(id_miembro=m).select_related("id_asamblea", "id_estado") \
            .order_by("-id_asamblea__fecha_inicio")
        context["postulaciones"] = Postulado.objects.filter(id_miembro=m).select_related("id_organo", "id_cargo", "id_asamblea")
        # Módulo nuevo de postulaciones y moderación de iglesias
        context["candidaturas"] = Candidato.objects.filter(miembro=m).select_related(
            "eleccion__asamblea", "eleccion__organo", "eleccion__cargo").order_by("-eleccion__asamblea__fecha_inicio")
        context["moderaciones"] = ModeracionIglesia.objects.filter(moderador=m).select_related("iglesia")
        for mo in context["organos"]:
            mo.vigente = reglas_organo.es_vigente(mo)
        context["vigentes"] = sum(1 for mo in context["organos"] if mo.vigente)
        context["total_postulaciones"] = context["candidaturas"].count() + context["postulaciones"].count()
        context["consistorios"] = reglas_consistorio.resumen_miembro(m)
        return context


class MiembroFormMixin(LoginRequiredMixin):
    model = Miembro
    form_class = MiembroForm
    template_name = "presbiterio/miembro/miembro_form.html"

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        presbiterio_id = self.request.session.get("presbiterio_id")
        kwargs["organizacion"] = Presbiterio.objects.filter(pk=presbiterio_id).first() if presbiterio_id else None
        return kwargs

    def form_valid(self, form):
        # Miembro y (si aplica) usuario nuevo se guardan juntos o no se guarda nada
        with transaction.atomic():
            response = super().form_valid(form)
        messages.success(self.request, self.mensaje_exito.format(miembro=self.object))
        return response

    def get_success_url(self):
        return reverse("miembro_detail", kwargs={"pk": self.object.pk})


class MiembroCreateView(MiembroFormMixin, CreateView):
    mensaje_exito = "Miembro {miembro} creado correctamente."

    def dispatch(self, request, *args, **kwargs):
        if request.user.is_authenticated and not request.session.get("presbiterio_id") and not request.user.is_superuser:
            messages.error(request, "Su usuario no está asociado a un presbiterio.")
            return redirect("miembro_list")
        return super().dispatch(request, *args, **kwargs)

    def get_initial(self):
        activo = Estado_miembro.objects.filter(codigo="A").first()
        return {"id_estado": activo.pk} if activo else {}


class MiembroUpdateView(MiembroFormMixin, UpdateView):
    mensaje_exito = "Miembro {miembro} actualizado correctamente."

    def get_queryset(self):
        return _miembros_permitidos(self.request)


class MiembroDeleteView(LoginRequiredMixin, DeleteView):
    model = Miembro
    template_name = "presbiterio/miembro/miembro_confirm_delete.html"
    context_object_name = "miembro"
    success_url = reverse_lazy("miembro_list")

    def get_queryset(self):
        return _miembros_permitidos(self.request)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["relaciones"] = relaciones_miembro(self.object)
        return context

    def form_valid(self, form):
        # Borrar en cascada eliminaría asistencias, votos, actas y postulaciones: se bloquea
        if relaciones_miembro(self.object):
            messages.error(self.request, "No se puede eliminar: el miembro tiene registros asociados. "
                                         "Cámbielo a un estado inactivo.")
            return redirect("miembro_detail", pk=self.object.pk)
        nombre = str(self.object)
        response = super().form_valid(form)
        messages.success(self.request, f"Miembro {nombre} eliminado.")
        return response


#-----------------------------------------------------------------
#                       MOCIONES
#----------------------------------------------------------------



from . import mociones as reglas_mocion


class ListaMocion(LoginRequiredMixin, TemplateView):
    """Tablero de mociones de una asamblea: listado (principales + derivadas) y detalle."""
    template_name = "presbiterio/mocion/tablero_mociones.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        asambleas = _asambleas_del_presbiterio(self.request).order_by("-fecha_inicio")
        asamblea = get_object_or_404(asambleas, pk=self.kwargs["pkasamblea"])
        context.update({
            "asamblea": asamblea,
            "asambleas": asambleas,
            "datos": reglas_mocion.estado_json(asamblea),
            "organos": Organo.objects.filter(organizacion_id=asamblea.organizacion_id, presenta_mocion=True)
                       .order_by("descripcion"),
        })
        return context


@login_required(login_url='/presbiterio/login/')
@require_POST
def accion_mocion(request, pkasamblea, accion, pk=None):
    """crear | derivada | activar | desactivar | retirar | descripcion | eliminar. Devuelve el estado completo."""
    asamblea = get_object_or_404(_asambleas_del_presbiterio(request), pk=pkasamblea)
    try:
        datos = json.loads(request.body or "{}")
        assert isinstance(datos, dict)
    except (ValueError, AssertionError):
        return JsonResponse({"status": "error", "message": "Datos inválidos."}, status=400)
    mocion = get_object_or_404(Mocion, pk=pk, id_asamblea=asamblea) if pk else None
    acciones = {
        "crear": lambda: reglas_mocion.crear_principal(asamblea, datos, request.user),
        "derivada": lambda: reglas_mocion.crear_derivada(mocion, datos, request.user),
        "activar": lambda: reglas_mocion.activar(mocion),
        "desactivar": lambda: reglas_mocion.desactivar(mocion),
        "retirar": lambda: reglas_mocion.retirar(mocion),
        "descripcion": lambda: reglas_mocion.actualizar_descripcion(mocion, datos.get("descripcion")),
        "eliminar": lambda: reglas_mocion.eliminar(mocion),
    }
    mensajes = {"crear": "Moción registrada.", "derivada": "Moción derivada creada y activada.",
                "activar": "Moción activada.", "desactivar": "Moción desactivada.",
                "retirar": "Moción retirada.", "descripcion": "Descripción actualizada.",
                "eliminar": "Moción eliminada."}
    if accion not in acciones or (accion != "crear" and mocion is None):
        return JsonResponse({"status": "error", "message": "Acción no válida."}, status=400)
    try:
        resultado = acciones[accion]()
    except ValidationError as e:
        return JsonResponse({"status": "error", "message": " ".join(e.messages)}, status=400)
    return JsonResponse({"status": "success", "message": mensajes[accion],
                         # Solo al crear se envía el id, para seleccionar la moción nueva en el tablero
                         "id": resultado.id if accion in ("crear", "derivada") else None,
                         **reglas_mocion.estado_json(asamblea)})


class DetalleMocion(LoginRequiredMixin,DetailView):
    model = Mocion
    context_object_name = 'mocion'
    template_name = 'mocion/mocion.html'



class CrearMocion(LoginRequiredMixin,CreateView):
    """Obsoleta: las mociones se crean en el tablero de mociones."""
    model = Mocion
    template_name = 'mocion/mocion_form.html'

    def dispatch(self, request, *args, **kwargs):
        return redirect("mociones", pkasamblea=self.kwargs["pkasamblea"])

    fields = ['titulo', 'mocion','observacion','id_tipo','id_estado','id_tipo_presenta','id_organo_presenta','id_asistente_presenta']

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        asamblea= Asamblea.objects.filter(id=self.kwargs["pkasamblea"]).first()
        context["asamblea"] = asamblea

        context["asistentes_relacionados"] = Asistente.objects.filter(id_asamblea=asamblea,id_estado__codigo='A')


        return context

    def form_valid(self, form):
        asamblea = get_object_or_404(Asamblea, id=self.kwargs["pkasamblea"])
        form.instance.id_asamblea=asamblea
        form.instance.encurso = "False"

        return  super(CrearMocion, self).form_valid(form)


    def get_form(self, form_class=None):
        form = super().get_form(form_class)
        form.fields['id_asistente_presenta'].required = False
        form.fields['id_organo_presenta'].required = False
        return form

    def get_success_url(self):
        return reverse_lazy('mociones', kwargs={'pkasamblea': self.kwargs.get('pkasamblea')})


class EditarMocion(LoginRequiredMixin, UpdateView):
    """Obsoleta: las mociones se editan en el tablero de mociones."""
    model = Mocion
    template_name = 'mocion/mocion_editar_form.html'

    def dispatch(self, request, *args, **kwargs):
        mocion = get_object_or_404(Mocion, pk=self.kwargs["pk"])
        return redirect("mociones", pkasamblea=mocion.id_asamblea_id)

    fields = ['titulo', 'mocion','observacion','id_tipo','id_estado','id_tipo_presenta','id_organo_presenta','id_asistente_presenta', 'encurso']

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        instemp = get_object_or_404(Mocion, id=self.kwargs["pk"])
        context["asamblea"] = Asamblea.objects.get(id=instemp.id_asamblea.id)
        context["asistentes_relacionados"] = Asistente.objects.filter(id_asamblea=context["asamblea"] ,id_estado__codigo='A')
        return context

    def form_valid(self, form):
        instancia = form.instance  # Obtenemos la moción actual

        # Si se marca como 'encurso', primero aseguramos que no haya otra moción activa
        if instancia.encurso:
            Mocion.objects.filter(id_asamblea=instancia.id_asamblea, encurso=True).exclude(id=instancia.id).update(encurso=False)

        return  super(EditarMocion, self).form_valid(form)


    def get_success_url(self):
        instemp = Mocion.objects.filter(id=self.kwargs["pk"]).first()
        return reverse_lazy('mociones', kwargs={'pkasamblea': instemp.id_asamblea.id})



class EliminarMocion(LoginRequiredMixin,DeleteView):
    """Obsoleta: las mociones se eliminan en el tablero de mociones."""
    model = Mocion
    template_name = 'mocion/mocion_confirm_delete.html'

    def dispatch(self, request, *args, **kwargs):
        mocion = get_object_or_404(Mocion, pk=self.kwargs["pk"])
        return redirect("mociones", pkasamblea=mocion.id_asamblea_id)
    context_object_name = 'mocion'
    fields = '__all__'
    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        instemp = Mocion.objects.filter(id=self.kwargs["pk"]).first()
        context["asamblea"] = Asamblea.objects.get(id=instemp.id_asamblea.id)
        return context

    def get_success_url(self):
        instemp=Mocion.objects.filter(id=self.kwargs["pk"]).first()
        return reverse_lazy('mociones', kwargs={'pkasamblea': instemp.id_asamblea.id})



#-----------------------------------------------------------------
#                       VOTACION
#----------------------------------------------------------------

class Votacion(LoginRequiredMixin, ListView):
    model = Asamblea
    template_name = 'votacion/votacion.html'
    context_object_name = 'votacion'



    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)

        asamblea = Asamblea.objects.filter(finalizada=False).first()
        context['asamblea'] = asamblea

        if not context['asamblea']:
            context['msg_return'] = "No hay Asamblea disponible"
        elif not context['asamblea'].habilita_votacion:
            context['msg_return'] = "La votación no está habilitada"
        else:
            if not Asistente.objects.filter(id_asamblea=asamblea.id, id_estado__codigo=1):
               context['msg_return'] = "Usted se encuentra INACTIVO en la asamblea"


        return context

    def get(self, request, *args, **kwargs):
        # Obtener la asamblea activa
        asamblea = Asamblea.objects.filter(finalizada=False).first()


        if asamblea:
            if asamblea.id_sesion and asamblea.id_sesion.codigo == '4' and asamblea.habilita_votacion \
                    and reglas_accesos_votar(request):  # Mocion
                return redirect('mi_votacion')   # módulo de asistente de votación (si lo tiene en su perfil)
            elif asamblea.id_sesion and asamblea.id_sesion.codigo == '5' and asamblea.habilita_votacion:  # Votacion
                return redirect(reverse_lazy('votacion-postulacion', kwargs={'pkasamblea': asamblea.id}))

        # Si no hay redirección, seguir con el flujo normal
        return super().get(request, *args, **kwargs)


#-----------------------------------------------------------------
#                       VOTACION MOCION
#----------------------------------------------------------------

class Votacion_a_mocion(LoginRequiredMixin, CreateView, forms.ModelForm ):
    model = Votacion_mocion
    template_name = 'votacion/votacion_mocion_form.html'
    context_object_name = 'Votacion_mocion'

    form_class = VotacionMocionForm

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)

        # Obtener la asamblea activa
        asamblea = Asamblea.objects.filter(finalizada=False,id=self.kwargs["pkasamblea"]).first()
        context['asamblea'] = asamblea
        context['mocion'] = Mocion.objects.filter(id_asamblea=asamblea.id, encurso=True).first()

        return context


    def get(self, request, *args, **kwargs):
        # Obtener la asamblea activa
        asamblea = Asamblea.objects.filter(finalizada=False).first()

        if asamblea:

            if asamblea.id_sesion and asamblea.id_sesion.codigo == '4' and asamblea.habilita_votacion: #Mocion
                mocion = Mocion.objects.filter(id_asamblea=asamblea.id, encurso=True).first()
                votacion_mocion = Votacion_mocion.objects.filter(id_mocion=mocion.id, id_asistente__id_miembro__id_usuario=self.request.user.id).first()

                if votacion_mocion:
                    return redirect(reverse_lazy('resultado-votacion-mocion', kwargs={'pkasamblea': asamblea.id}))

        return super().get(request, *args, **kwargs)


    def form_valid(self, form):
        asamblea = get_object_or_404(Asamblea, id=self.kwargs["pkasamblea"])
        form.instance.id_asamblea=asamblea

        mocion=Mocion.objects.filter(id_asamblea=asamblea.id, encurso=True).first()
        form.instance.id_mocion = mocion

        asistente=   get_object_or_404(Asistente, id_miembro__id_usuario=self.request.user)
        form.instance.id_asistente =  asistente

        return  super(Votacion_a_mocion, self).form_valid(form)

    def get_success_url(self):
        return reverse_lazy('resultado-votacion-mocion', kwargs={'pkasamblea': self.kwargs.get('pkasamblea')})



class Resultado_Votacion_mocion(LoginRequiredMixin, ListView):
    model = Votacion_mocion
    template_name = 'votacion/resultado_votacion_mocion.html'
    context_object_name = 'Resultado'


    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)

        # Obtener la asamblea activa
        asamblea = Asamblea.objects.filter(finalizada=False,id=self.kwargs["pkasamblea"]).first()
        context['asamblea'] = asamblea
        mocion = Mocion.objects.filter(id_asamblea=asamblea.id, encurso=True).first()
        context['mocion'] = mocion

        context['votacionFavor'] = Votacion_mocion.objects.filter(id_asamblea=asamblea.id, id_mocion=mocion.id, id_opcion__codigo=1).count()
        context['votacionContra'] = Votacion_mocion.objects.filter(id_asamblea=asamblea.id, id_mocion=mocion.id, id_opcion__codigo=2).count()
        context['votacionBlanco']  = Votacion_mocion.objects.filter(id_asamblea=asamblea.id, id_mocion=mocion.id, id_opcion__codigo=3).count()

        context['count'] = context['votacionFavor']+context['votacionContra']+context['votacionBlanco']

        context['countVotantes']  =  Asistente.objects.filter(id_asamblea=asamblea.id, id_estado__codigo=1).count()


        datosGrafica = [
            {"nombre": "A favor", "valor": context['votacionFavor']},
            {"nombre": "En contra", "valor": context['votacionContra']},
            {"nombre": "En Blanco", "valor": context['votacionBlanco']},
         ]
        context['datosGrafica'] = datosGrafica

        total_votos_validos = context['votacionFavor'] + context['votacionContra']

        if total_votos_validos == 0:
            context['resultado_aprobacion']='nula'
            context['msg_resultado_aprobacion'] = "No hay suficientes votos para decidir"
        else:

            porcentaje_a_favor = (context['votacionFavor'] / total_votos_validos) * 100

            if porcentaje_a_favor >= mocion.id_tipo.umbral_aprobacion:
                context['resultado_aprobacion']='aporbada'
                context['msg_resultado_aprobacion'] = "Mocion Aprobada"
            else:
                context['resultado_aprobacion'] = 'rechazada'
                context['msg_resultado_aprobacion'] = "Mocion Rechazada"







        return context


    def get(self, request, *args, **kwargs):
        # Obtener la asamblea activa
        asamblea = Asamblea.objects.filter(finalizada=False).first()

        if asamblea:
            if asamblea.id_sesion and asamblea.id_sesion.codigo == '4' and asamblea.habilita_votacion:
                mocion = Mocion.objects.filter(id_asamblea=asamblea.id, encurso=True).first()
                votacion_mocion = Votacion_mocion.objects.filter(id_mocion=mocion.id, id_asistente__id_miembro__id_usuario=self.request.user.id).first()
                if not votacion_mocion:
                    return redirect(reverse_lazy('votacion-mocion', kwargs={'pkasamblea': asamblea.id}))

        return super().get(request, *args, **kwargs)



#-----------------------------------------------------------------
#                       VOTACION POSTULACION
#----------------------------------------------------------------
class Votacion_a_postulacion(LoginRequiredMixin, ListView):
    model = Asamblea
    template_name = 'votacion/votacion_postulacion.html'
    context_object_name = 'votacion'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)

        # Obtener la asamblea activa
        asamblea = Asamblea.objects.filter(finalizada=False).first()
        context['asamblea'] = asamblea

        return context




#-----------------------------------------------------------------
#                       Acta
#----------------------------------------------------------------

# ====== ACTAS DE LOS ÓRGANOS ======
# Solo gestiona quien es miembro vigente del órgano con cargo de secretario o moderador (presbiterio/actas.py).
from . import actas as reglas_acta


def _organo_gestionable(request, organo_id):
    organo = get_object_or_404(Organo, pk=organo_id)
    if not reglas_acta.puede_gestionar(request.user, organo):
        raise PermissionDenied("Solo el secretario o el moderador del órgano gestionan sus actas.")
    return organo


def _acta_gestionable(request, pk):
    acta = get_object_or_404(Acta.objects.select_related("id_organo"), pk=pk)
    _organo_gestionable(request, acta.id_organo_id)
    return acta


class OrganoListView(LoginRequiredMixin, ListView):
    """Órganos donde el usuario es secretario o moderador."""
    template_name = 'presbiterio/actas/organos.html'
    context_object_name = 'organos'

    def get_queryset(self):
        return reglas_acta.organos_gestionables(self.request.user).annotate(num_actas=Count("acta"))

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["cargos"] = reglas_acta.cargos_del_usuario(self.request.user)
        return context


class ActaListView(LoginRequiredMixin, PaginadoConfigurable, ListView):
    template_name = 'presbiterio/actas/lista.html'
    context_object_name = 'actas'

    def get_queryset(self):
        self.organo = _organo_gestionable(self.request, self.kwargs["organo_id"])
        qs = Acta.objects.filter(id_organo=self.organo).prefetch_related("archivos")
        q = (self.request.GET.get("q") or "").strip()
        if q:
            filtro = Q(titulo__icontains=q) | Q(asunto__icontains=q) | Q(conclusiones__icontains=q) | Q(lugar__icontains=q)
            if q.isdigit():
                filtro |= Q(numero=int(q))
            qs = qs.filter(filtro)
        return qs

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context.update({"organo": self.organo, "q": self.request.GET.get("q", ""),
                        "siguiente": reglas_acta.siguiente_numero(self.organo)})
        return context


class ActaCreateView(LoginRequiredMixin, CreateView):
    model = Acta
    form_class = ActaForm
    template_name = 'presbiterio/actas/form.html'

    def dispatch(self, request, *args, **kwargs):
        if request.user.is_authenticated:
            self.organo = _organo_gestionable(request, kwargs["organo_id"])
        return super().dispatch(request, *args, **kwargs)

    def get_initial(self):
        return {"fecha": timezone.localdate()}

    def form_valid(self, form):
        self.object = reglas_acta.crear_acta(self.organo, form, self.request.user)
        messages.success(self.request, f"Acta N.º {self.object.numero} creada. Ahora cargue el archivo del acta.")
        return redirect("acta_detail", pk=self.object.pk)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context.update({"organo": self.organo, "numero": reglas_acta.siguiente_numero(self.organo)})
        return context


class ActaUpdateView(LoginRequiredMixin, UpdateView):
    model = Acta
    form_class = ActaForm
    template_name = 'presbiterio/actas/form.html'

    def get_object(self, queryset=None):
        acta = _acta_gestionable(self.request, self.kwargs["pk"])
        if acta.id_organo_id != self.kwargs.get("organo_id", acta.id_organo_id):
            raise Http404
        if acta.confirmada:
            raise PermissionDenied("El acta está confirmada: desconfírmela para modificarla.")
        return acta

    def form_valid(self, form):
        messages.success(self.request, "Acta actualizada.")
        form.save()
        return redirect("acta_detail", pk=self.object.pk)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context.update({"organo": self.object.id_organo, "numero": self.object.numero})
        return context


class ActaDeleteView(LoginRequiredMixin, View):
    def post(self, request, pk):
        acta = _acta_gestionable(request, pk)
        organo_id = acta.id_organo_id
        try:
            reglas_acta.eliminar_acta(acta)
            messages.success(request, f"Acta N.º {acta.numero} eliminada.")
        except ValidationError as e:
            messages.error(request, " ".join(e.messages))
            return redirect("acta_detail", pk=pk)
        return redirect("acta_list", organo_id=organo_id)


class ActaDetailView(LoginRequiredMixin, DetailView):
    """Datos de la reunión, archivo del acta y archivos de soporte."""
    template_name = 'presbiterio/actas/detalle.html'
    context_object_name = 'acta'

    def get_object(self, queryset=None):
        return _acta_gestionable(self.request, self.kwargs["pk"])

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        archivos = list(self.object.archivos.select_related("subido_por"))
        for a in archivos:
            a.nombre_mostrar, a.tamano_mostrar = reglas_acta.nombre_archivo(a), reglas_acta.tamano_archivo(a)
        context.update({
            "organo": self.object.id_organo,
            "archivo_acta": next((a for a in archivos if a.principal), None),
            "soportes": [a for a in archivos if not a.principal],
            "extensiones": reglas_acta.EXTENSIONES, "acepta": reglas_acta.ACEPTA,
            "tamano_maximo_mb": reglas_acta.TAMANO_MAXIMO_MB,
        })
        return context


class ArchivoSubirView(LoginRequiredMixin, View):
    """accion=acta (archivo del acta, reemplaza el anterior) | soportes (varios)."""
    def post(self, request, pk):
        acta = _acta_gestionable(request, pk)
        try:
            if request.POST.get("accion") == "acta":
                reglas_acta.cargar_archivo_acta(acta, request.FILES.get("archivo"), request.user)
                messages.success(request, "Archivo del acta cargado.")
            else:
                docs = reglas_acta.cargar_soportes(acta, request.FILES.getlist("archivos"), request.POST.get("descripcion"), request.user)
                messages.success(request, f"{len(docs)} archivo{'s' if len(docs) != 1 else ''} de soporte cargado{'s' if len(docs) != 1 else ''}.")
        except ValidationError as e:
            messages.error(request, " ".join(e.messages))
        return redirect("acta_detail", pk)


class ArchivoActaDeleteView(LoginRequiredMixin, View):
    def post(self, request, pk):
        archivo = get_object_or_404(ArchivoActa.objects.select_related("id_acta"), pk=pk)
        _organo_gestionable(request, archivo.id_acta.id_organo_id)
        try:
            reglas_acta.eliminar_archivo(archivo)
            messages.success(request, "Archivo eliminado.")
        except ValidationError as e:
            messages.error(request, " ".join(e.messages))
        return redirect("acta_detail", archivo.id_acta_id)


class ArchivoActaDescargarView(LoginRequiredMixin, View):
    def get(self, request, pk):
        archivo = get_object_or_404(ArchivoActa.objects.select_related("id_acta"), pk=pk)
        _organo_gestionable(request, archivo.id_acta.id_organo_id)
        try:
            return FileResponse(archivo.archivo.open("rb"), filename=reglas_acta.nombre_archivo(archivo))
        except FileNotFoundError:
            raise Http404("El archivo no se encuentra en el servidor.")


class ActaConfirmarView(LoginRequiredMixin, View):
    valor = True

    def post(self, request, pk):
        acta = _acta_gestionable(request, pk)
        try:
            reglas_acta.confirmar(acta, self.valor)
            messages.success(request, "Acta confirmada." if self.valor else "Acta desconfirmada: se puede modificar.")
        except ValidationError as e:
            messages.error(request, " ".join(e.messages))
        return redirect("acta_detail", pk=pk)


class ActaDesConfirmarView(ActaConfirmarView):
    valor = False

#-----------------------------------------------------------------
#                       POSTULACION
#----------------------------------------------------------------

def chunk_queryset(queryset, chunk_size=2):
    """Devuelve una lista de listas, cada sublista con 'chunk_size' elementos."""
    for i in range(0, len(queryset), chunk_size):
        yield queryset[i:i + chunk_size]

class PostulacionAllOrgansView(TemplateView):
    template_name = 'postulacion/postulacion_list_all.html'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)

        # Filtramos los órganos según tus criterios:
        # - elegible_asamblea = True
        # - estado del órgano "Activo" (ajusta según tu modelo, p.e. id_estado__codigo="AC")
        # - presenta_mocion = True
        organos = Organo.objects.filter(
            elegible_asamblea=True,
            id_estado__codigo='AC',  # o id_estado__codigo='AC'
            estado_postulacion=0, #0: en postulacion, 1: en Cola para votacion, 2: ya se hizo la votacion
        )

        # Convertimos el queryset en chunks de 2 (o las columnas que quieras)
        organos_en_pares = list(chunk_queryset(organos, chunk_size=2))

        context['organos_en_pares'] = organos_en_pares
        context['asamblea'] = Asamblea.objects.filter(finalizada=False).first()
        return context

#====Vista para buscar miembros vía AJAX
class MemberSearchView(View):
    def get(self, request, organo_id):
        query = request.GET.get('q', '')
        # Se buscan miembros cuyo nombre o apellido contenga la consulta
        organo = get_object_or_404(Organo, pk=organo_id)
        miembros = Miembro.objects.filter(organizacion_id=organo.organizacion_id).filter(
            Q(nombre__icontains=query) | Q(apellido__icontains=query)
        )
        results = []
        for m in miembros:
            results.append({
                'id': m.id,
                'nombre': m.nombre,
                'apellido': m.apellido,
            })
        return JsonResponse(results, safe=False)

#====Vista para obtener cargos (opcional)
class CargoForMemberView(View):
    def get(self, request, miembro_id):
        # Ejemplo: retornar todos los cargos (o filtrar según lógica)
        from .models import Cargo_organo
        cargos = Cargo_organo.objects.all()
        results = []
        for c in cargos:
            results.append({'id': c.id, 'descripcion': c.descripcion})
        return JsonResponse(results, safe=False)




#====Vista para crear un postulado vía AJAX
class CreatePostuladoView(CreateView):
    model = Postulado
    fields = ['id_miembro', 'id_cargo']

    def post(self, request, *args, **kwargs):
        organo_id = self.kwargs.get('organo_id')
        organo = get_object_or_404(Organo, pk=organo_id)
        data = json.loads(request.body)
        miembro_id = data.get('id_miembro')
        cargo_id = data.get('id_cargo')
        asamblea=  get_object_or_404(Asamblea, finalizada=False)

        if not (miembro_id and cargo_id):
            return HttpResponseBadRequest("Faltan datos")
        postulado = Postulado.objects.create(
            id_asamblea=asamblea,
            id_organo=organo,
            id_miembro_id=miembro_id,
            id_cargo_id=cargo_id
        )
        response_data = {
            'id': postulado.id,
            'miembro': f"{postulado.id_miembro.nombre} {postulado.id_miembro.apellido}",
            'cargo': postulado.id_cargo.descripcion,
        }
        return JsonResponse(response_data)
#========= Eliminar Posulado
class DeletePostuladoView(View):
    def post(self, request, organo_id, postulado_id):
        # Se asume que validas que el postulado pertenezca a organo_id
        postulado = get_object_or_404(Postulado, pk=postulado_id, id_organo_id=organo_id)
        postulado.delete()
        return JsonResponse({'status': 'ok'})

#=======
class PostuladoListJSONView(View):
    def get(self, request, organo_id):
        asamblea = get_object_or_404(Asamblea, finalizada=False)
        organo = get_object_or_404(Organo, pk=organo_id)
        #postulados = organo.postulados.all()  # Asumiendo 'related_name="postulados"' en Postulado
        postulados = Postulado.objects.filter(id_asamblea=asamblea, id_organo=organo)

        data = []
        for p in postulados:
            data.append({
                'id': p.id,
                'miembro': f"{p.id_miembro.nombre} {p.id_miembro.apellido}",
                'cargo': p.id_cargo.descripcion,
            })
        return JsonResponse(data, safe=False)

#==================================
#                           Registrar viotación de postulacion
#==================================
class ListPostuladoVotarView(LoginRequiredMixin, View):
    template_name = "postulacion/list_postulados_votar.html"

    def get(self, request):
        asamblea = get_object_or_404(Asamblea, finalizada=False)

        organo = Organo.objects.filter(estado_postulacion=1).first()
        if organo:
            return HttpResponse("No se puede votar.", status=400)

        # Verificar si el usuario YA votó en este órgano
        ya_voto = VotacionPostulado.objects.filter(
            id_postulado__id_organo=organo,
            id_asamblea=asamblea,
            id_usuario=request.user
        ).exists()
        if ya_voto:
            # Si ya votó, redirigir a la página de gracias
            return redirect("grafica_votos", organo.id)

        # Mostrar la lista de postulados
        postulados = Postulado.objects.filter(id_asamblea=asamblea,id_organo=organo)
        return render(request, self.template_name, {
            'organo': organo,
            'postulados': postulados
        })

    def post(self, request):
        asamblea = get_object_or_404(Asamblea, finalizada=False)
        organo = Organo.objects.filter(estado_postulacion=1).first()
        if organo:
            return HttpResponse("No se puede votar.", status=400)

        # Validación en POST para evitar doble voto (por si alguien salta la pantalla)
        ya_voto = VotacionPostulado.objects.filter(
            id_postulado__id_organo=organo,
            id_asamblea=asamblea,
            id_usuario=request.user
        ).exists()
        if ya_voto:
            return redirect("grafica_votos", organo.id)

        postulado_id = request.POST.get('postulado_id')
        if not postulado_id:
            return HttpResponse("No se seleccionó un postulado.", status=400)

        # Registrar la votación
        VotacionPostulado.objects.create(
            id_postulado_id=postulado_id,
            id_asamblea=asamblea,
            id_usuario=request.user
        )
        return redirect("gracias_voto")
#==================================
#                           GRafica Votacion
#==================================
@xframe_options_exempt
def Grafica_votos(request, organo_id):
    # Obtenemos el órgano mediante el ID
    organo = get_object_or_404(Organo, id=organo_id)
    asamblea = get_object_or_404(Asamblea, finalizada=False)

    # Filtramos los postulados del órgano y anotamos la cantidad de votos para cada uno.
    # Se asume que la relación de VotacionPostulado en Postulado es 'votacionpostulado_set'
    postulados = Postulado.objects.filter(id_asamblea=asamblea,id_organo=organo) \
        .annotate(total_votes=Count('votacionpostulado'))

    # Creamos las listas para etiquetas y datos.
    labels = [postulado.id_miembro.nombre for postulado in postulados]
    data = [postulado.total_votes for postulado in postulados]

    context = {
        'organo': organo,
        'postulados': postulados,
        'labels': labels,
        'data': data,
    }



    return render(request, 'postulacion/grafica_votos.html', context)


#==================================
#                           Habilitar organos para postulacion
#==================================


class OrganoPostulacionListView(TemplateView):
    template_name = 'postulacion/organo_habilitar_postulacion_list.html'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        organos = Organo.objects.filter(
            elegible_asamblea=True,
            id_estado__codigo='AC',  # o id_estado__codigo='AC'
        )

        #organos = Organo.objects.all().prefetch_related('postulados')
        context['organos'] = organos
        return context

class TogglePostulacionStateView(View):
    def post(self, request, organo_id):
        organo = get_object_or_404(Organo, pk=organo_id)
        asamblea = get_object_or_404(Asamblea, finalizada=False)
        if organo.estado_postulacion == 0:
            # 1) Buscar si hay otro órgano en estado 1
            organos_en_votacion = Organo.objects.filter(estado_postulacion=1).exclude(pk=organo_id)
            # 2) Poner esos órganos en estado 0
            for o in organos_en_votacion:
                o.estado_postulacion = 0
                o.save()
            # 3) Ahora sí, poner el órgano actual en 1
            organo.estado_postulacion = 1
            organo.save()

        elif organo.estado_postulacion == 1:
            postulados = Postulado.objects.filter(id_asamblea=asamblea,id_organo=organo)

            for p in postulados:
                # Cantidad de votos que no son "conteo_final"
                # (Suponiendo que cada fila sin conteo_final es un voto individual)
                votos = VotacionPostulado.objects.filter(id_postulado=p, conteo_final__isnull=True).count()

                # 2) Guardar el total en el postulado
                p.total_votos = votos
                p.save()

                # 3) Crear un nuevo registro en VotacionPostulado con el conteo final

                #VotacionPostulado.objects.create(
                #    id_postulado=p,
                #    id_usuario=request.user,  # O un usuario "sistema"
                 #   conteo_final=votos
                #)


            # 4) Finalmente, poner estado_postulacion=2


            organo.estado_postulacion = 2  # Cerrar votación

        organo.save()
        return redirect('organo_habilitar_postulacion_list')


#============ Elegir los postulados votaodos
class ElegirPostuladosView(View):
    def post(self, request, organo_id):


        organo = get_object_or_404(Organo, pk=organo_id)
        ids_elegidos = request.POST.getlist('postulados_elegidos')  # lista de strings

        Postulado.objects.filter(id_organo=organo).exclude(pk__in=ids_elegidos).update(elegido=False)

        # 1) Marcar como elegido los postulados seleccionados
        for p_id in ids_elegidos:
            p = get_object_or_404(Postulado, pk=p_id, id_organo=organo)
            p.elegido = True
            p.save()

        # 2) Si quieres desmarcar los no seleccionados, podrías hacerlo aquí
        #    Postulado.objects.filter(id_organo=organo).exclude(pk__in=ids_elegidos).update(elegido=False)

        # 3) Redirigir de vuelta a la misma gráfica (iframe)
        return HttpResponseRedirect(reverse('grafica_votos', args=[organo_id]))


#==================================
#                           Reportes
#==================================

class ReporteOrganoListView(ListView):
    model = Organo
    template_name = 'reportes/reporte_organo_list.html'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        organos = Organo.objects.filter(
            elegible_asamblea=True,
            id_estado__codigo='AC',  # o id_estado__codigo='AC'
        )

        #organos = Organo.objects.all().prefetch_related('postulados')
        context['organos'] = organos
        return context


class ReportePostuladosOrganoView(View):
    template_name = 'reportes/reporte_organo_posulados.html'

    def get(self, request, organo_id):
        organo = get_object_or_404(Organo, pk=organo_id)
        # 1) Obtener miembros del órgano (con su cargo)
        miembros_organo = Miembro_organo.objects.filter(id_organo=organo).select_related('id_miembro', 'id_cargo')

        # 2) Obtener postulados del órgano
        postulados = Postulado.objects.filter(id_organo=organo).select_related('id_miembro', 'id_cargo')

        context = {
            'organo': organo,
            'miembros_organo': miembros_organo,
            'postulados': postulados,
        }
        return render(request, self.template_name, context)

#-----------------------------------------------------------------
#                       ÓRGANOS: GESTIÓN
#----------------------------------------------------------------
from . import organos as reglas_organo
from .forms import OrganoForm, MiembroOrganoForm, OrganoCargoFormSet
from .models import Tipo_organo, Estado_organo, Cargo_organo, Estado_miembro_organo


def _organos_permitidos(request):
    qs = Organo.objects.select_related("id_tipo", "id_estado", "organizacion")
    presbiterio_id = request.session.get("presbiterio_id")
    if presbiterio_id:
        return qs.filter(organizacion_id=presbiterio_id)
    return qs if request.user.is_superuser else qs.none()


def _presbiterio_en_sesion(request):
    presbiterio_id = request.session.get("presbiterio_id")
    return Presbiterio.objects.filter(pk=presbiterio_id).first() if presbiterio_id else None


def _presbiterio_actual(request):
    """Presbiterio activo de la sesión; si no hay, 404. (El superusuario del sistema primero elige uno.)"""
    presbiterio = _presbiterio_en_sesion(request)
    if not presbiterio or not presbiterio.activo:
        raise Http404("No hay un presbiterio activo en su sesión.")
    return presbiterio


class GestionOrganoListView(LoginRequiredMixin, PaginadoConfigurable, ListView):
    model = Organo
    template_name = "presbiterio/organo/organo_list.html"
    context_object_name = "organos"

    def get_queryset(self):
        qs = _organos_permitidos(self.request).annotate(
            vigentes=Count("miembro_organo", filter=reglas_organo.filtro_vigentes("miembro_organo__"))
        ).prefetch_related("cargos_requeridos__cargo").order_by("descripcion")
        q = self.request.GET.get("q", "").strip()
        if q:
            qs = qs.filter(Q(descripcion__icontains=q) | Q(codigo__icontains=q))
        if self.request.GET.get("tipo"):
            qs = qs.filter(id_tipo_id=self.request.GET["tipo"])
        if self.request.GET.get("estado"):
            qs = qs.filter(id_estado_id=self.request.GET["estado"])
        return qs

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        filtros = self.request.GET.copy()
        filtros.pop("page", None)
        presb = _presbiterio_en_sesion(self.request)
        context.update({
            "q": self.request.GET.get("q", ""),
            "tipo_sel": self.request.GET.get("tipo", ""),
            "estado_sel": self.request.GET.get("estado", ""),
            "tipos": Tipo_organo.objects.filter(organizacion=presb) if presb else Tipo_organo.objects.all(),
            "estados": Estado_organo.objects.all(),
            "filtros_url": filtros.urlencode(),
            "total": context["paginator"].count,
        })
        return context


class GestionOrganoFormMixin(LoginRequiredMixin):
    model = Organo
    form_class = OrganoForm
    template_name = "presbiterio/organo/organo_form.html"
    success_url = reverse_lazy("gestion_organo_list")

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs["organizacion"] = _presbiterio_en_sesion(self.request)
        return kwargs

    def get_formset(self):
        """Cargos requeridos del órgano (cuántos miembros deben tener cada cargo)."""
        if not hasattr(self, "_formset"):
            datos = self.request.POST if self.request.method == "POST" else None
            self._formset = OrganoCargoFormSet(datos, instance=getattr(self, "object", None) or Organo(), prefix="cargos")
        return self._formset

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["cargos_formset"] = self.get_formset()
        return context

    def form_valid(self, form):
        formset = self.get_formset()
        formset.total_miembros = form.cleaned_data.get("cantidad_miembros")
        if not formset.is_valid():
            return self.form_invalid(form)
        with transaction.atomic():
            self.object = form.save()
            formset.instance = self.object
            formset.save()
        messages.success(self.request, self.mensaje_exito.format(organo=self.object))
        return redirect(self.get_success_url())


class GestionOrganoCreateView(GestionOrganoFormMixin, CreateView):
    mensaje_exito = "Órgano {organo} creado correctamente."

    def dispatch(self, request, *args, **kwargs):
        if request.user.is_authenticated and not request.session.get("presbiterio_id") and not request.user.is_superuser:
            messages.error(request, "Su usuario no está asociado a un presbiterio.")
            return redirect("gestion_organo_list")
        return super().dispatch(request, *args, **kwargs)

    def get_initial(self):
        activo = Estado_organo.objects.filter(codigo=reglas_organo.CODIGO_ORGANO_ACTIVO).first()
        return {"id_estado": activo.pk} if activo else {}

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        presb = _presbiterio_en_sesion(self.request)
        context["sin_tipos"] = bool(presb) and not Tipo_organo.objects.filter(organizacion=presb).exists()
        return context


class GestionOrganoUpdateView(GestionOrganoFormMixin, UpdateView):
    mensaje_exito = "Órgano {organo} actualizado correctamente."

    def get_queryset(self):
        return _organos_permitidos(self.request)


class GestionOrganoDeleteView(LoginRequiredMixin, DeleteView):
    model = Organo
    template_name = "presbiterio/organo/organo_confirm_delete.html"
    context_object_name = "organo"
    success_url = reverse_lazy("gestion_organo_list")

    def get_queryset(self):
        return _organos_permitidos(self.request)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["relaciones"] = reglas_organo.relaciones_organo(self.object)
        return context

    def form_valid(self, form):
        # El borrado en cascada eliminaría actas, postulaciones, mociones y miembros: se bloquea
        if reglas_organo.relaciones_organo(self.object):
            messages.error(self.request, "No se puede eliminar: el órgano tiene registros asociados. "
                                         "Cámbielo a un estado inactivo.")
            return redirect("gestion_organo_list")
        nombre = str(self.object)
        response = super().form_valid(form)
        messages.success(self.request, f"Órgano {nombre} eliminado.")
        return response


#-----------------------------------------------------------------
#                       ÓRGANOS: MIEMBROS
#----------------------------------------------------------------

class MiembrosOrganoView(LoginRequiredMixin, TemplateView):
    """Selector de órgano + gestión de sus miembros."""
    template_name = "presbiterio/organo/miembros_organo.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        organos = _organos_permitidos(self.request).order_by("descripcion")
        context["organos"] = organos
        if "organo_id" not in self.kwargs:
            return context
        organo = get_object_or_404(organos, pk=self.kwargs["organo_id"])
        form = MiembroOrganoForm(organo=organo)
        context.update({
            "organo": organo,
            "datos": reglas_organo.estado_json(organo),
            "miembros_opciones": [
                {"id": m.id, "d": f"{m.apellido}, {m.nombre} ({m.identificacion}) · {m.id_tipo}"}
                for m in form.fields["id_miembro"].queryset.select_related("id_tipo").order_by("apellido", "nombre")
            ],
            "cargos": Cargo_organo.objects.all(),
            "estados": Estado_miembro_organo.objects.all(),
            "hoy": reglas_organo.hoy().isoformat(),
            # años de un período (configuración del presbiterio), para sugerir la fecha de fin
            "periodo_anios": getattr(ConfiPresbiterio.objects.filter(presbiterio_id=organo.organizacion_id).first(),
                                     "periodo_miembros_organo", None),
        })
        return context

    def get(self, request, *args, **kwargs):
        if "organo_id" not in kwargs:
            primero = _organos_permitidos(request).order_by("descripcion").first()
            if primero:
                return redirect("miembros_organo", organo_id=primero.pk)
        return super().get(request, *args, **kwargs)


def _organo_para_miembros(request, organo_id):
    return get_object_or_404(_organos_permitidos(request), pk=organo_id)


@login_required(login_url='/presbiterio/login/')
@require_POST
def miembro_organo_guardar(request, organo_id):
    """Crea (sin 'id') o actualiza (con 'id') un miembro del órgano."""
    organo = _organo_para_miembros(request, organo_id)
    try:
        datos = json.loads(request.body or "{}")
        assert isinstance(datos, dict)
    except (ValueError, AssertionError):
        return JsonResponse({"status": "error", "message": "Datos inválidos."}, status=400)

    instancia = None
    if datos.get("id"):
        instancia = get_object_or_404(Miembro_organo, pk=datos["id"], id_organo=organo)
    campos = {k: (datos.get(k) or "") for k in MiembroOrganoForm.Meta.fields}
    form = MiembroOrganoForm(campos, instance=instancia, organo=organo)
    if not form.is_valid():
        errores = {campo: [str(e) for e in lista] for campo, lista in form.errors.items()}
        return JsonResponse({"status": "error", "message": "Revise los datos del formulario.",
                             "errores": errores}, status=400)
    mo = form.save()
    accion = "actualizado" if instancia else "agregado"
    return JsonResponse({"status": "success", "message": f"{mo.id_miembro} {accion}.",
                         **reglas_organo.estado_json(organo)})


@login_required(login_url='/presbiterio/login/')
@require_POST
def miembro_organo_finalizar(request, organo_id, pk):
    """Termina el período hoy (conserva el historial)."""
    organo = _organo_para_miembros(request, organo_id)
    mo = get_object_or_404(Miembro_organo, pk=pk, id_organo=organo)
    hoy = reglas_organo.hoy()
    if not reglas_organo.es_vigente(mo):
        return JsonResponse({"status": "error", "message": "El período ya había terminado."}, status=400)
    if mo.fecha_inicio > hoy:
        return JsonResponse({"status": "error", "message": "El período aún no ha comenzado; elimínelo si no aplica."}, status=400)
    mo.fecha_fin = hoy
    mo.save(update_fields=["fecha_fin"])
    return JsonResponse({"status": "success", "message": f"Período de {mo.id_miembro} finalizado.",
                         **reglas_organo.estado_json(organo)})


@login_required(login_url='/presbiterio/login/')
@require_POST
def miembro_organo_eliminar(request, organo_id, pk):
    """Borra el registro (para corregir errores de digitación)."""
    organo = _organo_para_miembros(request, organo_id)
    mo = get_object_or_404(Miembro_organo, pk=pk, id_organo=organo)
    nombre = str(mo.id_miembro) if mo.id_miembro else "El registro"
    mo.delete()
    return JsonResponse({"status": "success", "message": f"{nombre} fue eliminado del órgano.",
                         **reglas_organo.estado_json(organo)})


#-----------------------------------------------------------------
#                       SESIONES: CONFIGURACIÓN
#----------------------------------------------------------------
from django.contrib import messages
from django.core.exceptions import ValidationError
from django.db import transaction
from django.views.decorators.http import require_POST
from .models import Sesion
from .forms import SesionForm


def _asambleas_abiertas_tablero(request):
    """Asambleas del presbiterio en estado «Abierta» (y no finalizadas), la más reciente primero."""
    qs = Asamblea.objects.filter(finalizada=False).select_related("id_estado").order_by("-fecha_inicio", "-id")
    presbiterio_id = request.session.get("presbiterio_id")
    if presbiterio_id:
        qs = qs.filter(organizacion_id=presbiterio_id)
    return [a for a in qs if a.id_estado_id and asistencia.normalizar(a.id_estado.descripcion).startswith("abiert")]


def _asamblea_activa(request):
    """
    Asamblea que maneja el tablero (y la votación): una asamblea abierta del presbiterio. Si hay varias,
    la elegida en el tablero (se recuerda en la sesión del usuario); si no, la más reciente.
    """
    abiertas = _asambleas_abiertas_tablero(request)
    elegida = request.session.get("tablero_asamblea_id")
    return next((a for a in abiertas if a.id == elegida), abiertas[0] if abiertas else None)


def _asambleas_permitidas(request):
    qs = Asamblea.objects.all()
    presbiterio_id = request.session.get("presbiterio_id")
    if presbiterio_id:
        qs = qs.filter(organizacion_id=presbiterio_id)
    return qs


class ListaSesiones(LoginRequiredMixin, ListView):
    model = Sesion
    template_name = "presbiterio/sesion/sesion_list.html"
    context_object_name = "sesiones"

    def get_queryset(self):
        self.asamblea = get_object_or_404(_asambleas_permitidas(self.request), pk=self.kwargs["pkasamblea"])
        return self.asamblea.sesiones.prefetch_related("pausas", "actividades__actividad", "verificaciones_quorum")

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["asamblea"] = self.asamblea
        # Asistentes de cada sesión = los de su última verificación de quórum
        for s in context["sesiones"]:
            verificaciones = sorted(s.verificaciones_quorum.all(), key=lambda v: (v.fecha, v.id))
            s.num_asistentes = verificaciones[-1].presentes if verificaciones else 0
        return context


class AsistentesSesionView(LoginRequiredMixin, DetailView):
    """Asistentes asociados a una sesión (por verificación de quórum), agrupados por tipo de miembro."""
    model = Sesion
    template_name = "presbiterio/sesion/sesion_asistentes.html"
    context_object_name = "sesion"

    def get_queryset(self):
        return Sesion.objects.select_related("asamblea").filter(asamblea__in=_asambleas_permitidas(self.request))

    def get_context_data(self, **kwargs):
        from . import asistencia
        context = super().get_context_data(**kwargs)
        sesion = self.object
        desde = asistencia.asociados_sesion(sesion)
        asociados = list(Asistente.objects.filter(id__in=desde)
                         .select_related("id_miembro__id_tipo", "id_estado", "id_tipo"))
        for a in asociados:
            a.desde = desde[a.id]
        context.update({
            "asamblea": sesion.asamblea,
            "grupos": asistencia.agrupar_por_tipo(asociados),
            "total": len(asociados),
            "verificaciones": sesion.verificaciones_quorum.order_by("fecha", "id"),
            "ultima": sesion.ultima_verificacion_quorum,
            "anterior": Sesion.objects.filter(asamblea=sesion.asamblea, numero__lt=sesion.numero).order_by("-numero").first(),
            "siguiente": Sesion.objects.filter(asamblea=sesion.asamblea, numero__gt=sesion.numero).order_by("numero").first(),
        })
        return context


class SesionAsambleaMixin(LoginRequiredMixin):
    """Comparte la carga de la asamblea y el paso de 'asamblea' al formulario."""
    model = Sesion
    form_class = SesionForm
    template_name = "presbiterio/sesion/sesion_form.html"

    def get_asamblea(self):
        raise NotImplementedError

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs["asamblea"] = self.get_asamblea()
        return kwargs

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["asamblea"] = self.get_asamblea()
        return context

    def get_success_url(self):
        return reverse("sesiones", kwargs={"pkasamblea": self.get_asamblea().pk})


class CrearSesion(SesionAsambleaMixin, CreateView):
    def get_asamblea(self):
        if not hasattr(self, "_asamblea"):
            self._asamblea = get_object_or_404(_asambleas_permitidas(self.request), pk=self.kwargs["pkasamblea"])
        return self._asamblea

    def get_initial(self):
        return {"fecha_programada": self.get_asamblea().fecha_inicio}

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        # Solo informativo: el número real se asigna al guardar
        ultimo = self.get_asamblea().sesiones.aggregate(m=models.Max("numero"))["m"] or 0
        context["proximo_numero"] = ultimo + 1
        return context

    def form_valid(self, form):
        if self.get_asamblea().finalizada:
            form.add_error(None, "La asamblea está finalizada; no se pueden agregar sesiones.")
            return self.form_invalid(form)
        form.instance.asamblea = self.get_asamblea()
        return super().form_valid(form)


class EditarSesion(SesionAsambleaMixin, UpdateView):
    def get_queryset(self):
        return Sesion.objects.filter(asamblea__in=_asambleas_permitidas(self.request))

    def get_asamblea(self):
        # UpdateView ya cargó self.object en get()/post()
        return self.object.asamblea


class EliminarSesion(LoginRequiredMixin, DeleteView):
    model = Sesion
    template_name = "presbiterio/sesion/sesion_confirm_delete.html"
    context_object_name = "sesion"

    def get_queryset(self):
        return Sesion.objects.filter(asamblea__in=_asambleas_permitidas(self.request))

    def form_valid(self, form):
        if self.object.estado != Sesion.PROGRAMADA:
            messages.error(self.request, "Solo se pueden eliminar sesiones que aún no se han iniciado.")
            return redirect(self.get_success_url())
        return super().form_valid(form)

    def get_success_url(self):
        return reverse("sesiones", kwargs={"pkasamblea": self.object.asamblea_id})


#-----------------------------------------------------------------
#                       TABLERO DE LA ASAMBLEA
#----------------------------------------------------------------

@login_required(login_url='/presbiterio/login/')
def tablero_asamblea(request):
    if request.GET.get("asamblea", "").isdigit():
        request.session["tablero_asamblea_id"] = int(request.GET["asamblea"])
        return redirect("tablero_asamblea")
    asamblea = _asamblea_activa(request)
    sesiones = []
    sesion_activa = None
    if asamblea:
        sesiones = list(asamblea.sesiones.prefetch_related("pausas", "actividades__actividad", "verificaciones_quorum"))
        sesion_activa = next((s for s in sesiones if s.es_activa), None)

    pausa_abierta = sesion_activa.pausa_abierta if sesion_activa else None
    actividad_en_curso = sesion_activa.actividad_en_curso if sesion_activa else None
    quorum = sesion_activa.ultima_verificacion_quorum if sesion_activa else None
    return render(request, 'presbiterio/asamblea/asamblea_tablero.html', {
        'asamblea': asamblea,
        'sesiones': sesiones,
        'sesion_activa': sesion_activa,
        'pausa_abierta': pausa_abierta,
        'actividad_en_curso': actividad_en_curso,
        'quorum': quorum,
        'quorum_ok': bool(quorum and quorum.aprobado),
        # Segundos calculados en el servidor; el JS solo los incrementa (evita desfase de reloj)
        'segundos_efectivos': int(sesion_activa.duracion_efectiva().total_seconds()) if sesion_activa else 0,
        'segundos_pausa_actual': int(pausa_abierta.duracion.total_seconds()) if pausa_abierta else 0,
        'actividades': Sesion_asamblea.objects.all(),
        'estados_asamblea': Estado_asamblea.objects.all(),
        'mocion_tratamiento': reglas_mocion.en_tratamiento(asamblea) if asamblea else None,
        'actividad_es_mocion': bool(asamblea) and reglas_votacion.es_actividad_mocion(asamblea.id_sesion),
        'hay_mocion_activa': bool(asamblea) and Mocion.objects.filter(id_asamblea=asamblea, activa=True).exists(),
        'proceso_votacion': reglas_votacion.proceso_json(reglas_votacion.proceso_abierto(asamblea)) if asamblea else None,
        'modalidades_votacion': ProcesoVotacion.MODALIDADES,
        # Postulaciones
        'postulacion_activa': reglas_post.activa_json(asamblea) if asamblea else None,
        'actividad_es_postulacion': bool(asamblea) and reglas_vpost.es_actividad_postulacion(asamblea.id_sesion),
        'proceso_postulacion': reglas_vpost.proceso_json(reglas_vpost.proceso_abierto(asamblea)) if asamblea else None,
        # Informes
        'informe_activo': reglas_informe.activo_json(asamblea) if asamblea else None,
        'actividad_es_informe': bool(asamblea) and reglas_informe.es_actividad_informe(asamblea.id_sesion),
        # Encabezado y cierre de la asamblea
        'asambleas_abiertas': _asambleas_abiertas_tablero(request),
        'cierre': reglas_cierre.resumen(asamblea) if asamblea else None,
    })


@login_required(login_url='/presbiterio/login/')
@require_POST
def cerrar_asamblea(request):
    """Cierra la asamblea del tablero (estado «Cerrada»). Exige que no haya sesión activa ni votación abierta."""
    asamblea = _asamblea_activa(request)
    if not asamblea or str(asamblea.id) != request.POST.get("asamblea"):
        return JsonResponse({"status": "error", "message": "La asamblea ya no está abierta en el tablero."}, status=400)
    try:
        reglas_cierre.cerrar(asamblea, request.user)
    except ValidationError as e:
        return _json_error(e)
    request.session.pop("tablero_asamblea_id", None)
    return JsonResponse({"status": "success", "message": f"La asamblea «{asamblea}» quedó cerrada."})


@login_required(login_url='/presbiterio/login/')
@require_POST
def accion_sesion(request, pk, accion):
    """Iniciar / pausar / reanudar / cerrar una sesión desde el tablero."""
    acciones = {"iniciar", "pausar", "reanudar", "cerrar"}
    if accion not in acciones:
        return JsonResponse({"status": "error", "message": "Acción no válida"}, status=400)

    try:
        with transaction.atomic():
            # select_for_update evita que dos clics simultáneos dupliquen la acción
            sesion = get_object_or_404(
                Sesion.objects.select_for_update().filter(asamblea__in=_asambleas_permitidas(request)),
                pk=pk,
            )
            if accion == "pausar":
                sesion.pausar(request.user, request.POST.get("motivo", "").strip()[:200])
            else:
                getattr(sesion, accion)(request.user)
    except ValidationError as e:
        return JsonResponse({"status": "error", "message": " ".join(e.messages)}, status=400)

    return JsonResponse({
        "status": "success",
        "estado": sesion.estado,
        "estado_display": sesion.get_estado_display(),
    })


@login_required(login_url='/presbiterio/login/')
def quorum_sesion(request, pk):
    """GET: asistentes activos para verificar quórum. POST: registra los presentes y evalúa."""
    from . import asistencia
    sesion = get_object_or_404(
        Sesion.objects.select_related("asamblea").filter(asamblea__in=_asambleas_permitidas(request)), pk=pk)
    if request.method == "GET":
        return JsonResponse({"status": "success", **asistencia.datos_quorum(sesion)})
    if request.method != "POST":
        return JsonResponse({"status": "error", "message": "Método no permitido"}, status=405)
    try:
        ids = [int(i) for i in json.loads(request.body or "{}").get("asistentes", [])]
    except (ValueError, TypeError, AttributeError):
        return JsonResponse({"status": "error", "message": "Datos inválidos."}, status=400)
    try:
        with transaction.atomic():
            sesion = Sesion.objects.select_for_update().get(pk=sesion.pk)
            v = asistencia.verificar_quorum(sesion, ids, request.user)
    except ValidationError as e:
        return JsonResponse({"status": "error", "message": " ".join(e.messages)}, status=400)
    mensaje = (f"Hay quórum: {v.presentes} de {v.total_activos} presentes."
               if v.aprobado else
               f"No hay quórum: {v.presentes} de {v.total_activos} presentes (se requieren {v.requeridos}).")
    return JsonResponse({"status": "success", "message": mensaje, "quorum": asistencia.verificacion_json(v)})


def _exigir_sesion_en_curso(asamblea):
    return asamblea and asamblea.sesiones.filter(estado=Sesion.EN_CURSO).exists()


@login_required(login_url='/presbiterio/login/')
@require_POST
def actualizar_sesion_asamblea(request):
    """Cambia la ACTIVIDAD en curso (catálogo Sesion_asamblea) y la registra en la sesión activa."""
    sesion_id = request.POST.get("sesion_id")  # id del catálogo Sesion_asamblea (nombre heredado)
    asamblea = _asamblea_activa(request)
    actividad = Sesion_asamblea.objects.filter(id=sesion_id).first()
    if not asamblea or not actividad:
        return JsonResponse({"status": "error", "message": "Solicitud inválida"}, status=400)
    try:
        with transaction.atomic():
            sesion = Sesion.objects.select_for_update().filter(
                asamblea=asamblea, estado=Sesion.EN_CURSO
            ).first()
            if not sesion:
                return JsonResponse({"status": "error", "message": "Debe haber una sesión en curso para cambiar la actividad."}, status=400)
            sesion.registrar_actividad(actividad, request.user)
    except ValidationError as e:
        return JsonResponse({"status": "error", "message": " ".join(e.messages)}, status=400)
    return JsonResponse({"status": "success", "message": f"Actividad '{actividad}' registrada en {sesion}"})


from django.utils import timezone
from . import votacion as reglas_votacion
from .models import ProcesoVotacion


def _json_error(e):
    return JsonResponse({"status": "error", "message": " ".join(e.messages) if hasattr(e, "messages") else str(e)}, status=400)


@login_required(login_url='/presbiterio/login/')
@require_POST
def actualizar_habilitacion_votacion(request):
    """Habilita (según la actividad en curso) o deshabilita la votación."""
    asamblea = _asamblea_activa(request)
    if not asamblea:
        return JsonResponse({"status": "error", "message": "No hay asamblea activa"}, status=400)
    try:
        if asamblea.habilita_votacion:
            reglas_votacion.deshabilitar(asamblea, request.user)
        else:
            reglas_votacion.habilitar(asamblea, request.user)
    except ValidationError as e:
        return _json_error(e)
    asamblea.refresh_from_db()
    return JsonResponse({"status": "success", "habilita_votacion": asamblea.habilita_votacion})


def _proceso_de_la_asamblea(request):
    asamblea = _asamblea_activa(request)
    proceso = reglas_votacion.proceso_abierto(asamblea) if asamblea else None
    return asamblea, proceso


@login_required(login_url='/presbiterio/login/')
@require_POST
def votacion_modalidad(request):
    _, proceso = _proceso_de_la_asamblea(request)
    if not proceso:
        return JsonResponse({"status": "error", "message": "No hay una votación abierta."}, status=400)
    try:
        datos = json.loads(request.body or "{}")
        reglas_votacion.cambiar_modalidad(proceso, datos.get("modalidad"))
    except (ValueError, AttributeError):
        return JsonResponse({"status": "error", "message": "Datos inválidos."}, status=400)
    except ValidationError as e:
        return _json_error(e)
    return JsonResponse({"status": "success", "message": f"Modalidad: {proceso.get_modalidad_display()}.",
                         "proceso": reglas_votacion.proceso_json(proceso)})


@login_required(login_url='/presbiterio/login/')
@require_POST
def votacion_reiniciar(request):
    """Repite la votación de la moción: descarta el intento actual y abre uno nuevo."""
    _, proceso = _proceso_de_la_asamblea(request)
    if not proceso:
        return JsonResponse({"status": "error", "message": "No hay una votación abierta."}, status=400)
    try:
        nuevo = reglas_votacion.reiniciar(proceso, request.user)
    except ValidationError as e:
        return _json_error(e)
    return JsonResponse({"status": "success", "message": f"Votación reiniciada: intento {nuevo.intento}.",
                         "proceso": reglas_votacion.proceso_json(nuevo)})


@login_required(login_url='/presbiterio/login/')
def votacion_estado(request):
    """Estado de la votación abierta (la mesa lo consulta cada pocos segundos)."""
    _, proceso = _proceso_de_la_asamblea(request)
    return JsonResponse({"status": "success", "proceso": reglas_votacion.proceso_json(proceso)})


@login_required(login_url='/presbiterio/login/')
@require_POST
def votacion_registrar(request):
    _, proceso = _proceso_de_la_asamblea(request)
    if not proceso:
        return JsonResponse({"status": "error", "message": "No hay una votación abierta."}, status=400)
    try:
        datos = json.loads(request.body or "{}")
        assert isinstance(datos, dict)
        reglas_votacion.registrar_resultado(proceso, datos, request.user)
    except (ValueError, AssertionError):
        return JsonResponse({"status": "error", "message": "Datos inválidos."}, status=400)
    except ValidationError as e:
        return _json_error(e)
    mensaje = ("Moción aprobada por unanimidad." if proceso.unanimidad else
               f"Moción {'aprobada' if proceso.aprobada else 'no aprobada'}: "
               f"{proceso.a_favor} a favor, {proceso.en_contra} en contra, {proceso.en_blanco} en blanco.")
    return JsonResponse({"status": "success", "message": mensaje})


#-----------------------------------------------------------------
#                 MÓDULO DE ASISTENTE DE VOTACIÓN
#----------------------------------------------------------------

def _estado_asistente(request):
    asistente, sesion, motivo = reglas_votacion.asistente_habilitado(request.user)
    proceso = reglas_votacion.proceso_abierto(asistente.id_asamblea) if asistente else None
    voto = proceso.votos.filter(asistente=asistente).first() if proceso else None
    # Postulación: solo si no hay una votación de moción abierta (nunca hay dos abiertas a la vez)
    proceso_post = reglas_vpost.proceso_abierto(asistente.id_asamblea) if asistente and not proceso else None
    return {
        "habilitado": bool(asistente), "motivo": motivo,
        "asistente": asistente.id_miembro.nombre_completo if asistente and asistente.id_miembro else "",
        "sesion": str(sesion) if sesion else "",
        "proceso": reglas_votacion.proceso_json(proceso, con_votos=False),
        "mi_voto": {"opcion": reglas_votacion.opcion_de(voto),
                    "opcion_display": reglas_votacion.OPCIONES_VOTO.get(reglas_votacion.opcion_de(voto), ""),
                    "hora": timezone.localtime(voto.creado).strftime("%H:%M:%S")} if voto else None,
        "postulacion": reglas_vpost.proceso_json(proceso_post, con_votos=False),
        "mi_voto_postulacion": reglas_vpost.mi_voto_json(proceso_post, asistente),
    }, asistente, proceso or proceso_post


def reglas_accesos_votar(request):
    """El usuario tiene el módulo «Mi votación»."""
    from . import accesos
    return accesos.puede(request, "mi_votacion")


@login_required(login_url='/presbiterio/login/')
def mi_votacion(request):
    estado, _, _ = _estado_asistente(request)
    return render(request, "presbiterio/votacion/mi_votacion.html", {"estado": estado})


@login_required(login_url='/presbiterio/login/')
def mi_votacion_estado(request):
    estado, _, _ = _estado_asistente(request)
    return JsonResponse({"status": "success", **estado})


@login_required(login_url='/presbiterio/login/')
@require_POST
def mi_votacion_votar(request):
    _, asistente, proceso = _estado_asistente(request)
    if not asistente:
        return JsonResponse({"status": "error", "message": "Usted no está asociado al quórum de la sesión activa."}, status=403)
    if not proceso:
        return JsonResponse({"status": "error", "message": "No hay una votación abierta."}, status=400)
    try:
        datos = json.loads(request.body or "{}")
        assert isinstance(datos, dict)
        if isinstance(proceso, ProcesoVotacion):
            reglas_votacion.votar(proceso, asistente, datos)
        else:
            reglas_vpost.votar(proceso, asistente, datos)
    except (ValueError, AssertionError):
        return JsonResponse({"status": "error", "message": "Datos inválidos."}, status=400)
    except ValidationError as e:
        return _json_error(e)
    estado, _, _ = _estado_asistente(request)
    return JsonResponse({"status": "success", "message": "Su voto fue registrado.", **estado})


@login_required(login_url='/presbiterio/login/')
@require_POST
def actualizar_estado_asamblea(request):
    estado_id = request.POST.get("estado_id")
    asamblea = _asamblea_activa(request)
    estado_asamble = Estado_asamblea.objects.filter(id=estado_id).first()
    if not asamblea or not estado_asamble:
        return JsonResponse({"status": "error", "message": "Solicitud inválida"}, status=400)

    finalizada = estado_asamble.codigo == "4"  # Finalizar
    if finalizada and asamblea.sesiones.filter(estado__in=Sesion.ESTADOS_ACTIVOS).exists():
        return JsonResponse({"status": "error", "message": "Cierre la sesión activa antes de finalizar la asamblea."}, status=400)

    asamblea.finalizada = finalizada
    asamblea.id_estado = estado_asamble
    if finalizada:
        asamblea.habilita_votacion = False
    asamblea.save()
    return JsonResponse({"status": "success", "message": "Estado de asamblea actualizado correctamente"})




#==================================
#   Estadisticas de las iglesias
#==================================


@login_required(login_url='/presbiterio/login/')
def reportes_estadistica_presbiterio(request):

    presbiterio = _presbiterio_actual(request)   # el de la sesión (también el que eligió el superusuario del sistema)



    anio = request.GET.get("anio")

    if not anio:
        anio = date.today().year

    nombre_iglesia = request.GET.get("iglesia")
    if nombre_iglesia:
        iglesias = Iglesia.objects.filter(nombre__icontains=nombre_iglesia,
                                          presbiterio=presbiterio,
                                            activa=True
                                            )
    else:
        iglesias = Iglesia.objects.filter(
            presbiterio=presbiterio,
            activa=True
        )


    reportes = ReporteAnualIglesia.objects.filter(
        iglesia__presbiterio=presbiterio,
        anio=anio
    )

    reportesi = ReporteAnualIglesia.objects.filter(
        iglesia__presbiterio=presbiterio,
        anio=anio
    ).select_related("iglesia")

    reportes_dict = {
        r.iglesia_id: r
        for r in reportes
    }

    data = []

    for i in iglesias:
        reporte = reportes_dict.get(i.id)

        data.append({
            "iglesia": i,
            "reporte": reporte,
            "tiene_reporte": bool(reporte)
        })


    anio_actual = date.today().year
    puede_recordar = int(anio) in [anio_actual, anio_actual - 1]

    data = paginar(request, data)
    return render(request, "reportes/estadisticas_anual/list_reporte.html", {
        "data": data, "pagina": data,
        "anio": int(anio),
        "current_year": date.today().year,
        "puede_recordar": puede_recordar
    })

@login_required(login_url='/presbiterio/login/')
def ver_reporte_estadistica_iglesia(request, pk):

    reporte = get_object_or_404(ReporteAnualIglesia, pk=pk)

    return render(request, "reportes/estadisticas_anual/ver_reporte.html", {
        "r": reporte
    })


@login_required(login_url='/presbiterio/login/')
def crear_reporte__estadistica_presbiterio(request, iglesia_id, anio):

    iglesia = get_object_or_404(Iglesia, id=iglesia_id)

    if request.method == "POST":
        form = ReporteAnualForm(request.POST, iglesia=iglesia)

        if form.is_valid():
            reporte = form.save(commit=False)
            reporte.iglesia = iglesia
            reporte.anio = anio
            reporte.save()
            return redirect("reportes_estadistica_presbiterio")

    else:
        form = ReporteAnualForm(
            initial={"anio": anio},
            iglesia=iglesia
        )


    form.iglesia=iglesia
    hay_anios = len(form.fields["anio"].choices) > 0

    return render(request, "reportes/estadisticas_anual/reporte_presb_form.html", {
        "form": form,
        "iglesia": iglesia,
        "hay_anios":hay_anios
    })


#==================================
#   Resumen anual
#==================================
@login_required(login_url='/presbiterio/login/')
def resumen_estadistica_anual_presbiterio(request):

    anio = int(request.GET.get("anio", date.today().year))

    presbiterio = _presbiterio_actual(request)   # el de la sesión (también el que eligió el superusuario del sistema)


    iglesias = Iglesia.objects.filter(
        presbiterio=presbiterio,
        activa=True
    )



    reportes = ReporteAnualIglesia.objects.filter(
        iglesia__presbiterio=presbiterio,
        anio=anio
    )

    #reportes2 = ReporteAnualIglesia.objects.filter(iglesia__presbiterio=presbiterio,
    #    anio=anio
    #).select_related("iglesia")


    total_iglesias = iglesias.count()
    total_reportaron = reportes.count()
    total_no_reportaron = total_iglesias - total_reportaron

    totales = reportes.aggregate(
        miembros_inicio=Sum("miembros_inicio"),
        miembros_ganados=Sum("miembros_ganados"),
        miembros_perdidos=Sum("miembros_perdidos"),
        miembros_final=Sum("miembros_final"),
        miembros_activos=Sum("miembros_activos"),
        promedio_escuela=Sum("promedio_escuela"),
        diezmos_ofrendas=Sum("diezmos_ofrendas"),
        aportes_presbiterio=Sum("aportes_presbiterio"),
        otros_gastos=Sum("otros_gastos"),
    )

    return render(request, "reportes/estadisticas_anual/resumen_estadistica_anual.html", {
        "anio": anio,
        "total_iglesias": total_iglesias,
        "total_reportaron": total_reportaron,
        "total_no_reportaron": total_no_reportaron,
        "totales": totales,
        "reportes": reportes,
        "current_year": date.today().year
    })





@login_required(login_url='/presbiterio/login/')
def exportar_excel_resumen_estadistica_anual(request, anio):

    wb = Workbook()
    ws = wb.active
    ws.title = "Reporte"

    ws.append(["Resumen Presbiterio", anio])

    ws.append(["Total iglesias", request.GET.get("total_iglesias")])
    ws.append(["Reportaron", request.GET.get("total_reportaron")])
    ws.append(["No reportaron", request.GET.get("total_no_reportaron")])

    ws.append([])
    ws.append(["Indicador", "Total"])

    # debes recalcular o reutilizar lógica
    totales = obtener_totales_resumen_estadistica_anual(request, anio)

    for k, v in totales.items():
        ws.append([k, v])

    response = HttpResponse(
        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )
    response["Content-Disposition"] = f"attachment; filename=reporte_{anio}.xlsx"

    wb.save(response)
    return response



@login_required(login_url='/presbiterio/login/')
def exportar_pdf_resumen_estadistica_anual(request, anio):

    response = HttpResponse(content_type="application/pdf")
    response["Content-Disposition"] = f"attachment; filename=reporte_{anio}.pdf"

    doc = SimpleDocTemplate(response)
    styles = getSampleStyleSheet()

    data = []

    data.append(["Indicador", "Total"])

    totales = obtener_totales_resumen_estadistica_anual(request, anio)

    for k, v in totales.items():
        data.append([k, v])

    elements = [
        Paragraph(f"Resumen Presbiterio {anio}", styles["Title"]),
        Table(data)
    ]

    doc.build(elements)

    return response

@login_required(login_url='/presbiterio/login/')
def obtener_totales_resumen_estadistica_anual(request, anio):

    presbiterio = _presbiterio_actual(request)   # el de la sesión (también el que eligió el superusuario del sistema)


    reportes = ReporteAnualIglesia.objects.filter(
        iglesia__presbiterio=presbiterio,
        anio=anio
    )

    return reportes.aggregate(
        miembros_inicio=Sum("miembros_inicio"),
        miembros_ganados=Sum("miembros_ganados"),
        miembros_perdidos=Sum("miembros_perdidos"),
        miembros_final=Sum("miembros_final"),
        miembros_activos=Sum("miembros_activos"),
        promedio_escuela=Sum("promedio_escuela"),
        diezmos_ofrendas=Sum("diezmos_ofrendas"),
        aportes_presbiterio=Sum("aportes_presbiterio"),
        otros_gastos=Sum("otros_gastos"),
    )

@login_required(login_url='/presbiterio/login/')
def grafica_presbiterio_anio_anio(request):

    presbiterio = _presbiterio_actual(request)   # el de la sesión (también el que eligió el superusuario del sistema)


    config = ConfiPresbiterio.objects.filter(presbiterio=presbiterio).first()


    anio_actual = date.today().year
    # sin configuración registrada se usan 3 años (valor por defecto del modelo)
    anio_inicio = anio_actual - (config.cantidad_anios if config else 3)

    # 🔹 Traer reportes del presbiterio en rango
    reportes = ReporteAnualIglesia.objects.filter(
        iglesia__presbiterio=presbiterio,
        anio__gte=anio_inicio,
        anio__lte=anio_actual
    )

    # 🔹 Agrupar por año y sumar
    agrupados = reportes.values("anio").annotate(
        miembros_inicio=Sum("miembros_inicio"),
        miembros_final=Sum("miembros_final"),
        miembros_ganados=Sum("miembros_ganados"),
        miembros_perdidos=Sum("miembros_perdidos"),

        miembros_activos=Sum("miembros_activos"),
        promedio_escuela=Sum("promedio_escuela"),
        diezmos_ofrendas=Sum("diezmos_ofrendas"),
        aportes_presbiterio=Sum("aportes_presbiterio"),
        otros_gastos=Sum("otros_gastos"),
    )

    # 🔹 Convertir a diccionario para asegurar continuidad de años
    data_dict = {item["anio"]: item for item in agrupados}

    anios = []
    inicio = []
    final = []
    ganados = []
    perdidos = []

    mactivos = []
    promedioescuelas = []

    diezmos_ofrendas = []
    aportes_presbiterio = []
    otros_gastos = []


    for y in range(anio_inicio, anio_actual + 1):

        item = data_dict.get(y, {})

        anios.append(y)
        inicio.append(item.get("miembros_inicio") or 0)
        final.append(item.get("miembros_final") or 0)
        ganados.append(item.get("miembros_ganados") or 0)
        perdidos.append(item.get("miembros_perdidos") or 0)


        mactivos.append(item.get("miembros_activos") or 0)
        promedioescuelas.append(item.get("promedio_escuela") or 0)
        diezmos_ofrendas.append(float(item.get("diezmos_ofrendas") or 0))
        aportes_presbiterio.append(float(item.get("aportes_presbiterio") or 0))
        otros_gastos.append(float(item.get("otros_gastos") or 0))





    return render(request, "reportes/estadisticas_anual/grafica_pres_anio_anio.html", {
        "anios": anios,
        "inicio": inicio,
        "final": final,
        "ganados": ganados,
        "perdidos": perdidos,
        "anio_actual": anio_actual,
        "anio_inicio": anio_inicio,
        "mactivos": mactivos,
        "promedioescuelas": promedioescuelas,
        "diezmos_ofrendas": diezmos_ofrendas,
        "aportes_presbiterio": aportes_presbiterio,
        "otros_gastos": otros_gastos
    })



#***************** Recordatorio de reportes anuales a iglesia



@login_required(login_url='/presbiterio/login/')
def enviar_recordatorio_iglesia(request):

    iglesia_id = request.POST.get("iglesia_id")
    anio = request.POST.get("anio")

    iglesia = get_object_or_404(Iglesia, id=iglesia_id)

    # ⚠️ Validar que NO haya reporte
    if ReporteAnualIglesia.objects.filter(
        iglesia=iglesia,
        anio=anio
    ).exists():
        return JsonResponse({"error": "Ya tiene reporte"}, status=400)


    mensaje = f"""
    Estimanda iglesia  {iglesia},

    Recordatorio: Por favor envíe el reporte del año {anio}
    
    Bendiciones.
    """


    email = EmailMessage(
        subject="Recrdatorio reporte estadistico anual ",
        body=mensaje,
        to=[iglesia.correo]
    )
    email.send()


    return JsonResponse({"ok": True})



# ***********************
#      CRUD IGLESIA
# **********************

@login_required(login_url='/presbiterio/login/')
def iglesias_list(request):

    presbiterio = _presbiterio_actual(request)   # el de la sesión (también el que eligió el superusuario del sistema)


    q = request.GET.get("q", "").strip()
    categoria_id = request.GET.get("categoria")

    iglesias = Iglesia.objects.filter(
        presbiterio=presbiterio
    ).select_related("categoria", "iglesia_padre")

    # 🔍 filtro por nombre
    if q:
        iglesias = iglesias.filter(nombre__icontains=q)

    # 🏷️ filtro por categoría
    if categoria_id:
        iglesias = iglesias.filter(categoria_id=categoria_id)

    categorias = Categoria_iglesia.objects.filter(
        presbiterio=presbiterio
    )
    iglesias = paginar(request, iglesias.order_by("nombre"))
    return render(request, "iglesia_pres/iglesia_list.html", {
        "iglesias": iglesias, "pagina": iglesias,
        "categorias": categorias
    })


@login_required(login_url='/presbiterio/login/')
def iglesia_create(request):

    presbiterio = _presbiterio_actual(request)   # el de la sesión (también el que eligió el superusuario del sistema)


    if request.method == "POST":
        form = IglesiaForm(request.POST, presbiterio=presbiterio)

        if form.is_valid():
            iglesia = form.save(commit=False)
            iglesia.presbiterio = presbiterio
            iglesia.save()

            return redirect("iglesias_pres_list")

    else:
        form = IglesiaForm(presbiterio=presbiterio)

    return render(request, "iglesia_pres/iglesia_form.html", {
        "form": form
    })


@login_required(login_url='/presbiterio/login/')
def iglesia_edit(request, pk):

    presbiterio = _presbiterio_actual(request)   # el de la sesión (también el que eligió el superusuario del sistema)


    iglesia = get_object_or_404(
        Iglesia,
        pk=pk,
        presbiterio=presbiterio
    )

    if request.method == "POST":
        form = IglesiaForm(request.POST, instance=iglesia, presbiterio=presbiterio)

        if form.is_valid():
            form.save()
            return redirect("iglesias_pres_list")

    else:
        form = IglesiaForm(instance=iglesia, presbiterio=presbiterio)

    return render(request, "iglesia_pres/iglesia_form.html", {
        "form": form
    })

@login_required(login_url='/presbiterio/login/')
def iglesia_delete(request, pk):


    presbiterio = _presbiterio_actual(request)   # el de la sesión (también el que eligió el superusuario del sistema)

    iglesia = get_object_or_404(
        Iglesia,
        pk=pk,
        presbiterio=presbiterio
    )

    iglesia.delete()

    return redirect("iglesias_pres_list")




#-----------------------------------------------------------------
#                 CONFIGURACIÓN DEL PRESBITERIO
#----------------------------------------------------------------
from .forms import ConfiPresbiterioForm


@login_required(login_url='/presbiterio/login/')
def configuracion_presbiterio(request):
    """Edita el único registro de configuración del presbiterio en sesión (lo crea si no existe)."""
    presbiterio = _presbiterio_en_sesion(request)
    if not presbiterio:
        messages.error(request, "Su usuario no está asociado a un presbiterio.")
        return redirect("menu_principal_presbiterio")
    config = ConfiPresbiterio.objects.filter(presbiterio=presbiterio).first()
    banner_anterior = config.imagen_banner_presbiterio.name if config and config.imagen_banner_presbiterio else None
    logo_anterior = config.logo_presbiterio.name if config and config.logo_presbiterio else None
    form = ConfiPresbiterioForm(request.POST or None, request.FILES or None, instance=config)
    if request.method == "POST" and form.is_valid():
        config = form.save(commit=False)
        config.presbiterio = presbiterio
        # Imagen reemplazada o quitada: se borra la anterior (así la nueva conserva el nombre fijo del banner)
        if banner_anterior and ("imagen_banner_presbiterio" in request.FILES or not config.imagen_banner_presbiterio):
            config.imagen_banner_presbiterio.storage.delete(banner_anterior)
        if logo_anterior and ("logo_presbiterio" in request.FILES or not config.logo_presbiterio):
            config.logo_presbiterio.storage.delete(logo_anterior)
        config.save()
        guardar_banner_en_sesion(request, config)   # el encabezado muestra el banner nuevo de inmediato
        messages.success(request, "Configuración guardada.")
        return redirect("configuracion_presbiterio")
    return render(request, "presbiterio/configuracion/configuracion_form.html", {
        "form": form, "presbiterio": presbiterio, "nueva": config is None,
        # cada opción de votación con su descripción
        "opciones_votacion": [(r, ConfiPresbiterio.DESCRIPCION_TIPOS_VOTACION[r.data["value"]])
                              for r in form["tipo_votacion_postulacion"]],
        "voto_limitado": ConfiPresbiterio.VOTO_LIMITADO,
        "votaciones_en_curso": reglas_votacion.votaciones_en_curso(presbiterio.id),
    })


@login_required(login_url='/presbiterio/login/')
@require_POST
def desbloquear_votacion(request):
    """Cancela una votación que quedó abierta (o todas) en las asambleas del presbiterio en sesión."""
    presbiterio = _presbiterio_en_sesion(request)
    if not presbiterio:
        messages.error(request, "Su usuario no está asociado a un presbiterio.")
        return redirect("menu_principal_presbiterio")
    clave = request.POST.get("clave") or None
    try:
        n = reglas_votacion.desbloquear(presbiterio.id, request.user, clave)
    except ValidationError as e:
        messages.error(request, " ".join(e.messages))
    else:
        if n:
            messages.success(request, f"{'Se desbloqueó 1 votación' if n == 1 else f'Se desbloquearon {n} votaciones'}: "
                                      "quedó cancelada sin resultado y se puede volver a habilitar desde el tablero.")
        else:
            messages.info(request, "No había votaciones en curso.")
    return redirect(reverse("configuracion_presbiterio") + "#votaciones-en-curso")


#-----------------------------------------------------------------
#                 POSTULACIONES (configurar · hacer · votar)
#----------------------------------------------------------------


def _datos_json(request):
    datos = json.loads(request.body or "{}")
    if not isinstance(datos, dict):
        raise ValueError
    return datos


def _asambleas_abiertas(request):
    """Asambleas del presbiterio que no están cerradas (las únicas con postulaciones gestionables)."""
    return [a for a in _asambleas_del_presbiterio(request).select_related("id_estado").order_by("-fecha_inicio", "-numero")
            if not asistencia.esta_cerrada(a)]


def _asamblea_abierta(request, pkasamblea, paso):
    """La asamblea si no está cerrada; si lo está, None (y un mensaje) para volver al selector."""
    asamblea = get_object_or_404(_asambleas_del_presbiterio(request), pk=pkasamblea)
    if asistencia.esta_cerrada(asamblea):
        messages.error(request, f"La asamblea «{asamblea}» está cerrada: sus postulaciones se consultan en el reporte de postulaciones.")
        return None
    return asamblea


@login_required(login_url='/presbiterio/login/')
def postulacion_inicio(request, paso):
    """Selector de asamblea (solo las que no están cerradas) para configurar o hacer postulaciones."""
    destino = "postulacion_configurar" if paso == "configurar" else "postulacion_hacer"
    abiertas = _asambleas_abiertas(request)
    elegida = request.GET.get("asamblea")
    if elegida and any(str(a.id) == elegida for a in abiertas):
        return redirect(destino, pkasamblea=int(elegida))
    return render(request, "presbiterio/postulaciones/seleccionar.html", {
        "asambleas": abiertas, "paso": paso,
        "titulo": "Configurar postulaciones" if paso == "configurar" else "Hacer postulaciones"})


@login_required(login_url='/presbiterio/login/')
def postulacion_configurar(request, pkasamblea):
    """1. Configurar postulaciones: qué miembros de cada órgano dejan su puesto (vacantes)."""
    asamblea = _asamblea_abierta(request, pkasamblea, "configurar")
    if not asamblea:
        if request.method == "POST":
            return JsonResponse({"status": "error", "message": "La asamblea está cerrada."}, status=400)
        return redirect("postulacion_inicio_configurar")
    if request.method == "POST":
        try:
            n = reglas_post.guardar_configuracion(asamblea, _datos_json(request).get("vacantes") or [], request.user)
        except ValueError:
            return JsonResponse({"status": "error", "message": "Datos inválidos."}, status=400)
        except ValidationError as e:
            return _json_error(e)
        return JsonResponse({"status": "success", "message": f"Configuración guardada: {n} {'postulación' if n == 1 else 'postulaciones'} en total.",
                             **reglas_post.datos_configuracion(asamblea)})
    return render(request, "presbiterio/postulaciones/configurar.html",
                  {"asamblea": asamblea, "datos": reglas_post.datos_configuracion(asamblea),
                   "asambleas_abiertas": _asambleas_abiertas(request), "paso": "configurar"})


@login_required(login_url='/presbiterio/login/')
def postulacion_hacer(request, pkasamblea):
    """2. Hacer postulaciones: candidatos por órgano o por cargo, y activación de la que se vota."""
    asamblea = _asamblea_abierta(request, pkasamblea, "hacer")
    if not asamblea:
        return redirect("postulacion_inicio_hacer")
    return render(request, "presbiterio/postulaciones/hacer.html",
                  {"asamblea": asamblea, "datos": reglas_post.datos_postulaciones(asamblea),
                   "asambleas_abiertas": _asambleas_abiertas(request), "paso": "hacer"})


@login_required(login_url='/presbiterio/login/')
@require_POST
def postulacion_accion(request, pkasamblea, accion):
    """agregar | quitar | activar | desactivar. Devuelve el estado completo de las postulaciones."""
    asamblea = get_object_or_404(_asambleas_del_presbiterio(request), pk=pkasamblea)
    try:
        datos = _datos_json(request)
    except ValueError:
        return JsonResponse({"status": "error", "message": "Datos inválidos."}, status=400)
    eleccion = EleccionPostulacion.objects.filter(asamblea=asamblea, pk=datos.get("eleccion") or 0) \
        .select_related("organo", "cargo", "asamblea").first()
    candidato = Candidato.objects.filter(eleccion__asamblea=asamblea, pk=datos.get("candidato") or 0) \
        .select_related("eleccion__organo", "eleccion__asamblea", "miembro").first()
    acciones = {
        "agregar": (eleccion, lambda: reglas_post.agregar_candidato(eleccion, datos.get("miembro"), request.user), "Postulado agregado."),
        "quitar": (candidato, lambda: reglas_post.quitar_candidato(candidato), "Postulado retirado."),
        "activar": (eleccion, lambda: reglas_post.activar(eleccion), "Postulación activada."),
        "desactivar": (eleccion, lambda: reglas_post.desactivar(eleccion), "Postulación desactivada."),
    }
    if accion not in acciones or acciones[accion][0] is None:
        return JsonResponse({"status": "error", "message": "Acción no válida."}, status=400)
    _, hacer, mensaje = acciones[accion]
    try:
        hacer()
    except ValidationError as e:
        return _json_error(e)
    return JsonResponse({"status": "success", "message": mensaje, **reglas_post.datos_postulaciones(asamblea)})


# ---- Votación de la postulación activa (mesa, desde el tablero) ----
def _proceso_postulacion(request):
    asamblea = _asamblea_activa(request)
    return reglas_vpost.proceso_abierto(asamblea) if asamblea else None


def _sin_proceso():
    return JsonResponse({"status": "error", "message": "No hay una votación de postulación abierta."}, status=400)


@login_required(login_url='/presbiterio/login/')
def votacion_postulacion_estado(request):
    return JsonResponse({"status": "success", "proceso": reglas_vpost.proceso_json(_proceso_postulacion(request))})


@login_required(login_url='/presbiterio/login/')
@require_POST
def votacion_postulacion_modalidad(request):
    proceso = _proceso_postulacion(request)
    if not proceso:
        return _sin_proceso()
    try:
        reglas_vpost.cambiar_modalidad(proceso, _datos_json(request).get("modalidad"))
    except ValueError:
        return JsonResponse({"status": "error", "message": "Datos inválidos."}, status=400)
    except ValidationError as e:
        return _json_error(e)
    return JsonResponse({"status": "success", "message": f"Modalidad: {proceso.get_modalidad_display()}.",
                         "proceso": reglas_vpost.proceso_json(proceso)})


@login_required(login_url='/presbiterio/login/')
@require_POST
def votacion_postulacion_reiniciar(request):
    proceso = _proceso_postulacion(request)
    if not proceso:
        return _sin_proceso()
    try:
        nuevo = reglas_vpost.reiniciar(proceso, request.user)
    except ValidationError as e:
        return _json_error(e)
    return JsonResponse({"status": "success", "message": f"Votación reiniciada: intento {nuevo.intento}.",
                         "proceso": reglas_vpost.proceso_json(nuevo)})


@login_required(login_url='/presbiterio/login/')
@require_POST
def votacion_postulacion_registrar(request):
    proceso = _proceso_postulacion(request)
    if not proceso:
        return _sin_proceso()
    try:
        proceso, elegidos = reglas_vpost.registrar_resultado(proceso, _datos_json(request), request.user)
    except ValueError:
        return JsonResponse({"status": "error", "message": "Datos inválidos."}, status=400)
    except ValidationError as e:
        return _json_error(e)
    nombres = ", ".join(c.miembro.nombre_completo for c in Candidato.objects.filter(pk__in=elegidos).select_related("miembro"))
    avisos = reglas_vpost.avisos_elegidos(proceso, elegidos)
    return JsonResponse({"status": "success", "avisos": avisos,
                         "message": f"Votación de {proceso.eleccion.nombre} cerrada. Elegidos: {nombres or 'ninguno'}."
                                    + (" " + " ".join(avisos) if avisos else "")})


#-----------------------------------------------------------------
#                 RECIBIR INFORMES (órganos y miembros)
#----------------------------------------------------------------
from django.http import FileResponse, Http404
from .models import InformeAsamblea, ArchivoInforme


@login_required(login_url='/presbiterio/login/')
def informes_asamblea(request, pkasamblea):
    asamblea = get_object_or_404(_asambleas_del_presbiterio(request), pk=pkasamblea)
    return render(request, "presbiterio/informes/informes.html",
                  {"asamblea": asamblea, "datos": reglas_informe.datos_informes(asamblea)})


@login_required(login_url='/presbiterio/login/')
@require_POST
def informe_accion(request, pkasamblea, accion):
    """crear | archivos | quitar_archivo | eliminar | activar | desactivar (multipart: los archivos van en 'archivos')."""
    asamblea = get_object_or_404(_asambleas_del_presbiterio(request), pk=pkasamblea)
    informe = InformeAsamblea.objects.filter(asamblea=asamblea, pk=request.POST.get("informe") or 0) \
        .select_related("asamblea", "organo", "miembro").first()
    archivo = ArchivoInforme.objects.filter(informe__asamblea=asamblea, pk=request.POST.get("archivo") or 0) \
        .select_related("informe__asamblea").first()
    archivos = request.FILES.getlist("archivos")
    acciones = {
        "crear": (True, lambda: reglas_informe.crear_informe(asamblea, request.POST.get("tipo"), request.POST.get("presentador"),
                                                            request.POST.get("titulo"), archivos, request.user), "Informe cargado."),
        "archivos": (informe, lambda: reglas_informe.agregar_archivos(informe, archivos, request.user), "Archivos agregados."),
        "quitar_archivo": (archivo, lambda: reglas_informe.eliminar_archivo(archivo), "Archivo eliminado."),
        "eliminar": (informe, lambda: reglas_informe.eliminar_informe(informe), "Informe eliminado."),
        "activar": (informe, lambda: reglas_informe.activar(informe), "Informe en recepción: ya puede habilitar su votación en el tablero."),
        "desactivar": (informe, lambda: reglas_informe.desactivar(informe), "Recepción del informe desactivada."),
    }
    if accion not in acciones or not acciones[accion][0]:
        return JsonResponse({"status": "error", "message": "Acción no válida."}, status=400)
    _, hacer, mensaje = acciones[accion]
    try:
        hacer()
    except ValidationError as e:
        return _json_error(e)
    return JsonResponse({"status": "success", "message": mensaje, **reglas_informe.datos_informes(asamblea)})


@login_required(login_url='/presbiterio/login/')
def informe_archivo(request, pk):
    """Descarga un archivo de informe (solo usuarios del mismo presbiterio)."""
    archivo = get_object_or_404(ArchivoInforme.objects.select_related("informe__asamblea"), pk=pk)
    if not _asambleas_del_presbiterio(request).filter(pk=archivo.informe.asamblea_id).exists():
        raise Http404
    try:
        return FileResponse(archivo.archivo.open("rb"), as_attachment=False, filename=archivo.nombre_original)
    except FileNotFoundError:
        raise Http404("El archivo no se encuentra en el servidor.")


#-----------------------------------------------------------------
#                 DOCUMENTOS DE LA ASAMBLEA (acta y soportes)
#----------------------------------------------------------------
from . import documentos_asamblea as reglas_docs
from .models import DocumentoAsamblea


@login_required(login_url='/presbiterio/login/')
def documentos_asamblea(request, pkasamblea):
    """Acta (un archivo) y archivos de soporte (varios) de la asamblea."""
    asamblea = get_object_or_404(_asambleas_del_presbiterio(request), pk=pkasamblea)
    if request.method == "POST":
        accion = request.POST.get("accion")
        try:
            if accion == "acta":
                reglas_docs.cargar_acta(asamblea, request.FILES.get("archivo"), request.user)
                messages.success(request, "Acta cargada.")
            elif accion == "soportes":
                docs = reglas_docs.cargar_soportes(asamblea, request.FILES.getlist("archivos"),
                                                   request.POST.get("descripcion"), request.user)
                messages.success(request, f"{len(docs)} archivo{'s' if len(docs) != 1 else ''} de soporte cargado{'s' if len(docs) != 1 else ''}.")
            elif accion == "eliminar":
                doc = get_object_or_404(DocumentoAsamblea, asamblea=asamblea, pk=request.POST.get("documento") or 0)
                reglas_docs.eliminar(doc)
                messages.success(request, f"{doc.get_tipo_display()} eliminado: {doc.nombre_original}.")
            else:
                messages.error(request, "Acción no válida.")
        except ValidationError as e:
            messages.error(request, " ".join(e.messages))
        return redirect("documentos_asamblea", pkasamblea=asamblea.id)
    return render(request, "presbiterio/asamblea/asamblea_documentos.html",
                  {"asamblea": asamblea, "docs": reglas_docs.datos(asamblea)})


@login_required(login_url='/presbiterio/login/')
def documento_asamblea(request, pk):
    """Sirve un documento de la asamblea (solo usuarios del mismo presbiterio)."""
    doc = get_object_or_404(DocumentoAsamblea, pk=pk)
    if not _asambleas_del_presbiterio(request).filter(pk=doc.asamblea_id).exists():
        raise Http404
    try:
        return FileResponse(doc.archivo.open("rb"), as_attachment=False, filename=doc.nombre_original)
    except FileNotFoundError:
        raise Http404("El archivo no se encuentra en el servidor.")


#-----------------------------------------------------------------
#                 MODERADORES DE IGLESIAS (asignación y seguimiento)
#----------------------------------------------------------------
from . import moderaciones as reglas_moderacion
from .models import ArchivoReporteModeracion, ModeracionIglesia, ReporteModeracion


def _presbiterio_o_menu(request):
    presbiterio = _presbiterio_en_sesion(request)
    if not presbiterio:
        messages.error(request, "Su usuario no está asociado a un presbiterio.")
    return presbiterio


@login_required(login_url='/presbiterio/login/')
def moderadores_asignacion(request):
    """1. Asignar, cambiar o quitar el moderador (ministro) de cada iglesia del presbiterio."""
    presbiterio = _presbiterio_o_menu(request)
    if not presbiterio:
        return redirect("menu_principal_presbiterio")
    if request.method == "POST":
        iglesia = get_object_or_404(Iglesia, pk=request.POST.get("iglesia") or 0, presbiterio=presbiterio)
        try:
            if request.POST.get("accion") == "quitar":
                anterior = reglas_moderacion.quitar(presbiterio, iglesia, request.user, request.POST.get("motivo"))
                messages.success(request, f"{anterior.moderador.nombre_completo} dejó de ser moderador de {iglesia.nombre}.")
            else:
                nueva = reglas_moderacion.asignar(presbiterio, iglesia, request.POST.get("miembro"), request.user,
                                                  request.POST.get("motivo"))
                messages.success(request, f"{nueva.moderador.nombre_completo} es ahora el moderador de {iglesia.nombre}.")
        except ValidationError as e:
            messages.error(request, " ".join(e.messages))
        return redirect(reverse("moderadores_asignacion") + f"#iglesia-{iglesia.id}")
    q = (request.GET.get("q") or "").strip()
    filas = reglas_moderacion.resumen_asignacion(presbiterio)
    if q:
        filas = [f for f in filas if asistencia.normalizar(q) in asistencia.normalizar(f["iglesia"].nombre)
                 or (f["actual"] and asistencia.normalizar(q) in asistencia.normalizar(f["actual"].moderador.nombre_completo))]
    sin_moderador = sum(1 for f in filas if not f["actual"])
    filas = paginar(request, filas)
    return render(request, "presbiterio/moderadores/asignacion.html", {
        "filas": filas, "pagina": filas, "ministros": reglas_moderacion.ministros(presbiterio), "q": q,
        "sin_moderador": sin_moderador, "presbiterio": presbiterio,
    })


@login_required(login_url='/presbiterio/login/')
def moderadores_historial(request, iglesia_id):
    """Historial de moderadores de una iglesia, con sus reportes de seguimiento."""
    presbiterio = _presbiterio_o_menu(request)
    if not presbiterio:
        return redirect("menu_principal_presbiterio")
    iglesia = get_object_or_404(Iglesia, pk=iglesia_id, presbiterio=presbiterio)
    return render(request, "presbiterio/moderadores/historial.html", {
        "iglesia": iglesia, "historial": reglas_moderacion.historial(iglesia)})


@login_required(login_url='/presbiterio/login/')
def mis_iglesias_moderadas(request):
    """2. El moderador ve sus iglesias y registra los reportes de seguimiento."""
    moderaciones = list(reglas_moderacion.mis_moderaciones(request.user))
    if request.method == "POST":
        accion = request.POST.get("accion")
        try:
            if accion == "reporte":
                mod = next((m for m in moderaciones if str(m.id) == request.POST.get("moderacion")), None)
                if not mod:
                    raise PermissionDenied
                reglas_moderacion.crear_reporte(mod, request.POST.get("fecha"), request.POST.get("descripcion"),
                                                request.FILES.get("informe"), request.FILES.getlist("soportes"), request.user)
                messages.success(request, f"Reporte de {mod.iglesia.nombre} registrado.")
            else:
                reporte = get_object_or_404(ReporteModeracion.objects.select_related("moderacion"),
                                            pk=request.POST.get("reporte") or 0, moderacion__in=moderaciones)
                if accion == "soportes":
                    docs = reglas_moderacion.agregar_soportes(reporte, request.FILES.getlist("soportes"), request.user)
                    messages.success(request, f"{len(docs)} soporte{'s' if len(docs) != 1 else ''} agregado{'s' if len(docs) != 1 else ''}.")
                elif accion == "eliminar":
                    reglas_moderacion.eliminar_reporte(reporte)
                    messages.success(request, "Reporte eliminado.")
        except ValidationError as e:
            messages.error(request, " ".join(e.messages))
        return redirect("mis_iglesias_moderadas")
    for m in moderaciones:
        for r in m.reportes.all():
            for a in r.archivos.all():
                a.tamano_mostrar = reglas_moderacion.tamano(a.tamano)
    return render(request, "presbiterio/moderadores/mis_iglesias.html", {
        "moderaciones": moderaciones, "hoy": reglas_moderacion.hoy(),
        "extensiones": reglas_moderacion.EXTENSIONES, "acepta": reglas_moderacion.ACEPTA,
        "tamano_maximo_mb": reglas_moderacion.TAMANO_MAXIMO_MB,
    })


@login_required(login_url='/presbiterio/login/')
def moderacion_archivo(request, pk):
    archivo = get_object_or_404(ArchivoReporteModeracion.objects.select_related(
        "reporte__moderacion__iglesia", "reporte__moderacion__moderador"), pk=pk)
    if not reglas_moderacion.puede_ver_archivo(request.user, archivo, request.session.get("presbiterio_id")):
        raise Http404
    try:
        return FileResponse(archivo.archivo.open("rb"), filename=archivo.nombre_original)
    except FileNotFoundError:
        raise Http404("El archivo no se encuentra en el servidor.")


#-----------------------------------------------------------------
#                 REPORTES DE HISTORIAL
#----------------------------------------------------------------
from django.core.paginator import Paginator
from . import reportes_historial as rh
from .models import ArchivoActa, Estado_asamblea, Estado_organo


def _pagina(request, qs, por_pagina=None):
    return paginar(request, qs, por_pagina)


def _filtros_url(request):
    """Parámetros de búsqueda actuales, sin la página (para la paginación)."""
    g = request.GET.copy()
    g.pop("page", None)
    return g.urlencode()


def _ctx_reporte(request, activo, **extra):
    return {"reporte_activo": activo, "f": request.GET, "filtros_url": _filtros_url(request),
            "ve_moderadores": rh.es_de_evangelismo(request.user), **extra}


@login_required(login_url='/presbiterio/login/')
def reportes_historial(request):
    return render(request, "presbiterio/reportes/inicio.html", _ctx_reporte(request, ""))


@login_required(login_url='/presbiterio/login/')
def reporte_asambleas(request):
    presbiterio = _presbiterio_o_menu(request)
    if not presbiterio:
        return redirect("menu_principal_presbiterio")
    pagina = _pagina(request, rh.asambleas(presbiterio, request.GET))
    return render(request, "presbiterio/reportes/asambleas.html", _ctx_reporte(
        request, "asambleas", pagina=pagina, estados=Estado_asamblea.objects.all(), tipos=tipos_asamblea.asegurar()))


@login_required(login_url='/presbiterio/login/')
def reporte_asamblea_asistentes(request, pk):
    presbiterio = _presbiterio_o_menu(request)
    if not presbiterio:
        return redirect("menu_principal_presbiterio")
    asamblea = get_object_or_404(Asamblea, pk=pk, organizacion=presbiterio)
    return render(request, "presbiterio/reportes/asamblea_asistentes.html", _ctx_reporte(
        request, "asambleas", asamblea=asamblea, filas=rh.asistentes_de_asamblea(asamblea)))


@login_required(login_url='/presbiterio/login/')
def reporte_asistentes(request):
    presbiterio = _presbiterio_o_menu(request)
    if not presbiterio:
        return redirect("menu_principal_presbiterio")
    pagina = _pagina(request, rh.miembros_asistentes(presbiterio, request.GET))
    for m in pagina:
        m.asistencias = rh.asistencias_de_miembro(m)
    return render(request, "presbiterio/reportes/asistentes.html", _ctx_reporte(
        request, "asistentes", pagina=pagina, tipos=rh.tipos_miembro()))


@login_required(login_url='/presbiterio/login/')
def reporte_mociones(request):
    presbiterio = _presbiterio_o_menu(request)
    if not presbiterio:
        return redirect("menu_principal_presbiterio")
    pagina = _pagina(request, rh.mociones(presbiterio, request.GET))
    return render(request, "presbiterio/reportes/mociones.html", _ctx_reporte(
        request, "mociones", pagina=pagina, clases=rh.clases_mocion(), resultados=rh.RESULTADOS))


@login_required(login_url='/presbiterio/login/')
def reporte_organos(request):
    presbiterio = _presbiterio_o_menu(request)
    if not presbiterio:
        return redirect("menu_principal_presbiterio")
    filtros = request.GET.copy()
    if "estado" not in filtros:
        filtros["estado"] = "activo"
    return render(request, "presbiterio/reportes/organos.html", _ctx_reporte(
        request, "organos", organos=(pagina := paginar(request, list(rh.organos(presbiterio, filtros)))), pagina=pagina,
        estados=Estado_organo.objects.all(), estado_sel=filtros["estado"]))


@login_required(login_url='/presbiterio/login/')
def reporte_acta_archivo(request, pk):
    """Archivo de un acta de órgano, en modo consulta para los usuarios del presbiterio.
    Solo actas confirmadas; un borrador lo ve únicamente quien gestiona el órgano."""
    archivo = get_object_or_404(ArchivoActa.objects.select_related("id_acta__id_organo"), pk=pk)
    organo = archivo.id_acta.id_organo
    gestiona = reglas_acta.puede_gestionar(request.user, organo)
    if organo.organizacion_id != request.session.get("presbiterio_id") and not gestiona:
        raise Http404
    if not archivo.id_acta.confirmada and not gestiona:
        raise Http404
    try:
        return FileResponse(archivo.archivo.open("rb"), filename=reglas_acta.nombre_archivo(archivo))
    except FileNotFoundError:
        raise Http404("El archivo no se encuentra en el servidor.")


def _presbiterio_evangelismo(request):
    if not rh.es_de_evangelismo(request.user):
        raise PermissionDenied("Este reporte es solo para los miembros del órgano de evangelismo.")
    return rh.presbiterio_de_evangelismo(request.user) or request.session.get("presbiterio_id")


@login_required(login_url='/presbiterio/login/')
def reporte_moderadores(request):
    presbiterio_id = _presbiterio_evangelismo(request)
    return render(request, "presbiterio/reportes/moderadores.html", _ctx_reporte(
        request, "moderadores", filas=(pagina := paginar(request, list(rh.moderadores(presbiterio_id, request.GET)))),
        pagina=pagina))


@login_required(login_url='/presbiterio/login/')
def reporte_moderador(request, miembro_id):
    presbiterio_id = _presbiterio_evangelismo(request)
    miembro = get_object_or_404(Miembro, pk=miembro_id, organizacion_id=presbiterio_id)
    reportes = list(rh.reportes_de_moderador(miembro, presbiterio_id, request.GET))
    for r in reportes:
        for a in r.archivos.all():
            a.tamano_mostrar = reglas_moderacion.tamano(a.tamano)
    return render(request, "presbiterio/reportes/moderador.html", _ctx_reporte(
        request, "moderadores", miembro=miembro, reportes=reportes,
        iglesias=ModeracionIglesia.objects.filter(moderador=miembro, fecha_fin__isnull=True).select_related("iglesia")))


@login_required(login_url='/presbiterio/login/')
def reporte_postulaciones(request):
    """Postulados y elegidos por asamblea."""
    presbiterio = _presbiterio_o_menu(request)
    if not presbiterio:
        return redirect("menu_principal_presbiterio")
    grupos = paginar(request, list(rh.postulaciones(presbiterio, request.GET)))   # una asamblea por grupo
    return render(request, "presbiterio/reportes/postulaciones.html", _ctx_reporte(
        request, "postulaciones", grupos=grupos, pagina=grupos, asambleas=rh.asambleas_con_postulaciones(presbiterio),
        organos=Organo.objects.filter(organizacion=presbiterio, elecciones_postulacion__isnull=False).distinct()
        .order_by("descripcion")))


#-----------------------------------------------------------------
#                 CARGAR MOCIONES DESDE EXCEL (configuración)
#----------------------------------------------------------------
from . import importar_mociones as reglas_importar

CLAVE_IMPORTACION = "importar_mociones"


@login_required(login_url='/presbiterio/login/')
def importar_mociones(request):
    """Paso 1: subir el Excel y ver la vista previa. Paso 2: confirmar el registro."""
    presbiterio = _presbiterio_en_sesion(request)
    if not presbiterio:
        messages.error(request, "Su usuario no está asociado a un presbiterio.")
        return redirect("menu_principal_presbiterio")
    datos = request.session.get(CLAVE_IMPORTACION)
    if request.method == "POST":
        accion = request.POST.get("accion")
        if accion == "previsualizar":
            try:
                datos = reglas_importar.leer(request.FILES.get("archivo") or _sin_archivo())
            except ValidationError as e:
                messages.error(request, " ".join(e.messages))
                request.session.pop(CLAVE_IMPORTACION, None)
                return redirect("importar_mociones")
            request.session[CLAVE_IMPORTACION] = datos
            return redirect("importar_mociones")
        if accion == "cancelar":
            request.session.pop(CLAVE_IMPORTACION, None)
            return redirect("importar_mociones")
        if accion == "confirmar" and datos:
            asamblea, creadas, omitidas, nueva = reglas_importar.registrar(
                presbiterio, datos, request.user, omitir_repetidas=request.POST.get("omitir") == "1")
            request.session.pop(CLAVE_IMPORTACION, None)
            messages.success(request, f"{'Se creó la' if nueva else 'Se actualizó la'} asamblea N.º {asamblea.numero} "
                                      f"con {creadas} moci{'ón' if creadas == 1 else 'ones'}"
                                      + (f" ({omitidas} ya registrada{'s' if omitidas != 1 else ''} se omitieron)" if omitidas else "") + ".")
            return redirect("asamblea", pk=asamblea.id)
    existente = reglas_importar.asamblea_existente(presbiterio, datos) if datos else None
    return render(request, "presbiterio/configuracion/importar_mociones.html", {
        "datos": datos, "existente": existente, "presbiterio": presbiterio,
        "sesiones_por_indice": dict(enumerate(s["nombre"] for s in datos["sesiones"])) if datos else {},
    })


def _sin_archivo():
    raise ValidationError("Seleccione el archivo de Excel.")


#-----------------------------------------------------------------
#        ORGANIZACIONES: General, Sínodo y Presbiterio (y sus carpetas)
#----------------------------------------------------------------
from . import organizaciones as reglas_org
from .forms import DatosPresbiterioForm, PresbiterioForm
from .models import Presbiterio


def _solo_superusuario(vista):
    """Solo el superusuario del sistema administra las organizaciones."""
    @login_required(login_url='/presbiterio/login/')
    def envoltura(request, *args, **kwargs):
        if not request.user.is_superuser:
            messages.error(request, "Solo el superusuario del sistema puede administrar las organizaciones.")
            return redirect("menu_principal_presbiterio")
        return vista(request, *args, **kwargs)
    envoltura.__name__ = vista.__name__
    return envoltura


@_solo_superusuario
def organizaciones(request):
    q = (request.GET.get("q") or "").strip()
    tipo = request.GET.get("tipo") or ""
    estado = request.GET.get("estado") or ""
    qs = Presbiterio.objects.select_related("organizacion_padre").annotate(
        num_dependencias=Count("dependencias", distinct=True),
        num_miembros=Count("miembros", distinct=True),
        num_asambleas=Count("asambleas", distinct=True))
    if q:
        qs = qs.filter(Q(nombre__icontains=q) | Q(codigo__iexact=q) | Q(organizacion_padre__nombre__icontains=q))
    if tipo in ("G", "S", "P"):
        qs = qs.filter(tipo=tipo)
    if estado == "activas":
        qs = qs.filter(activo=True)
    elif estado == "inactivas":
        qs = qs.filter(activo=False)
    lista = paginar(request, qs.order_by("tipo", "nombre"))
    for o in lista:
        o.carpetas_ok = reglas_org.estado_carpetas(o)["completas"]
    totales = {t: Presbiterio.objects.filter(tipo=t).count() for t in ("G", "S", "P")}
    return render(request, "presbiterio/organizaciones/lista.html", {
        "organizaciones": lista, "pagina": lista, "q": q, "tipo": tipo, "estado": estado, "totales": totales,
        "tipos": Presbiterio.TIPO, "filtrando": bool(q or tipo or estado),
        "sin_carpetas": sum(1 for o in Presbiterio.objects.all() if not reglas_org.estado_carpetas(o)["completas"])})


def _form_org(request, instancia=None):
    form = PresbiterioForm(request.POST or None, instance=instancia,
                           initial=None if instancia else {"tipo": request.GET.get("tipo") or "P",
                                                           "organizacion_padre": request.GET.get("padre")})
    if request.method == "POST" and form.is_valid():
        nueva = instancia is None
        try:
            org = form.save()
        except OSError as e:
            # El registro ya quedó guardado; solo fallaron las carpetas
            org = form.instance if form.instance.pk else None
            messages.warning(request, f"La organización se guardó, pero no se pudieron crear sus carpetas ({e}). "
                                      "Use «Crear carpetas faltantes».")
            return redirect("organizacion", pk=org.pk) if org else redirect("organizaciones")
        if nueva:
            estado = reglas_org.estado_carpetas(org)
            if estado["completas"]:
                messages.success(request, f"Se creó {org.nombre} (código {org.codigo}) con sus carpetas y su plantilla.")
            else:
                messages.warning(request, f"Se creó {org.nombre}, pero faltan {estado['faltan']} carpetas: "
                                          "use «Crear carpetas faltantes».")
        else:
            messages.success(request, f"{'Se creó' if nueva else 'Se actualizó'} la organización {org.nombre}.")
        return redirect("organizacion", pk=org.pk)
    padres = {t: [{"id": p.id, "nombre": f"{p.get_tipo_display()} · {p.nombre}"}
                  for p in reglas_org.padres_validos(t).exclude(pk=getattr(instancia, "pk", None))]
              for t in ("S", "P")}
    return render(request, "presbiterio/organizaciones/form.html", {
        "form": form, "object": instancia, "padres": padres,
        "plantilla_general": reglas_org.estado_carpetas(instancia or Presbiterio(codigo="X"))["plantilla_general"]})


@_solo_superusuario
def organizacion_crear(request):
    return _form_org(request)


@_solo_superusuario
def organizacion_editar(request, pk):
    return _form_org(request, get_object_or_404(Presbiterio, pk=pk))


@_solo_superusuario
def organizacion(request, pk):
    org = get_object_or_404(Presbiterio.objects.select_related("organizacion_padre"), pk=pk)
    return render(request, "presbiterio/organizaciones/detalle.html", {
        "org": org, "uso": reglas_org.uso(org),
        "carpetas": reglas_org.estado_carpetas(org),
        "dependencias": org.dependencias.order_by("nombre"),
        "usuarios": reglas_org.usuarios_de(org),
        "ruta": [o for o in (org.organizacion_padre and org.organizacion_padre.organizacion_padre,
                             org.organizacion_padre) if o],
    })


@_solo_superusuario
@require_POST
def organizacion_carpetas(request, pk):
    org = get_object_or_404(Presbiterio, pk=pk)
    antes = reglas_org.estado_carpetas(org)["faltan"]
    try:
        reglas_org.crear_carpetas(org)
    except ValidationError as e:
        messages.error(request, " ".join(e.messages))
    else:
        if antes:
            messages.success(request, f"Se crearon {antes} carpeta{'s' if antes != 1 else ''} faltante{'s' if antes != 1 else ''}.")
        else:
            messages.info(request, "Las carpetas ya estaban completas.")
    return redirect(reverse("organizacion", args=[pk]) + "#carpetas")


@_solo_superusuario
@require_POST
def organizacion_activar(request, pk):
    org = get_object_or_404(Presbiterio, pk=pk)
    org.activo = not org.activo
    org.save()
    messages.success(request, f"La organización {org.nombre} quedó {'activa' if org.activo else 'inactiva'}.")
    return redirect("organizacion", pk=pk)


@_solo_superusuario
def organizacion_eliminar(request, pk):
    org = get_object_or_404(Presbiterio, pk=pk)
    uso = reglas_org.uso(org)
    if request.method == "POST":
        if (request.POST.get("confirmar") or "").strip().upper() != org.codigo:
            messages.error(request, "Escriba el código de la organización para confirmar.")
            return redirect("organizacion_eliminar", pk=pk)
        nombre = org.nombre
        try:
            borradas = reglas_org.eliminar(org, borrar_carpetas=request.POST.get("carpetas") == "1")
        except ValidationError as e:
            messages.error(request, " ".join(e.messages))
            return redirect("organizacion", pk=pk)
        messages.success(request, f"Se eliminó la organización {nombre}"
                                  + (f" y {borradas} carpeta{'s' if borradas != 1 else ''}." if borradas else "."))
        return redirect("organizaciones")
    return render(request, "presbiterio/organizaciones/eliminar.html", {
        "org": org, "uso": uso, "puede": uso["total"] == 0,
        "carpetas": reglas_org.estado_carpetas(org)})


@login_required(login_url='/presbiterio/login/')
def datos_presbiterio(request):
    """El superusuario del presbiterio en sesión edita sus datos de contacto."""
    presbiterio = _presbiterio_en_sesion(request)
    if not presbiterio:
        messages.error(request, "Su usuario no está asociado a un presbiterio.")
        return redirect("menu_principal_presbiterio")
    if not reglas_org.es_admin_del_presbiterio(request.user, presbiterio):
        messages.error(request, "Solo el superusuario del presbiterio puede modificar sus datos.")
        return redirect("configuracion_presbiterio")
    form = DatosPresbiterioForm(request.POST or None, instance=presbiterio)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Datos del presbiterio guardados.")
        return redirect("datos_presbiterio")
    return render(request, "presbiterio/organizaciones/datos.html", {"form": form, "org": presbiterio})


@_solo_superusuario
@require_POST
def organizaciones_carpetas(request):
    """Crea las carpetas que falten en todas las organizaciones (p. ej. las creadas antes de este cambio)."""
    pendientes = [o for o in Presbiterio.objects.all() if not reglas_org.estado_carpetas(o)["completas"]]
    hechas = 0
    for o in pendientes:
        try:
            reglas_org.crear_carpetas(o)
            hechas += 1
        except ValidationError as e:
            messages.error(request, " ".join(e.messages))
            break
    if hechas:
        messages.success(request, f"Se completaron las carpetas de {hechas} organizaci{'ón' if hechas == 1 else 'ones'}.")
    elif not pendientes:
        messages.info(request, "Todas las organizaciones ya tienen sus carpetas completas.")
    return redirect("organizaciones")


#-----------------------------------------------------------------
#        USUARIOS DE LA ORGANIZACIÓN: un solo superusuario por organización
#----------------------------------------------------------------
ACCIONES_USUARIO = ("superusuario", "quitar_superusuario", "activar", "desactivar")


def _aplicar_accion_usuario(request, up, accion):
    nombre = reglas_org.nombre_usuario(up)
    try:
        if accion == "superusuario":
            anterior = reglas_org.hacer_superusuario(up)
            messages.success(request, f"{nombre} es ahora el superusuario de {up.presbiterio.nombre}"
                                      + (f"; {reglas_org.nombre_usuario(anterior)} dejó de serlo." if anterior else "."))
        elif accion == "quitar_superusuario":
            reglas_org.quitar_superusuario(up)
            messages.success(request, f"{nombre} dejó de ser superusuario. {up.presbiterio.nombre} queda sin superusuario.")
        elif accion in ("activar", "desactivar"):
            perdio = reglas_org.cambiar_activo(up, accion == "activar")
            messages.success(request, f"{nombre} quedó {'activo' if accion == 'activar' else 'inactivo'} en la organización"
                                      + (" y dejó de ser superusuario (un usuario inactivo no puede serlo)." if perdio else "."))
    except ValidationError as e:
        messages.error(request, " ".join(e.messages))


@_solo_superusuario
@require_POST
def organizacion_usuario(request, pk, up_id, accion):
    """El superusuario del sistema nombra o quita el superusuario de una organización y activa/desactiva usuarios."""
    up = get_object_or_404(Usuario_presbiterio.objects.select_related("usuario", "presbiterio"), pk=up_id, presbiterio_id=pk)
    if accion not in ACCIONES_USUARIO:
        raise Http404
    _aplicar_accion_usuario(request, up, accion)
    return redirect(reverse("organizacion", args=[pk]) + "#usuarios")


@login_required(login_url='/presbiterio/login/')
def usuarios_presbiterio(request):
    """El superusuario del presbiterio ve los usuarios, traspasa su rol y activa o desactiva a los demás."""
    presbiterio = _presbiterio_en_sesion(request)
    if not presbiterio:
        messages.error(request, "Su usuario no está asociado a un presbiterio.")
        return redirect("menu_principal_presbiterio")
    if not reglas_org.es_admin_del_presbiterio(request.user, presbiterio):
        messages.error(request, "Solo el superusuario del presbiterio gestiona sus usuarios.")
        return redirect("configuracion_presbiterio")
    if request.method == "POST":
        up = get_object_or_404(Usuario_presbiterio.objects.select_related("usuario", "presbiterio"),
                               pk=request.POST.get("usuario") or 0, presbiterio=presbiterio)
        accion = request.POST.get("accion")
        if accion not in ("superusuario", "activar", "desactivar"):
            messages.error(request, "Acción no válida.")
        elif up.usuario_id == request.user.id:
            # Así el presbiterio nunca queda sin administrador por error: el rol solo se traspasa
            messages.error(request, "No puede cambiar su propio usuario: traspase el rol de superusuario a otra persona.")
        else:
            _aplicar_accion_usuario(request, up, accion)
            if accion == "superusuario" and up.superusuario:
                request.session["presbiterio_superusuario"] = False
                return redirect("configuracion_presbiterio")   # quien traspasó ya no gestiona usuarios
        return redirect("usuarios_presbiterio")
    todos = reglas_org.usuarios_de(presbiterio).select_related("perfil")
    sin_perfil = todos.filter(activo=True, superusuario=False, perfil__isnull=True).filter(Q(modulos_extra=[]) | Q(modulos_extra__isnull=True)).count()
    usuarios = paginar(request, todos)
    for u in usuarios:
        u.num_modulos = len(reglas_accesos.modulos_de(u.usuario, presbiterio.id)) if u.activo else 0
    return render(request, "presbiterio/organizaciones/usuarios.html", {
        "org": presbiterio, "usuarios": usuarios, "pagina": usuarios, "pestana": "usuarios", "sin_perfil": sin_perfil})


def _eliminar_usuario(request, up, volver, despues):
    """GET: página de confirmación. POST: elimina el usuario de la organización."""
    if request.method == "POST":
        nombre, org = reglas_org.nombre_usuario(up), up.presbiterio.nombre
        era_super, _ = reglas_org.eliminar_usuario(up)
        messages.success(request, f"{nombre} fue eliminado de {org}"
                                  + (". La organización quedó sin superusuario." if era_super else "."))
        return redirect(despues)
    return render(request, "presbiterio/organizaciones/usuario_eliminar.html", {
        "up": up, "org": up.presbiterio, "volver": volver, "otras": reglas_org.otras_organizaciones(up),
        "miembro": Miembro.objects.filter(id_usuario=up.usuario_id, organizacion=up.presbiterio).first()})


@_solo_superusuario
def organizacion_usuario_eliminar(request, pk, up_id):
    up = get_object_or_404(Usuario_presbiterio.objects.select_related("usuario", "presbiterio"), pk=up_id, presbiterio_id=pk)
    destino = reverse("organizacion", args=[pk]) + "#usuarios"
    return _eliminar_usuario(request, up, destino, destino)


@login_required(login_url='/presbiterio/login/')
def usuarios_presbiterio_eliminar(request, up_id):
    presbiterio = _presbiterio_en_sesion(request)
    if not presbiterio or not reglas_org.es_admin_del_presbiterio(request.user, presbiterio):
        messages.error(request, "Solo el superusuario del presbiterio gestiona sus usuarios.")
        return redirect("configuracion_presbiterio" if presbiterio else "menu_principal_presbiterio")
    up = get_object_or_404(Usuario_presbiterio.objects.select_related("usuario", "presbiterio"), pk=up_id, presbiterio=presbiterio)
    if up.usuario_id == request.user.id:
        messages.error(request, "No puede eliminarse a sí mismo: traspase antes el rol de superusuario.")
        return redirect("usuarios_presbiterio")
    return _eliminar_usuario(request, up, reverse("usuarios_presbiterio"), reverse("usuarios_presbiterio"))


#-----------------------------------------------------------------
#        CONSISTORIOS (los gestiona el moderador vigente de cada iglesia)
#----------------------------------------------------------------
from . import consistorios as reglas_consistorio
from .forms import MiembroConsistorioForm
from .models import Consistorio, MiembroConsistorio


@login_required(login_url='/presbiterio/login/')
def consistorios(request):
    """Consistorios que el usuario gestiona: los de las iglesias que modera y, si es superusuario de la organización
    o secretario/moderador del órgano de evangelismo, los de todas sus iglesias activas."""
    filas = []
    gestionables = paginar(request, reglas_consistorio.gestionables(request.user))
    for f in gestionables:
        c = Consistorio.objects.filter(iglesia=f["iglesia"]).first()
        filas.append({**f, "consistorio": c,
                      "activos": c.integrantes.filter(fecha_fin__isnull=True).count() if c else 0,
                      "historicos": c.integrantes.filter(fecha_fin__isnull=False).count() if c else 0})
    return render(request, "presbiterio/consistorios/lista.html", {
        "filas": filas, "pagina": gestionables, "a_cargo": reglas_consistorio.organizaciones_a_cargo(request.user)})


@login_required(login_url='/presbiterio/login/')
def consistorio(request, iglesia_id):
    consistorio, moderacion, motivo = reglas_consistorio.consistorio_gestionable(request.user, iglesia_id)
    presbiterio = reglas_consistorio.presbiterio_de(consistorio)
    tipo = reglas_consistorio.tipo_anciano()
    form = MiembroConsistorioForm(organizacion=presbiterio, tipo=tipo)
    abrir_crear = False
    if request.method == "POST":
        accion = request.POST.get("accion")
        try:
            if accion == "agregar":
                i = reglas_consistorio.agregar(consistorio, request.POST.get("miembro"), request.user, request.POST.get("fecha"))
                messages.success(request, f"{i.miembro.nombre_completo} ingresó al consistorio.")
            elif accion == "crear":
                form = MiembroConsistorioForm(request.POST, organizacion=presbiterio, tipo=tipo)
                if form.is_valid():
                    i = reglas_consistorio.crear_y_agregar(consistorio, form, request.user, request.POST.get("fecha"))
                    messages.success(request, f"Se creó el anciano {i.miembro.nombre_completo} (usuario "
                                              f"{i.miembro.id_usuario.username}) y quedó en el consistorio.")
                else:
                    abrir_crear = True
                    messages.error(request, "Revise los datos del nuevo anciano.")
            elif accion == "retirar":
                integrante = get_object_or_404(MiembroConsistorio, pk=request.POST.get("integrante") or 0, consistorio=consistorio)
                reglas_consistorio.retirar(integrante, request.user, request.POST.get("fecha"), request.POST.get("motivo"))
                messages.success(request, f"{integrante.miembro.nombre_completo} salió del consistorio.")
            else:
                messages.error(request, "Acción no válida.")
        except ValidationError as e:
            messages.error(request, " ".join(e.messages))
            abrir_crear = accion == "crear"
        if not abrir_crear:
            return redirect("consistorio", iglesia_id=iglesia_id)
    q = (request.GET.get("q") or "").strip()
    return render(request, "presbiterio/consistorios/consistorio.html", {
        "consistorio": consistorio, "iglesia": consistorio.iglesia, "moderacion": moderacion, "motivo": motivo,
        "vigentes": reglas_consistorio.vigentes(consistorio), "anteriores": paginar(request, reglas_consistorio.anteriores(consistorio)),
        "disponibles": reglas_consistorio.ancianos_disponibles(consistorio, q)[:30] if q else None,
        "num_disponibles": reglas_consistorio.ancianos_disponibles(consistorio).count(),
        "q": q, "form": form, "abrir_crear": abrir_crear, "hoy": reglas_consistorio.hoy(), "tipo": tipo,
    })


#-----------------------------------------------------------------
#        REGISTRO PÚBLICO POR ENLACE: miembros (token de la organización) e inscripción a asambleas
#----------------------------------------------------------------
from django.contrib.auth import login as _login
from . import registro_publico as reglas_registro
from .forms import InscripcionAsambleaForm, MiembroRegistroForm, fecha_larga


def _banner(presbiterio):
    config = ConfiPresbiterio.objects.filter(presbiterio=presbiterio).first()
    return config.imagen_banner_presbiterio.url if config and config.imagen_banner_presbiterio else ""


def registro_miembro_token(request, token):
    """Enlace de la organización para que una persona se registre como miembro indicando su tipo."""
    presbiterio = get_object_or_404(Presbiterio, token=token, activo=True)
    if request.user.is_authenticated:
        messages.info(request, "Ya tiene una sesión iniciada: cierre sesión para registrar a otra persona.")
        return redirect("menu_principal_presbiterio")
    form = MiembroRegistroForm(request.POST or None, organizacion=presbiterio)
    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            miembro = form.save()   # crea usuario y miembro, y lo asocia a la organización
        _login(request, miembro.id_usuario, backend="django.contrib.auth.backends.ModelBackend")
        cargar_sesion_usuario(request, miembro.id_usuario, form.usuario_presbiterio)
        messages.success(request, f"Bienvenido(a), {miembro.nombre}: quedó registrado(a) como {miembro.id_tipo} de {presbiterio.nombre}.")
        return redirect("menu_principal_presbiterio")
    return render(request, "presbiterio/publico/registro_miembro.html",
                  {"org": presbiterio, "form": form, "banner": _banner(presbiterio)})


def inscripcion_asamblea_token(request, token):
    """Enlace de una asamblea programada: identifica a la persona (miembro o no) y la inscribe como asistente."""
    asamblea = get_object_or_404(Asamblea.objects.select_related("organizacion", "id_estado", "id_modalidad"), token=token)
    org = asamblea.organizacion
    fechas = reglas_registro.dias(asamblea)
    ctx = {"asamblea": asamblea, "org": org, "banner": _banner(org),
           "dias": [fecha_larga(f) for f in fechas]}
    clave, clave_ok = f"inscripcion_{asamblea.id}", f"inscripcion_hecha_{asamblea.id}"

    hecha = request.session.pop(clave_ok, None)
    if hecha:
        inscripcion = InscripcionAsamblea.objects.filter(pk=hecha).select_related("asistente__id_miembro").first()
        if inscripcion:
            aviso = (MensajeDestinatario.objects.filter(mensaje__automatico=True, mensaje__asamblea=asamblea,
                                                        miembro=inscripcion.asistente.id_miembro).order_by("-id").first())
            return render(request, "presbiterio/publico/inscripcion.html", {**ctx, "paso": "listo", "inscripcion": inscripcion,
                          "dias_elegidos": [fecha_larga(f) for f in inscripcion.fechas],
                          "correo_aviso": aviso.correo if aviso and aviso.estado_correo == "E" else ""})
    if not reglas_registro.esta_programada(asamblea) or not org.activo:
        return render(request, "presbiterio/publico/inscripcion.html", {**ctx, "paso": "cerrada"})

    accion = request.POST.get("accion") if request.method == "POST" else None
    if accion == "identificar":
        ident = reglas_registro.normalizar_identificacion(request.POST.get("identificacion"))
        if not ident:
            messages.error(request, "Digite su número de identificación.")
        elif reglas_registro.es_de_otro_presbiterio(asamblea, ident):
            # Pertenece a un miembro de otro presbiterio: no se inscribe ni se registra de nuevo aquí
            request.session.pop(clave, None)
            messages.error(request, reglas_registro.MENSAJE_OTRO_PRESBITERIO.format(org=org.nombre))
        else:
            request.session[clave] = ident
        return redirect("inscripcion_asamblea_token", token=token)
    if accion == "cambiar":
        request.session.pop(clave, None)
        return redirect("inscripcion_asamblea_token", token=token)

    ident = request.session.get(clave)
    if not ident:
        return render(request, "presbiterio/publico/inscripcion.html", {**ctx, "paso": "identificar"})

    if reglas_registro.es_de_otro_presbiterio(asamblea, ident):   # p. ej. se registró en otro presbiterio entre un paso y otro
        request.session.pop(clave, None)
        messages.error(request, reglas_registro.MENSAJE_OTRO_PRESBITERIO.format(org=org.nombre))
        return redirect("inscripcion_asamblea_token", token=token)
    miembro = reglas_registro.buscar_miembro(asamblea, ident)
    datos = request.POST if accion == "inscribir" else None
    form_insc = InscripcionAsambleaForm(datos, fechas=fechas)
    form_miembro = None
    if miembro:
        asistente, inscripcion = reglas_registro.inscripcion_de(asamblea, miembro)
        if asistente:
            request.session.pop(clave, None)
            return render(request, "presbiterio/publico/inscripcion.html", {
                **ctx, "paso": "ya_inscrito", "nombre": reglas_registro.nombre_parcial(miembro),
                "dias_elegidos": [fecha_larga(f) for f in inscripcion.fechas] if inscripcion else []})
    else:
        form_miembro = MiembroRegistroForm(datos, organizacion=org, identificacion=ident)

    if accion == "inscribir" and form_insc.is_valid() and (form_miembro is None or form_miembro.is_valid()):
        d = form_insc.cleaned_data
        try:
            if miembro:
                inscripcion = reglas_registro.inscribir(asamblea, miembro, d["dias"], d["contraindicaciones"], d["recomendaciones"])
            else:
                inscripcion = reglas_registro.registrar_e_inscribir(asamblea, form_miembro, d["dias"],
                                                                     d["contraindicaciones"], d["recomendaciones"])
        except ValidationError as e:
            messages.error(request, " ".join(e.messages))
        else:
            from . import mensajes as reglas_mensajes
            reglas_mensajes.avisar_seguro(reglas_mensajes.aviso_inscripcion_asamblea, inscripcion, request)
            request.session.pop(clave, None)
            request.session[clave_ok] = inscripcion.id
            return redirect("inscripcion_asamblea_token", token=token)
    return render(request, "presbiterio/publico/inscripcion.html", {
        **ctx, "paso": "datos", "identificacion": ident, "miembro": miembro,
        "nombre": reglas_registro.nombre_parcial(miembro) if miembro else "",
        "form": form_insc, "form_miembro": form_miembro})


from .models import InscripcionAsamblea


@login_required(login_url='/presbiterio/login/')
def asamblea_inscripciones(request, pk):
    """Inscritos por enlace: días, contraindicaciones y recomendaciones (para la secretaría)."""
    asamblea = get_object_or_404(_asambleas_del_presbiterio(request), pk=pk)
    datos = reglas_registro.inscripciones(asamblea)
    datos["total"] = len(datos["filas"])
    datos["filas"] = paginar(request, datos["filas"])
    for i in datos["filas"]:
        i.dias_texto = [fecha_larga(f) for f in i.fechas]
    return render(request, "presbiterio/asamblea/inscripciones.html", {
        "asamblea": asamblea, **datos, "programada": reglas_registro.esta_programada(asamblea),
        "por_dia": [(fecha_larga(f), n) for f, n in datos["por_dia"]]})


#-----------------------------------------------------------------
#        MENÚ Y ACCESOS: módulos por organización, perfiles, accesos por usuario y por cargo
#----------------------------------------------------------------
from . import accesos as reglas_accesos
from .forms import AccesoCargoForm, ModulosOrganizacionForm, PerfilUsuarioForm, UsuarioAccesosForm
from .models import AccesoCargo, PerfilUsuario


def _org_administrada(request):
    """Presbiterio en sesión si el usuario es su superusuario; si no, None (y un mensaje)."""
    presbiterio = _presbiterio_en_sesion(request)
    if not presbiterio:
        messages.error(request, "Su usuario no está asociado a un presbiterio.")
        return None
    if not reglas_accesos.es_superusuario_org(request.user, presbiterio.id):
        messages.error(request, "Solo el superusuario de la organización gestiona los usuarios y sus accesos.")
        return None
    return presbiterio


def _ctx_accesos(presbiterio, pestana, **extra):
    return {"org": presbiterio, "pestana": pestana, **extra}


def _checks(form, campo, claves):
    """Casillas de módulos agrupadas por sección: [(sección, [(clave, nombre, marcada)])]."""
    marcados = set(form[campo].value() or [])
    return [(sec, [(c, n, c in marcados) for c, n in mods]) for sec, mods in reglas_accesos.por_seccion(claves)]


@_solo_superusuario
def organizacion_modulos(request, pk):
    """El superusuario del sistema elige los módulos que la organización puede usar."""
    org = get_object_or_404(Presbiterio, pk=pk)
    form = ModulosOrganizacionForm(request.POST or None, initial={"habilitados": sorted(reglas_accesos.habilitados(org.id))})
    if request.method == "POST" and form.is_valid():
        reglas_accesos.guardar_habilitados(org, form.cleaned_data["habilitados"], request.user)
        n = len(form.cleaned_data["habilitados"])
        messages.success(request, f"{org.nombre} tiene {n} de {len(reglas_accesos.MODULOS)} módulos habilitados.")
        return redirect("organizacion_modulos", pk=pk)
    return render(request, "presbiterio/accesos/organizacion_modulos.html", {"org": org, "form": form,
                  "checks": _checks(form, "habilitados", None), "campo": "habilitados",
                  "total": len(reglas_accesos.MODULOS), "propios": reglas_accesos.MODULOS_PROPIOS})


@login_required(login_url='/presbiterio/login/')
def usuario_accesos(request, up_id):
    """Perfil y módulos extra de un usuario, con el detalle de lo que puede usar y por qué."""
    presbiterio = _org_administrada(request)
    if not presbiterio:
        return redirect("menu_principal_presbiterio")
    up = get_object_or_404(Usuario_presbiterio.objects.select_related("usuario", "perfil"), pk=up_id, presbiterio=presbiterio)
    form = UsuarioAccesosForm(request.POST or None, presbiterio=presbiterio,
                              initial={"perfil": up.perfil_id, "modulos_extra": up.modulos_extra})
    if request.method == "POST" and form.is_valid():
        up.perfil = form.cleaned_data["perfil"]
        up.modulos_extra = reglas_accesos.limpiar(form.cleaned_data["modulos_extra"])
        up.save(update_fields=["perfil", "modulos_extra"])
        messages.success(request, f"Accesos de {reglas_org.nombre_usuario(up)} guardados.")
        return redirect("usuario_accesos", up_id=up.id)
    efectivos = reglas_accesos.modulos_de(up.usuario, presbiterio.id) if up.activo else set()
    detalle = [(sec, [(n, reglas_accesos.origen(up.usuario, presbiterio.id, c)) for c, n in mods])
               for sec, mods in reglas_accesos.por_seccion(efectivos)]
    return render(request, "presbiterio/accesos/usuario.html", _ctx_accesos(
        presbiterio, "usuarios", up=up, form=form, detalle=detalle, total=len(efectivos), campo="modulos_extra",
        checks=_checks(form, "modulos_extra", reglas_accesos.habilitados(presbiterio.id)),
        perfil_modulos=[reglas_accesos.nombre(c) for c in reglas_accesos.limpiar(up.perfil.modulos)] if up.perfil else []))


@login_required(login_url='/presbiterio/login/')
def perfiles_usuario(request):
    presbiterio = _org_administrada(request)
    if not presbiterio:
        return redirect("menu_principal_presbiterio")
    form = PerfilUsuarioForm(request.POST or None, presbiterio=presbiterio)
    if request.method == "POST" and form.is_valid():
        perfil = form.save()
        messages.success(request, f"Perfil «{perfil.nombre}» creado. Ahora asígnelo a los usuarios.")
        return redirect("perfiles_usuario")
    perfiles = paginar(request, PerfilUsuario.objects.filter(presbiterio=presbiterio).annotate(num_usuarios=Count("usuarios")))
    for p in perfiles:
        p.nombres_modulos = [reglas_accesos.nombre(c) for c in reglas_accesos.limpiar(p.modulos)]
    return render(request, "presbiterio/accesos/perfiles.html", _ctx_accesos(
        presbiterio, "perfiles", perfiles=perfiles, pagina=perfiles, form=form, abrir=request.method == "POST" or not perfiles,
        campo="modulos", checks=_checks(form, "modulos", reglas_accesos.habilitados(presbiterio.id))))


@login_required(login_url='/presbiterio/login/')
def perfil_usuario(request, pk):
    presbiterio = _org_administrada(request)
    if not presbiterio:
        return redirect("menu_principal_presbiterio")
    perfil = get_object_or_404(PerfilUsuario, pk=pk, presbiterio=presbiterio)
    form = PerfilUsuarioForm(request.POST or None, instance=perfil, presbiterio=presbiterio)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, f"Perfil «{perfil.nombre}» actualizado: aplica de inmediato a sus {perfil.usuarios.count()} usuario(s).")
        return redirect("perfiles_usuario")
    return render(request, "presbiterio/accesos/perfil.html", _ctx_accesos(
        presbiterio, "perfiles", perfil=perfil, form=form, usuarios=perfil.usuarios.select_related("usuario"),
        campo="modulos", checks=_checks(form, "modulos", reglas_accesos.habilitados(presbiterio.id))))


@login_required(login_url='/presbiterio/login/')
@require_POST
def perfil_usuario_eliminar(request, pk):
    presbiterio = _org_administrada(request)
    if not presbiterio:
        return redirect("menu_principal_presbiterio")
    perfil = get_object_or_404(PerfilUsuario, pk=pk, presbiterio=presbiterio)
    n, nombre = perfil.usuarios.count(), perfil.nombre
    perfil.delete()   # sus usuarios quedan sin perfil (perfil = NULL)
    messages.success(request, f"Perfil «{nombre}» eliminado" + (f": {n} usuario(s) quedaron sin perfil." if n else "."))
    return redirect("perfiles_usuario")


@login_required(login_url='/presbiterio/login/')
def accesos_cargo(request):
    """Órganos y cargos que dan acceso a un módulo (p. ej. Consistorios: Comité de Evangelismo · Secretario)."""
    presbiterio = _org_administrada(request)
    if not presbiterio:
        return redirect("menu_principal_presbiterio")
    form = AccesoCargoForm(request.POST or None, presbiterio=presbiterio,
                           initial={"modulo": request.GET.get("modulo")})
    if request.method == "POST" and form.is_valid():
        d = form.cleaned_data
        AccesoCargo.objects.create(presbiterio=presbiterio, modulo=d["modulo"], organo=d["organo"], cargo=d["cargo"],
                                   creado_por=request.user)
        messages.success(request, f"{d['cargo']} de {d['organo']} ahora tiene acceso a «{reglas_accesos.nombre(d['modulo'])}».")
        return redirect(reverse("accesos_cargo") + f"#mod-{d['modulo']}")
    reglas = {}
    for a in reglas_accesos.accesos_cargo(presbiterio.id):
        reglas.setdefault(a.modulo, []).append(a)
    secciones = [(sec, [(c, n, reglas.get(c, [])) for c, n in mods])
                 for sec, mods in reglas_accesos.por_seccion(reglas_accesos.habilitados(presbiterio.id))]
    return render(request, "presbiterio/accesos/cargos.html", _ctx_accesos(
        presbiterio, "cargos", form=form, secciones=secciones, total=sum(len(v) for v in reglas.values())))


@login_required(login_url='/presbiterio/login/')
@require_POST
def accesos_cargo_quitar(request, pk):
    presbiterio = _org_administrada(request)
    if not presbiterio:
        return redirect("menu_principal_presbiterio")
    acceso = get_object_or_404(AccesoCargo, pk=pk, presbiterio=presbiterio)
    acceso.delete()
    messages.success(request, f"{acceso.cargo} de {acceso.organo} ya no tiene acceso a «{reglas_accesos.nombre(acceso.modulo)}».")
    return redirect(reverse("accesos_cargo") + f"#mod-{acceso.modulo}")


#-----------------------------------------------------------------
#        SUPERUSUARIO DEL SISTEMA: elegir la organización en la que trabaja
#----------------------------------------------------------------
from django.utils.http import url_has_allowed_host_and_scheme


@_solo_superusuario
def seleccionar_organizacion(request):
    """El superusuario del sistema elige una organización y trabaja en ella como si fuera su superusuario."""
    siguiente = request.POST.get("siguiente") or request.GET.get("siguiente") or ""
    if not url_has_allowed_host_and_scheme(siguiente, allowed_hosts={request.get_host()}, require_https=request.is_secure()):
        siguiente = ""
    if request.method == "POST":
        if request.POST.get("accion") == "salir":
            nombre = request.session.get("presbiterio_nombre")
            salir_de_presbiterio(request)
            messages.info(request, f"Dejó de trabajar en {nombre}." if nombre else "No está trabajando en ninguna organización.")
            return redirect("seleccionar_organizacion")
        org = get_object_or_404(Presbiterio, pk=request.POST.get("organizacion") or 0, activo=True)
        cargar_presbiterio_en_sesion(request, org)
        messages.success(request, f"Ahora trabaja en {org.nombre}.")
        return redirect(siguiente or "menu_principal_presbiterio")
    q = (request.GET.get("q") or "").strip()
    qs = Presbiterio.objects.filter(activo=True).select_related("organizacion_padre").order_by("tipo", "nombre")
    if q:
        qs = qs.filter(Q(nombre__icontains=q) | Q(codigo__iexact=q))
    grupos = [(etiqueta, [o for o in qs if o.tipo == tipo]) for tipo, etiqueta in (("P", "Presbiterios"), ("S", "Sínodos"), ("G", "General"))]
    return render(request, "presbiterio/organizaciones/seleccionar.html", {
        "grupos": [(e, l) for e, l in grupos if l], "q": q, "siguiente": siguiente,
        "actual": request.session.get("presbiterio_id")})


#-----------------------------------------------------------------
#        CAMBIAR CONTRASEÑA (cualquier usuario con sesión iniciada)
#----------------------------------------------------------------
from django.contrib.auth import update_session_auth_hash
from .forms import CambiarContrasenaForm


@login_required(login_url='/presbiterio/login/')
def cambiar_contrasena(request):
    form = CambiarContrasenaForm(request.user, request.POST or None)
    if request.method == "POST" and form.is_valid():
        usuario = form.save()
        # Conserva la sesión actual (y su presbiterio); las sesiones abiertas en otros equipos se cierran
        update_session_auth_hash(request, usuario)
        messages.success(request, "Su contraseña fue cambiada. Las sesiones abiertas en otros equipos se cerraron.")
        return redirect("cambiar_contrasena")
    return render(request, "presbiterio/cuenta/cambiar_contrasena.html", {"form": form})


#-----------------------------------------------------------------
#                 BUSCADORES GENERALES (un módulo por buscador: accesos.BUSCADORES)
#----------------------------------------------------------------
from . import buscadores as reglas_buscar

# (clave de la pestaña, texto, ruta, módulo)
BUSCADORES = (
    ("mociones", "Mociones", "buscar_mociones", "buscador_mociones"),
    ("informes", "Informes a la asamblea", "buscar_informes", "buscador_informes"),
    ("actas_asamblea", "Actas de asamblea", "buscar_actas_asamblea", "buscador_actas_asamblea"),
    ("actas_organo", "Actas de órganos", "buscar_actas_organo", "buscador_actas_organo"),
)


def _buscador(request, clave, funcion, campos, plantilla, **extra):
    presbiterio = _presbiterio_en_sesion(request)
    if not presbiterio or not reglas_buscar.puede_consultar(request.user, presbiterio.id):
        messages.error(request, "Su usuario no está asociado a esta organización.")
        return redirect("menu_principal_presbiterio")
    pagina = paginar(request, funcion(presbiterio, request.GET))
    pestanas = [(c, texto, ruta) for c, texto, ruta, modulo in BUSCADORES if reglas_accesos.puede(request, modulo)]
    contexto = {"pagina": pagina, "f": request.GET, "buscador_activo": clave, "buscadores": pestanas,
                "busco": reglas_buscar.hay_busqueda(request.GET, campos), **reglas_buscar.catalogos(presbiterio), **extra}
    return render(request, f"presbiterio/buscadores/{plantilla}.html", contexto)


@login_required(login_url='/presbiterio/login/')
def buscar_mociones(request):
    return _buscador(request, "mociones", reglas_buscar.mociones, reglas_buscar.FILTROS_MOCIONES, "mociones")


@login_required(login_url='/presbiterio/login/')
def buscar_informes(request):
    por = request.GET.get("por") if request.GET.get("por") in (reglas_buscar.POR_ORGANO, reglas_buscar.POR_MODERADOR) \
        else reglas_buscar.POR_ORGANO
    return _buscador(request, "informes", reglas_buscar.informes, reglas_buscar.FILTROS_INFORMES, "informes", por=por)


@login_required(login_url='/presbiterio/login/')
def buscar_actas_asamblea(request):
    return _buscador(request, "actas_asamblea", reglas_buscar.actas_asamblea, reglas_buscar.FILTROS_ACTAS_ASAMBLEA,
                     "actas_asamblea")


@login_required(login_url='/presbiterio/login/')
def buscar_actas_organo(request):
    return _buscador(request, "actas_organo", reglas_buscar.actas_organo, reglas_buscar.FILTROS_ACTAS_ORGANO,
                     "actas_organo")


@login_required(login_url='/presbiterio/login/')
def buscador_archivo(request, clave, pk):
    """Abre (?descargar=0) o descarga un archivo encontrado en los buscadores; solo si es de la organización en sesión."""
    pid = request.session.get("presbiterio_id")
    if not reglas_buscar.puede_consultar(request.user, pid):
        raise Http404
    obj = reglas_buscar.archivo(clave, pk, pid)
    if not obj:
        raise Http404
    try:
        return FileResponse(obj.archivo.open("rb"), as_attachment=request.GET.get("descargar") != "0",
                            filename=reglas_buscar.nombre_archivo(obj))
    except FileNotFoundError:
        raise Http404("El archivo no se encuentra en el servidor.")


#-----------------------------------------------------------------
#                 HISTÓRICO DE MIS VOTACIONES (módulo «mis_votaciones»)
#----------------------------------------------------------------
from . import mis_votaciones as reglas_mis_votos


@login_required(login_url='/presbiterio/login/')
def mis_votaciones(request):
    presbiterio = _presbiterio_en_sesion(request)
    if not presbiterio or not reglas_buscar.puede_consultar(request.user, presbiterio.id):
        messages.error(request, "Su usuario no está asociado a esta organización.")
        return redirect("menu_principal_presbiterio")
    lista = reglas_mis_votos.votos(request.user, presbiterio.id, request.GET)
    return render(request, "presbiterio/votacion/mis_votaciones.html", {
        "pagina": paginar(request, lista), "resumen": reglas_mis_votos.resumen(lista), "f": request.GET,
        "clases": reglas_mis_votos.CLASES, "busco": reglas_buscar.hay_busqueda(request.GET, reglas_mis_votos.FILTROS),
        **reglas_buscar.catalogos(presbiterio),
    })



#-----------------------------------------------------------------
#                 RECUPERAR LA CONTRASEÑA
#----------------------------------------------------------------
from django.contrib.auth import views as auth_views


class RecuperarContrasenaView(auth_views.PasswordResetView):
    """Pide el usuario o el correo y envía un enlace de un solo uso al correo registrado.
    Siempre muestra la misma respuesta, exista o no la cuenta (no revela quién está registrado)."""
    template_name = "presbiterio/cuenta/recuperar.html"
    email_template_name = "presbiterio/cuenta/recuperar_correo.txt"
    subject_template_name = "presbiterio/cuenta/recuperar_asunto.txt"
    success_url = reverse_lazy("recuperar_contrasena_enviado")
    extra_context = {"banner": "/media/header.jpg"}

    def get_form_class(self):
        from .forms import RecuperarContrasenaForm
        return RecuperarContrasenaForm


class RecuperarEnviadoView(auth_views.PasswordResetDoneView):
    template_name = "presbiterio/cuenta/recuperar_enviado.html"
    extra_context = {"banner": "/media/header.jpg"}


class RecuperarConfirmarView(auth_views.PasswordResetConfirmView):
    template_name = "presbiterio/cuenta/recuperar_confirmar.html"
    success_url = reverse_lazy("recuperar_contrasena_listo")
    extra_context = {"banner": "/media/header.jpg"}

    def get_form_class(self):
        from .forms import NuevaContrasenaForm
        return NuevaContrasenaForm


class RecuperarListoView(auth_views.PasswordResetCompleteView):
    template_name = "presbiterio/cuenta/recuperar_listo.html"
    extra_context = {"banner": "/media/header.jpg"}
