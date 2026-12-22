"""
Buscadores generales (módulo «buscadores» de accesos.py: se habilita por organización y se asigna por perfil,
módulo extra o cargo, como los demás módulos).

1. Mociones: texto (título, moción, resultado u observación), número, tipo, modalidad y fechas de la asamblea.
2. Informes a la asamblea: por órgano (se elige) o por moderador/miembro (nombre), con los filtros de la asamblea.
3. Actas de asamblea: texto (título o descripción de la asamblea) y los filtros de la asamblea; acta y soportes.
4. Actas de órganos: órgano, asunto/título, número y fechas del acta. Solo actas confirmadas: una sin confirmar
   todavía es un borrador que el secretario puede cambiar.

Los archivos se descargan por buscador_archivo, que comprueba que el archivo sea de la organización en sesión.
"""
from datetime import date

from django.db.models import Count, Prefetch, Q

from .models import (Acta, ArchivoActa, ArchivoInforme, Asamblea, DocumentoAsamblea, InformeAsamblea,
                     Modalidad_asamblea, Mocion, Organo, Usuario_presbiterio)
from . import tipos_asamblea

POR_ORGANO, POR_MODERADOR = "organo", "moderador"
# clave de la dirección → (modelo, cómo llegar a la organización)
ARCHIVOS = {
    "informe": (ArchivoInforme, "informe__asamblea__organizacion_id"),
    "asamblea": (DocumentoAsamblea, "asamblea__organizacion_id"),
    "acta": (ArchivoActa, "id_acta__id_organo__organizacion_id"),
}


def puede_consultar(usuario, presbiterio_id):
    """Usuario activo de la organización (o superusuario del sistema que ya eligió una). El acceso al módulo lo
    controla el middleware; esto evita además consultar una organización a la que el usuario ya no pertenece."""
    if not usuario.is_authenticated or not presbiterio_id:
        return False
    return usuario.is_superuser or Usuario_presbiterio.objects.filter(
        usuario=usuario, presbiterio_id=presbiterio_id, activo=True).exists()


def _texto(filtros, clave):
    return (filtros.get(clave) or "").strip()


def _entero(filtros, clave):
    valor = _texto(filtros, clave)
    return int(valor) if valor.isdigit() else None


def _fecha(filtros, clave):
    try:
        return date.fromisoformat(_texto(filtros, clave))
    except ValueError:
        return None


def hay_busqueda(filtros, claves):
    return any(_texto(filtros, c) for c in claves)


def _filtros_asamblea(filtros, prefijo=""):
    """Número, tipo, modalidad y rango de fechas de la asamblea (prefijo: ruta hasta la asamblea)."""
    q = Q()
    if (numero := _entero(filtros, "numero")) is not None:
        q &= Q(**{f"{prefijo}numero": numero})
    if (tipo := _entero(filtros, "tipo")) is not None:
        q &= Q(**{f"{prefijo}id_tipo_id": tipo})
    if (modalidad := _entero(filtros, "modalidad")) is not None:
        q &= Q(**{f"{prefijo}id_modalidad_id": modalidad})
    # Rango: la asamblea cuenta si alguno de sus días cae dentro (empieza antes de 'hasta' y termina después de 'desde')
    if desde := _fecha(filtros, "desde"):
        q &= Q(**{f"{prefijo}fecha_fin__gte": desde}) | Q(**{f"{prefijo}fecha_fin__isnull": True,
                                                             f"{prefijo}fecha_inicio__gte": desde})
    if hasta := _fecha(filtros, "hasta"):
        q &= Q(**{f"{prefijo}fecha_inicio__lte": hasta})
    return q


def _palabras(texto):
    return [p for p in texto.split() if p]


def catalogos(presbiterio):
    return {"tipos": tipos_asamblea.asegurar(), "modalidades": Modalidad_asamblea.objects.order_by("descripcion"),
            "organos": Organo.objects.filter(organizacion=presbiterio).order_by("descripcion")}


# ---------- 1. Mociones ----------
FILTROS_MOCIONES = ("q", "numero", "tipo", "modalidad", "desde", "hasta")


def mociones(presbiterio, filtros):
    qs = (Mocion.objects.filter(id_asamblea__organizacion=presbiterio)
          .filter(_filtros_asamblea(filtros, "id_asamblea__"))
          .select_related("id_asamblea__id_tipo", "id_asamblea__id_modalidad", "id_estado", "id_tipo",
                          "id_organo_presenta", "id_asistente_presenta__id_miembro", "mocion_padre"))
    for palabra in _palabras(_texto(filtros, "q")):
        qs = qs.filter(Q(titulo__icontains=palabra) | Q(mocion__icontains=palabra) | Q(resultado__icontains=palabra)
                       | Q(observacion__icontains=palabra))
    return qs.order_by("-id_asamblea__fecha_inicio", "-id_asamblea__numero", "id")


# ---------- 2. Informes a la asamblea ----------
FILTROS_INFORMES = ("organo", "moderador", "numero", "tipo", "modalidad", "desde", "hasta")


def informes(presbiterio, filtros):
    qs = (InformeAsamblea.objects.filter(asamblea__organizacion=presbiterio)
          .filter(_filtros_asamblea(filtros, "asamblea__"))
          .select_related("asamblea__id_tipo", "asamblea__id_modalidad", "organo", "miembro")
          .prefetch_related("archivos"))
    por = filtros.get("por") or POR_ORGANO
    if por == POR_MODERADOR:
        qs = qs.filter(miembro__isnull=False)
        for palabra in _palabras(_texto(filtros, "moderador")):
            qs = qs.filter(Q(miembro__nombre__icontains=palabra) | Q(miembro__apellido__icontains=palabra))
    else:
        qs = qs.filter(organo__isnull=False)
        if (organo := _entero(filtros, "organo")) is not None:
            qs = qs.filter(organo_id=organo)
    return qs.order_by("-asamblea__fecha_inicio", "-asamblea__numero", "creado", "id")


# ---------- 3. Actas de asamblea ----------
FILTROS_ACTAS_ASAMBLEA = ("q", "numero", "tipo", "modalidad", "desde", "hasta")


def actas_asamblea(presbiterio, filtros):
    """Asambleas que tienen acta o soportes, con sus documentos."""
    qs = (Asamblea.objects.filter(organizacion=presbiterio).filter(_filtros_asamblea(filtros))
          .annotate(num_documentos=Count("documentos")).filter(num_documentos__gt=0)
          .select_related("id_tipo", "id_modalidad", "id_estado")
          .prefetch_related(Prefetch("documentos", queryset=DocumentoAsamblea.objects.order_by("tipo", "creado", "id"))))
    for palabra in _palabras(_texto(filtros, "q")):
        qs = qs.filter(Q(titulo__icontains=palabra) | Q(descripcion__icontains=palabra)
                       | Q(documentos__descripcion__icontains=palabra) | Q(documentos__nombre_original__icontains=palabra))
    return qs.distinct().order_by("-fecha_inicio", "-numero")


# ---------- 4. Actas de órganos ----------
FILTROS_ACTAS_ORGANO = ("organo", "q", "numero", "desde", "hasta")


def actas_organo(presbiterio, filtros):
    qs = (Acta.objects.filter(id_organo__organizacion=presbiterio, confirmada=True)
          .select_related("id_organo").prefetch_related("archivos"))
    if (organo := _entero(filtros, "organo")) is not None:
        qs = qs.filter(id_organo_id=organo)
    if (numero := _entero(filtros, "numero")) is not None:
        qs = qs.filter(numero=numero)
    if desde := _fecha(filtros, "desde"):
        qs = qs.filter(fecha__gte=desde)
    if hasta := _fecha(filtros, "hasta"):
        qs = qs.filter(fecha__lte=hasta)
    for palabra in _palabras(_texto(filtros, "q")):
        qs = qs.filter(Q(titulo__icontains=palabra) | Q(asunto__icontains=palabra) | Q(conclusiones__icontains=palabra))
    return qs.order_by("-fecha", "id_organo__descripcion", "-numero")


def archivo(clave, pk, presbiterio_id):
    """El archivo pedido si es de la organización; si no, None."""
    if clave not in ARCHIVOS:
        return None
    modelo, ruta = ARCHIVOS[clave]
    qs = modelo.objects.filter(pk=pk, **{ruta: presbiterio_id})
    if clave == "acta":
        qs = qs.filter(id_acta__confirmada=True)
    return qs.first()


def nombre_archivo(obj):
    import os
    return getattr(obj, "nombre_original", "") or os.path.basename(obj.archivo.name)
