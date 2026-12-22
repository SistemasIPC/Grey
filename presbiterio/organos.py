"""
Reglas de gestión de órganos y de sus miembros (Miembro_organo).

Un miembro está VIGENTE en un órgano si su período no ha terminado:
fecha_fin vacía o posterior a hoy. La fecha_fin es el día en que deja el cargo.
"""
from django.db.models import Q
from django.utils import timezone

from .asistencia import normalizar
from .models import Acta, Miembro_organo, Mocion, Postulado

TIPO_MIEMBRO_MINISTRO = "ministro"   # descripción de Tipo_miembro que cuenta como ministro
TIPO_MIEMBRO_ANCIANO = "anciano"     # cuenta como anciano todo tipo que empiece así ("Anciano gobernante")
CODIGO_ORGANO_ACTIVO = "AC"          # Estado_organo con el que se crea un órgano (lo usa la postulación)


def hoy():
    return timezone.localdate()


def filtro_vigentes(prefijo=""):
    return Q(**{f"{prefijo}fecha_fin__isnull": True}) | Q(**{f"{prefijo}fecha_fin__gt": hoy()})


def es_vigente(mo):
    return mo.fecha_fin is None or mo.fecha_fin > hoy()


def es_ministro(miembro):
    return bool(miembro and miembro.id_tipo_id and normalizar(miembro.id_tipo.descripcion) == TIPO_MIEMBRO_MINISTRO)


def es_anciano(miembro):
    return bool(miembro and miembro.id_tipo_id and normalizar(miembro.id_tipo.descripcion).startswith(TIPO_MIEMBRO_ANCIANO))


def cupos_por_cargo(organo):
    """{id_cargo: cantidad requerida} según la configuración del órgano."""
    return {oc.cargo_id: oc.cantidad for oc in organo.cargos_requeridos.all()}


def cupos_libres(organo):
    """
    Puestos sin ocupar según la composición: {id_cargo o None: cantidad}.
    - Órgano sin elección por cargo: {None: cantidad_miembros - vigentes}.
    - Elección por cargo: por cada cargo configurado, su cantidad - vigentes en ese cargo; lo que quede libre
      del total (cantidad_miembros) sin cargo asignado va a None.
    - Si hay cantidad_miembros, la suma nunca supera cantidad_miembros - vigentes (p. ej. vigentes sin cargo).
    Solo incluye cantidades mayores que 0.
    """
    actuales = list(vigentes(organo).values_list("id_cargo_id", flat=True))
    # nunca más puestos libres que los que faltan para completar el total del órgano
    total = None if organo.cantidad_miembros is None else max(0, organo.cantidad_miembros - len(actuales))
    libres = {}
    if organo.eleccion_por_cargo:
        disponible = total
        for oc in organo.cargos_requeridos.select_related("cargo").order_by("id"):
            n = oc.cantidad - sum(1 for c in actuales if c == oc.cargo_id)
            if disponible is not None:
                n = min(n, disponible)
            if n > 0:
                libres[oc.cargo_id] = n
                if disponible is not None:
                    disponible -= n
    if total is not None:
        resto = total - sum(libres.values())
        if resto > 0:
            libres[None] = libres.get(None, 0) + resto
    return libres


def miembros_de(organo):
    return (Miembro_organo.objects.filter(id_organo=organo)
            .select_related("id_miembro__id_tipo", "id_cargo", "id_estado")
            .order_by("id_miembro__apellido", "id_miembro__nombre", "-fecha_inicio"))


def vigentes(organo):
    return Miembro_organo.objects.filter(id_organo=organo).filter(filtro_vigentes())


def resumen(organo):
    actuales = list(vigentes(organo).select_related("id_miembro__id_tipo"))
    cargos = [{
        "id": oc.cargo_id, "cargo": str(oc.cargo), "cantidad": oc.cantidad,
        "ocupados": sum(1 for mo in actuales if mo.id_cargo_id == oc.cargo_id),
    } for oc in organo.cargos_requeridos.select_related("cargo")]
    return {
        "vigentes": len(actuales),
        "capacidad": organo.cantidad_miembros,
        "ministros": sum(1 for mo in actuales if es_ministro(mo.id_miembro)),
        "cantidad_ministro": organo.cantidad_ministro,
        "ancianos": sum(1 for mo in actuales if es_anciano(mo.id_miembro)),
        "cantidad_ancianos": organo.cantidad_ancianos,
        "sin_distingo_tipo": organo.sin_distingo_tipo,
        "cargos": cargos,
        "postulacion": organo.elegible_asamblea,
        "eleccion_por_cargo": organo.eleccion_por_cargo,
    }


def relaciones_organo(organo):
    """Registros que se borrarían en cascada si se elimina el órgano."""
    conteos = {
        "miembros registrados": Miembro_organo.objects.filter(id_organo=organo).count(),
        "actas": Acta.objects.filter(id_organo=organo).count(),
        "postulaciones": Postulado.objects.filter(id_organo=organo).count(),
        "mociones presentadas": Mocion.objects.filter(id_organo_presenta=organo).count(),
    }
    return {k: v for k, v in conteos.items() if v}


def miembro_organo_json(mo):
    m = mo.id_miembro
    return {
        "id": mo.id,
        "id_miembro": mo.id_miembro_id,
        "nombre": f"{m.apellido}, {m.nombre}" if m else "Sin miembro",
        "identificacion": m.identificacion if m else "",
        "tipo_miembro": str(m.id_tipo) if m and m.id_tipo_id else "",
        "ministro": es_ministro(m),
        "id_cargo": mo.id_cargo_id, "cargo": str(mo.id_cargo) if mo.id_cargo_id else "",
        "id_estado": mo.id_estado_id, "estado": str(mo.id_estado) if mo.id_estado_id else "",
        "fecha_inicio": mo.fecha_inicio.isoformat() if mo.fecha_inicio else "",
        "fecha_fin": mo.fecha_fin.isoformat() if mo.fecha_fin else "",
        "observacion": mo.observacion or "",
        "vigente": es_vigente(mo),
    }


def estado_json(organo):
    return {
        "miembros": [miembro_organo_json(mo) for mo in miembros_de(organo)],
        "resumen": resumen(organo),
    }
