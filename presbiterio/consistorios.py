"""
Consistorios de las iglesias.

- Cada iglesia tiene un solo consistorio (Consistorio.iglesia es OneToOne); se crea la primera vez que se gestiona.
- Lo gestiona el moderador vigente de la iglesia (ModeracionIglesia sin fecha_fin), es decir, el ministro que el
  presbiterio asignó como moderador en el módulo de moderadores.
- Además gestionan TODOS los consistorios de las iglesias activas de la organización quienes tienen el módulo
  «consistorios» (presbiterio/accesos.py): su superusuario, y los perfiles, usuarios u órganos/cargos a los que el
  superusuario se lo asigne (por ejemplo, Comité de Evangelismo · Secretario).
- Integrantes: miembros del presbiterio con tipo «Anciano…» y estado activo. Se buscan entre los existentes o se
  crean (miembro + usuario de acceso + vínculo con el presbiterio).
- Un miembro solo puede estar activo en un consistorio (restricción en la base de datos).
- Retirar a alguien no lo borra: se cierra su registro con fecha y motivo, y queda el historial.
"""
import datetime

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.utils import timezone

from . import asistencia
from . import organos as reglas_organo
from .models import Consistorio, Miembro, MiembroConsistorio, ModeracionIglesia, Tipo_miembro, Usuario_presbiterio


def hoy():
    return timezone.localdate()


# ---------- Quién gestiona ----------
def mis_moderaciones(usuario):
    """Iglesias que el usuario modera hoy (de las que gestiona el consistorio)."""
    if not usuario.is_authenticated:
        return ModeracionIglesia.objects.none()
    return (ModeracionIglesia.objects.filter(moderador__id_usuario=usuario, fecha_fin__isnull=True)
            .select_related("iglesia", "moderador").order_by("iglesia__nombre"))


def organizaciones_a_cargo(usuario):
    """
    {presbiterio_id: motivo} de las organizaciones cuyos consistorios gestiona el usuario por completo: quienes tienen
    el módulo «consistorios» (superusuario de la organización, su perfil, un módulo extra o un cargo configurado en
    Configuración → Accesos por órgano y cargo).
    """
    from . import accesos
    from .models import AccesoCargo, Miembro_organo
    a_cargo = {}
    if not usuario.is_authenticated:
        return a_cargo
    for up in Usuario_presbiterio.objects.filter(usuario=usuario, activo=True, presbiterio__activo=True).select_related("perfil"):
        pid = up.presbiterio_id
        if "consistorios" not in accesos.modulos_de(usuario, pid):
            continue
        if up.superusuario or usuario.is_superuser:
            a_cargo[pid] = "Superusuario de la organización"
            continue
        cargos = set(Miembro_organo.objects.filter(reglas_organo.filtro_vigentes(), id_miembro__id_usuario=usuario,
                                                   id_organo__organizacion_id=pid).values_list("id_organo_id", "id_cargo_id"))
        por_cargo = [a for a in AccesoCargo.objects.filter(presbiterio_id=pid, modulo="consistorios").select_related("organo", "cargo")
                     if (a.organo_id, a.cargo_id) in cargos]
        if por_cargo:
            a_cargo[pid] = f"{por_cargo[0].cargo} de {por_cargo[0].organo}"
        elif up.perfil and "consistorios" in up.perfil.modulos:
            a_cargo[pid] = f"Perfil {up.perfil.nombre}"
        else:
            a_cargo[pid] = "Acceso asignado por el superusuario"
    return a_cargo


def gestionables(usuario):
    """Iglesias cuyo consistorio puede gestionar el usuario: [{iglesia, moderacion, motivo}], por nombre."""
    from . import moderaciones as reglas_moderacion
    from base.models import Iglesia
    filas = {}
    for mod in mis_moderaciones(usuario):
        filas[mod.iglesia_id] = {"iglesia": mod.iglesia, "moderacion": mod, "motivo": "Moderador de la iglesia"}
    for presbiterio_id, motivo in organizaciones_a_cargo(usuario).items():
        for iglesia in reglas_moderacion.iglesias(presbiterio_id):   # iglesias activas de categoría «Iglesia»
            if iglesia.id not in filas:
                filas[iglesia.id] = {"iglesia": iglesia, "moderacion": reglas_moderacion.vigente(iglesia), "motivo": motivo}
    return sorted(filas.values(), key=lambda f: asistencia.normalizar(f["iglesia"].nombre))


def consistorio_gestionable(usuario, iglesia_id):
    """(consistorio, moderacion vigente o None, motivo) si el usuario puede gestionarlo; si no, PermissionDenied."""
    fila = next((f for f in gestionables(usuario) if str(f["iglesia"].id) == str(iglesia_id)), None)
    if not fila:
        raise PermissionDenied("Gestionan el consistorio el moderador de la iglesia y quienes tengan el módulo "
                               "Consistorios (superusuario de la organización, perfiles o cargos con acceso).")
    consistorio, _ = Consistorio.objects.get_or_create(iglesia=fila["iglesia"], defaults={"creado_por": usuario})
    return consistorio, fila["moderacion"], fila["motivo"]


def presbiterio_de(consistorio):
    return consistorio.iglesia.presbiterio


# ---------- Consultas ----------
def vigentes(consistorio):
    return (consistorio.integrantes.filter(fecha_fin__isnull=True).select_related("miembro__id_tipo", "agregado_por")
            .order_by("miembro__apellido", "miembro__nombre"))


def anteriores(consistorio):
    return (consistorio.integrantes.filter(fecha_fin__isnull=False)
            .select_related("miembro", "agregado_por", "finalizado_por").order_by("-fecha_fin", "-id"))


def _ancianos_activos(presbiterio):
    return (Miembro.objects.filter(organizacion=presbiterio, id_estado__codigo=asistencia.CODIGO_MIEMBRO_ACTIVO,
                                   id_tipo__descripcion__istartswith=reglas_organo.TIPO_MIEMBRO_ANCIANO)
            .select_related("id_tipo"))


def ancianos_disponibles(consistorio, q=""):
    """Ancianos activos del presbiterio que no están activos en ningún consistorio."""
    qs = (_ancianos_activos(presbiterio_de(consistorio))
          # (con exclude(consistorios__fecha_fin__isnull=True) Django también excluiría a quienes nunca han
          #  estado en un consistorio, porque el LEFT JOIN deja fecha_fin en NULL)
          .exclude(pk__in=MiembroConsistorio.objects.filter(fecha_fin__isnull=True).values("miembro_id"))
          .order_by("apellido", "nombre"))
    q = (q or "").strip()
    if q:
        qs = qs.filter(Q(nombre__icontains=q) | Q(apellido__icontains=q) | Q(identificacion__icontains=q))
    return qs


def tipo_anciano():
    """Tipo de miembro con el que se crean los integrantes nuevos («Anciano gobernante»)."""
    return next((t for t in Tipo_miembro.objects.order_by("id")
                 if asistencia.normalizar(t.descripcion).startswith(reglas_organo.TIPO_MIEMBRO_ANCIANO)), None)


# ---------- Cambios ----------
def _fecha(valor, nombre):
    if isinstance(valor, datetime.date):
        return valor
    try:
        return datetime.date.fromisoformat(str(valor or "")) if valor else hoy()
    except ValueError:
        raise ValidationError(f"La fecha de {nombre} no es válida.")


def agregar(consistorio, miembro_id, usuario, fecha=None):
    """Ingresa un anciano activo del presbiterio al consistorio."""
    fecha = _fecha(fecha, "ingreso")
    if fecha > hoy():
        raise ValidationError("La fecha de ingreso no puede ser futura.")
    miembro = (Miembro.objects.filter(pk=miembro_id or 0, organizacion=presbiterio_de(consistorio))
               .select_related("id_tipo", "id_estado").first())
    if not miembro:
        raise ValidationError("Seleccione un miembro del presbiterio.")
    if not reglas_organo.es_anciano(miembro):
        raise ValidationError(f"{miembro.nombre_completo} no es anciano: solo los ancianos integran el consistorio.")
    if not miembro.id_estado or miembro.id_estado.codigo != asistencia.CODIGO_MIEMBRO_ACTIVO:
        raise ValidationError(f"{miembro.nombre_completo} no está activo.")
    try:
        with transaction.atomic():
            Miembro.objects.select_for_update().filter(pk=miembro.pk).first()   # dos altas simultáneas del mismo miembro
            actual = MiembroConsistorio.objects.filter(miembro=miembro, fecha_fin__isnull=True).select_related("consistorio__iglesia").first()
            if actual:
                if actual.consistorio_id == consistorio.id:
                    raise ValidationError(f"{miembro.nombre_completo} ya está activo en este consistorio.")
                raise ValidationError(f"{miembro.nombre_completo} está activo en el consistorio de "
                                      f"{actual.consistorio.iglesia.nombre}: un miembro solo puede estar en un consistorio.")
            return MiembroConsistorio.objects.create(consistorio=consistorio, miembro=miembro, fecha_inicio=fecha,
                                                     agregado_por=usuario)
    except IntegrityError:
        raise ValidationError(f"{miembro.nombre_completo} ya está activo en un consistorio.")


def crear_y_agregar(consistorio, form, usuario, fecha=None):
    """Crea el miembro (anciano) y su usuario de acceso, lo vincula al presbiterio y lo ingresa al consistorio."""
    with transaction.atomic():
        miembro = form.save()   # el formulario también lo asocia a la organización (Usuario_presbiterio)
        integrante = agregar(consistorio, miembro.id, usuario, fecha)
    return integrante


def retirar(integrante, usuario, fecha=None, motivo=""):
    if not integrante.vigente:
        raise ValidationError("Ese registro ya estaba cerrado.")
    fecha = _fecha(fecha, "retiro")
    if fecha > hoy():
        raise ValidationError("La fecha de retiro no puede ser futura.")
    if fecha < integrante.fecha_inicio:
        raise ValidationError(f"La fecha de retiro no puede ser anterior al ingreso ({integrante.fecha_inicio:%d/%m/%Y}).")
    integrante.fecha_fin, integrante.motivo_fin = fecha, (motivo or "").strip()[:200]
    integrante.finalizado_por = usuario
    integrante.save(update_fields=["fecha_fin", "motivo_fin", "finalizado_por"])
    return integrante


# ---------- Ficha del miembro ----------
def resumen_miembro(miembro):
    """Historial de consistorios del miembro: cuántos ha integrado y en cuál está activo hoy."""
    registros = list(miembro.consistorios.select_related("consistorio__iglesia").order_by("-fecha_inicio", "-id"))
    return {"registros": registros,
            "total": len({r.consistorio_id for r in registros}),
            "actual": next((r for r in registros if r.vigente), None)}
