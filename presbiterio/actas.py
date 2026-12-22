"""
Actas de los órganos.

- Cada reunión de un órgano tiene un acta (Acta) con número consecutivo por órgano, asignado por el sistema,
  y datos de la reunión (fecha, tipo, modalidad, horas, lugar, asistentes, descripción, conclusiones).
- Cada acta tiene un archivo del acta (ArchivoActa con principal=True; al cargar otro se reemplaza) y
  varios archivos de soporte.
- Solo gestiona las actas de un órgano quien inició sesión y es miembro vigente de ese órgano con cargo de
  secretario o moderador. Los demás no ven ni descargan nada de este módulo.
"""
import os

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Max

from . import organos as reglas_organo
from .asistencia import normalizar
from .informes import EXTENSIONES_PERMITIDAS, TAMANO_MAXIMO_MB, _tamano, _validar_archivos
from .models import Acta, ArchivoActa, Miembro, Miembro_organo, Organo

# Cargos que gestionan actas: por código o por nombre (sin tildes ni mayúsculas)
CODIGOS_CARGO_GESTION = {"SE", "MO"}
NOMBRES_CARGO_GESTION = ("secretari", "moderador")


def es_cargo_de_gestion(cargo):
    if not cargo:
        return False
    return (cargo.codigo or "").upper() in CODIGOS_CARGO_GESTION or \
        normalizar(cargo.descripcion).startswith(NOMBRES_CARGO_GESTION)


def cargos_del_usuario(usuario):
    """{id_organo: cargo} de los órganos donde el usuario es miembro vigente con cargo de secretario o moderador."""
    if not usuario.is_authenticated:
        return {}
    mos = (Miembro_organo.objects.filter(id_miembro__id_usuario=usuario).filter(reglas_organo.filtro_vigentes())
           .select_related("id_cargo"))
    return {mo.id_organo_id: mo.id_cargo for mo in mos if es_cargo_de_gestion(mo.id_cargo)}


def organos_gestionables(usuario):
    return Organo.objects.filter(pk__in=cargos_del_usuario(usuario).keys()).order_by("descripcion")


def puede_gestionar(usuario, organo):
    return organo.id in cargos_del_usuario(usuario)


def miembro_del_usuario(usuario, organo):
    return Miembro.objects.filter(id_usuario=usuario, miembro_organo__id_organo=organo).first() or \
        Miembro.objects.filter(id_usuario=usuario).first()


# ---------- Actas ----------
def siguiente_numero(organo):
    return (Acta.objects.filter(id_organo=organo).aggregate(n=Max("numero"))["n"] or 0) + 1


def crear_acta(organo, form, usuario):
    """Guarda el acta con el siguiente número consecutivo del órgano (bloqueando el órgano)."""
    with transaction.atomic():
        Organo.objects.select_for_update().filter(pk=organo.pk).first()
        acta = form.save(commit=False)
        acta.id_organo = organo
        acta.id_miembro = miembro_del_usuario(usuario, organo)
        acta.numero = siguiente_numero(organo)
        acta.save()
    return acta


def _validar_editable(acta):
    if acta.confirmada:
        raise ValidationError("El acta está confirmada: desconfírmela para modificarla.")


def eliminar_acta(acta):
    _validar_editable(acta)
    for a in acta.archivos.all():
        a.archivo.delete(save=False)
    acta.delete()


# ---------- Archivos ----------
def _guardar(acta, f, principal, descripcion, usuario):
    a = ArchivoActa(id_acta=acta, id_organo=acta.id_organo, principal=principal,
                    nombre_original=os.path.basename(f.name)[:255], tamano=f.size,
                    descripcion=(descripcion or "").strip()[:200], subido_por=usuario)
    a.archivo.save(f.name, f, save=True)
    return a


def cargar_archivo_acta(acta, archivo, usuario):
    """Archivo del acta: uno solo; si ya había, se reemplaza."""
    _validar_editable(acta)
    if not archivo:
        raise ValidationError("Seleccione el archivo del acta.")
    _validar_archivos([archivo])
    with transaction.atomic():
        anterior = acta.archivos.filter(principal=True).first()
        if anterior:
            anterior.archivo.delete(save=False)
            anterior.delete()
        return _guardar(acta, archivo, True, "", usuario)


def cargar_soportes(acta, archivos, descripcion, usuario):
    _validar_editable(acta)
    _validar_archivos(archivos)
    with transaction.atomic():
        return [_guardar(acta, f, False, descripcion, usuario) for f in archivos]


def eliminar_archivo(archivo):
    _validar_editable(archivo.id_acta)
    archivo.archivo.delete(save=False)
    archivo.delete()


def confirmar(acta, valor):
    if valor and not acta.archivos.filter(principal=True).exists():
        raise ValidationError("Cargue el archivo del acta antes de confirmarla.")
    acta.confirmada = bool(valor)
    acta.save(update_fields=["confirmada"])


def nombre_archivo(a):
    return a.nombre_original or os.path.basename(a.archivo.name)


def tamano_archivo(a):
    return _tamano(a.tamano) if a.tamano else ""


EXTENSIONES = ", ".join(sorted(e[1:] for e in EXTENSIONES_PERMITIDAS))
ACEPTA = ",".join(sorted(EXTENSIONES_PERMITIDAS))
