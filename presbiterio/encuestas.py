"""
Encuestas propias del sistema (sin Google Forms: así se controla quién responde, se ligan a asambleas, eventos y
órganos, y los resultados quedan en la base de datos de la organización).

- Enlace público con token por encuesta.
- Audiencia: pública (cualquiera, sin identificarse), privada (solo miembros, que se identifican) o mixta (miembros
  identificados y público).
- Programada para: general (miembros de la organización), una asamblea (sus asistentes), un evento (sus inscritos)
  o un órgano (sus miembros vigentes). En privada solo responden ellos; en mixta, los demás responden como público.
- Anónima: no se guarda quién respondió; una «huella» (hash) evita que un miembro responda dos veces.
- Quién la programa: el módulo «encuestas» (administrador: cualquiera) y el secretario o moderador de un órgano
  (encuestas de su órgano o de los eventos de su órgano).
- Quién ve los resultados: el administrador, quien la creó, el órgano respectivo (secretario/moderador) y, si es de
  asamblea, quien tiene el módulo «asambleas». Si se permite, también los participantes después de responder.
"""
import csv
import hashlib
import io
from collections import Counter
from decimal import Decimal, InvalidOperation

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.utils import timezone

from . import accesos
from . import actas as reglas_acta
from . import eventos as reglas_eventos
from . import organos as reglas_organo
from .models import (Asamblea, Asistente, Encuesta, Evento, InscripcionEvento, Miembro, Organo, PreguntaEncuesta,
                     RespuestaEncuesta, RespuestaPregunta)

P = PreguntaEncuesta
TIPOS_CON_OPCIONES = (P.UNICA, P.MULTIPLE)
MAX_PREGUNTAS, MAX_OPCIONES = 60, 30


# ---------- Permisos ----------
def es_admin(request):
    return accesos.puede(request, "encuestas")


def organos_del_usuario(request, presbiterio):
    qs = Organo.objects.filter(organizacion=presbiterio)
    if es_admin(request):
        return qs.order_by("descripcion")
    return qs.filter(pk__in=reglas_acta.cargos_del_usuario(request.user).keys()).order_by("descripcion")


def ambitos_permitidos(request, presbiterio):
    if es_admin(request):
        return [Encuesta.GENERAL, Encuesta.ASAMBLEA, Encuesta.EVENTO, Encuesta.ORGANO]
    if organos_del_usuario(request, presbiterio).exists():
        return [Encuesta.ORGANO, Encuesta.EVENTO]
    return []


def filtro_organos_activos():
    from .organos import CODIGO_ORGANO_ACTIVO
    return Q(id_estado__codigo=CODIGO_ORGANO_ACTIVO) | Q(id_estado__descripcion__iexact="Activo")


def _y_la_actual(qs, actual_id):
    """Al editar, la elegida se conserva en la lista aunque ya no esté activa."""
    return (qs | qs.model.objects.filter(pk=actual_id)).distinct() if actual_id else qs


def asambleas_para(request, presbiterio, actual_id=None):
    """Asambleas programadas o abiertas (las que se pueden elegir para una encuesta)."""
    if not es_admin(request):
        return Asamblea.objects.none()
    from .mensajes import asambleas_disponibles
    ids = [a.id for a in asambleas_disponibles(presbiterio)]
    return _y_la_actual(Asamblea.objects.filter(pk__in=ids), actual_id).order_by("-fecha_inicio", "-numero")


def eventos_para(request, presbiterio, actual_id=None):
    """Eventos activos (activo, sin cancelar, sin terminar) de los órganos de quien programa."""
    organos = Organo.objects.filter(organizacion=presbiterio) if es_admin(request) \
        else organos_del_usuario(request, presbiterio)
    qs = Evento.objects.filter(general__organizacion=presbiterio, general__organo__in=organos).filter(
        reglas_eventos.filtro_activos())
    return _y_la_actual(qs, actual_id).select_related("general__organo").order_by("-fecha_inicio")


def organos_para(request, presbiterio, actual_id=None):
    """Órganos en estado activo de quien programa."""
    qs = organos_del_usuario(request, presbiterio).filter(filtro_organos_activos())
    return _y_la_actual(qs, actual_id).order_by("descripcion")


def _filtro_gestion(request, presbiterio):
    organos = list(organos_del_usuario(request, presbiterio).values_list("id", flat=True))
    return (Q(creado_por=request.user) | Q(ambito=Encuesta.ORGANO, organo_id__in=organos)
            | Q(ambito=Encuesta.EVENTO, evento__general__organo_id__in=organos))


def gestionables(request, presbiterio):
    qs = Encuesta.objects.filter(organizacion=presbiterio)
    return qs if es_admin(request) else qs.filter(_filtro_gestion(request, presbiterio))


def puede_gestionar(request, encuesta):
    return gestionables(request, encuesta.organizacion).filter(pk=encuesta.pk).exists()


def puede_ver_resultados(request, encuesta):
    if puede_gestionar(request, encuesta):
        return True
    return encuesta.ambito == Encuesta.ASAMBLEA and accesos.puede(request, "asambleas")


def visibles_resultados(request, presbiterio):
    qs = Encuesta.objects.filter(organizacion=presbiterio)
    if es_admin(request):
        return qs
    q = _filtro_gestion(request, presbiterio)
    if accesos.puede(request, "asambleas"):
        q |= Q(ambito=Encuesta.ASAMBLEA)
    return qs.filter(q)


# ---------- Estado ----------
def motivo_cierre(encuesta, ahora=None):
    """Por qué no se puede responder ahora ("" si se puede)."""
    ahora = ahora or timezone.now()
    if encuesta.estado == Encuesta.BORRADOR:
        return "La encuesta todavía no está publicada."
    if encuesta.estado == Encuesta.CERRADA:
        return "La encuesta está cerrada."
    if encuesta.abre and encuesta.abre > ahora:
        return f"La encuesta abre el {timezone.localtime(encuesta.abre):%d/%m/%Y a las %H:%M}."
    if encuesta.cierra and encuesta.cierra <= ahora:
        return "El plazo para responder terminó."
    if not encuesta.organizacion.activo:
        return "La organización no está activa."
    return ""


def estado_display(encuesta):
    if encuesta.estado == Encuesta.PUBLICADA:
        ahora = timezone.now()
        if encuesta.abre and encuesta.abre > ahora:
            return "Programada"
        if encuesta.cierra and encuesta.cierra <= ahora:
            return "Plazo vencido"
        return "Abierta"
    return encuesta.get_estado_display()


def destino_display(encuesta):
    if encuesta.ambito == Encuesta.ASAMBLEA and encuesta.asamblea_id:
        return f"Asamblea N.º {encuesta.asamblea.numero} · {encuesta.asamblea.titulo}"
    if encuesta.ambito == Encuesta.EVENTO and encuesta.evento_id:
        return f"Evento {encuesta.evento.codigo} · {encuesta.evento.nombre}"
    if encuesta.ambito == Encuesta.ORGANO and encuesta.organo_id:
        return f"Órgano · {encuesta.organo.descripcion}"
    return "General"


# ---------- Quién responde ----------
def normalizar_identificacion(valor):
    return "".join((valor or "").split()).upper()[:20]


def miembro_por_identificacion(encuesta, identificacion):
    return Miembro.objects.filter(organizacion=encuesta.organizacion, identificacion__iexact=identificacion).first()


def miembro_del_usuario(encuesta, usuario):
    if not usuario.is_authenticated:
        return None
    return Miembro.objects.filter(organizacion=encuesta.organizacion, id_usuario=usuario).first()


def es_del_grupo(encuesta, miembro, identificacion=""):
    """El miembro pertenece al grupo al que va la encuesta (general, asamblea, evento u órgano)."""
    if miembro is None:
        return False
    if encuesta.ambito == Encuesta.ASAMBLEA:
        return Asistente.objects.filter(id_asamblea=encuesta.asamblea_id, id_miembro=miembro).exists()
    if encuesta.ambito == Encuesta.EVENTO:
        return InscripcionEvento.objects.filter(evento_id=encuesta.evento_id, cancelada=False).filter(
            Q(miembro=miembro) | Q(identificacion__iexact=miembro.identificacion)).exists()
    if encuesta.ambito == Encuesta.ORGANO:
        return reglas_organo.vigentes(encuesta.organo).filter(id_miembro=miembro).exists() if encuesta.organo_id else False
    return miembro.organizacion_id == encuesta.organizacion_id


def nombre_grupo(encuesta):
    return {Encuesta.ASAMBLEA: "asistentes de la asamblea", Encuesta.EVENTO: "inscritos del evento",
            Encuesta.ORGANO: "miembros del órgano"}.get(encuesta.ambito, f"miembros de {encuesta.organizacion.nombre}")


def huella(encuesta, clave):
    return hashlib.sha256(f"{encuesta.token}:{clave}".encode()).hexdigest()


def ya_respondio(encuesta, clave_huella):
    return bool(clave_huella) and encuesta.respuestas.filter(huella=clave_huella).exists()


# ---------- Preguntas ----------
def guardar_preguntas(encuesta, preguntas):
    """Reemplaza las preguntas (lista de dicts). No se permite si ya hay respuestas."""
    if encuesta.respuestas.exists():
        raise ValidationError("La encuesta ya tiene respuestas: sus preguntas no se pueden cambiar.")
    limpias, errores = [], []
    for n, p in enumerate((preguntas or [])[:MAX_PREGUNTAS], 1):
        texto = " ".join(str(p.get("texto") or "").split())[:300]
        tipo = p.get("tipo") if p.get("tipo") in dict(P.TIPOS) else P.UNICA
        if not texto:
            errores.append(f"La pregunta {n} no tiene texto.")
            continue
        opciones = []
        for o in p.get("opciones") or []:
            o = " ".join(str(o).split())[:200]
            if o and o.lower() not in [x.lower() for x in opciones]:
                opciones.append(o)
        if tipo in TIPOS_CON_OPCIONES and len(opciones) < 2:
            errores.append(f"«{texto[:40]}» necesita al menos dos opciones.")
        try:
            escala = min(max(int(p.get("escala_max") or 5), 2), 10)
        except (TypeError, ValueError):
            escala = 5
        limpias.append(P(encuesta=encuesta, orden=len(limpias), texto=texto,
                         ayuda=" ".join(str(p.get("ayuda") or "").split())[:300], tipo=tipo,
                         obligatoria=bool(p.get("obligatoria", True)),
                         opciones=opciones[:MAX_OPCIONES] if tipo in TIPOS_CON_OPCIONES else [], escala_max=escala))
    if not limpias and not errores:
        errores.append("Agregue al menos una pregunta.")
    if errores:
        raise ValidationError(errores)
    with transaction.atomic():
        encuesta.preguntas.all().delete()
        P.objects.bulk_create(limpias)


def preguntas_json(encuesta):
    return [{"texto": p.texto, "ayuda": p.ayuda, "tipo": p.tipo, "obligatoria": p.obligatoria, "opciones": p.opciones,
             "escala_max": p.escala_max} for p in encuesta.preguntas.all()]


def duplicar(encuesta, usuario):
    with transaction.atomic():
        copia = Encuesta.objects.create(
            organizacion=encuesta.organizacion, titulo=f"{encuesta.titulo} (copia)"[:200], descripcion=encuesta.descripcion,
            audiencia=encuesta.audiencia, ambito=encuesta.ambito, asamblea=encuesta.asamblea, evento=encuesta.evento,
            organo=encuesta.organo, anonima=encuesta.anonima, resultados_participantes=encuesta.resultados_participantes,
            creado_por=usuario)
        P.objects.bulk_create([P(encuesta=copia, orden=p.orden, texto=p.texto, ayuda=p.ayuda, tipo=p.tipo,
                                 obligatoria=p.obligatoria, opciones=p.opciones, escala_max=p.escala_max)
                               for p in encuesta.preguntas.all()])
    return copia


# ---------- Responder ----------
def validar_respuestas(encuesta, datos):
    """(valores {pregunta_id: dict}, errores {pregunta_id: texto}) a partir de un POST."""
    valores, errores = {}, {}
    for p in encuesta.preguntas.all():
        clave = f"p{p.id}"
        if p.tipo == P.MULTIPLE:
            elegidas = [o for o in datos.getlist(clave) if o in p.opciones]
            if p.obligatoria and not elegidas:
                errores[p.id] = "Marque al menos una opción."
            valores[p.id] = {"valores": elegidas}
            continue
        valor = (datos.get(clave) or "").strip()
        if not valor:
            if p.obligatoria:
                errores[p.id] = "Esta pregunta es obligatoria."
            valores[p.id] = {}
            continue
        if p.tipo == P.UNICA and valor not in p.opciones:
            errores[p.id] = "Elija una de las opciones."
        elif p.tipo == P.SI_NO and valor not in ("Sí", "No"):
            errores[p.id] = "Responda sí o no."
        elif p.tipo == P.ESCALA:
            if not valor.isdigit() or not 1 <= int(valor) <= p.escala_max:
                errores[p.id] = f"Elija un valor de 1 a {p.escala_max}."
            else:
                valores[p.id] = {"numero": Decimal(valor), "texto": valor}
                continue
        elif p.tipo == P.NUMERO:
            try:
                valores[p.id] = {"numero": Decimal(valor.replace(",", ".")), "texto": valor}
                continue
            except InvalidOperation:
                errores[p.id] = "Escriba un número."
        elif p.tipo == P.FECHA:
            import datetime
            try:
                datetime.date.fromisoformat(valor)
            except ValueError:
                errores[p.id] = "Escriba una fecha válida."
        valores[p.id] = {"texto": valor[:5000]}
    return valores, errores


def registrar(encuesta, valores, miembro=None, nombre="", clave_huella=""):
    if motivo := motivo_cierre(encuesta):
        raise ValidationError(motivo)
    with transaction.atomic():
        Encuesta.objects.select_for_update().filter(pk=encuesta.pk).first()
        if ya_respondio(encuesta, clave_huella):
            raise ValidationError("Ya respondió esta encuesta.")
        respuesta = RespuestaEncuesta.objects.create(
            encuesta=encuesta, miembro=None if encuesta.anonima else miembro, es_miembro=miembro is not None,
            nombre="" if encuesta.anonima else (nombre or (miembro.nombre_completo if miembro else ""))[:200],
            huella=clave_huella)
        RespuestaPregunta.objects.bulk_create([RespuestaPregunta(
            respuesta=respuesta, pregunta_id=pid, texto=v.get("texto", ""), numero=v.get("numero"),
            valores=v.get("valores", [])) for pid, v in valores.items() if v])
    return respuesta


# ---------- Resultados ----------
def _barras(conteo, orden, total):
    return [{"etiqueta": str(o), "cantidad": conteo.get(o, 0),
             "porcentaje": round(conteo.get(o, 0) * 100 / total) if total else 0} for o in orden]


def resultados(encuesta, quienes=""):
    """Resumen por pregunta. quienes: '' (todos), 'miembros' o 'publico'."""
    respuestas = encuesta.respuestas.all()
    if quienes == "miembros":
        respuestas = respuestas.filter(es_miembro=True)
    elif quienes == "publico":
        respuestas = respuestas.filter(es_miembro=False)
    ids = set(respuestas.values_list("id", flat=True))
    detalles = {}
    for d in RespuestaPregunta.objects.filter(respuesta_id__in=ids).select_related("respuesta"):
        detalles.setdefault(d.pregunta_id, []).append(d)
    salida = []
    for p in encuesta.preguntas.all():
        lista = detalles.get(p.id, [])
        item = {"pregunta": p, "respondieron": len(lista), "grafica": None, "textos": [], "promedio": None}
        if p.tipo in (P.UNICA, P.SI_NO):
            orden = p.opciones if p.tipo == P.UNICA else ["Sí", "No"]
            item["grafica"] = _barras(Counter(d.texto for d in lista), orden, len(lista))
        elif p.tipo == P.MULTIPLE:
            conteo = Counter(v for d in lista for v in d.valores)
            item["grafica"] = _barras(conteo, p.opciones, len(lista))
            item["nota"] = "Cada persona pudo marcar varias opciones: los porcentajes no suman 100."
        elif p.tipo == P.ESCALA:
            conteo = Counter(int(d.numero) for d in lista if d.numero is not None)
            item["grafica"] = _barras(conteo, list(range(1, p.escala_max + 1)), len(lista))
            numeros = [d.numero for d in lista if d.numero is not None]
            item["promedio"] = round(sum(numeros) / len(numeros), 2) if numeros else None
        elif p.tipo == P.NUMERO:
            numeros = [d.numero for d in lista if d.numero is not None]
            if numeros:
                item.update(promedio=round(sum(numeros) / len(numeros), 2), minimo=min(numeros), maximo=max(numeros))
        else:
            item["textos"] = [(d.texto, "" if encuesta.anonima else d.respuesta.nombre)
                              for d in sorted(lista, key=lambda x: x.respuesta.creado, reverse=True)][:200]
        salida.append(item)
    return {"total": len(ids), "miembros": respuestas.filter(es_miembro=True).count(),
            "publico": respuestas.filter(es_miembro=False).count(), "preguntas": salida}


def exportar_csv(encuesta):
    preguntas = list(encuesta.preguntas.all())
    salida = io.StringIO()
    salida.write("\ufeff")                                  # Excel reconoce las tildes
    w = csv.writer(salida, delimiter=";")
    w.writerow(["Fecha", "Tipo de participante"] + ([] if encuesta.anonima else ["Nombre"]) + [p.texto for p in preguntas])
    for r in encuesta.respuestas.prefetch_related("detalles").order_by("creado"):
        por_pregunta = {d.pregunta_id: (", ".join(d.valores) if d.valores else d.texto) for d in r.detalles.all()}
        w.writerow([timezone.localtime(r.creado).strftime("%d/%m/%Y %H:%M"), "Miembro" if r.es_miembro else "Público"]
                   + ([] if encuesta.anonima else [r.nombre]) + [por_pregunta.get(p.id, "") for p in preguntas])
    return salida.getvalue()


# ---------- Para el miembro que inició sesión ----------
def de_mi_interes(usuario, presbiterio):
    """Encuestas publicadas para el miembro (por su grupo) y si ya respondió."""
    miembro = Miembro.objects.filter(organizacion=presbiterio, id_usuario=usuario).first()

    if not miembro:
        return []
    filas = []
    for e in Encuesta.objects.filter(organizacion=presbiterio).exclude(estado=Encuesta.BORRADOR).exclude(
            audiencia=Encuesta.PUBLICA).select_related("asamblea", "evento", "organo"):
        if not es_del_grupo(e, miembro):
            continue
        respondio = ya_respondio(e, huella(e, f"m{miembro.id}"))
        filas.append({"encuesta": e, "respondio": respondio, "abierta": not motivo_cierre(e),
                      "ver_resultados": respondio and e.resultados_participantes, "estado": estado_display(e)})
    return filas
