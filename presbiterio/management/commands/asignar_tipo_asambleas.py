"""
Asigna el tipo (Ordinaria / Extraordinaria) a las asambleas creadas antes de este campo.
Si el título o la descripción dicen «extraordinaria», queda Extraordinaria; si no, Ordinaria.

    python manage.py asignar_tipo_asambleas            # solo muestra lo que haría
    python manage.py asignar_tipo_asambleas --aplicar  # aplica
"""
from django.core.management.base import BaseCommand
from django.db import transaction

from presbiterio import tipos_asamblea
from presbiterio.models import Asamblea


class Command(BaseCommand):
    help = "Asigna Ordinaria o Extraordinaria a las asambleas sin tipo."

    def add_arguments(self, parser):
        parser.add_argument("--aplicar", action="store_true", help="Guarda los cambios (sin esto solo los muestra).")

    def handle(self, *args, aplicar=False, **options):
        pendientes = list(Asamblea.objects.filter(id_tipo__isnull=True).select_related("organizacion").order_by("organizacion__nombre", "numero"))
        if not pendientes:
            self.stdout.write(self.style.SUCCESS("Todas las asambleas tienen tipo."))
            return
        tipos_asamblea.asegurar()
        cambios = [(a, tipos_asamblea.desde_texto(f"{a.titulo} {a.descripcion or ''}")) for a in pendientes]
        for a, tipo in cambios:
            self.stdout.write(f"  {a.organizacion.nombre}: N.º {a.numero} «{a.titulo}» → {tipo}")
        if not aplicar:
            self.stdout.write(self.style.WARNING(f"{len(cambios)} asamblea(s) sin tipo. Ejecute con --aplicar para guardarlo."))
            return
        with transaction.atomic():
            for a, tipo in cambios:
                Asamblea.objects.filter(pk=a.pk).update(id_tipo=tipo)
        self.stdout.write(self.style.SUCCESS(f"Listo: {len(cambios)} asamblea(s) con tipo asignado."))
