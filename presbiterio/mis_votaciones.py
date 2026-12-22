"""
Histórico de mis votaciones: los votos que el usuario emitió desde «Mi votación» (sistema de votación).

- Mociones e informes: VotoAsistente (una opción: a favor, en contra o en blanco).
- Elecciones de postulación: VotoPostulacion (candidatos elegidos o en blanco).

Solo se ven los votos propios (asistentes cuyo miembro es el usuario) en asambleas de la organización en sesión.
Las votaciones que la mesa registra manualmente no guardan el voto de cada asistente, por eso no aparecen.
Módulo «mis_votaciones» de accesos.py.
"""
from dataclasses import dataclass, field
from datetime import datetime

from django.db.models import Prefetch, Q

from . import votacion as reglas_votacion
from .buscadores import _filtros_asamblea
from .models import Candidato, VotoAsistente, VotoPostulacion

MOCION, INFORME, POSTULACION = "mocion", "informe", "postulacion"
CLASES = ((MOCION, "Mociones"), (INFORME, "Informes"), (POSTULACION, "Elecciones"))
FILTROS = ("q", "clase", "numero", "tipo", "modalidad", "desde", "hasta")


@dataclass
class Voto:
    clase: str
    asunto: str
    asamblea: object
    creado: datetime
    intento: int
    estado: str             # estado del proceso (Aprobada, No aprobada, Reiniciada, Cerrada…)
    conto: bool             # False si la votación se reinició o canceló: el voto no quedó en el resultado
    opcion: str = ""        # a_favor / en_contra / en_blanco (mociones e informes)
    opcion_display: str = ""
    candidatos: list = field(default_factory=list)   # [(nombre, elegido)]
    en_blanco: bool = False
    resultado: str = ""

    @property
    def clase_display(self):
        return {MOCION: "Moción", INFORME: "Informe", POSTULACION: "Elección"}[self.clase]


def _texto(filtros, clave):
    return (filtros.get(clave) or "").strip()


def _filtro_asamblea(filtros, ruta):
    """Organización en sesión + número, tipo, modalidad y rango de fechas de la asamblea (como los buscadores)."""
    return Q(**{f"{ruta}organizacion_id": filtros["_presbiterio"]}) & _filtros_asamblea(filtros, ruta)


def _votos_mocion_informe(usuario, filtros):
    qs = (VotoAsistente.objects.filter(asistente__id_miembro__id_usuario=usuario)
          .filter(_filtro_asamblea(filtros, "asistente__id_asamblea__"))
          .select_related("proceso__mocion", "proceso__informe__organo", "proceso__informe__miembro",
                          "asistente__id_asamblea__id_tipo", "asistente__id_asamblea__id_modalidad"))
    clase = _texto(filtros, "clase")
    if clase == MOCION:
        qs = qs.filter(proceso__mocion__isnull=False)
    elif clase == INFORME:
        qs = qs.filter(proceso__informe__isnull=False)
    elif clase == POSTULACION:
        return []
    for palabra in _texto(filtros, "q").split():
        qs = qs.filter(Q(proceso__mocion__titulo__icontains=palabra) | Q(proceso__mocion__mocion__icontains=palabra)
                       | Q(proceso__informe__organo__descripcion__icontains=palabra)
                       | Q(proceso__informe__miembro__nombre__icontains=palabra)
                       | Q(proceso__informe__miembro__apellido__icontains=palabra))
    votos = []
    for v in qs:
        p = v.proceso
        opcion = reglas_votacion.opcion_de(v)
        resultado = "" if p.abierta or p.reiniciada or p.cancelada else (
            "Aprobada por unanimidad" if p.unanimidad else f"{p.a_favor} a favor · {p.en_contra} en contra · {p.en_blanco} en blanco")
        votos.append(Voto(clase=MOCION if p.mocion_id else INFORME, asunto=str(p.mocion.titulo if p.mocion_id else p.informe.nombre),
                          asamblea=v.asistente.id_asamblea, creado=v.creado, intento=p.intento, estado=p.estado_display,
                          conto=not (p.reiniciada or p.cancelada), opcion=opcion,
                          opcion_display=reglas_votacion.OPCIONES_VOTO.get(opcion, ""), resultado=resultado))
    return votos


def _votos_postulacion(usuario, filtros):
    if _texto(filtros, "clase") in (MOCION, INFORME):
        return []
    qs = (VotoPostulacion.objects.filter(asistente__id_miembro__id_usuario=usuario)
          .filter(_filtro_asamblea(filtros, "asistente__id_asamblea__"))
          .select_related("proceso__eleccion__organo", "proceso__eleccion__cargo",
                          "asistente__id_asamblea__id_tipo", "asistente__id_asamblea__id_modalidad")
          .prefetch_related(Prefetch("candidatos", queryset=Candidato.objects.select_related("miembro"))))
    for palabra in _texto(filtros, "q").split():
        qs = qs.filter(Q(proceso__eleccion__organo__descripcion__icontains=palabra)
                       | Q(proceso__eleccion__cargo__descripcion__icontains=palabra)
                       | Q(candidatos__miembro__nombre__icontains=palabra)
                       | Q(candidatos__miembro__apellido__icontains=palabra))
    votos = []
    for v in qs.distinct():
        p = v.proceso
        cerrada = not (p.abierta or p.reiniciada or p.cancelada)
        votos.append(Voto(clase=POSTULACION, asunto=p.eleccion.nombre, asamblea=v.asistente.id_asamblea, creado=v.creado,
                          intento=p.intento, estado=p.estado_display, conto=not (p.reiniciada or p.cancelada),
                          candidatos=[(c.miembro.nombre_completo, cerrada and c.elegido) for c in v.candidatos.all()],
                          en_blanco=v.en_blanco))
    return votos


def votos(usuario, presbiterio_id, filtros):
    """Votos del usuario, del más reciente al más antiguo."""
    filtros = {**{k: filtros.get(k, "") for k in FILTROS}, "_presbiterio": presbiterio_id}
    lista = _votos_mocion_informe(usuario, filtros) + _votos_postulacion(usuario, filtros)
    return sorted(lista, key=lambda v: v.creado, reverse=True)


def resumen(lista):
    """Totales para las tarjetas de arriba."""
    contados = [v for v in lista if v.conto]
    return {
        "total": len(lista),
        "asambleas": len({v.asamblea.id for v in lista}),
        "a_favor": sum(v.opcion == "a_favor" for v in contados),
        "en_contra": sum(v.opcion == "en_contra" for v in contados),
        "en_blanco": sum(v.opcion == "en_blanco" or v.en_blanco for v in contados),
        "elecciones": sum(v.clase == POSTULACION for v in contados),
    }
