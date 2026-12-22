"""
Asocia a su organización (Usuario_presbiterio) los usuarios de los miembros que aún no lo están.
Desde ahora se hace al crear o editar un miembro; este comando completa los miembros creados antes.

    python manage.py vincular_miembros_usuarios            # solo muestra a quiénes asociaría
    python manage.py vincular_miembros_usuarios --aplicar  # crea los vínculos
"""
from django.core.management.base import BaseCommand
from django.db import transaction

from presbiterio.models import Miembro, Usuario_presbiterio
from presbiterio.organizaciones import vincular_miembro


class Command(BaseCommand):
    help = "Asocia a su organización los usuarios de los miembros que aún no lo están."

    def add_arguments(self, parser):
        parser.add_argument("--aplicar", action="store_true", help="Crea los vínculos (sin esto solo los muestra).")

    def handle(self, *args, aplicar=False, **options):
        existentes = set(Usuario_presbiterio.objects.values_list("presbiterio_id", "usuario_id"))
        pendientes = [m for m in Miembro.objects.select_related("organizacion", "id_usuario").order_by("organizacion__nombre", "apellido")
                      if m.id_usuario_id and (m.organizacion_id, m.id_usuario_id) not in existentes]
        vistos = set()
        pendientes = [m for m in pendientes if not ((m.organizacion_id, m.id_usuario_id) in vistos or vistos.add((m.organizacion_id, m.id_usuario_id)))]
        for m in pendientes:
            self.stdout.write(f"  {m.organizacion.nombre}: {m.nombre_completo} (usuario {m.id_usuario.username})")
        if not pendientes:
            self.stdout.write(self.style.SUCCESS("Todos los miembros ya están asociados a su organización."))
            return
        if not aplicar:
            self.stdout.write(self.style.WARNING(f"{len(pendientes)} miembro(s) sin asociar. Ejecute con --aplicar para crearlos."))
            return
        with transaction.atomic():
            for m in pendientes:
                vincular_miembro(m)
        self.stdout.write(self.style.SUCCESS(f"Listo: {len(pendientes)} usuario(s) asociados a su organización."))
