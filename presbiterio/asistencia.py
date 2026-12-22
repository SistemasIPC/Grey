"""
Reglas del registro de asistentes a una asamblea.

Los catálogos (Modalidad_asamblea, Tipo_asistente, Estado_asamblea, Estado_asistente)
se identifican por su DESCRIPCIÓN, sin importar mayúsculas ni tildes.
Si en su base de datos usan otras palabras, ajuste las constantes de abajo.
"""
import unicodedata

from django.core.exceptions import ValidationError
from django.db import transaction

import math

from django.utils import timezone

from .models import (Asamblea, Asistente, Estado_asistente, Miembro, Mocion, Sesion, Tipo_asistente,
                     VerificacionQuorum, Votacion_mocion)

# ---- Configuración ----
MODALIDAD_PRESENCIAL = "presencial"
MODALIDAD_VIRTUAL = "virtual"
MODALIDADES_MIXTAS = ("mixta", "mixto", "hibrida", "hibrido")
TIPO_PRESENCIAL = "presencial"
TIPO_VIRTUAL = "virtual"
ESTADOS_ASAMBLEA_CERRADA = ("cerrada",)
CODIGOS_ESTADO_ASISTENTE_INICIAL = ("1", "A")   # estado con el que entra un asistente nuevo
CODIGO_MIEMBRO_ACTIVO = "A"                      # solo miembros activos pueden asistir
ESTADO_ASISTENTE_ACTIVO = "activo"               # descripción del Estado_asistente que cuenta para quórum
QUORUM_PORCENTAJE = 50                           # hay quórum con MÁS de este % de los asistentes activos

PRESENCIAL, VIRTUAL, MIXTA = "presencial", "virtual", "mixta"


def normalizar(texto):
    texto = unicodedata.normalize("NFKD", texto or "")
    return "".join(c for c in texto if not unicodedata.combining(c)).strip().lower()


def modalidad(asamblea):
    """'presencial', 'virtual' o 'mixta' según Modalidad_asamblea.descripcion."""
    desc = normalizar(asamblea.id_modalidad.descripcion if asamblea.id_modalidad_id else "")
    if any(m in desc for m in MODALIDADES_MIXTAS):
        return MIXTA
    if MODALIDAD_VIRTUAL in desc:
        return VIRTUAL
    return PRESENCIAL


def esta_cerrada(asamblea):
    estado = normalizar(asamblea.id_estado.descripcion if asamblea.id_estado_id else "")
    return asamblea.finalizada or estado in ESTADOS_ASAMBLEA_CERRADA


def _tipo_por_descripcion(descripcion):
    for t in Tipo_asistente.objects.all():
        if normalizar(t.descripcion) == descripcion:
            return t
    raise ValidationError(f"Falta el tipo de asistente '{descripcion.title()}' en el catálogo Tipo_asistente.")


def tipo_forzado(asamblea):
    """Tipo obligatorio para presencial/virtual; None si la asamblea es mixta."""
    mod = modalidad(asamblea)
    if mod == PRESENCIAL:
        return _tipo_por_descripcion(TIPO_PRESENCIAL)
    if mod == VIRTUAL:
        return _tipo_por_descripcion(TIPO_VIRTUAL)
    return None


def tipo_por_defecto(asamblea):
    return tipo_forzado(asamblea) or _tipo_por_descripcion(TIPO_PRESENCIAL)


def estado_inicial():
    for codigo in CODIGOS_ESTADO_ASISTENTE_INICIAL:
        estado = Estado_asistente.objects.filter(codigo=codigo).first()
        if estado:
            return estado
    estado = Estado_asistente.objects.order_by("id").first()
    if not estado:
        raise ValidationError("El catálogo Estado_asistente está vacío.")
    return estado


def miembros_disponibles(asamblea):
    """Miembros activos del presbiterio de la asamblea que aún no son asistentes."""
    ya = Asistente.objects.filter(id_asamblea=asamblea, id_miembro__isnull=False).values_list("id_miembro", flat=True)
    return (Miembro.objects
            .filter(organizacion_id=asamblea.organizacion_id, id_estado__codigo=CODIGO_MIEMBRO_ACTIVO)
            .exclude(id__in=ya)
            .select_related("id_tipo")
            .order_by("apellido", "nombre"))


def asistentes(asamblea):
    return (Asistente.objects.filter(id_asamblea=asamblea)
            .select_related("id_miembro__id_tipo", "id_estado", "id_tipo")
            .order_by("id_miembro__apellido", "id_miembro__nombre"))


def _validar_editable(asamblea):
    if esta_cerrada(asamblea):
        raise ValidationError("La asamblea está cerrada: solo se pueden consultar los asistentes.")


def agregar(asamblea, ids_miembros):
    """Relaciona los miembros indicados; ignora los que ya estaban. Devuelve cuántos se agregaron."""
    _validar_editable(asamblea)
    with transaction.atomic():
        # Bloquea la asamblea para que dos usuarios no agreguen al mismo miembro a la vez
        Asamblea.objects.select_for_update().filter(pk=asamblea.pk).first()
        pedidos = set(ids_miembros)
        validos = list(miembros_disponibles(asamblea).filter(id__in=pedidos))
        ya_asistentes = set(Asistente.objects.filter(id_asamblea=asamblea, id_miembro_id__in=pedidos)
                            .values_list("id_miembro_id", flat=True))
        if pedidos - {m.id for m in validos} - ya_asistentes:
            raise ValidationError("Algunos miembros no pertenecen al presbiterio o no están activos.")
        estado, tipo = estado_inicial(), tipo_por_defecto(asamblea)
        Asistente.objects.bulk_create([
            Asistente(id_asamblea=asamblea, id_miembro=m, id_estado=estado, id_tipo=tipo) for m in validos
        ])
        return len(validos)


def actualizar(asistente, id_estado=None, id_tipo=None):
    asamblea = asistente.id_asamblea
    _validar_editable(asamblea)
    campos = []
    if id_estado is not None:
        asistente.id_estado = Estado_asistente.objects.get(pk=id_estado)
        campos.append("id_estado")
    if id_tipo is not None:
        forzado = tipo_forzado(asamblea)
        if forzado and int(id_tipo) != forzado.pk:
            raise ValidationError(f"En una asamblea {modalidad(asamblea)} el tipo de asistente es '{forzado}'.")
        asistente.id_tipo = Tipo_asistente.objects.get(pk=id_tipo)
        campos.append("id_tipo")
    if campos:
        asistente.save(update_fields=campos)
    return asistente


def registros_asociados(asistente):
    """Registros que se perderían en cascada al quitar al asistente."""
    conteos = {
        "votos en mociones": Votacion_mocion.objects.filter(id_asistente=asistente).count(),
        "mociones presentadas": Mocion.objects.filter(id_asistente_presenta=asistente).count(),
    }
    return {k: v for k, v in conteos.items() if v}


def quitar(asistente):
    _validar_editable(asistente.id_asamblea)
    asociados = registros_asociados(asistente)
    if asociados:
        detalle = ", ".join(f"{v} {k}" for k, v in asociados.items())
        raise ValidationError(f"No se puede quitar a {asistente}: tiene {detalle}. Cambie su estado en su lugar.")
    asistente.delete()


# ---- Serialización para la interfaz ----
def miembro_json(m):
    return {
        "id": m.id, "nombre": m.nombre, "apellido": m.apellido, "identificacion": m.identificacion,
        "tipo_miembro_id": m.id_tipo_id, "tipo_miembro": str(m.id_tipo) if m.id_tipo_id else "",
    }


def asistente_json(a):
    m = a.id_miembro
    return {
        "id": a.id,
        "miembro": miembro_json(m) if m else None,
        "id_estado": a.id_estado_id, "estado": str(a.id_estado),
        "id_tipo": a.id_tipo_id, "tipo": str(a.id_tipo),
    }


def estado_json(asamblea):
    return {
        "disponibles": [miembro_json(m) for m in miembros_disponibles(asamblea)],
        "asistentes": [asistente_json(a) for a in asistentes(asamblea)],
    }


# ---- Quórum ----
def asistentes_activos(asamblea):
    """Asistentes de la asamblea cuyo Estado_asistente es 'Activo'."""
    ids = [e.id for e in Estado_asistente.objects.all() if normalizar(e.descripcion) == ESTADO_ASISTENTE_ACTIVO]
    return asistentes(asamblea).filter(id_estado_id__in=ids)


def requeridos_quorum(total_activos):
    """Mínimo de presentes: estrictamente más del QUORUM_PORCENTAJE (con 50%: mitad + 1)."""
    if total_activos == 0:
        return 1
    return math.floor(total_activos * QUORUM_PORCENTAJE / 100) + 1


def asociados_sesion(sesion):
    """
    Asistentes asociados hoy a la sesión (los de la última verificación) y desde cuándo:
    {id_asistente: fecha de la verificación en que se asoció por última vez}.
    Si alguien fue retirado y luego vuelto a asociar, cuenta desde la nueva asociación.
    """
    desde = {}
    for v in sesion.verificaciones_quorum.order_by("fecha", "id").prefetch_related("asistentes"):
        ids = {a.id for a in v.asistentes.all()}
        desde = {i: desde.get(i, v.fecha) for i in ids}
    return desde


def datos_quorum(sesion):
    """Asistentes activos de la asamblea, indicando cuáles ya están asociados a la sesión."""
    activos = list(asistentes_activos(sesion.asamblea))
    asociados = asociados_sesion(sesion)
    lista = []
    for a in activos:
        dato = asistente_json(a)
        dato["asociado"] = a.id in asociados
        dato["desde"] = timezone.localtime(asociados[a.id]).strftime("%H:%M:%S") if a.id in asociados else ""
        lista.append(dato)
    ultima = sesion.ultima_verificacion_quorum
    return {
        "sesion": str(sesion),
        "total": len(activos),
        "requeridos": requeridos_quorum(len(activos)),
        "porcentaje": QUORUM_PORCENTAJE,
        "asociados": sum(1 for d in lista if d["asociado"]),
        "ultima": verificacion_json(ultima) if ultima else None,
        "asistentes": lista,
    }


def verificar_quorum(sesion, ids_presentes, usuario):
    """Registra los asistentes presentes en la sesión y evalúa el quórum."""
    if sesion.estado not in Sesion.ESTADOS_ACTIVOS:
        raise ValidationError("Solo se puede verificar el quórum de una sesión en curso o pausada.")
    if esta_cerrada(sesion.asamblea):
        raise ValidationError("La asamblea está cerrada.")

    activos = asistentes_activos(sesion.asamblea)
    total = activos.count()
    if total == 0:
        raise ValidationError("La asamblea no tiene asistentes con estado Activo.")
    # La verificación registra exactamente los presentes enviados: quien se desmarca queda retirado de la sesión
    pedidos = set(ids_presentes)
    presentes = list(activos.filter(id__in=pedidos))
    if len(presentes) != len(pedidos):
        raise ValidationError("Algunos asistentes no pertenecen a la asamblea o no están activos.")

    requeridos = requeridos_quorum(total)
    with transaction.atomic():
        verificacion = VerificacionQuorum.objects.create(
            sesion=sesion, fecha=timezone.now(), presentes=len(presentes), total_activos=total,
            requeridos=requeridos, aprobado=len(presentes) >= requeridos, registrada_por=usuario,
        )
        verificacion.asistentes.set(presentes)
        if not verificacion.aprobado:
            # Sin quórum no se puede seguir votando
            Asamblea.objects.filter(pk=sesion.asamblea_id).update(habilita_votacion=False)
    return verificacion


def verificacion_json(v):
    return {
        "aprobado": v.aprobado, "presentes": v.presentes, "total": v.total_activos,
        "requeridos": v.requeridos, "fecha": timezone.localtime(v.fecha).strftime("%H:%M:%S"),
    }


def prioridad_tipo_miembro(descripcion):
    """Orden de los grupos: Ministro, luego Anciano, luego los demás."""
    t = normalizar(descripcion)
    return 0 if t.startswith("ministro") else 1 if t.startswith("anciano") else 2


def agrupar_por_tipo(asistentes_lista):
    """[(tipo, [asistentes...]), ...] ordenado: Ministro, Anciano, resto alfabético; personas por apellido."""
    grupos = {}
    for a in asistentes_lista:
        m = a.id_miembro
        tipo = str(m.id_tipo) if m and m.id_tipo_id else "Sin tipo"
        grupos.setdefault(tipo, []).append(a)
    clave_persona = lambda a: normalizar(f"{a.id_miembro.apellido} {a.id_miembro.nombre}") if a.id_miembro else ""
    return [(tipo, sorted(lista, key=clave_persona))
            for tipo, lista in sorted(grupos.items(), key=lambda g: (prioridad_tipo_miembro(g[0]), normalizar(g[0])))]
