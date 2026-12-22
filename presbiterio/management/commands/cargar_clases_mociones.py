"""
Carga las clases de mociones y sus características (Cuadro "Clases de mociones").

    python manage.py cargar_clases_mociones

Se puede ejecutar varias veces: busca cada clase y cada moción por su descripción
(sin importar mayúsculas ni tildes, y por los alias indicados) y la actualiza; si no existe, la crea.
Los tipos de moción que ya existían y no aparecen en el cuadro no se modifican.
Los datos están en presbiterio/catalogo_mociones.py.
"""
from django.core.management.base import BaseCommand

from presbiterio.catalogo_mociones import CLASES, cargar_catalogo
from presbiterio.models import Tipo_mocion


class Command(BaseCommand):
    help = "Carga las clases de mociones y las características de cada tipo de moción."

    def handle(self, *args, **options):
        creadas, actualizadas = cargar_catalogo()
        sin_clase = list(Tipo_mocion.objects.filter(clase__isnull=True).values_list("descripcion", flat=True))
        self.stdout.write(self.style.SUCCESS(
            f"Clases: {len(CLASES)}. Tipos de moción creados: {creadas}, actualizados: {actualizadas}."))
        if sin_clase:
            self.stdout.write(self.style.WARNING(
                "Tipos de moción sin clase (revíselos en el administrador): " + ", ".join(sin_clase)))
