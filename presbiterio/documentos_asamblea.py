"""
Documentos de la asamblea: el acta (un solo archivo; al cargar otro, reemplaza al anterior) y los archivos
de soporte (varios). Se pueden cargar también con la asamblea cerrada, que es cuando suele estar el acta.
"""
import os

from django.core.exceptions import ValidationError
from django.db import transaction
from django.urls import reverse

from .informes import EXTENSIONES_PERMITIDAS, TAMANO_MAXIMO_MB, _tamano, _validar_archivos
from .models import DocumentoAsamblea


def _guardar(asamblea, tipo, f, descripcion, usuario):
    d = DocumentoAsamblea(asamblea=asamblea, tipo=tipo, nombre_original=os.path.basename(f.name)[:255],
                          tamano=f.size, descripcion=(descripcion or "").strip()[:200], subido_por=usuario)
    d.archivo.save(f.name, f, save=True)
    return d


def cargar_acta(asamblea, archivo, usuario):
    """Carga el acta; si ya había una, la reemplaza (y borra el archivo anterior)."""
    if not archivo:
        raise ValidationError("Seleccione el archivo del acta.")
    _validar_archivos([archivo])
    with transaction.atomic():
        anterior = DocumentoAsamblea.objects.filter(asamblea=asamblea, tipo=DocumentoAsamblea.ACTA).first()
        if anterior:
            anterior.archivo.delete(save=False)
            anterior.delete()
        return _guardar(asamblea, DocumentoAsamblea.ACTA, archivo, "", usuario)


def cargar_soportes(asamblea, archivos, descripcion, usuario):
    _validar_archivos(archivos)
    with transaction.atomic():
        return [_guardar(asamblea, DocumentoAsamblea.SOPORTE, f, descripcion, usuario) for f in archivos]


def eliminar(documento):
    documento.archivo.delete(save=False)
    documento.delete()


def documento_json(d):
    return {"id": d.id, "tipo": d.tipo, "nombre": d.nombre_original, "descripcion": d.descripcion,
            "tamano": _tamano(d.tamano), "fecha": d.creado, "subido_por": d.subido_por.get_username() if d.subido_por_id else "",
            "url": reverse("documento_asamblea", args=[d.id])}


def datos(asamblea):
    docs = list(asamblea.documentos.select_related("subido_por"))
    acta = next((d for d in docs if d.tipo == DocumentoAsamblea.ACTA), None)
    return {"acta": documento_json(acta) if acta else None,
            "soportes": [documento_json(d) for d in docs if d.tipo == DocumentoAsamblea.SOPORTE],
            "extensiones": ", ".join(sorted(e[1:] for e in EXTENSIONES_PERMITIDAS)),
            "acepta": ",".join(sorted(EXTENSIONES_PERMITIDAS)), "tamano_maximo_mb": TAMANO_MAXIMO_MB}
