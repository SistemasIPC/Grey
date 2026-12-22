from django.contrib import admin

# Register your models here.
from django.contrib import admin
from .models import Asamblea,Estado_asamblea,Modalidad_asamblea, Miembro,Estado_miembro, Tipo_miembro, Estado_asistente
from .models import Asistente, Estado_organo,Postulado,VotacionPostulado
from .models import Estado_mocion,Tipo_mocion,Tipo_presenta_mocion,Tipo_organo,Organo,Mocion, Opcion_votacion_mocion, Votacion_mocion
from .models import Miembro_organo, Cargo_organo, Acta, ArchivoActa
from .models import Sesion_asamblea,Presbiterio, ConfiPresbiterio, ReporteAnualIglesia, Usuario_presbiterio, ModulosOrganizacion, AccesoCargo, Encuesta

# Register your models here.
admin.site.register(Usuario_presbiterio)
admin.site.register(Asamblea)
admin.site.register(Estado_asamblea)
admin.site.register(Modalidad_asamblea)
admin.site.register(Miembro)
admin.site.register(Estado_miembro)
admin.site.register(Tipo_miembro)
admin.site.register(Estado_asistente)
admin.site.register(Asistente)
admin.site.register(Estado_mocion)
admin.site.register(Tipo_presenta_mocion)
admin.site.register(Tipo_organo)
admin.site.register(Organo)
admin.site.register(Mocion)
admin.site.register(Opcion_votacion_mocion)
admin.site.register(Votacion_mocion)

admin.site.register(Estado_organo)
admin.site.register(Miembro_organo)
admin.site.register(Cargo_organo)
admin.site.register(Acta)
admin.site.register(ArchivoActa)
admin.site.register(Postulado)
admin.site.register(VotacionPostulado)
admin.site.register(Sesion_asamblea)
admin.site.register(Presbiterio)
admin.site.register(ReporteAnualIglesia)



admin.site.register(Encuesta)
admin.site.register(ModulosOrganizacion)
admin.site.register(AccesoCargo)



from .models import Sesion, PausaSesion, ActividadSesion, VerificacionQuorum


class PausaSesionInline(admin.TabularInline):
    model = PausaSesion
    extra = 0


class ActividadSesionInline(admin.TabularInline):
    model = ActividadSesion
    extra = 0


@admin.register(Sesion)
class SesionAdmin(admin.ModelAdmin):
    list_display = ("asamblea", "numero", "nombre", "estado", "hora_inicio", "hora_cierre")
    list_filter = ("estado", "asamblea")
    readonly_fields = ("numero",)
    inlines = [PausaSesionInline, ActividadSesionInline]


@admin.register(VerificacionQuorum)
class VerificacionQuorumAdmin(admin.ModelAdmin):
    list_display = ("sesion", "fecha", "presentes", "total_activos", "requeridos", "aprobado")
    list_filter = ("aprobado",)
    filter_horizontal = ("asistentes",)


from .models import Clase_mocion


class TipoMocionInline(admin.TabularInline):
    model = Tipo_mocion
    fields = ("orden", "descripcion", "requiere_secundar", "votacion", "debatible", "enmendable", "reconsiderable")
    extra = 0


@admin.register(Clase_mocion)
class ClaseMocionAdmin(admin.ModelAdmin):
    list_display = ("orden", "descripcion", "proposito")
    list_display_links = ("descripcion",)
    inlines = [TipoMocionInline]


@admin.register(Tipo_mocion)
class TipoMocionAdmin(admin.ModelAdmin):
    list_display = ("descripcion", "clase", "requiere_secundar", "votacion", "debatible", "enmendable",
                    "reconsiderable", "umbral_aprobacion")
    list_filter = ("clase", "votacion", "requiere_secundar")
    readonly_fields = ("umbral_aprobacion",)
    fieldsets = (
        (None, {"fields": ("clase", "orden", "codigo", "descripcion", "referencia")}),
        ("Características", {"fields": ("requiere_secundar", "votacion", "detalle_votacion", "umbral_aprobacion",
                                        "debatible", "enmendable", "reconsiderable", "caracteristicas")}),
    )



@admin.register(ConfiPresbiterio)
class ConfiPresbiterioAdmin(admin.ModelAdmin):
    list_display = ("presbiterio", "fecha_reporte", "cantidad_anios", "periodo_miembros_organo",
                    "tipo_votacion_postulacion", "voto_limitado")


from .models import EleccionPostulacion, Candidato, ProcesoVotacionPostulacion, VacantePostulacion


@admin.register(EleccionPostulacion)
class EleccionPostulacionAdmin(admin.ModelAdmin):
    list_display = ("asamblea", "organo", "cargo", "activa", "votada")
    list_filter = ("asamblea",)


@admin.register(Candidato)
class CandidatoAdmin(admin.ModelAdmin):
    list_display = ("miembro", "eleccion", "votos", "elegido")
    list_filter = ("eleccion__asamblea",)


admin.site.register(VacantePostulacion)
admin.site.register(ProcesoVotacionPostulacion)

from .models import InformeAsamblea, ArchivoInforme


class ArchivoInformeInline(admin.TabularInline):
    model = ArchivoInforme
    extra = 0


@admin.register(InformeAsamblea)
class InformeAsambleaAdmin(admin.ModelAdmin):
    list_display = ("asamblea", "organo", "miembro", "titulo", "activa", "votada", "aprobada")
    list_filter = ("asamblea",)
    inlines = [ArchivoInformeInline]

from .models import DocumentoAsamblea


@admin.register(DocumentoAsamblea)
class DocumentoAsambleaAdmin(admin.ModelAdmin):
    list_display = ("asamblea", "tipo", "nombre_original", "creado")
    list_filter = ("tipo", "asamblea")

from .models import ModeracionIglesia, ReporteModeracion


@admin.register(ModeracionIglesia)
class ModeracionIglesiaAdmin(admin.ModelAdmin):
    list_display = ("iglesia", "moderador", "fecha_inicio", "fecha_fin")
    list_filter = ("fecha_fin",)


admin.site.register(ReporteModeracion)
