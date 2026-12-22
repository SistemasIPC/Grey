"""
Puesta en marcha del control de accesos (presbiterio/accesos.py). Ejecútelo una vez después de migrar.

    python manage.py inicializar_accesos            # solo muestra lo que haría
    python manage.py inicializar_accesos --aplicar  # aplica

- Consistorios: crea los accesos por cargo que antes eran fijos (secretario y moderador de los órganos de
  evangelismo de cada organización), para que sigan gestionando los consistorios.
- Módulos divididos (accesos.MODULOS_REEMPLAZADOS, p. ej. «buscadores» → un módulo por buscador): cambia la clave
  vieja por las nuevas en perfiles, módulos extra, accesos por cargo y módulos de cada organización.
- Módulos que antes tenía todo usuario (accesos.MODULOS_ANTES_LIBRES, p. ej. Mi votación): en cada organización donde
  todavía nadie lo tiene asignado, lo agrega a todos los perfiles y, como módulo extra, a los usuarios sin perfil.
  Así nadie deja de poder votar; luego el superusuario de la organización lo quita a quien no deba tenerlo.
- Módulos nuevos del catálogo (accesos.MODULOS_NUEVOS, p. ej. Buscadores): los habilita en las organizaciones que
  ya tienen guardada su lista de módulos habilitados. No los da a ningún usuario: el superusuario de cada
  organización los asigna por perfil, módulo extra o cargo.
- Informa las organizaciones sin superusuario (nadie podría repartir los accesos) y cuántos usuarios quedan sin
  perfil, es decir, sin ningún módulo hasta que su superusuario se lo asigne.
"""
from django.core.management.base import BaseCommand
from django.db import transaction

from presbiterio import accesos, actas as reglas_acta
from presbiterio.asistencia import normalizar
from presbiterio.models import AccesoCargo, ModulosOrganizacion, PerfilUsuario, Cargo_organo, Organo, Presbiterio, Usuario_presbiterio


class Command(BaseCommand):
    help = "Prepara el control de accesos: accesos de consistorios por cargo y avisos por organización."

    def add_arguments(self, parser):
        parser.add_argument("--aplicar", action="store_true", help="Crea los accesos (sin esto solo los muestra).")

    def handle(self, *args, aplicar=False, **options):
        cargos = [c for c in Cargo_organo.objects.all() if reglas_acta.es_cargo_de_gestion(c)]
        nuevos = []
        for organo in Organo.objects.select_related("organizacion"):
            if "evangelism" not in normalizar(organo.descripcion):
                continue
            for cargo in cargos:
                if not AccesoCargo.objects.filter(modulo="consistorios", organo=organo, cargo=cargo).exists():
                    nuevos.append(AccesoCargo(presbiterio=organo.organizacion, modulo="consistorios", organo=organo, cargo=cargo))
                    self.stdout.write(f"  Consistorios ← {organo} · {cargo} ({organo.organizacion.nombre})")
        reemplazos = self._reemplazos() + self._antes_libres()
        por_habilitar = []
        for registro in ModulosOrganizacion.objects.select_related("presbiterio"):
            actuales = self._cambiar(registro.habilitados)
            faltan = [m for m in accesos.MODULOS_NUEVOS if m not in actuales]
            if faltan:
                por_habilitar.append((registro, faltan))
                self.stdout.write(f"  Habilitar {', '.join(accesos.nombre(m) for m in faltan)} en {registro.presbiterio.nombre}")
        for org in Presbiterio.objects.filter(tipo="P", activo=True).order_by("nombre"):
            ups = Usuario_presbiterio.objects.filter(presbiterio=org, activo=True)
            if not ups.filter(superusuario=True).exists():
                self.stdout.write(self.style.WARNING(f"  ⚠ {org.nombre} no tiene superusuario: nómbrelo en Organizaciones."))
            sin = ups.filter(superusuario=False, perfil__isnull=True).count()
            if sin:
                self.stdout.write(f"  {org.nombre}: {sin} usuario(s) sin perfil (no verán módulos hasta que se les asigne).")
        if not nuevos and not por_habilitar and not reemplazos:
            self.stdout.write(self.style.SUCCESS("No hay accesos por crear ni módulos por habilitar."))
            return
        if not aplicar:
            self.stdout.write(self.style.WARNING(f"{len(nuevos)} acceso(s) por cargo, {len(reemplazos)} registro(s) con módulos "
                                                 f"divididos o por conservar y {len(por_habilitar)} organización(es) con módulos por "
                                                 "habilitar. Ejecute con --aplicar para guardarlos."))
            return
        with transaction.atomic():
            for guardar in reemplazos:
                guardar()
            AccesoCargo.objects.bulk_create(nuevos)
            for registro, faltan in por_habilitar:
                registro.refresh_from_db()
                registro.habilitados = accesos.limpiar(self._cambiar(registro.habilitados) + faltan)
                registro.save(update_fields=["habilitados"])
        self.stdout.write(self.style.SUCCESS(f"Listo: {len(nuevos)} acceso(s) por cargo creados y módulos nuevos "
                                             f"habilitados en {len(por_habilitar)} organización(es)."))

    # ---------- Módulos divididos ----------
    @staticmethod
    def _cambiar(claves):
        """Lista de claves con las viejas cambiadas por sus reemplazos (sin repetir, en orden)."""
        salida = []
        for c in claves or []:
            for nueva in accesos.MODULOS_REEMPLAZADOS.get(c, (c,)):
                if nueva not in salida:
                    salida.append(nueva)
        return salida

    def _reemplazos(self):
        """Acciones para guardar los cambios de clave (se ejecutan solo con --aplicar)."""
        viejas, acciones = set(accesos.MODULOS_REEMPLAZADOS), []

        def lista(obj, campo, texto):
            if viejas & set(getattr(obj, campo) or []):
                self.stdout.write(f"  {texto}: {', '.join(sorted(viejas & set(getattr(obj, campo))))} → módulos separados")
                def guardar(obj=obj, campo=campo):
                    setattr(obj, campo, self._cambiar(getattr(obj, campo)))
                    obj.save(update_fields=[campo])
                acciones.append(guardar)

        for perfil in PerfilUsuario.objects.select_related("presbiterio"):
            lista(perfil, "modulos", f"Perfil {perfil.nombre} ({perfil.presbiterio.nombre})")
        for up in Usuario_presbiterio.objects.exclude(modulos_extra=[]).select_related("usuario", "presbiterio"):
            lista(up, "modulos_extra", f"Extras de {up.usuario.username} ({up.presbiterio.nombre})")
        for registro in ModulosOrganizacion.objects.select_related("presbiterio"):
            lista(registro, "habilitados", f"Módulos de {registro.presbiterio.nombre}")
        for acceso in AccesoCargo.objects.filter(modulo__in=viejas).select_related("organo", "cargo", "presbiterio"):
            self.stdout.write(f"  Acceso por cargo {acceso.organo} · {acceso.cargo}: {acceso.modulo} → módulos separados")
            def guardar(acceso=acceso):
                for nueva in accesos.MODULOS_REEMPLAZADOS[acceso.modulo]:
                    AccesoCargo.objects.get_or_create(presbiterio=acceso.presbiterio, modulo=nueva,
                                                      organo=acceso.organo, cargo=acceso.cargo)
                acceso.delete()
            acciones.append(guardar)
        return acciones

    # ---------- Módulos que antes eran de todos ----------
    def _antes_libres(self):
        acciones = []
        for clave in accesos.MODULOS_ANTES_LIBRES:
            for org in Presbiterio.objects.filter(tipo="P").order_by("nombre"):
                perfiles = list(PerfilUsuario.objects.filter(presbiterio=org))
                usuarios = list(Usuario_presbiterio.objects.filter(presbiterio=org, activo=True, superusuario=False)
                                .select_related("usuario"))
                ya_asignado = (any(clave in (p.modulos or []) for p in perfiles)
                               or any(clave in (u.modulos_extra or []) for u in usuarios)
                               or AccesoCargo.objects.filter(presbiterio=org, modulo=clave).exists())
                if ya_asignado:
                    continue
                sin_perfil = [u for u in usuarios if not u.perfil_id]
                if not perfiles and not sin_perfil:
                    continue
                self.stdout.write(f"  {accesos.nombre(clave)} en {org.nombre}: {len(perfiles)} perfil(es) y "
                                  f"{len(sin_perfil)} usuario(s) sin perfil")

                def guardar(clave=clave, perfiles=perfiles, sin_perfil=sin_perfil):
                    for p in perfiles:
                        p.refresh_from_db(fields=["modulos"])        # otro paso pudo cambiarlo antes
                        if clave not in (p.modulos or []):
                            p.modulos = list(p.modulos or []) + [clave]
                            p.save(update_fields=["modulos"])
                    for u in sin_perfil:
                        u.refresh_from_db(fields=["modulos_extra"])
                        if clave not in (u.modulos_extra or []):
                            u.modulos_extra = list(u.modulos_extra or []) + [clave]
                            u.save(update_fields=["modulos_extra"])
                acciones.append(guardar)
        return acciones
