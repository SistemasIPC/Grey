"""
Envía los correos de los mensajes programados cuya hora ya llegó (y los envíos grandes que se dejaron en cola).

Programarlo cada 5 minutos:
  Linux (cron):  */5 * * * *  cd /ruta/proyecto && python manage.py enviar_mensajes_programados
  Windows:       Programador de tareas → acción «python manage.py enviar_mensajes_programados», repetir cada 5 min.
"""
from django.core.management.base import BaseCommand

from presbiterio import mensajes


class Command(BaseCommand):
    help = "Envía los mensajes programados cuya hora llegó."

    def handle(self, *args, **opciones):
        resultados = mensajes.enviar_programados()
        if not resultados:
            self.stdout.write("No hay mensajes por enviar.")
            return
        for mensaje, enviados, fallidos in resultados:
            self.stdout.write(f"  #{mensaje.id} {mensaje}: {enviados} enviado(s), {fallidos} fallido(s)")
        self.stdout.write(self.style.SUCCESS(f"Listo: {len(resultados)} mensaje(s) procesados."))
