"""
Votación de mociones.

Flujo:
1. En el tablero se habilita la votación. Si la actividad en curso es "Moción", debe haber una moción activa;
   se abre un ProcesoVotacion en modalidad "Registro manual" (por defecto).
2. La mesa puede cambiar a "Registro mediante sistema de votación" mientras nadie haya votado.
3. Manual: la mesa digita a favor / en contra / en blanco, si se aprueba y una nota.
   Sistema: cada asistente presente en la sesión registra sus votos desde el módulo de asistente;
   la mesa ve los votos en tiempo real y cierra la votación.
4. Al registrar el resultado la moción queda votada, deja de estar activa y su estado pasa a
   "Aprobada" o "No aprobada". La votación se deshabilita.
"""
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from . import mociones as reglas_mocion
from .asistencia import asociados_sesion, normalizar
from .models import (Asamblea, Asistente, Mocion, ProcesoVotacion, Sesion, Tipo_mocion, VotoAsistente)

ESTADO_APROBADA = ("Aprobada", "AP")
ESTADO_NO_APROBADA = ("No aprobada", "NA")
CODIGO_ACTIVIDAD_MOCION = "4"   # el que ya usa la votación antigua


# ---------- Actividad y proceso ----------
def es_actividad_mocion(actividad):
    return bool(actividad) and (actividad.codigo == CODIGO_ACTIVIDAD_MOCION
                                or normalizar(actividad.descripcion).startswith("mocion"))


def proceso_abierto(asamblea):
    """Votación abierta de una moción o de un informe (a favor / en contra / en blanco)."""
    return (ProcesoVotacion.de_asamblea(asamblea.id).filter(abierta=True)
            .select_related("mocion__id_tipo__clase", "informe__organo", "informe__miembro", "sesion").first())


def _sesion_en_curso_con_quorum(asamblea):
    sesion = Sesion.objects.filter(asamblea=asamblea, estado=Sesion.EN_CURSO).first()
    if not sesion:
        raise ValidationError("Solo se puede habilitar la votación con una sesión en curso.")
    if not sesion.quorum_aprobado:
        raise ValidationError("No se puede habilitar la votación: la sesión no tiene quórum.")
    return sesion


def habilitar(asamblea, usuario):
    """Habilita la votación según la actividad en curso. Devuelve el proceso (o None si no es moción)."""
    sesion = _sesion_en_curso_con_quorum(asamblea)
    actividad = asamblea.id_sesion
    if not actividad:
        raise ValidationError("Seleccione primero la actividad en curso de la sesión.")
    from . import votacion_postulacion
    if votacion_postulacion.es_actividad_postulacion(actividad):
        return votacion_postulacion.habilitar(asamblea, usuario, sesion)
    from . import informes as reglas_informe
    if reglas_informe.es_actividad_informe(actividad):
        return _habilitar_informe(asamblea, usuario, sesion)
    if not es_actividad_mocion(actividad):
        # Otras actividades: se conserva el comportamiento anterior
        Asamblea.objects.filter(pk=asamblea.pk).update(habilita_votacion=True)
        return None

    with transaction.atomic():
        Asamblea.objects.select_for_update().filter(pk=asamblea.pk).first()
        mocion = Mocion.objects.filter(id_asamblea=asamblea, activa=True).select_related("id_tipo").first()
        if not mocion:
            raise ValidationError("No hay moción activa: active una moción en el tablero de mociones.")
        from .postulaciones import votacion_abierta
        if votacion_abierta(asamblea):
            raise ValidationError("Ya hay una votación abierta.")
        anteriores = ProcesoVotacion.objects.filter(mocion=mocion).count()
        proceso = ProcesoVotacion.objects.create(
            mocion=mocion, sesion=sesion, modalidad=ProcesoVotacion.MANUAL, inicio=timezone.now(),
            abierta_por=usuario, intento=anteriores + 1)
        Asamblea.objects.filter(pk=asamblea.pk).update(habilita_votacion=True)
    return proceso


def _habilitar_informe(asamblea, usuario, sesion):
    from . import informes as reglas_informe
    with transaction.atomic():
        Asamblea.objects.select_for_update().filter(pk=asamblea.pk).first()
        informe = reglas_informe.informe_activo(asamblea)
        if not informe:
            raise ValidationError("No hay informe en recepción: reciba un informe en «Recibir informes».")
        from .postulaciones import votacion_abierta
        if votacion_abierta(asamblea):
            raise ValidationError("Ya hay una votación abierta.")
        proceso = ProcesoVotacion.objects.create(
            informe=informe, sesion=sesion, modalidad=ProcesoVotacion.MANUAL, inicio=timezone.now(),
            abierta_por=usuario, intento=informe.procesos_votacion.count() + 1)
        Asamblea.objects.filter(pk=asamblea.pk).update(habilita_votacion=True)
    return proceso


def deshabilitar(asamblea, usuario):
    """Deshabilita la votación; si había una votación abierta (moción, informe o postulación), se cancela."""
    with transaction.atomic():
        ProcesoVotacion.de_asamblea(asamblea.id).filter(abierta=True).update(
            abierta=False, cancelada=True, cierre=timezone.now(), cerrada_por=usuario)
        from .votacion_postulacion import cancelar_abiertas
        cancelar_abiertas(asamblea, usuario)
        Asamblea.objects.filter(pk=asamblea.pk).update(habilita_votacion=False)


def reiniciar(proceso, usuario):
    """
    Repite la votación: el intento actual queda como 'Reiniciada' (con sus votos, como historial)
    y se abre uno nuevo de la misma moción y modalidad. Los asistentes pueden volver a votar.
    """
    if not proceso.abierta:
        raise ValidationError("La votación ya está cerrada.")
    with transaction.atomic():
        ProcesoVotacion.objects.select_for_update().filter(pk=proceso.pk).first()
        ahora = timezone.now()
        proceso.abierta, proceso.reiniciada, proceso.cierre, proceso.cerrada_por = False, True, ahora, usuario
        proceso.save(update_fields=["abierta", "reiniciada", "cierre", "cerrada_por"])
        return ProcesoVotacion.objects.create(
            mocion=proceso.mocion, informe=proceso.informe, sesion=proceso.sesion, modalidad=proceso.modalidad,
            inicio=ahora, abierta_por=usuario, intento=proceso.intento + 1)


def cambiar_modalidad(proceso, modalidad):
    if not proceso.abierta:
        raise ValidationError("La votación ya está cerrada.")
    if modalidad not in dict(ProcesoVotacion.MODALIDADES):
        raise ValidationError("Modalidad no válida.")
    if modalidad == ProcesoVotacion.SISTEMA and proceso.mocion_id and not proceso.mocion.id_tipo.se_vota:
        raise ValidationError(f"Esta moción no se somete a votación ({proceso.mocion.id_tipo.get_votacion_display()}): "
                              "registre la decisión de forma manual.")
    if modalidad != proceso.modalidad and proceso.votos.exists():
        raise ValidationError("Ya hay votos registrados por el sistema: no se puede cambiar la modalidad.")
    proceso.modalidad = modalidad
    proceso.save(update_fields=["modalidad"])
    return proceso


# ---------- Cálculo del resultado ----------
def presentes(proceso):
    return len(asociados_sesion(proceso.sesion)) if proceso.sesion_id else 0


def resultado_sugerido(tipo, a_favor, en_contra, en_blanco, n_presentes):
    """(aprobada | None, explicación) según la regla de votación del tipo de moción. tipo None = informe."""
    if tipo is None:
        return a_favor > en_contra, (f"Mayoría simple: se aprueba si los votos a favor superan a los votos en contra "
                                     f"({a_favor} frente a {en_contra}; los votos en blanco no cuentan).")
    regla = tipo.get_votacion_display()
    if not tipo.se_vota:
        return None, f"{regla}: no se calcula por votos."
    validos = a_favor + en_contra
    if tipo.votacion == Tipo_mocion.MAYORIA_SENCILLA:
        return a_favor > en_contra, f"{regla}: se aprueba si los votos a favor superan a los votos en contra ({a_favor} frente a {en_contra}; los votos en blanco no cuentan)."
    if tipo.votacion == Tipo_mocion.DOS_TERCIOS:
        minimo = -(-2 * validos // 3)   # techo de 2/3
        return (validos > 0 and a_favor >= minimo), f"{regla}: se requieren al menos {minimo} votos a favor de {validos} válidos."
    if tipo.votacion == Tipo_mocion.MAYORIA_PRESENTES:
        minimo = n_presentes // 2 + 1
        return a_favor >= minimo, f"{regla}: se requieren al menos {minimo} votos a favor ({n_presentes} presentes)."
    if tipo.votacion == Tipo_mocion.DOS_TERCIOS_PRESENTES:
        minimo = -(-2 * n_presentes // 3)
        return a_favor >= minimo, f"{regla}: se requieren al menos {minimo} votos a favor ({n_presentes} presentes)."
    return None, regla


def totales_sistema(proceso):
    votos = list(proceso.votos.all())
    return (sum(v.a_favor for v in votos), sum(v.en_contra for v in votos), sum(v.en_blanco for v in votos))


def _entero(valor, campo):
    try:
        n = int(valor if valor not in (None, "") else 0)
    except (TypeError, ValueError):
        raise ValidationError(f"{campo}: ingrese un número entero.")
    if n < 0:
        raise ValidationError(f"{campo}: no puede ser negativo.")
    return n


def _conteos(datos):
    return (_entero(datos.get("a_favor"), "Votos a favor"), _entero(datos.get("en_contra"), "Votos en contra"),
            _entero(datos.get("en_blanco"), "Votos en blanco"))


def registrar_resultado(proceso, datos, usuario):
    """Cierra la votación con el resultado. En modalidad sistema los conteos salen de los votos registrados."""
    if not proceso.abierta:
        raise ValidationError("La votación ya está cerrada.")
    mocion = proceso.mocion
    se_vota = mocion.id_tipo.se_vota if mocion else True
    unanimidad = datos.get("unanimidad") is True
    if unanimidad:
        # Unanimidad: se aprueba de una vez, sin conteo de votos (solo en registro manual)
        if proceso.modalidad != ProcesoVotacion.MANUAL:
            raise ValidationError("La unanimidad se registra en la modalidad de registro manual.")
        a_favor = en_contra = en_blanco = 0
        datos = {**datos, "aprobada": True}
    elif proceso.modalidad == ProcesoVotacion.SISTEMA:
        a_favor, en_contra, en_blanco = totales_sistema(proceso)
        if a_favor + en_contra + en_blanco == 0:
            raise ValidationError("Aún no hay votos registrados por el sistema.")
    else:
        a_favor, en_contra, en_blanco = _conteos(datos)
        total = a_favor + en_contra + en_blanco
        if se_vota and total == 0:
            raise ValidationError("Ingrese la cantidad de votos.")
        n_presentes = presentes(proceso)
        if total > n_presentes:
            raise ValidationError(f"El total de votos ({total}) supera la cantidad de asistentes habilitados "
                                  f"en la sesión ({n_presentes}).")
    aprobada = datos.get("aprobada")
    if aprobada not in (True, False):
        raise ValidationError("Indique si es aprobada o no aprobada.")
    nota = (datos.get("nota") or "").strip()

    with transaction.atomic():
        proceso.a_favor, proceso.en_contra, proceso.en_blanco = a_favor, en_contra, en_blanco
        proceso.aprobada, proceso.nota, proceso.unanimidad = aprobada, nota, unanimidad
        proceso.abierta, proceso.cierre, proceso.cerrada_por = False, timezone.now(), usuario
        proceso.save()

        if not mocion:   # informe
            _cerrar_informe(proceso, a_favor, en_contra, en_blanco, aprobada, unanimidad, nota)
            return proceso
        mocion.afavor, mocion.encontra, mocion.enblanco = a_favor, en_contra, en_blanco
        mocion.votada = True
        mocion.activa = mocion.encurso = False
        mocion.id_estado = reglas_mocion.estado(ESTADO_APROBADA if aprobada else ESTADO_NO_APROBADA)
        if unanimidad:
            mocion.resultado = "Aprobada por unanimidad." + (f" {nota}" if nota else "")
        else:
            mocion.resultado = (f"{'Aprobada' if aprobada else 'No aprobada'}: {a_favor} a favor, {en_contra} en contra, "
                                f"{en_blanco} en blanco ({proceso.get_modalidad_display().lower()})."
                                + (f" {nota}" if nota else ""))
        mocion.save(update_fields=["afavor", "encontra", "enblanco", "votada", "activa", "encurso", "id_estado", "resultado"])
        Asamblea.objects.filter(pk=mocion.id_asamblea_id).update(habilita_votacion=False)
    return proceso


def _cerrar_informe(proceso, a_favor, en_contra, en_blanco, aprobada, unanimidad, nota):
    informe = proceso.informe
    informe.votada, informe.activa, informe.aprobada = True, False, aprobada
    if unanimidad:
        informe.resultado = "Aprobado por unanimidad." + (f" {nota}" if nota else "")
    else:
        informe.resultado = (f"{'Aprobado' if aprobada else 'No aprobado'}: {a_favor} a favor, {en_contra} en contra, "
                             f"{en_blanco} en blanco ({proceso.get_modalidad_display().lower()})."
                             + (f" {nota}" if nota else ""))
    informe.save(update_fields=["votada", "activa", "aprobada", "resultado"])
    Asamblea.objects.filter(pk=informe.asamblea_id).update(habilita_votacion=False)


# ---------- Asistente que vota ----------
def asistente_habilitado(usuario):
    """
    (asistente, sesion, motivo). El usuario puede votar si es asistente de una asamblea abierta
    y está asociado al quórum de su sesión activa. 'motivo' explica por qué no, si es el caso.
    """
    if not usuario.is_authenticated:
        return None, None, "Inicie sesión para votar."
    candidatos = (Asistente.objects.filter(id_miembro__id_usuario=usuario, id_asamblea__finalizada=False)
                  .select_related("id_asamblea", "id_miembro"))
    if not candidatos:
        return None, None, "Usted no está registrado como asistente de una asamblea abierta."
    for asistente in candidatos:
        sesion = Sesion.objects.filter(asamblea_id=asistente.id_asamblea_id, estado__in=Sesion.ESTADOS_ACTIVOS).first()
        if sesion and asistente.id in asociados_sesion(sesion):
            return asistente, sesion, ""
    return None, None, "Usted no está asociado al quórum de la sesión activa."


OPCIONES_VOTO = {"a_favor": "A favor", "en_contra": "En contra", "en_blanco": "En blanco"}


def opcion_de(voto):
    """El voto de un asistente es una sola opción: el campo que vale 1."""
    return next((clave for clave in OPCIONES_VOTO if getattr(voto, clave)), "")


def votar(proceso, asistente, datos):
    if not proceso.abierta:
        raise ValidationError("La votación ya está cerrada.")
    if proceso.modalidad != ProcesoVotacion.SISTEMA:
        raise ValidationError("Esta votación se registra manualmente en la mesa.")
    if proceso.asamblea_id != asistente.id_asamblea_id or asistente.id not in asociados_sesion(proceso.sesion):
        raise ValidationError("Usted no está asociado al quórum de la sesión.")
    opcion = datos.get("opcion")
    if opcion not in OPCIONES_VOTO:
        raise ValidationError("Seleccione una opción: a favor, en contra o en blanco.")
    with transaction.atomic():
        ProcesoVotacion.objects.select_for_update().filter(pk=proceso.pk).first()
        if VotoAsistente.objects.filter(proceso=proceso, asistente=asistente).exists():
            raise ValidationError("Usted ya registró su voto en esta votación.")
        # Un voto por asistente: la opción elegida vale 1 y las demás 0
        return VotoAsistente.objects.create(proceso=proceso, asistente=asistente,
                                            **{clave: int(clave == opcion) for clave in OPCIONES_VOTO})


# ---------- Serialización ----------
def _hora(dt):
    return timezone.localtime(dt).strftime("%H:%M:%S") if dt else ""


def proceso_json(proceso, con_votos=True):
    if not proceso:
        return None
    m = proceso.mocion
    tipo = m.id_tipo if m else None
    n_presentes = presentes(proceso)
    if proceso.modalidad == ProcesoVotacion.SISTEMA or not proceso.abierta:
        a_favor, en_contra, en_blanco = (totales_sistema(proceso) if proceso.abierta
                                         else (proceso.a_favor, proceso.en_contra, proceso.en_blanco))
    else:
        a_favor = en_contra = en_blanco = 0
    sugerida, explicacion = resultado_sugerido(tipo, a_favor, en_contra, en_blanco, n_presentes)
    if m:
        asunto = {"id": m.id, "titulo": m.titulo, "descripcion": m.mocion or "", "tipo": str(m.id_tipo),
                  "principal": m.es_principal, "caracteristicas": reglas_mocion.caracteristicas_json(m.id_tipo)}
    else:
        from .informes import asunto_votacion_json
        asunto = asunto_votacion_json(proceso.informe)
    dato = {
        "id": proceso.id, "abierta": proceso.abierta, "cancelada": proceso.cancelada,
        "intento": proceso.intento, "estado": proceso.estado_display,
        "modalidad": proceso.modalidad, "modalidad_display": proceso.get_modalidad_display(),
        "inicio": _hora(proceso.inicio), "cierre": _hora(proceso.cierre),
        # "mocion" es el asunto que se vota (moción o informe): las pantallas de votación son las mismas
        "asunto": "mocion" if m else "informe",
        "mocion": asunto,
        "regla": {"votacion": tipo.votacion if tipo else "MS", "se_vota": tipo.se_vota if tipo else True},
        "sesion": str(proceso.sesion) if proceso.sesion_id else "",
        "presentes": n_presentes,
        "totales": {"a_favor": a_favor, "en_contra": en_contra, "en_blanco": en_blanco},
        "sugerida": sugerida, "explicacion": explicacion,
        "aprobada": proceso.aprobada, "unanimidad": proceso.unanimidad, "nota": proceso.nota,
    }
    if con_votos:
        votos = {v.asistente_id: v for v in proceso.votos.select_related("asistente__id_miembro__id_tipo")}
        filas = []
        if proceso.sesion_id:
            ids = asociados_sesion(proceso.sesion)
            for a in Asistente.objects.filter(id__in=ids).select_related("id_miembro__id_tipo"):
                v = votos.get(a.id)
                filas.append({
                    "asistente": f"{a.id_miembro.apellido}, {a.id_miembro.nombre}" if a.id_miembro else "—",
                    "tipo_miembro": str(a.id_miembro.id_tipo) if a.id_miembro and a.id_miembro.id_tipo_id else "",
                    "voto": bool(v), "hora": _hora(v.creado) if v else "",
                    "opcion": opcion_de(v) if v else "", "opcion_display": OPCIONES_VOTO.get(opcion_de(v), "") if v else "",
                })
        filas.sort(key=lambda f: (not f["voto"], normalizar(f["asistente"])))
        dato["votos"] = filas
        dato["votaron"] = len(votos)
    return dato



# ---------- Desbloqueo (configuración del presbiterio) ----------
def votaciones_en_curso(presbiterio_id):
    """
    Votaciones abiertas en las asambleas del presbiterio (mociones, informes y postulaciones), y asambleas
    que quedaron con la votación habilitada sin ninguna votación abierta. Sirve para destrabar el sistema
    si una votación quedó abierta (p. ej. tras reiniciar el servidor o cerrar el navegador).
    """
    from .models import ProcesoVotacionPostulacion
    items, con_proceso = [], set()
    for p in (ProcesoVotacion.objects.filter(abierta=True)
              .filter(Q(mocion__id_asamblea__organizacion_id=presbiterio_id) | Q(informe__asamblea__organizacion_id=presbiterio_id))
              .select_related("mocion__id_asamblea", "informe__asamblea", "informe__organo", "informe__miembro")):
        asamblea = p.mocion.id_asamblea if p.mocion_id else p.informe.asamblea
        con_proceso.add(asamblea.id)
        items.append({"clave": f"v-{p.id}", "asamblea": str(asamblea), "tipo": "Moción" if p.mocion_id else "Informe",
                      "asunto": p.mocion.titulo if p.mocion_id else p.informe.nombre, "intento": p.intento,
                      "modalidad": p.get_modalidad_display(), "votos": p.votos.count(),
                      "desde": timezone.localtime(p.inicio).strftime("%d/%m/%Y %H:%M")})
    for p in (ProcesoVotacionPostulacion.objects.filter(abierta=True, eleccion__asamblea__organizacion_id=presbiterio_id)
              .select_related("eleccion__asamblea", "eleccion__organo", "eleccion__cargo")):
        con_proceso.add(p.eleccion.asamblea_id)
        items.append({"clave": f"p-{p.id}", "asamblea": str(p.eleccion.asamblea), "tipo": "Postulación",
                      "asunto": p.eleccion.nombre, "intento": p.intento, "modalidad": p.get_modalidad_display(),
                      "votos": p.votos.count(), "desde": timezone.localtime(p.inicio).strftime("%d/%m/%Y %H:%M")})
    for a in Asamblea.objects.filter(organizacion_id=presbiterio_id, habilita_votacion=True).exclude(id__in=con_proceso):
        items.append({"clave": f"a-{a.id}", "asamblea": str(a), "tipo": "Votación habilitada",
                      "asunto": "Quedó habilitada sin ninguna votación abierta", "intento": None,
                      "modalidad": "", "votos": 0, "desde": ""})
    return items


def desbloquear(presbiterio_id, usuario, clave=None):
    """
    Cancela la votación indicada (o todas, si clave es None) sin registrar resultado, y deshabilita la
    votación en su asamblea. La moción, el informe o la postulación siguen activos: se puede volver a votar.
    Los intentos cancelados quedan en el historial como 'Cancelada'. Devuelve cuántas se desbloquearon.
    """
    from .models import ProcesoVotacionPostulacion
    claves = {i["clave"] for i in votaciones_en_curso(presbiterio_id)}
    if clave is not None and clave not in claves:
        raise ValidationError("La votación ya no está en curso o no pertenece a este presbiterio.")
    elegidas = claves if clave is None else {clave}
    ahora = timezone.now()
    asambleas = set()
    with transaction.atomic():
        for c in elegidas:
            tipo, pk = c.split("-", 1)
            if tipo == "v":
                p = ProcesoVotacion.objects.select_related("mocion", "informe").get(pk=pk)
                asambleas.add(p.asamblea_id)
                ProcesoVotacion.objects.filter(pk=pk, abierta=True).update(
                    abierta=False, cancelada=True, cierre=ahora, cerrada_por=usuario)
            elif tipo == "p":
                p = ProcesoVotacionPostulacion.objects.select_related("eleccion").get(pk=pk)
                asambleas.add(p.eleccion.asamblea_id)
                ProcesoVotacionPostulacion.objects.filter(pk=pk, abierta=True).update(
                    abierta=False, cancelada=True, cierre=ahora, cerrada_por=usuario)
            else:
                asambleas.add(int(pk))
        Asamblea.objects.filter(pk__in=asambleas, organizacion_id=presbiterio_id).update(habilita_votacion=False)
    return len(elegidas)
