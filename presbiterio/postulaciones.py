"""
Postulaciones: elección de miembros de los órganos en una asamblea.

Momentos:
1. Configurar postulaciones: por cada órgano de postulación se marcan los miembros vigentes cuyo puesto se
   elige (por defecto, quienes cumplen período este año). Cada marcado es una vacante (VacantePostulacion);
   la cantidad de vacantes es la cantidad de puestos a elegir. Al guardar se crean las elecciones
   (EleccionPostulacion): una por órgano o, si el órgano se elige por cargo, una por cargo.
   Además de las vacantes, se eligen los puestos sin ocupar según la composición del órgano
   (cantidad_miembros o cantidad por cargo menos los vigentes).
2. Hacer postulaciones: por cada elección se registran candidatos (Candidato). Se exige al menos tantos
   candidatos como puestos y, por órgano, los ministros y ancianos que faltan para completar
   cantidad_ministro y cantidad_ancianos (descontando a quienes permanecen en el órgano). Si alguna de las
   dos cantidades es 0, el órgano es sin distingo del tipo de miembro y no hay requisito por tipo.
   Luego se activa la elección que se va a votar (una activa por asamblea).
3 y 4. La votación está en votacion_postulacion.py.
"""
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Q

from . import asistencia
from . import organos as reglas_organo
from .asistencia import normalizar
from .models import (Candidato, Cargo_organo, EleccionPostulacion, Miembro, Miembro_organo, Organo, ProcesoVotacion,
                     ProcesoVotacionPostulacion, Sesion, VacantePostulacion)


# ---------- Consultas básicas ----------
def organos_postulacion(asamblea):
    return (Organo.objects.filter(organizacion_id=asamblea.organizacion_id, elegible_asamblea=True)
            .order_by("descripcion"))


def cumple_periodo(mo, anio=None):
    """Cumple período si su fecha de fin cae en el año en curso (o antes)."""
    anio = anio or reglas_organo.hoy().year
    return bool(mo.fecha_fin and mo.fecha_fin.year <= anio)


def _vigentes(organo):
    return list(reglas_organo.vigentes(organo).select_related("id_miembro__id_tipo", "id_cargo")
                .order_by("id_miembro__apellido", "id_miembro__nombre"))


def _tipo_miembro(m):
    return "ministro" if reglas_organo.es_ministro(m) else "anciano" if reglas_organo.es_anciano(m) else "otro"


def _validar_editable(asamblea):
    if asistencia.esta_cerrada(asamblea):
        raise ValidationError("La asamblea está cerrada: las postulaciones solo se pueden consultar.")


def votacion_abierta(asamblea):
    return (ProcesoVotacionPostulacion.objects.filter(eleccion__asamblea=asamblea, abierta=True).exists()
            or ProcesoVotacion.de_asamblea(asamblea.id).filter(abierta=True).exists())


def _organo_bloqueado(asamblea, organo):
    """Un órgano cuya elección ya se activó o votó no cambia su configuración."""
    return EleccionPostulacion.objects.filter(asamblea=asamblea, organo=organo).filter(
        Q(activa=True) | Q(votada=True) | Q(procesos__isnull=False)).exists()


# ---------- 1. Configurar postulaciones ----------
def configuracion_guardada(asamblea):
    return EleccionPostulacion.objects.filter(asamblea=asamblea).exists() or \
        VacantePostulacion.objects.filter(asamblea=asamblea).exists()


def datos_configuracion(asamblea):
    anio = reglas_organo.hoy().year
    guardada = configuracion_guardada(asamblea)
    marcadas = set(VacantePostulacion.objects.filter(asamblea=asamblea).values_list("miembro_organo_id", flat=True))
    organos = []
    for o in organos_postulacion(asamblea):
        miembros = []
        for mo in _vigentes(o):
            cumple = cumple_periodo(mo, anio)
            m = mo.id_miembro
            miembros.append({
                "id": mo.id, "nombre": m.nombre_completo if m else "—",
                "tipo": str(m.id_tipo) if m and m.id_tipo_id else "", "clase": _tipo_miembro(m),
                "cargo": str(mo.id_cargo) if mo.id_cargo_id else "",
                "fecha_inicio": mo.fecha_inicio.isoformat(), "fecha_fin": mo.fecha_fin.isoformat() if mo.fecha_fin else "",
                "cumple": cumple,
                "seleccionado": (mo.id in marcadas) if guardada else cumple,
            })
        libres = reglas_organo.cupos_libres(o)
        cargos = {c.id: str(c) for c in Cargo_organo.objects.filter(pk__in=[k for k in libres if k])}
        organos.append({
            "id": o.id, "nombre": str(o), "eleccion_por_cargo": o.eleccion_por_cargo,
            "cupos_libres": sum(libres.values()),
            "cupos_libres_cargo": [{"cargo": cargos.get(k, "Sin cargo") if k else "Sin cargo", "cantidad": n}
                                   for k, n in libres.items()] if o.eleccion_por_cargo else [],
            "cantidad_miembros": o.cantidad_miembros, "cantidad_ministro": o.cantidad_ministro or 0,
            "cantidad_ancianos": o.cantidad_ancianos or 0, "sin_distingo_tipo": o.sin_distingo_tipo,
            "bloqueado": _organo_bloqueado(asamblea, o), "miembros": miembros,
        })
    return {"anio": anio, "guardada": guardada, "editable": not asistencia.esta_cerrada(asamblea), "organos": organos}


def guardar_configuracion(asamblea, ids, usuario):
    """Guarda las vacantes marcadas y sincroniza las elecciones (por órgano o por cargo)."""
    _validar_editable(asamblea)
    try:
        ids = {int(i) for i in ids}
    except (TypeError, ValueError):
        raise ValidationError("Datos inválidos.")
    organos = list(organos_postulacion(asamblea))
    validos = {mo.id: mo for o in organos for mo in _vigentes(o)}
    if ids - set(validos):
        raise ValidationError("Solo se pueden marcar miembros vigentes de órganos de postulación del presbiterio.")
    actuales = set(VacantePostulacion.objects.filter(asamblea=asamblea).values_list("miembro_organo_id", flat=True))
    for o in organos:
        if _organo_bloqueado(asamblea, o):
            del_organo = {i for i, mo in validos.items() if mo.id_organo_id == o.id}
            if (ids & del_organo) != (actuales & del_organo):
                raise ValidationError(f"La postulación de {o} ya se activó o votó: su configuración no se puede cambiar.")

    with transaction.atomic():
        VacantePostulacion.objects.filter(asamblea=asamblea).exclude(miembro_organo_id__in=ids).delete()
        for i in ids - actuales:
            VacantePostulacion.objects.create(asamblea=asamblea, miembro_organo_id=i, registrada_por=usuario)
        # Elecciones necesarias: (órgano, cargo) — cargo None si el órgano no se elige por cargo
        por_organo = {o.id: o for o in organos}
        necesarias = set()
        for i in ids:
            mo = validos[i]
            o = por_organo[mo.id_organo_id]
            necesarias.add((o.id, mo.id_cargo_id if o.eleccion_por_cargo else None))
        for o in organos:   # puestos sin ocupar según la composición
            for cargo_id in reglas_organo.cupos_libres(o):
                necesarias.add((o.id, cargo_id))
        for e in EleccionPostulacion.objects.filter(asamblea=asamblea).select_related("organo", "cargo"):
            if (e.organo_id, e.cargo_id) in necesarias:
                necesarias.discard((e.organo_id, e.cargo_id))
            elif e.candidatos.exists():
                raise ValidationError(f"{e.nombre} ya tiene postulados: quítelos en «Hacer postulaciones» "
                                      "antes de dejarlo sin vacantes.")
            else:
                e.delete()
        for organo_id, cargo_id in necesarias:
            EleccionPostulacion.objects.create(asamblea=asamblea, organo_id=organo_id, cargo_id=cargo_id)
    # total de puestos a elegir (vacantes + puestos sin ocupar)
    return sum(puestos(e) for e in EleccionPostulacion.objects.filter(asamblea=asamblea).select_related("organo"))


# ---------- 2. Hacer postulaciones ----------
def vacantes_de(eleccion):
    qs = VacantePostulacion.objects.filter(asamblea_id=eleccion.asamblea_id, miembro_organo__id_organo_id=eleccion.organo_id)
    if eleccion.organo.eleccion_por_cargo:
        qs = qs.filter(miembro_organo__id_cargo_id=eleccion.cargo_id)
    return qs


def puestos(eleccion):
    """Vacantes marcadas (quienes salen) + puestos sin ocupar según la composición del órgano."""
    libres = reglas_organo.cupos_libres(eleccion.organo)
    clave = eleccion.cargo_id if eleccion.organo.eleccion_por_cargo else None
    return vacantes_de(eleccion).count() + libres.get(clave, 0)


def requisitos_organo(asamblea, organo):
    """Ministros y ancianos que deben estar entre los elegidos: lo que falta tras descontar a quienes permanecen."""
    salen = set(VacantePostulacion.objects.filter(asamblea=asamblea, miembro_organo__id_organo=organo)
                .values_list("miembro_organo_id", flat=True))
    permanecen = [mo.id_miembro for mo in _vigentes(organo) if mo.id not in salen]
    ministros = sum(1 for m in permanecen if reglas_organo.es_ministro(m))
    ancianos = sum(1 for m in permanecen if reglas_organo.es_anciano(m))
    sin_distingo = organo.sin_distingo_tipo
    return {
        "salen": len(salen), "permanecen": len(permanecen), "sin_distingo_tipo": sin_distingo,
        "sin_ocupar": sum(reglas_organo.cupos_libres(organo).values()),
        "permanecen_ministros": ministros, "permanecen_ancianos": ancianos,
        "ministros": 0 if sin_distingo else max(0, (organo.cantidad_ministro or 0) - ministros),
        "ancianos": 0 if sin_distingo else max(0, (organo.cantidad_ancianos or 0) - ancianos),
    }


def _candidatos_organo(asamblea, organo):
    return list(Candidato.objects.filter(eleccion__asamblea=asamblea, eleccion__organo=organo)
                .select_related("miembro__id_tipo"))


def faltantes(eleccion, requisitos=None, candidatos_organo=None):
    """Lista de alertas que impiden votar la elección (vacía si está completa)."""
    alertas = []
    n_puestos = puestos(eleccion)
    n_cand = eleccion.candidatos.count()
    if n_cand < n_puestos:
        alertas.append(f"{'Falta' if n_puestos - n_cand == 1 else 'Faltan'} {n_puestos - n_cand} postulado{'s' if n_puestos - n_cand != 1 else ''} "
                       f"para {n_puestos} puesto{'s' if n_puestos != 1 else ''} en {eleccion.nombre}.")
    req = requisitos or requisitos_organo(eleccion.asamblea, eleccion.organo)
    cands = candidatos_organo if candidatos_organo is not None else _candidatos_organo(eleccion.asamblea, eleccion.organo)
    for clave, singular, plural, prueba in (("ministros", "ministro", "ministros", reglas_organo.es_ministro),
                                            ("ancianos", "anciano", "ancianos", reglas_organo.es_anciano)):
        falta = req[clave] - sum(1 for c in cands if prueba(c.miembro))
        if falta > 0:
            alertas.append(f"{eleccion.organo}: {'falta' if falta == 1 else 'faltan'} {falta} {singular if falta == 1 else plural} postulado"
                           f"{'s' if falta != 1 else ''} (se requieren al menos {req[clave]}).")
    return alertas


def miembros_postulables(asamblea, organo):
    """Miembros activos del presbiterio, sin quienes permanecen en el órgano (los salientes pueden repetir)."""
    salen = set(VacantePostulacion.objects.filter(asamblea=asamblea, miembro_organo__id_organo=organo)
                .values_list("miembro_organo__id_miembro_id", flat=True))
    permanecen = {mo.id_miembro_id for mo in _vigentes(organo)} - salen
    return (Miembro.objects.filter(organizacion_id=asamblea.organizacion_id,
                                   id_estado__codigo=asistencia.CODIGO_MIEMBRO_ACTIVO)
            .exclude(id__in=permanecen).select_related("id_tipo").order_by("apellido", "nombre"))


def _miembro_json(m):
    return {"id": m.id, "nombre": m.nombre_completo, "tipo": str(m.id_tipo) if m.id_tipo_id else "",
            "clase": _tipo_miembro(m)}


def datos_postulaciones(asamblea):
    sesion = Sesion.objects.filter(asamblea=asamblea, estado=Sesion.EN_CURSO).first()
    abierta = votacion_abierta(asamblea)
    elecciones = list(EleccionPostulacion.objects.filter(asamblea=asamblea)
                      .select_related("organo", "cargo").prefetch_related("candidatos__miembro__id_tipo"))
    organos, total_puestos, total_cand = [], 0, 0
    for o in organos_postulacion(asamblea):
        propias = [e for e in elecciones if e.organo_id == o.id]
        if not propias:
            continue
        req = requisitos_organo(asamblea, o)
        cands = _candidatos_organo(asamblea, o)
        ya = {c.miembro_id: c.eleccion_id for c in cands}
        disponibles = [_miembro_json(m) for m in miembros_postulables(asamblea, o)]
        lista = []
        for e in propias:
            n = puestos(e)
            alertas = faltantes(e, req, cands)
            proceso = e.procesos.filter(abierta=False, cancelada=False, reiniciada=False).first()
            lista.append({
                "id": e.id, "nombre": e.nombre, "cargo": str(e.cargo) if e.cargo_id else "",
                "puestos": n, "activa": e.activa, "votada": e.votada,
                "candidatos": [{**_miembro_json(c.miembro), "id_candidato": c.id, "votos": c.votos, "elegido": c.elegido}
                               for c in e.candidatos.all()],
                # se puede postular a quien no esté ya postulado en este órgano
                "disponibles": [m for m in disponibles if m["id"] not in ya],
                "alertas": alertas,
                "editable": not (e.activa or e.votada),
                "resultado": {"en_blanco": proceso.en_blanco, "nota": proceso.nota,
                              "modalidad": proceso.get_modalidad_display(),
                              "tipo_votacion": proceso.get_tipo_votacion_display()} if proceso else None,
            })
            total_puestos += n
        total_cand += len(cands)
        lista_tipo = lambda prueba: sum(1 for c in cands if prueba(c.miembro))
        organos.append({
            "id": o.id, "nombre": str(o), "eleccion_por_cargo": o.eleccion_por_cargo,
            "puestos": sum(x["puestos"] for x in lista), "requisitos": req,
            "postulados": len(cands), "postulados_ministros": lista_tipo(reglas_organo.es_ministro),
            "postulados_ancianos": lista_tipo(reglas_organo.es_anciano),
            "elecciones": lista,
        })
    activa = next((e for e in elecciones if e.activa), None)
    return {
        "editable": not asistencia.esta_cerrada(asamblea),
        "sesion_en_curso": bool(sesion), "quorum": bool(sesion and sesion.quorum_aprobado),
        "votacion_abierta": abierta, "activa": activa.id if activa else None,
        "total_puestos": total_puestos, "total_postulados": total_cand, "organos": organos,
    }


def _validar_modificable(eleccion):
    _validar_editable(eleccion.asamblea)
    if eleccion.votada:
        raise ValidationError(f"{eleccion.nombre} ya fue votada.")
    if eleccion.activa:
        raise ValidationError(f"{eleccion.nombre} está activa: desactívela para cambiar sus postulados.")


def agregar_candidato(eleccion, miembro_id, usuario):
    _validar_modificable(eleccion)
    miembro = miembros_postulables(eleccion.asamblea, eleccion.organo).filter(pk=miembro_id or 0).first()
    if not miembro:
        raise ValidationError("Seleccione un miembro activo del presbiterio que no continúe en el órgano.")
    otro = Candidato.objects.filter(eleccion__asamblea=eleccion.asamblea, eleccion__organo=eleccion.organo,
                                    miembro=miembro).select_related("eleccion__cargo", "eleccion__organo").first()
    if otro:
        raise ValidationError(f"{miembro.nombre_completo} ya está postulado en {otro.eleccion.nombre}.")
    return Candidato.objects.create(eleccion=eleccion, miembro=miembro, registrado_por=usuario)


def quitar_candidato(candidato):
    _validar_modificable(candidato.eleccion)
    candidato.delete()


def activar(eleccion):
    """Deja la elección como la postulación activa (la que se vota). Desactiva la que estuviera activa."""
    asamblea = eleccion.asamblea
    _validar_editable(asamblea)
    if eleccion.votada:
        raise ValidationError(f"{eleccion.nombre} ya fue votada.")
    if votacion_abierta(asamblea):
        raise ValidationError("Hay una votación en curso: regístrela o deshabilítela en el tablero de la asamblea.")
    alertas = faltantes(eleccion)
    if alertas:
        raise ValidationError("No se puede activar: " + " ".join(alertas))
    sesion = Sesion.objects.filter(asamblea=asamblea, estado=Sesion.EN_CURSO).first()
    if not sesion:
        raise ValidationError("Para activar una postulación debe haber una sesión en curso.")
    if not sesion.quorum_aprobado:
        raise ValidationError("Para activar una postulación la sesión debe tener quórum.")
    with transaction.atomic():
        from .models import Asamblea
        Asamblea.objects.select_for_update().filter(pk=asamblea.pk).first()
        EleccionPostulacion.objects.filter(asamblea=asamblea, activa=True).exclude(pk=eleccion.pk).update(activa=False)
        eleccion.activa = True
        eleccion.save(update_fields=["activa"])
    return eleccion


def desactivar(eleccion):
    _validar_editable(eleccion.asamblea)
    if not eleccion.activa:
        raise ValidationError("La postulación no está activa.")
    if eleccion.procesos.filter(abierta=True).exists():
        raise ValidationError("Hay una votación en curso de esta postulación: regístrela o deshabilítela primero.")
    eleccion.activa = False
    eleccion.save(update_fields=["activa"])
    return eleccion


def eleccion_activa(asamblea):
    return (EleccionPostulacion.objects.filter(asamblea=asamblea, activa=True)
            .select_related("organo", "cargo").first())


def activa_json(asamblea):
    """Resumen de la postulación activa para el tablero de la asamblea."""
    e = eleccion_activa(asamblea)
    if not e:
        return None
    return {"id": e.id, "nombre": e.nombre, "organo": str(e.organo), "cargo": str(e.cargo) if e.cargo_id else "",
            "puestos": puestos(e),
            "candidatos": [_miembro_json(c.miembro) for c in e.candidatos.select_related("miembro__id_tipo")]}
