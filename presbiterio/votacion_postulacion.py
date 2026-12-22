"""
Votación de postulaciones.

- Se habilita desde el tablero cuando la actividad en curso es "Postulación" y hay una postulación activa.
  Abre un ProcesoVotacionPostulacion (registro manual por defecto) y guarda la regla vigente de la
  configuración del presbiterio:
    · Voto único: cada votante marca un solo candidato.
    · Voto por aprobación: marca a todos los que considere aceptables.
    · Voto limitado: marca varios, pero menos que los puestos a elegir (hasta 'voto_limitado').
  Siempre se puede votar en blanco.
- Manual: la mesa digita los votos de cada candidato. Sistema: votan los asistentes del quórum desde el
  módulo de asistente de votación y la mesa ve el conteo en vivo.
- Al cerrar, quedan elegidos los más votados (tantos como puestos). Si hay empate por el último puesto
  no se puede cerrar: se reinicia la votación. Los elegidos solo se marcan; no se registran en el órgano.
"""
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from . import organos as reglas_organo
from . import postulaciones as reglas_post
from .asistencia import asociados_sesion, normalizar
from .models import (Asamblea, Asistente, Candidato, ConfiPresbiterio, ProcesoVotacion,
                     ProcesoVotacionPostulacion, ResultadoCandidato, Sesion, VotoPostulacion)


def es_actividad_postulacion(actividad):
    if not actividad:
        return False
    d = normalizar(actividad.descripcion)
    return "postulac" in d or d.startswith("eleccion")


def proceso_abierto(asamblea):
    proceso = (ProcesoVotacionPostulacion.objects.filter(eleccion__asamblea=asamblea, abierta=True)
               .select_related("eleccion__organo", "eleccion__cargo", "sesion").first())
    return sincronizar_regla(proceso) if proceso else None


def sincronizar_regla(proceso):
    """
    Aplica el tipo de votación vigente en la configuración del presbiterio mientras nadie haya votado.
    Así, si se cambia la configuración con la votación ya habilitada (o al reiniciarla), el módulo del
    asistente usa la regla nueva. Con votos registrados la regla queda fija para no alterar la votación.
    """
    if not proceso.abierta or proceso.votos.exists():
        return proceso
    tipo, maximo = regla(proceso.eleccion.asamblea, proceso.puestos, proceso.eleccion.candidatos.count())
    if (tipo, maximo) != (proceso.tipo_votacion, proceso.max_votos):
        proceso.tipo_votacion, proceso.max_votos = tipo, maximo
        proceso.save(update_fields=["tipo_votacion", "max_votos"])
    return proceso


def regla(asamblea, n_puestos, n_candidatos):
    """(tipo_votacion, max_votos). max_votos = 0 significa sin límite."""
    config = ConfiPresbiterio.objects.filter(presbiterio_id=asamblea.organizacion_id).first()
    tipo = config.tipo_votacion_postulacion if config else ConfiPresbiterio.VOTO_UNICO
    if tipo == ConfiPresbiterio.VOTO_APROBACION:
        return tipo, 0
    if tipo == ConfiPresbiterio.VOTO_LIMITADO:
        limite = config.voto_limitado if config else 2
        # el voto limitado da menos votos que puestos
        maximo = min(limite, n_puestos - 1) if n_puestos > 1 else 1
        return tipo, max(1, min(maximo, n_candidatos))
    return ConfiPresbiterio.VOTO_UNICO, 1


def descripcion_regla(proceso):
    if proceso.tipo_votacion == ConfiPresbiterio.VOTO_APROBACION:
        return "Marque a todos los candidatos que considere aceptables."
    if proceso.tipo_votacion == ConfiPresbiterio.VOTO_LIMITADO:
        base = f"Marque hasta {proceso.max_votos} candidato{'s' if proceso.max_votos != 1 else ''}"
        return base + (f" (menos que los {proceso.puestos} puestos a elegir)." if proceso.puestos > 1
                       else " (se elige un solo puesto).")
    return "Marque un solo candidato."


# ---------- Habilitar / deshabilitar ----------
def habilitar(asamblea, usuario, sesion):
    with transaction.atomic():
        Asamblea.objects.select_for_update().filter(pk=asamblea.pk).first()
        eleccion = reglas_post.eleccion_activa(asamblea)
        if not eleccion:
            raise ValidationError("No hay postulación activa: active una en «Hacer postulaciones».")
        if reglas_post.votacion_abierta(asamblea):
            raise ValidationError("Ya hay una votación abierta.")
        alertas = reglas_post.faltantes(eleccion)
        if alertas:
            raise ValidationError(" ".join(alertas))
        n_puestos = reglas_post.puestos(eleccion)
        tipo, maximo = regla(asamblea, n_puestos, eleccion.candidatos.count())
        proceso = ProcesoVotacionPostulacion.objects.create(
            eleccion=eleccion, sesion=sesion, modalidad=ProcesoVotacion.MANUAL, tipo_votacion=tipo, max_votos=maximo,
            puestos=n_puestos, inicio=timezone.now(), abierta_por=usuario,
            intento=eleccion.procesos.count() + 1)
        Asamblea.objects.filter(pk=asamblea.pk).update(habilita_votacion=True)
    return proceso


def cancelar_abiertas(asamblea, usuario):
    ProcesoVotacionPostulacion.objects.filter(eleccion__asamblea=asamblea, abierta=True).update(
        abierta=False, cancelada=True, cierre=timezone.now(), cerrada_por=usuario)


def reiniciar(proceso, usuario):
    """El intento actual queda como 'Reiniciada' (con sus votos) y se abre otro con la misma regla."""
    if not proceso.abierta:
        raise ValidationError("La votación ya está cerrada.")
    with transaction.atomic():
        ProcesoVotacionPostulacion.objects.select_for_update().filter(pk=proceso.pk).first()
        ahora = timezone.now()
        proceso.abierta, proceso.reiniciada, proceso.cierre, proceso.cerrada_por = False, True, ahora, usuario
        proceso.save(update_fields=["abierta", "reiniciada", "cierre", "cerrada_por"])
        # el nuevo intento toma el tipo de votación vigente en la configuración
        tipo, maximo = regla(proceso.eleccion.asamblea, proceso.puestos, proceso.eleccion.candidatos.count())
        return ProcesoVotacionPostulacion.objects.create(
            eleccion=proceso.eleccion, sesion=proceso.sesion, modalidad=proceso.modalidad,
            tipo_votacion=tipo, max_votos=maximo, puestos=proceso.puestos,
            inicio=ahora, abierta_por=usuario, intento=proceso.intento + 1)


def cambiar_modalidad(proceso, modalidad):
    if not proceso.abierta:
        raise ValidationError("La votación ya está cerrada.")
    if modalidad not in dict(ProcesoVotacion.MODALIDADES):
        raise ValidationError("Modalidad no válida.")
    if modalidad != proceso.modalidad and proceso.votos.exists():
        raise ValidationError("Ya hay votos registrados por el sistema: no se puede cambiar la modalidad.")
    proceso.modalidad = modalidad
    proceso.save(update_fields=["modalidad"])
    return proceso


# ---------- Voto del asistente ----------
def votar(proceso, asistente, datos):
    if not proceso.abierta:
        raise ValidationError("La votación ya está cerrada.")
    if proceso.modalidad != ProcesoVotacion.SISTEMA:
        raise ValidationError("Esta votación se registra manualmente en la mesa.")
    if (proceso.eleccion.asamblea_id != asistente.id_asamblea_id
            or asistente.id not in asociados_sesion(proceso.sesion)):
        raise ValidationError("Usted no está asociado al quórum de la sesión.")
    en_blanco = datos.get("en_blanco") is True
    try:
        ids = {int(i) for i in (datos.get("candidatos") or [])}
    except (TypeError, ValueError):
        raise ValidationError("Datos inválidos.")
    if en_blanco and ids:
        raise ValidationError("Un voto en blanco no marca candidatos.")
    candidatos = list(Candidato.objects.filter(eleccion=proceso.eleccion, pk__in=ids))
    if len(candidatos) != len(ids):
        raise ValidationError("Hay candidatos que no pertenecen a esta postulación.")
    if not en_blanco:
        if not ids:
            raise ValidationError("Marque al menos un candidato o vote en blanco.")
        if proceso.max_votos and len(ids) > proceso.max_votos:
            raise ValidationError(f"{proceso.get_tipo_votacion_display()}: puede marcar como máximo "
                                  f"{proceso.max_votos} candidato{'s' if proceso.max_votos != 1 else ''}.")
    with transaction.atomic():
        ProcesoVotacionPostulacion.objects.select_for_update().filter(pk=proceso.pk).first()
        if VotoPostulacion.objects.filter(proceso=proceso, asistente=asistente).exists():
            raise ValidationError("Usted ya registró su voto en esta votación.")
        voto = VotoPostulacion.objects.create(proceso=proceso, asistente=asistente, en_blanco=en_blanco)
        voto.candidatos.set(candidatos)
    return voto


# ---------- Conteo y cierre ----------
def presentes(proceso):
    return len(asociados_sesion(proceso.sesion)) if proceso.sesion_id else 0


def conteo_sistema(proceso):
    """({id_candidato: votos}, en_blanco) según los votos registrados por el sistema."""
    conteo = {c.id: 0 for c in proceso.eleccion.candidatos.all()}
    blanco = 0
    for v in proceso.votos.prefetch_related("candidatos"):
        if v.en_blanco:
            blanco += 1
        for c in v.candidatos.all():
            conteo[c.id] = conteo.get(c.id, 0) + 1
    return conteo, blanco


def calcular_elegidos(conteo, n_puestos):
    """(ids elegidos, ids empatados por el último puesto). Solo se elige a quien tenga votos."""
    orden = sorted(((v, cid) for cid, v in conteo.items() if v > 0), key=lambda x: -x[0])
    if len(orden) <= n_puestos:
        return [cid for _, cid in orden], []
    corte = orden[n_puestos - 1][0]
    if orden[n_puestos][0] == corte:
        return [cid for v, cid in orden if v > corte], [cid for v, cid in orden if v == corte]
    return [cid for _, cid in orden[:n_puestos]], []


def _entero(valor, campo):
    try:
        n = int(valor if valor not in (None, "") else 0)
    except (TypeError, ValueError):
        raise ValidationError(f"{campo}: ingrese un número entero.")
    if n < 0:
        raise ValidationError(f"{campo}: no puede ser negativo.")
    return n


def _conteo_manual(proceso, datos):
    candidatos = {c.id: c for c in proceso.eleccion.candidatos.select_related("miembro")}
    votos = datos.get("votos") or {}
    if not isinstance(votos, dict):
        raise ValidationError("Datos inválidos.")
    conteo = {cid: _entero(votos.get(str(cid), votos.get(cid)), f"Votos de {c.miembro.nombre_completo}")
              for cid, c in candidatos.items()}
    blanco = _entero(datos.get("en_blanco"), "Votos en blanco")
    n = presentes(proceso)
    for cid, v in conteo.items():
        if v > n:
            raise ValidationError(f"{candidatos[cid].miembro.nombre_completo} tiene {v} votos y solo hay "
                                  f"{n} asistentes habilitados en la sesión.")
    papeletas_maximas = n * (proceso.max_votos or len(candidatos))
    if sum(conteo.values()) + blanco > papeletas_maximas or blanco > n:
        raise ValidationError(f"El total de votos supera lo que pueden emitir {n} asistentes habilitados "
                              f"({proceso.get_tipo_votacion_display().lower()}).")
    if sum(conteo.values()) + blanco == 0:
        raise ValidationError("Ingrese la cantidad de votos de cada candidato.")
    return conteo, blanco


def registrar_resultado(proceso, datos, usuario):
    """Cierra definitivamente la votación: guarda los votos por candidato y marca a los elegidos."""
    if not proceso.abierta:
        raise ValidationError("La votación ya está cerrada.")
    if proceso.modalidad == ProcesoVotacion.SISTEMA:
        conteo, blanco = conteo_sistema(proceso)
        if not proceso.votos.exists():
            raise ValidationError("Aún no hay votos registrados por el sistema.")
    else:
        conteo, blanco = _conteo_manual(proceso, datos)
    elegidos, empatados = calcular_elegidos(conteo, proceso.puestos)
    if empatados:
        nombres = ", ".join(c.miembro.nombre_completo for c in Candidato.objects.filter(pk__in=empatados).select_related("miembro"))
        raise ValidationError(f"Hay empate por el último puesto entre {nombres}: reinicie la votación.")
    nota = (datos.get("nota") or "").strip()
    with transaction.atomic():
        for cid, v in conteo.items():
            ResultadoCandidato.objects.update_or_create(proceso=proceso, candidato_id=cid, defaults={"votos": v})
            Candidato.objects.filter(pk=cid).update(votos=v, elegido=cid in elegidos)
        proceso.en_blanco, proceso.nota = blanco, nota
        proceso.abierta, proceso.cierre, proceso.cerrada_por = False, timezone.now(), usuario
        proceso.save(update_fields=["en_blanco", "nota", "abierta", "cierre", "cerrada_por"])
        e = proceso.eleccion
        e.votada, e.activa = True, False
        e.save(update_fields=["votada", "activa"])
        Asamblea.objects.filter(pk=e.asamblea_id).update(habilita_votacion=False)
    return proceso, elegidos


def avisos_elegidos(proceso, elegidos):
    """Advierte si los elegidos no cubren los ministros o ancianos que faltan en el órgano."""
    e = proceso.eleccion
    if e.cargo_id and e.organo.elecciones_postulacion.filter(asamblea=e.asamblea, votada=False).exists():
        return []   # órgano por cargo: se evalúa cuando se hayan votado todos sus cargos
    req = reglas_post.requisitos_organo(e.asamblea, e.organo)
    todos = Candidato.objects.filter(eleccion__asamblea=e.asamblea, eleccion__organo=e.organo, elegido=True) \
        .select_related("miembro__id_tipo")
    avisos = []
    for clave, nombre, prueba in (("ministros", "ministros", reglas_organo.es_ministro),
                                  ("ancianos", "ancianos", reglas_organo.es_anciano)):
        n = sum(1 for c in todos if prueba(c.miembro))
        if n < req[clave]:
            avisos.append(f"Se requerían al menos {req[clave]} {nombre} entre los elegidos de {e.organo} y hay {n}.")
    return avisos


# ---------- Serialización ----------
def _hora(dt):
    return timezone.localtime(dt).strftime("%H:%M:%S") if dt else ""


def proceso_json(proceso, con_votos=True):
    if not proceso:
        return None
    e = proceso.eleccion
    candidatos = list(e.candidatos.select_related("miembro__id_tipo"))
    if proceso.abierta:
        conteo, blanco = conteo_sistema(proceso) if proceso.modalidad == ProcesoVotacion.SISTEMA else ({}, 0)
    else:
        conteo = {r.candidato_id: r.votos for r in proceso.resultados.all()}
        blanco = proceso.en_blanco
    dato = {
        "id": proceso.id, "tipo": "postulacion", "abierta": proceso.abierta, "intento": proceso.intento,
        "estado": proceso.estado_display, "modalidad": proceso.modalidad,
        "modalidad_display": proceso.get_modalidad_display(),
        "inicio": _hora(proceso.inicio), "cierre": _hora(proceso.cierre),
        "eleccion": {"id": e.id, "nombre": e.nombre, "organo": str(e.organo),
                     "cargo": str(e.cargo) if e.cargo_id else "", "puestos": proceso.puestos},
        "tipo_votacion": proceso.tipo_votacion, "tipo_votacion_display": proceso.get_tipo_votacion_display(),
        "max_votos": proceso.max_votos, "instruccion": descripcion_regla(proceso),
        "sesion": str(proceso.sesion) if proceso.sesion_id else "",
        "presentes": presentes(proceso),
        "candidatos": [{"id": c.id, "nombre": c.miembro.nombre_completo,
                        "tipo": str(c.miembro.id_tipo) if c.miembro.id_tipo_id else "",
                        "votos": conteo.get(c.id, 0)} for c in candidatos],
        "en_blanco": blanco, "nota": proceso.nota,
    }
    if proceso.abierta and proceso.modalidad == ProcesoVotacion.SISTEMA:
        elegidos, empatados = calcular_elegidos(conteo, proceso.puestos)
        dato["elegidos_parcial"], dato["empatados"] = elegidos, empatados
    if con_votos:
        votos = {v.asistente_id: v for v in proceso.votos.prefetch_related("candidatos__miembro")}
        filas = []
        if proceso.sesion_id:
            for a in Asistente.objects.filter(id__in=asociados_sesion(proceso.sesion)).select_related("id_miembro__id_tipo"):
                v = votos.get(a.id)
                filas.append({
                    "asistente": f"{a.id_miembro.apellido}, {a.id_miembro.nombre}" if a.id_miembro else "—",
                    "tipo_miembro": str(a.id_miembro.id_tipo) if a.id_miembro and a.id_miembro.id_tipo_id else "",
                    "voto": bool(v), "hora": _hora(v.creado) if v else "",
                    # La mesa ve quién votó, no por quién (voto secreto)
                })
        filas.sort(key=lambda f: (not f["voto"], normalizar(f["asistente"])))
        dato["votos"], dato["votaron"] = filas, len(votos)
    return dato


def mi_voto_json(proceso, asistente):
    v = proceso.votos.filter(asistente=asistente).prefetch_related("candidatos__miembro").first() if proceso else None
    if not v:
        return None
    return {"en_blanco": v.en_blanco, "hora": _hora(v.creado),
            "candidatos": [c.miembro.nombre_completo for c in v.candidatos.all()]}
