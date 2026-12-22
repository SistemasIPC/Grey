"""
Catálogo de clases de mociones y características de cada tipo (Cuadro "Clases de mociones").

- cargar_catalogo(): crea o actualiza las clases y los tipos. Busca por descripción (sin importar
  mayúsculas ni tildes, y por alias); si hay varios tipos equivalentes, los actualiza todos.
- asegurar_catalogo(): carga el catálogo solo si aún no existe la clase Principal. Lo usa el módulo
  de mociones, para que las características se vean aunque nadie haya ejecutado el comando.
"""
from django.db import transaction

from .asistencia import normalizar
from .models import Clase_mocion, Tipo_mocion

S, N, C = Tipo_mocion.SI, Tipo_mocion.NO, Tipo_mocion.CONDICIONAL
MS, MP, DT, DP, MO, NV = (Tipo_mocion.MAYORIA_SENCILLA, Tipo_mocion.MAYORIA_PRESENTES, Tipo_mocion.DOS_TERCIOS,
                          Tipo_mocion.DOS_TERCIOS_PRESENTES, Tipo_mocion.DECIDE_MODERADOR, Tipo_mocion.SIN_VOTACION)

# (codigo, descripcion, proposito)
CLASES = [
    ("PR", "Principal", "Introducir un asunto ante el tribunal."),
    ("AU", "Auxiliares", "Ayudar al tribunal a considerar y resolver la moción principal."),
    ("PV", "Privilegiadas", "Tratar sin debate asuntos importantes no relacionados con lo pendiente."),
    ("CO", "Contingentes", "Asuntos incidentales, usualmente de procedimiento; se deciden antes de continuar."),
    ("RE", "Para reconsiderar asuntos", "Traer de nuevo ante el tribunal asuntos ya tratados."),
]

# clase -> [(codigo, descripcion, alias, referencia, secundar, votacion, detalle_votacion,
#            debatible, enmendable, reconsiderable, otras características)]
# "" en debatible/enmendable/reconsiderable = el cuadro no lo indica.
MOCIONES = {
    "PR": [
        ("PR", "Moción principal", ["principal"], "8.31", True, MS, "",
         S, S, S, "Debatible, enmendable y reconsiderable."),
    ],
    "AU": [
        ("A1", "Postergar por tiempo indefinido", [], "", True, MS, "",
         S, N, C, "Debatible; no enmendable. El voto afirmativo puede reconsiderarse; el negativo no."),
        ("A2", "Enmendar", ["enmienda"], "", True, MS, "",
         S, C, C, "Debatible; por lo general enmendable y reconsiderable."),
        ("A3", "Remitir o referir", ["remitir", "referir"], "", True, MS, "",
         S, S, C, "Debatible y enmendable; reconsiderable si el comité no ha iniciado su investigación."),
        ("A4", "Postergar por tiempo definido", ["aplazamiento", "aplazar"], "", True, MP, "Mayoría de los asistentes",
         S, S, S, "Debatible, enmendable y reconsiderable."),
        ("A5", "Limitar o extender los límites del debate", [], "", True, DT, "",
         N, S, C, "No debatible; enmendable sin debate; reconsiderable sin debate antes de agotarse el término."),
        ("A6", "Cuestión previa", [], "", True, DT, "",
         N, C, C, "No debatible; no enmendable (salvo cambiar las cuestiones a que aplica); "
                  "reconsiderable antes de efectuar la votación exigida."),
        ("A7", "Poner sobre la mesa", [], "", True, MS, "",
         N, N, N, "No debatible, ni enmendable, ni reconsiderable."),
    ],
    "PV": [
        ("P1", "Pedir el orden del día", [], "", False, NV, "Suprimirla requiere dos terceras partes",
         N, N, N, "No debatible, enmendable ni reconsiderable."),
        ("P2", "Moción de prelación", [], "", False, MO, "",
         N, N, N, "No enmendable, debatible ni reconsiderable."),
        ("P3", "Receso", [], "", True, MS, "",
         N, C, "", "Se vota sin debate; enmendable sin debate (límite de tiempo)."),
        ("P4", "Levantar la sesión", [], "", True, MS, "Mayoría",
         N, N, N, "Sin debate, sin enmienda y sin reconsiderar."),
        ("P5", "Fijar la hora para levantar la sesión", [], "", True, MS, "Mayoría",
         N, S, S, "Se vota sin debate; enmendable sin debate y reconsiderable."),
    ],
    "CO": [
        ("C1", "Punto de orden", [], "", False, MO, "Sin voto, salvo duda o apelación",
         N, N, N, "No debatible, enmendable ni reconsiderable."),
        ("C2", "Apelar", ["apelacion"], "", True, MS, "Mayoría; el empate sostiene la decisión del moderador",
         N, C, S, "Se vota sin debate ni enmienda (con excepciones de Robert); reconsiderable."),
        ("C3", "Suspender las reglas", [], "", True, DT, "",
         N, N, N, "No debatible, enmendable ni reconsiderable."),
        ("C4", "Objeción a la consideración de un asunto", [], "", False, DT, "Dos terceras partes para sostener la objeción",
         N, N, C, "No debatible ni enmendable; reconsiderable solo si se sostuvo la objeción."),
        ("C5", "Dividir la cuestión", [], "", True, MS, "Mayoría",
         "", S, N, "Enmendable; no reconsiderable."),
        ("C6", "Considerar la moción por secciones", [], "", True, MS, "",
         N, S, N, "Se vota sin debate; enmendable; no reconsiderable."),
        ("C7", "Dividir el tribunal", [], "", False, NV, "Un solo miembro puede exigirla",
         N, N, N, "No debatible, enmendable ni reconsiderable."),
    ],
    "RE": [
        ("R1", "Levantar la moción de la mesa", [], "", True, MS, "",
         N, N, N, "Sin debate ni enmienda; no reconsiderable."),
        ("R2", "Anular o enmendar algo previamente adoptado", [], "", True, DT, "Borrar del acta: unánime",
         S, S, C, "Debatible y enmendable; reconsiderable solo si la votación fue negativa."),
        ("R3", "Descargar un comité", [], "", True, DP, "",
         "", "", C, "El voto negativo puede reconsiderarse; el positivo no."),
        ("R4", "Reconsiderar", ["reconsideracion"], "", True, MP, "Mayoría sencilla de los presentes",
         C, N, N, "Debatible si la original lo era; no enmendable ni reconsiderable. "
                  "Solo la propone quien votó con el grupo ganador."),
    ],
}


def _buscar_todos(modelo, nombres):
    claves = {normalizar(n) for n in nombres}
    return [obj for obj in modelo.objects.all() if normalizar(obj.descripcion) in claves]



@transaction.atomic
def cargar_catalogo():
    """Devuelve (tipos creados, tipos actualizados)."""
    creadas = actualizadas = 0
    for orden_clase, (codigo, descripcion, proposito) in enumerate(CLASES, 1):
        encontradas = _buscar_todos(Clase_mocion, [descripcion])
        clase = encontradas[0] if encontradas else Clase_mocion(descripcion=descripcion)
        clase.codigo, clase.proposito, clase.orden = codigo, proposito, orden_clase
        clase.save()

        for orden, fila in enumerate(MOCIONES[codigo], 1):
            (cod, desc, alias, ref, secundar, votacion, det_vot, debatible, enmendable, reconsiderable, otras) = fila
            tipos = _buscar_todos(Tipo_mocion, [desc, *alias])
            if tipos:
                actualizadas += len(tipos)
            else:
                tipos = [Tipo_mocion(descripcion=desc)]
                creadas += 1
            for tipo in tipos:
                tipo.codigo = cod
                tipo.clase = clase
                tipo.orden = orden
                tipo.referencia = ref
                tipo.requiere_secundar = secundar
                tipo.votacion = votacion
                tipo.detalle_votacion = det_vot
                tipo.debatible, tipo.enmendable, tipo.reconsiderable = debatible, enmendable, reconsiderable
                tipo.caracteristicas = otras
                tipo.save()   # el umbral de aprobación se calcula al guardar
    return creadas, actualizadas


def asegurar_catalogo():
    """Carga el cuadro solo si ningún tipo de moción tiene clase todavía."""
    if not Tipo_mocion.objects.filter(clase__isnull=False).exists():
        cargar_catalogo()
