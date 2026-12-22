"""
Da código (6 caracteres, generado por el sistema) a los eventos de órganos creados antes de que existiera el campo.

    python manage.py asignar_codigos_eventos            # muestra cuántos faltan
    python manage.py asignar_codigos_eventos --aplicar  # los asigna
"""
from django.core.management.base import BaseCommand

from presbiterio.models import Evento


class Command(BaseCommand):
    help = "Asigna código a los eventos de órganos que no lo tienen."

    def add_arguments(self, parser):
        parser.add_argument("--aplicar", action="store_true", help="Guardar los códigos (sin esto solo informa).")

    def handle(self, *args, **opciones):
        pendientes = Evento.objects.filter(codigo__isnull=True) | Evento.objects.filter(codigo="")
        total = pendientes.count()
        if not total:
            self.stdout.write(self.style.SUCCESS("Todos los eventos tienen código."))
            return
        if not opciones["aplicar"]:
            self.stdout.write(self.style.WARNING(f"{total} evento(s) sin código. Ejecute con --aplicar para asignarlos."))
            return
        for evento in pendientes:
            evento.codigo = None
            evento.save(update_fields=None)
            self.stdout.write(f"  {evento.codigo} · {evento.nombre}")
        self.stdout.write(self.style.SUCCESS(f"Listo: {total} código(s) asignados."))
