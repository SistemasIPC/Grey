"""
Reglas del tratamiento de mociones de una asamblea.

- Una moción PRINCIPAL la presenta un órgano (sin secundar) o un asistente
  (con quien la secunda). Los asistentes solo pueden presentar con una sesión abierta.
- Una moción DERIVADA cuelga de una principal, la presenta un asistente y otro la secunda.
- Solo una moción (principal o derivada) está activa a la vez en la asamblea.
- Mientras una principal tenga derivadas pendientes, la principal no se puede activar.
- Con la asamblea cerrada no se puede crear, editar, activar, retirar ni eliminar.

Los catálogos se identifican por su DESCRIPCIÓN (sin importar mayúsculas ni tildes).
Si falta un valor, se crea con el código indicado. Ajuste las constantes si su base usa otras palabras.
"""
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from . import asistencia
from .asistencia import normalizar
from .models import (Asamblea, Asistente, Estado_mocion, Mocion, Organo, ProcesoVotacion, Sesion, Tipo_mocion,
                     Tipo_presenta_mocion, Votacion_mocion)

# ---- Configuración de catálogos: (descripción, código si hay que crearlo) ----
ESTADO_SIN_TRATAMIENTO = ("Sin tratamiento", "ST")
ESTADO_TRATAMIENTO = ("Tratamiento", "TR")
ESTADO_RETIRADA = ("Retirada", "RE")
PRESENTA_ORGANO = ("Órgano", "OR")
PRESENTA_ASISTENTE = ("Asistente", "AS")


def _catalogo(modelo, valor, **extra):
    descripcion, codigo = valor
    for obj in modelo.objects.all():
        if normalizar(obj.descripcion) == normalizar(descripcion):
            return obj
    return modelo.objects.create(codigo=codigo, descripcion=descripcion, **extra)


def estado(valor):
    return _catalogo(Estado_mocion, valor)


CLASE_PRINCIPAL = "PR"   # código de Clase_mocion "Principal" (lo carga cargar_clases_mociones)


NOMBRES_PRINCIPAL = ("principal", "mocion principal")


def _es_clase_principal(clase):
    return bool(clase) and (clase.codigo == CLASE_PRINCIPAL or normalizar(clase.descripcion) in NOMBRES_PRINCIPAL)


def _buscar_tipo_principal():
    """Tipo cuya clase es la Principal (por código o por nombre); si no, el tipo llamado 'principal'."""
    tipos = list(Tipo_mocion.objects.select_related("clase").order_by("orden", "id"))
    return (next((t for t in tipos if _es_clase_principal(t.clase)), None)
            or next((t for t in tipos if normalizar(t.descripcion) in NOMBRES_PRINCIPAL and t.clase_id), None))


def tipo_principal():
    """
    El tipo de moción principal. Se reconoce la clase "Principal" por su código o por su nombre,
    sin modificar los códigos propios. Si aún no hay ninguno con clase, se carga el catálogo del cuadro.
    """
    tipo = _buscar_tipo_principal()
    if tipo:
        return tipo
    from .catalogo_mociones import asegurar_catalogo
    asegurar_catalogo()
    return _buscar_tipo_principal()


def tipos_derivados():
    """Todos los tipos que no son de la clase Principal, por clase y orden."""
    principal = tipo_principal()
    tipos = (Tipo_mocion.objects.select_related("clase").exclude(pk=principal.pk)
             .order_by("clase__orden", "orden", "descripcion"))
    return [t for t in tipos if not _es_clase_principal(t.clase)]


def caracteristicas_json(tipo):
    """Características del tipo de moción para mostrarlas en pantalla."""
    opcion = lambda v: dict(Tipo_mocion.OPCIONES).get(v, "No indicado")
    return {
        "clase": str(tipo.clase) if tipo.clase_id else "Sin clase",
        "proposito_clase": tipo.clase.proposito if tipo.clase_id else "",
        "referencia": tipo.referencia,
        "requiere_secundar": tipo.requiere_secundar,
        "votacion": tipo.get_votacion_display(),
        "detalle_votacion": tipo.detalle_votacion,
        "debatible": opcion(tipo.debatible),
        "enmendable": opcion(tipo.enmendable),
        "reconsiderable": opcion(tipo.reconsiderable),
        "caracteristicas": tipo.caracteristicas,
    }


def es_estado(mocion, valor):
    return normalizar(mocion.id_estado.descripcion) == normalizar(valor[0])


def es_pendiente(mocion):
    """Pendiente = sin resolver: en 'Sin tratamiento' o 'Tratamiento' y no votada."""
    return not mocion.votada and (es_estado(mocion, ESTADO_SIN_TRATAMIENTO) or es_estado(mocion, ESTADO_TRATAMIENTO))


def derivadas_pendientes(principal):
    return [d for d in principal.derivadas.select_related("id_estado") if es_pendiente(d)]


# ---- Sesión ----
def sesion_abierta(asamblea):
    return Sesion.objects.filter(asamblea=asamblea, estado__in=Sesion.ESTADOS_ACTIVOS).first()


def presentes_en_sesion(sesion):
    """Asistentes asociados a la sesión (última verificación de quórum)."""
    if not sesion:
        return Asistente.objects.none()
    return (Asistente.objects.filter(id__in=asistencia.asociados_sesion(sesion))
            .select_related("id_miembro__id_tipo"))


# ---- Validaciones comunes ----
def _validar_editable(asamblea):
    if asistencia.esta_cerrada(asamblea):
        raise ValidationError("La asamblea está cerrada: las mociones solo se pueden consultar.")


def _validar_sin_votacion(asamblea):
    if ProcesoVotacion.de_asamblea(asamblea.id).filter(abierta=True).exists():
        raise ValidationError("Hay una votación en curso: regístrela o deshabilítela en el tablero de la asamblea.")


def _validar_pendiente(mocion, accion):
    if not es_pendiente(mocion):
        raise ValidationError(f"No se puede {accion} una moción {mocion.id_estado.descripcion.lower()}"
                              f"{' y votada' if mocion.votada else ''}.")


def _validar_proponentes(asamblea, sesion, id_proponente, id_secunda, requiere_secunda=True):
    if not sesion:
        raise ValidationError("Los asistentes solo pueden presentar mociones con una sesión abierta. "
                              "Sin sesión, solo los órganos pueden presentar mociones.")
    if not id_proponente:
        raise ValidationError("Indique quién propone la moción.")
    if requiere_secunda and not id_secunda:
        raise ValidationError("Este tipo de moción requiere ser secundada: indique quién la secunda.")
    if id_secunda and str(id_proponente) == str(id_secunda):
        raise ValidationError("Quien propone y quien secunda deben ser personas distintas.")
    presentes = presentes_en_sesion(sesion)
    proponente = presentes.filter(pk=id_proponente).first()
    secunda = presentes.filter(pk=id_secunda).first() if id_secunda else None
    if not proponente or (id_secunda and not secunda):
        raise ValidationError(f"Quien propone y quien secunda deben estar presentes en {sesion} "
                              "(asociados al verificar el quórum).")
    return proponente, secunda


def _texto(valor, campo, maximo=None):
    texto = (valor or "").strip()
    if not texto:
        raise ValidationError(f"Indique {campo}.")
    if maximo and len(texto) > maximo:
        raise ValidationError(f"{campo.capitalize()} admite máximo {maximo} caracteres.")
    return texto


# ---- Acciones ----
def crear_principal(asamblea, datos, usuario):
    """datos: titulo, descripcion, presenta ('organo'|'asistente'), id_organo | (id_proponente, id_secunda)."""
    _validar_editable(asamblea)
    titulo = _texto(datos.get("titulo"), "el título", 200)
    descripcion = _texto(datos.get("descripcion"), "la descripción de la moción")
    sesion = sesion_abierta(asamblea)
    m = Mocion(id_asamblea=asamblea, titulo=titulo, mocion=descripcion, id_tipo=tipo_principal(),
               id_estado=estado(ESTADO_SIN_TRATAMIENTO), activa=False, encurso=False, votada=False,
               sesion=sesion, registrada_por=usuario)

    if datos.get("presenta") == "organo":
        organo = Organo.objects.filter(pk=datos.get("id_organo") or 0, organizacion_id=asamblea.organizacion_id,
                                       presenta_mocion=True).first()
        if not organo:
            raise ValidationError("Seleccione un órgano del presbiterio habilitado para presentar mociones.")
        m.id_tipo_presenta = _catalogo(Tipo_presenta_mocion, PRESENTA_ORGANO)
        m.id_organo_presenta = organo
    elif datos.get("presenta") == "asistente":
        m.id_asistente_presenta, m.id_asistente_secunda = _validar_proponentes(
            asamblea, sesion, datos.get("id_proponente"), datos.get("id_secunda"),
            requiere_secunda=m.id_tipo.requiere_secundar)
        m.id_tipo_presenta = _catalogo(Tipo_presenta_mocion, PRESENTA_ASISTENTE)
    else:
        raise ValidationError("Indique si la moción la presenta un órgano o un asistente.")
    m.save()
    return m


def crear_derivada(padre, datos, usuario):
    """Crea una moción derivada de una principal y la deja activa (las derivadas tienen prioridad)."""
    asamblea = padre.id_asamblea
    _validar_editable(asamblea)
    _validar_sin_votacion(asamblea)
    if not padre.es_principal:
        raise ValidationError("Las mociones derivadas se crean sobre una moción principal.")
    _validar_pendiente(padre, "derivar de")
    tipo = next((t for t in tipos_derivados() if str(t.id) == str(datos.get("id_tipo"))), None)
    if not tipo:
        raise ValidationError("Seleccione el tipo de la moción derivada.")
    titulo = _texto(datos.get("titulo"), "el título", 200)
    descripcion = _texto(datos.get("descripcion"), "la descripción de la moción")
    sesion = sesion_abierta(asamblea)
    proponente, secunda = _validar_proponentes(asamblea, sesion, datos.get("id_proponente"), datos.get("id_secunda"),
                                               requiere_secunda=tipo.requiere_secundar)
    _validar_puede_activar(asamblea)

    with transaction.atomic():
        _bloquear(asamblea)
        derivada = Mocion.objects.create(
            id_asamblea=asamblea, mocion_padre=padre, titulo=titulo, mocion=descripcion, id_tipo=tipo,
            id_estado=estado(ESTADO_SIN_TRATAMIENTO), votada=False, sesion=sesion,
            id_tipo_presenta=_catalogo(Tipo_presenta_mocion, PRESENTA_ASISTENTE),
            id_asistente_presenta=proponente, id_asistente_secunda=secunda, registrada_por=usuario)
        _activar(derivada)
    return derivada


def _bloquear(asamblea):
    Asamblea.objects.select_for_update().filter(pk=asamblea.pk).first()


def _validar_puede_activar(asamblea):
    sesion = Sesion.objects.filter(asamblea=asamblea, estado=Sesion.EN_CURSO).first()
    if not sesion:
        raise ValidationError("Para tratar una moción debe haber una sesión en curso.")
    if not sesion.quorum_aprobado:
        raise ValidationError("Para tratar una moción la sesión debe tener quórum.")


def _activar(mocion):
    """Desactiva la moción activa (si hay) y activa esta."""
    for otra in Mocion.objects.filter(id_asamblea=mocion.id_asamblea, activa=True).exclude(pk=mocion.pk):
        _desactivar(otra)
    # 'encurso' queda en falso en cualquier otra moción (lo usa la votación)
    Mocion.objects.filter(id_asamblea=mocion.id_asamblea, encurso=True).exclude(pk=mocion.pk).update(encurso=False)
    mocion.activa = mocion.encurso = True
    mocion.id_estado = estado(ESTADO_TRATAMIENTO)
    mocion.save(update_fields=["activa", "encurso", "id_estado"])


def _desactivar(mocion):
    mocion.activa = mocion.encurso = False
    if es_estado(mocion, ESTADO_TRATAMIENTO):
        mocion.id_estado = estado(ESTADO_SIN_TRATAMIENTO)
    mocion.save(update_fields=["activa", "encurso", "id_estado"])


def activar(mocion):
    asamblea = mocion.id_asamblea
    _validar_editable(asamblea)
    _validar_sin_votacion(asamblea)
    _validar_pendiente(mocion, "activar")
    if mocion.activa:
        return mocion
    if mocion.es_principal and derivadas_pendientes(mocion):
        raise ValidationError("Primero se deben resolver sus mociones derivadas.")
    if not mocion.es_principal:
        _validar_pendiente(mocion.mocion_padre, "activar una derivada de")
    _validar_puede_activar(asamblea)
    with transaction.atomic():
        _bloquear(asamblea)
        _activar(mocion)
    return mocion


def desactivar(mocion):
    _validar_editable(mocion.id_asamblea)
    _validar_sin_votacion(mocion.id_asamblea)
    if not mocion.activa:
        raise ValidationError("La moción no está activa.")
    _desactivar(mocion)
    return mocion


def retirar(mocion):
    """Estado = Retirada. Si es principal, también se retiran sus derivadas pendientes."""
    _validar_editable(mocion.id_asamblea)
    _validar_pendiente(mocion, "retirar")
    _validar_sin_votacion(mocion.id_asamblea)
    retirada = estado(ESTADO_RETIRADA)
    with transaction.atomic():
        afectadas = [mocion] + (derivadas_pendientes(mocion) if mocion.es_principal else [])
        for m in afectadas:
            m.activa = m.encurso = False
            m.id_estado = retirada
            m.save(update_fields=["activa", "encurso", "id_estado"])
    return mocion


def actualizar_descripcion(mocion, texto):
    _validar_editable(mocion.id_asamblea)
    _validar_pendiente(mocion, "editar")
    _validar_sin_votacion(mocion.id_asamblea)
    mocion.mocion = _texto(texto, "la descripción de la moción")
    mocion.save(update_fields=["mocion"])
    return mocion


def motivo_no_eliminable(mocion):
    if mocion.activa:
        return "está activa"
    if not es_estado(mocion, ESTADO_SIN_TRATAMIENTO) or mocion.votada:
        return f"ya fue {'votada' if mocion.votada else mocion.id_estado.descripcion.lower()}"
    if mocion.derivadas.exists():
        return "tiene mociones derivadas"
    if Votacion_mocion.objects.filter(id_mocion=mocion).exists():
        return "tiene votos registrados"
    return ""


def eliminar(mocion):
    _validar_editable(mocion.id_asamblea)
    _validar_sin_votacion(mocion.id_asamblea)
    motivo = motivo_no_eliminable(mocion)
    if motivo:
        raise ValidationError(f"No se puede eliminar: la moción {motivo}. Puede retirarla.")
    mocion.delete()


# ---- Consulta / serialización ----
def historial_votacion(mocion):
    """Intentos de votación de la moción (incluye reiniciados y cancelados)."""
    hora = lambda dt: timezone.localtime(dt).strftime("%H:%M:%S") if dt else ""
    filas = []
    for p in mocion.procesos_votacion.prefetch_related("votos").order_by("intento", "id"):
        votos = list(p.votos.all())
        if p.abierta or p.reiniciada or p.cancelada:
            # sin resultado registrado: lo que alcanzaron a votar por el sistema
            conteo = (sum(v.a_favor for v in votos), sum(v.en_contra for v in votos), sum(v.en_blanco for v in votos))
        else:
            conteo = (p.a_favor, p.en_contra, p.en_blanco)
        filas.append({"intento": p.intento, "estado": p.estado_display, "modalidad": p.get_modalidad_display(),
                      "inicio": hora(p.inicio), "cierre": hora(p.cierre), "a_favor": conteo[0],
                      "en_contra": conteo[1], "en_blanco": conteo[2], "nota": p.nota, "unanimidad": p.unanimidad})
    return filas



def _persona(asistente):
    if not asistente or not asistente.id_miembro:
        return None
    m = asistente.id_miembro
    return {"id": asistente.id, "nombre": f"{m.nombre} {m.apellido}", "tipo_miembro": str(m.id_tipo) if m.id_tipo_id else ""}


def mocion_json(m, derivadas=None):
    pendiente = es_pendiente(m)
    pendientes_hijas = [d for d in (derivadas or []) if es_pendiente(d)]
    dato = {
        "id": m.id, "titulo": m.titulo, "descripcion": m.mocion or "",
        "principal": m.es_principal, "id_padre": m.mocion_padre_id,
        "tipo": str(m.id_tipo), "estado": str(m.id_estado),
        "caracteristicas": caracteristicas_json(m.id_tipo),
        "estado_clave": ("activa" if m.activa else "pendiente" if pendiente
                         else "retirada" if es_estado(m, ESTADO_RETIRADA) else "resuelta"),
        "activa": m.activa, "votada": m.votada, "pendiente": pendiente,
        "presenta": "organo" if m.id_organo_presenta_id else "asistente",
        "organo": str(m.id_organo_presenta) if m.id_organo_presenta_id else "",
        "proponente": _persona(m.id_asistente_presenta),
        "secunda": _persona(m.id_asistente_secunda),
        "sesion": str(m.sesion) if m.sesion_id else "",
        "creado": timezone.localtime(m.creado).strftime("%d/%m/%Y %H:%M") if m.creado else "",
        "puede_eliminar": not motivo_no_eliminable(m) if pendiente else False,
        # La principal no se activa mientras tenga derivadas pendientes
        "bloqueada_por_derivadas": bool(m.es_principal and pendientes_hijas),
        "votaciones": historial_votacion(m),
    }
    if m.es_principal:
        dato["derivadas"] = [mocion_json(d) for d in derivadas or []]
    return dato


def _relacionados(qs):
    return qs.select_related("id_tipo__clase", "id_estado", "id_organo_presenta", "sesion",
                             "id_asistente_presenta__id_miembro__id_tipo",
                             "id_asistente_secunda__id_miembro__id_tipo")


def arbol(asamblea):
    """Principales con sus derivadas, en orden de creación."""
    todas = list(_relacionados(Mocion.objects.filter(id_asamblea=asamblea)).order_by("creado", "id"))
    hijas = {}
    for m in todas:
        if m.mocion_padre_id:
            hijas.setdefault(m.mocion_padre_id, []).append(m)
    return [(m, hijas.get(m.id, [])) for m in todas if m.es_principal]


def estado_json(asamblea):
    sesion = sesion_abierta(asamblea)
    en_curso = sesion if sesion and sesion.estado == Sesion.EN_CURSO else None
    return {
        "caracteristicas_principal": caracteristicas_json(tipo_principal()),
        "tipos_derivados": [{"id": t.id, "d": t.descripcion, **caracteristicas_json(t)} for t in tipos_derivados()],
        "votacion_abierta": ProcesoVotacion.de_asamblea(asamblea.id).filter(abierta=True).exists(),
        "editable": not asistencia.esta_cerrada(asamblea),
        "sesion": str(sesion) if sesion else "",
        "sesion_en_curso": bool(en_curso),
        "quorum": bool(en_curso and en_curso.quorum_aprobado),
        "presentes": sorted(
            ({"id": a.id, "d": f"{a.id_miembro.apellido}, {a.id_miembro.nombre} · {a.id_miembro.id_tipo}"}
             for a in presentes_en_sesion(sesion) if a.id_miembro),
            key=lambda x: normalizar(x["d"])),
        "mociones": [mocion_json(p, d) for p, d in arbol(asamblea)],
    }


def en_tratamiento(asamblea):
    """(principal, derivadas, activa) de la moción en tratamiento, o None."""
    activa = Mocion.objects.filter(id_asamblea=asamblea, activa=True).select_related("mocion_padre").first()
    if not activa:
        return None
    principal = activa.mocion_padre or activa
    derivadas = list(_relacionados(principal.derivadas.all()).order_by("creado", "id"))
    return principal, derivadas, activa
