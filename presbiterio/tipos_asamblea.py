"""
Tipos de asamblea: Ordinaria y Extraordinaria (catálogo Tipo_asamblea).
Si el catálogo está vacío se crean solos la primera vez que se necesitan.
"""
from .asistencia import normalizar
from .models import Tipo_asamblea

ORDINARIA = ("Ordinaria", "OR")
EXTRAORDINARIA = ("Extraordinaria", "EX")


def _tipo(valor):
    descripcion, codigo = valor
    for t in Tipo_asamblea.objects.all():
        if normalizar(t.descripcion) == normalizar(descripcion):
            return t
    return Tipo_asamblea.objects.create(codigo=codigo, descripcion=descripcion)


def asegurar():
    """Garantiza que existan Ordinaria y Extraordinaria y devuelve el catálogo completo."""
    _tipo(ORDINARIA)
    _tipo(EXTRAORDINARIA)
    return Tipo_asamblea.objects.all()


def ordinaria():
    return _tipo(ORDINARIA)


def extraordinaria():
    return _tipo(EXTRAORDINARIA)


def desde_texto(texto):
    """Tipo según un texto como «Asamblea Extraordinaria – Acta No. 3» (si no dice, Ordinaria)."""
    return extraordinaria() if "extraordinari" in normalizar(texto or "") else ordinaria()


def es_extraordinaria(asamblea):
    return bool(asamblea.id_tipo_id) and normalizar(asamblea.id_tipo.descripcion).startswith("extraordinari")
