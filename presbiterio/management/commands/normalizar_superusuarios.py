"""
Deja como máximo un superusuario (activo) por organización. Ejecútelo ANTES de aplicar la migración que crea la
restricción 'un_superusuario_por_organizacion'; si hubiera dos superusuarios en una organización, la migración fallaría.

    python manage.py normalizar_superusuarios            # solo muestra lo que haría
    python manage.py normalizar_superusuarios --aplicar  # aplica los cambios

Regla: los usuarios inactivos pierden el rol. Si quedan varios activos, se conserva el que ingresó más
recientemente al sistema (el que de hecho está administrando); los demás dejan de ser superusuarios.
"""
from django.core.management.base import BaseCommand
from django.db import transaction

from presbiterio.models import Usuario_presbiterio


class Command(BaseCommand):
    help = "Deja como máximo un superusuario activo por organización."

    def add_arguments(self, parser):
        parser.add_argument("--aplicar", action="store_true", help="Aplica los cambios (sin esto solo los muestra).")

    def handle(self, *args, aplicar=False, **options):
        supers = (Usuario_presbiterio.objects.filter(superusuario=True)
                  .select_related("presbiterio", "usuario").order_by("presbiterio_id", "id"))
        por_org = {}
        for up in supers:
            por_org.setdefault(up.presbiterio_id, []).append(up)
        quitar = []
        for lista in por_org.values():
            inactivos = [u for u in lista if not u.activo]
            activos = [u for u in lista if u.activo]
            if not inactivos and len(activos) <= 1:
                continue
            org = lista[0].presbiterio
            conserva = None
            if activos:
                conserva = max(activos, key=lambda u: (u.usuario.last_login is not None, u.usuario.last_login, -u.id))
            for u in lista:
                if u is not conserva:
                    quitar.append(u.id)
                    motivo = "inactivo" if not u.activo else "ya hay otro superusuario"
                    self.stdout.write(f"  {org.nombre}: {u.usuario.username} deja de ser superusuario ({motivo}).")
            if conserva:
                self.stdout.write(f"  {org.nombre}: se conserva {conserva.usuario.username}.")
        if not quitar:
            self.stdout.write(self.style.SUCCESS("Todo en orden: ninguna organización tiene más de un superusuario."))
            return
        if not aplicar:
            self.stdout.write(self.style.WARNING(f"{len(quitar)} cambio(s) pendiente(s). Ejecute con --aplicar para guardarlos."))
            return
        with transaction.atomic():
            Usuario_presbiterio.objects.filter(pk__in=quitar).update(superusuario=False)
        self.stdout.write(self.style.SUCCESS(f"Listo: {len(quitar)} usuario(s) dejaron de ser superusuarios."))
