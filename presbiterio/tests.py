import datetime
from unittest import mock

from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.test import TestCase
from django.test import Client as _Client
from django.urls import reverse
from django.utils import timezone

from .forms import SesionForm
from .models import (
    ActividadSesion, Asamblea, Estado_asamblea, Modalidad_asamblea, PausaSesion, Presbiterio,
    Sesion, Sesion_asamblea, Usuario_presbiterio,
)
from .utils import cargar_sesion_usuario


# Al guardar un Presbiterio se crean carpetas en MEDIA_ROOT y se copia la plantilla en base/templates.
# En las pruebas se desactiva para no tocar archivos reales del proyecto.
_patch_carpetas = mock.patch("presbiterio.models.generar_carpetas_presbiterios")
# Control de accesos (presbiterio/accesos.py): las pruebas de cada módulo se hacen con todos los módulos permitidos;
# las clases con AccesosReales usan el cálculo real.
from presbiterio import accesos as _accesos
_modulos_de_real = _accesos.modulos_de
_patch_accesos = mock.patch("presbiterio.accesos.modulos_de", lambda usuario, pid: set(_accesos.MODULOS))


def _vincular_al_ingresar(usuario):
    """Como en producción (MiembroForm / vincular_miembros_usuarios): el miembro tiene vínculo con su organización.
    Así las pruebas que ingresan con un miembro no chocan con el cierre de sesión de usuarios sin acceso activo."""
    from .models import Miembro as _M, Usuario_presbiterio as _UP
    if getattr(usuario, "pk", None) and not usuario.is_superuser:
        for org_id in _M.objects.filter(id_usuario=usuario).values_list("organizacion_id", flat=True).distinct():
            if org_id and not _UP.objects.filter(usuario=usuario, presbiterio_id=org_id).exists():
                _UP.objects.create(usuario=usuario, presbiterio_id=org_id, activo=True)


_force_login_original = _Client.force_login


def _force_login(self, user, backend=None):
    _vincular_al_ingresar(user)
    return _force_login_original(self, user, backend)


def setUpModule():
    _patch_carpetas.start()
    _patch_accesos.start()
    _Client.force_login = _force_login


def tearDownModule():
    _patch_carpetas.stop()
    _patch_accesos.stop()
    _Client.force_login = _force_login_original


class AccesosReales:
    """Mezcla para pruebas que necesitan el cálculo real de accesos."""
    def setUp(self):
        _patch_accesos.stop()
        self.addCleanup(_patch_accesos.start)
        super().setUp()


def crear_presbiterio(nombre):
    general = Presbiterio.objects.create(tipo="G", nombre=f"General {nombre}")
    sinodo = Presbiterio.objects.create(tipo="S", nombre=f"Sínodo {nombre}", organizacion_padre=general)
    return Presbiterio.objects.create(tipo="P", nombre=nombre, organizacion_padre=sinodo)


class SesionesTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("secretario", password="x")
        self.presb = crear_presbiterio("Presbiterio Central")
        self.up = Usuario_presbiterio.objects.create(presbiterio=self.presb, usuario=self.user)
        self.estado = Estado_asamblea.objects.create(codigo="1", descripcion="Abierta")
        self.estado_fin = Estado_asamblea.objects.create(codigo="4", descripcion="Finalizada")
        self.modalidad = Modalidad_asamblea.objects.create(codigo="1", descripcion="Presencial")
        self.asamblea = self._crear_asamblea(self.presb)
        self.s1 = Sesion.objects.create(asamblea=self.asamblea, nombre="Apertura")
        self.s2 = Sesion.objects.create(asamblea=self.asamblea, nombre="Mociones")
        self.client.force_login(self.user)
        s = self.client.session
        s.update({"presbiterio_id": self.presb.id})
        s.save()

    def _crear_asamblea(self, presb):
        return Asamblea.objects.create(
            id_usuario=self.user, organizacion=presb, numero=1, titulo=f"Asamblea {presb.nombre}",
            fecha_inicio=datetime.date(2026, 12, 1), fecha_fin=datetime.date(2026, 12, 3),
            hora_inicio=datetime.time(8), hora_fin=datetime.time(18),
            id_estado=self.estado, id_modalidad=self.modalidad,
        )

    def _dar_quorum(self, sesion):
        from .models import VerificacionQuorum
        VerificacionQuorum.objects.create(sesion=sesion, fecha=timezone.now(), presentes=1,
                                          total_activos=1, requeridos=1, aprobado=True)

    def _accion(self, sesion, accion, **datos):
        return self.client.post(reverse("accion_sesion", args=[sesion.id, accion]), datos)

    # ---------- Configuración ----------
    def test_form_valida_fecha_y_horas(self):
        form = SesionForm(asamblea=self.asamblea, data={
            "nombre": "X", "fecha_programada": "2026-12-10",
            "hora_programada_inicio": "10:00", "hora_programada_fin": "09:00",
        })
        self.assertFalse(form.is_valid())
        self.assertNotIn("numero", form.fields)
        self.assertIn("fecha_programada", form.errors)
        self.assertIn("hora_programada_fin", form.errors)

    def test_crear_sesion_desde_vista(self):
        r = self.client.get(reverse("crear-sesion", args=[self.asamblea.id]))
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.context["proximo_numero"], 3)
        self.assertContains(r, "Nueva sesión (n.º 3)")
        r = self.client.post(reverse("crear-sesion", args=[self.asamblea.id]), {
            "numero": 99, "nombre": "Elecciones", "fecha_programada": "2026-12-02",
            "hora_programada_inicio": "14:00", "hora_programada_fin": "16:00",
        })
        self.assertRedirects(r, reverse("sesiones", args=[self.asamblea.id]))
        self.assertTrue(self.asamblea.sesiones.filter(numero=3, nombre="Elecciones").exists())

    def test_editar_y_listar(self):
        r = self.client.post(reverse("editar-sesion", args=[self.s1.id]), {"nombre": "Apertura y culto"})
        self.assertEqual(r.status_code, 302)
        self.s1.refresh_from_db()
        self.assertEqual(self.s1.nombre, "Apertura y culto")
        self.assertEqual(self.s1.numero, 1)
        r = self.client.get(reverse("sesiones", args=[self.asamblea.id]))
        self.assertContains(r, "Apertura y culto")

    def test_no_se_elimina_sesion_iniciada(self):
        self.s1.iniciar(self.user)
        self.client.post(reverse("eliminar-sesion", args=[self.s1.id]))
        self.assertTrue(Sesion.objects.filter(pk=self.s1.pk).exists())
        self.client.post(reverse("eliminar-sesion", args=[self.s2.id]))
        self.assertFalse(Sesion.objects.filter(pk=self.s2.pk).exists())

    def test_otro_presbiterio_no_ve_mis_sesiones(self):
        otro = crear_presbiterio("Otro")
        ajena = self._crear_asamblea(otro)
        r = self.client.get(reverse("sesiones", args=[ajena.id]))
        self.assertEqual(r.status_code, 404)
        sesion_ajena = Sesion.objects.create(asamblea=ajena, numero=1, nombre="Ajena")
        self.assertEqual(self._accion(sesion_ajena, "iniciar").status_code, 404)

    # ---------- Ejecución ----------
    def test_flujo_completo_con_tiempos(self):
        t = timezone.now()
        with mock.patch("django.utils.timezone.now", return_value=t):
            self.assertEqual(self._accion(self.s1, "iniciar").status_code, 200)
        with mock.patch("django.utils.timezone.now", return_value=t + datetime.timedelta(minutes=30)):
            self.assertEqual(self._accion(self.s1, "pausar", motivo="Receso").status_code, 200)
        with mock.patch("django.utils.timezone.now", return_value=t + datetime.timedelta(minutes=45)):
            self.assertEqual(self._accion(self.s1, "reanudar").status_code, 200)
        with mock.patch("django.utils.timezone.now", return_value=t + datetime.timedelta(minutes=60)):
            self.assertEqual(self._accion(self.s1, "pausar").status_code, 200)
        with mock.patch("django.utils.timezone.now", return_value=t + datetime.timedelta(minutes=70)):
            self.assertEqual(self._accion(self.s1, "cerrar").status_code, 200)  # cerrar estando pausada

        self.s1.refresh_from_db()
        self.assertEqual(self.s1.estado, Sesion.CERRADA)
        self.assertEqual(self.s1.hora_inicio, t)
        self.assertEqual(self.s1.hora_cierre, t + datetime.timedelta(minutes=70))
        pausas = list(self.s1.pausas.all())
        self.assertEqual(len(pausas), 2)
        self.assertEqual(pausas[0].motivo, "Receso")
        self.assertTrue(all(p.fin for p in pausas))
        self.assertEqual(self.s1.tiempo_pausado(), datetime.timedelta(minutes=25))
        self.assertEqual(self.s1.duracion_efectiva(), datetime.timedelta(minutes=45))

    def test_solo_una_sesion_activa(self):
        self._accion(self.s1, "iniciar")
        r = self._accion(self.s2, "iniciar")
        self.assertEqual(r.status_code, 400)
        self.assertIn("Ya hay una sesión activa", r.json()["message"])

    def test_transiciones_invalidas(self):
        self.assertEqual(self._accion(self.s1, "pausar").status_code, 400)
        self.assertEqual(self._accion(self.s1, "cerrar").status_code, 400)
        self.assertEqual(self._accion(self.s1, "otra").status_code, 400)
        self.s1.iniciar(self.user)
        self.s1.cerrar(self.user)
        with self.assertRaises(ValidationError):
            self.s1.iniciar(self.user)  # una sesión cerrada no se reabre

    def test_get_no_permitido(self):
        r = self.client.get(reverse("accion_sesion", args=[self.s1.id, "iniciar"]))
        self.assertEqual(r.status_code, 405)

    def test_votacion_ligada_a_sesion(self):
        url = reverse("cambiar_estado_votacion")
        self.assertEqual(self.client.post(url).status_code, 400)  # sin sesión en curso
        self.s1.iniciar(self.user)
        self.assertEqual(self.client.post(url).status_code, 400)  # sin quórum
        self._dar_quorum(self.s1)
        r = self.client.post(url)                                  # sin actividad seleccionada
        self.assertIn("actividad", r.json()["message"])
        postulacion = Sesion_asamblea.objects.create(codigo="5", descripcion="Votación")
        self.client.post(reverse("cambiar_sesion"), {"sesion_id": postulacion.id})
        self.assertTrue(self.client.post(url).json()["habilita_votacion"])
        self._accion(self.s1, "pausar")
        self.asamblea.refresh_from_db()
        self.assertFalse(self.asamblea.habilita_votacion)  # pausar deshabilita

    def test_actividad_requiere_sesion_en_curso(self):
        act = Sesion_asamblea.objects.create(codigo="4", descripcion="Moción")
        url = reverse("cambiar_sesion")
        self.assertEqual(self.client.post(url, {"sesion_id": act.id}).status_code, 400)
        self.s1.iniciar(self.user)
        r = self.client.post(url, {"sesion_id": act.id})
        self.assertEqual(r.status_code, 400)
        self.assertIn("quórum", r.json()["message"])
        self._dar_quorum(self.s1)
        self.assertEqual(self.client.post(url, {"sesion_id": act.id}).status_code, 200)

    def test_no_finalizar_asamblea_con_sesion_activa(self):
        self.s1.iniciar(self.user)
        url = reverse("cambiar_estado_asamblea")
        self.assertEqual(self.client.post(url, {"estado_id": self.estado_fin.id}).status_code, 400)
        self.s1.cerrar(self.user)
        self.assertEqual(self.client.post(url, {"estado_id": self.estado_fin.id}).status_code, 200)
        self.asamblea.refresh_from_db()
        self.assertTrue(self.asamblea.finalizada)

    # ---------- Tablero ----------
    def test_tablero_en_cada_estado(self):
        url = reverse("tablero_asamblea")
        r = self.client.get(url)
        self.assertContains(r, "Iniciar sesión")
        self.assertContains(r, "Sesión 1: Apertura")
        self.s1.iniciar(self.user)
        r = self.client.get(url)
        self.assertContains(r, "Pausar")
        self.assertContains(r, "Cerrar sesión")
        self.s1.pausar(self.user, "Almuerzo")
        r = self.client.get(url)
        self.assertContains(r, "Reanudar")
        self.assertContains(r, "Almuerzo")
        self.s1.cerrar(self.user)
        r = self.client.get(url)
        self.assertContains(r, "Iniciar sesión")
        self.assertNotContains(r, '<option value="%s"' % reverse("accion_sesion", args=[self.s1.id, "iniciar"]))

    def test_tablero_requiere_login(self):
        self.client.logout()
        r = self.client.get(reverse("tablero_asamblea"))
        self.assertEqual(r.status_code, 302)

    # ---------- Numeración automática ----------
    def test_numeracion_independiente_por_asamblea(self):
        self.assertEqual((self.s1.numero, self.s2.numero), (1, 2))
        otra = self._crear_asamblea(self.presb)
        a = Sesion.objects.create(asamblea=otra, nombre="A")
        b = Sesion.objects.create(asamblea=otra, nombre="B")
        self.assertEqual((a.numero, b.numero), (1, 2))
        self.assertEqual(Sesion.objects.create(asamblea=self.asamblea, nombre="C").numero, 3)

    def test_al_eliminar_se_renumeran_las_siguientes(self):
        Sesion.objects.create(asamblea=self.asamblea, nombre="C")
        Sesion.objects.create(asamblea=self.asamblea, nombre="D")
        self.client.post(reverse("eliminar-sesion", args=[self.s2.id]))
        numeros = list(self.asamblea.sesiones.order_by("numero").values_list("nombre", "numero"))
        self.assertEqual(numeros, [("Apertura", 1), ("C", 2), ("D", 3)])
        self.assertEqual(Sesion.objects.create(asamblea=self.asamblea, nombre="E").numero, 4)

    # ---------- Actividades registradas en la sesión ----------
    def test_actividades_se_registran_en_la_sesion(self):
        mocion = Sesion_asamblea.objects.create(codigo="4", descripcion="Moción")
        votacion = Sesion_asamblea.objects.create(codigo="5", descripcion="Votación")
        url = reverse("cambiar_sesion")
        t = timezone.now()
        self.s1.iniciar(self.user)
        self._dar_quorum(self.s1)
        with mock.patch("django.utils.timezone.now", return_value=t + datetime.timedelta(minutes=5)):
            self.assertEqual(self.client.post(url, {"sesion_id": mocion.id}).status_code, 200)
        # repetir la misma actividad no duplica el registro
        self.assertEqual(self.client.post(url, {"sesion_id": mocion.id}).status_code, 400)
        with mock.patch("django.utils.timezone.now", return_value=t + datetime.timedelta(minutes=20)):
            self.client.post(url, {"sesion_id": votacion.id})
        with mock.patch("django.utils.timezone.now", return_value=t + datetime.timedelta(minutes=40)):
            self._accion(self.s1, "cerrar")

        regs = list(self.s1.actividades.all())
        self.assertEqual([r.actividad for r in regs], [mocion, votacion])
        self.assertEqual(regs[0].fin, t + datetime.timedelta(minutes=20))   # terminó al cambiar
        self.assertEqual(regs[1].fin, t + datetime.timedelta(minutes=40))   # terminó al cerrar la sesión
        self.assertEqual(regs[0].registrada_por, self.user)
        self.asamblea.refresh_from_db()
        self.assertIsNone(self.asamblea.id_sesion)  # la próxima sesión arranca limpia

        # La siguiente sesión tiene su propio registro
        self.s2.iniciar(self.user)
        self._dar_quorum(self.s2)
        self.client.post(url, {"sesion_id": votacion.id})
        self.assertEqual(self.s2.actividades.count(), 1)
        self.assertEqual(self.s1.actividades.count(), 2)

        r = self.client.get(reverse("tablero_asamblea"))
        self.assertContains(r, "Actividad en curso:")
        self.assertEqual(r.context["actividad_en_curso"].actividad.descripcion, "Votación")
        self.assertContains(r, "desde ")
        r = self.client.get(reverse("sesiones", args=[self.asamblea.id]))
        self.assertContains(r, "Moción:")

    def test_votacion_sin_actividad_no_falla(self):
        self.s1.iniciar(self.user)
        self.s1.cerrar(self.user)  # deja id_sesion en None
        self.assertEqual(self.client.get(reverse("votacion")).status_code, 200)


#==================================
#                        MIEMBROS
#==================================
from .models import Asistente, Estado_asistente, Estado_miembro, Miembro, Tipo_asistente, Tipo_miembro


class _EscenarioMiembros(TestCase):
    def setUp(self):
        self.admin = User.objects.create_user("admin_pres", password="x")
        self.presb = crear_presbiterio("Central")
        Usuario_presbiterio.objects.create(presbiterio=self.presb, usuario=self.admin)
        self.activo = Estado_miembro.objects.create(codigo="A", descripcion="Activo")
        self.inactivo = Estado_miembro.objects.create(codigo="I", descripcion="Inactivo")
        self.tipo = Tipo_miembro.objects.create(codigo="MI", descripcion="Ministro")
        self.client.force_login(self.admin)
        s = self.client.session
        s.update({"presbiterio_id": self.presb.id})
        s.save()

    def _crear(self, presb=None, ident="111", user=None, **kw):
        user = user or User.objects.create_user(f"u{ident}")
        return Miembro.objects.create(
            id_usuario=user, organizacion=presb or self.presb, identificacion=ident, celular="3001234567",
            nombre=kw.get("nombre", "Ana"), apellido=kw.get("apellido", "Pérez"),
            id_estado=self.activo, id_tipo=self.tipo,
        )

    def _datos(self, **extra):
        d = {"identificacion": "1020304050", "nombre": "juan", "apellido": "gómez", "celular": "300 123 4567",
             "id_tipo": self.tipo.id, "id_estado": self.activo.id, "observacion": "", "correo": "juan@correo.co",
             "usuario": "jgomez", "password1": "Clave-Segura-2026", "password2": "Clave-Segura-2026"}
        d.update(extra)
        return d



class MiembroCRUDTests(_EscenarioMiembros):
    def test_crear_con_usuario_nuevo(self):
        r = self.client.get(reverse("miembro_create"))
        self.assertEqual(r.context["form"].initial["id_estado"], self.activo.pk)
        self.assertNotIn("organizacion", r.context["form"].fields)
        r = self.client.post(reverse("miembro_create"), self._datos())
        m = Miembro.objects.get(identificacion="1020304050")
        self.assertRedirects(r, reverse("miembro_detail", args=[m.pk]))
        self.assertEqual((m.nombre, m.apellido, m.celular), ("Juan", "Gómez", "3001234567"))
        self.assertEqual(m.organizacion, self.presb)
        self.assertEqual(m.id_usuario.username, "jgomez")
        self.assertTrue(m.id_usuario.check_password("Clave-Segura-2026"))

    def test_crear_vinculando_usuario_existente(self):
        u = User.objects.create_user("existente")
        r = self.client.post(reverse("miembro_create"), self._datos(usuario="existente", password1="", password2=""))
        self.assertEqual(r.status_code, 302)
        self.assertEqual(Miembro.objects.get(identificacion="1020304050").id_usuario, u)

    def test_validaciones(self):
        self._crear(ident="1020304050", user=User.objects.create_user("ocupado"))
        r = self.client.post(reverse("miembro_create"), self._datos(
            celular="12ab", password2="otra", identificacion="1020304050"))
        errores = r.context["form"].errors
        self.assertIn("identificacion", errores)
        self.assertIn("celular", errores)
        self.assertIn("password2", errores)
        # usuario ya vinculado a otro miembro de la organización
        r = self.client.post(reverse("miembro_create"), self._datos(identificacion="999", usuario="ocupado", password1="", password2=""))
        self.assertIn("usuario", r.context["form"].errors)
        # usuario nuevo sin contraseña
        r = self.client.post(reverse("miembro_create"), self._datos(identificacion="999", password1="", password2=""))
        self.assertIn("password1", r.context["form"].errors)
        self.assertFalse(User.objects.filter(username="jgomez").exists())

    def test_misma_identificacion_en_otro_presbiterio_es_valida(self):
        self._crear(presb=crear_presbiterio("Otro"), ident="1020304050")
        r = self.client.post(reverse("miembro_create"), self._datos())
        self.assertEqual(r.status_code, 302)

    def test_listado_busqueda_filtros_y_aislamiento(self):
        self._crear(ident="1", nombre="Ana", apellido="Pérez")
        m2 = self._crear(ident="2", nombre="Luis", apellido="Rojas")
        m2.id_estado = self.inactivo
        m2.save()
        self._crear(presb=crear_presbiterio("Otro"), ident="3", nombre="Ajeno", apellido="X")
        r = self.client.get(reverse("miembro_list"))
        self.assertEqual(r.context["total"], 2)
        self.assertNotContains(r, "Ajeno")
        r = self.client.get(reverse("miembro_list"), {"q": "roj"})
        self.assertEqual([m.nombre for m in r.context["miembros"]], ["Luis"])
        r = self.client.get(reverse("miembro_list"), {"estado": self.activo.id})
        self.assertEqual([m.nombre for m in r.context["miembros"]], ["Ana"])

    def test_paginacion_conserva_filtros(self):
        for i in range(30):
            self._crear(ident=str(100 + i))
        r = self.client.get(reverse("miembro_list"), {"q": "ana"})
        self.assertEqual(len(r.context["miembros"]), 25)          # registros por página por defecto
        self.assertContains(r, 'href="?q=ana&amp;page=2"')
        self.assertContains(r, "1–25 de 30")
        # El superusuario lo cambia en Configuración
        ConfiPresbiterio.objects.create(presbiterio=self.presb, fecha_reporte=datetime.date(2026, 3, 31), registros_por_pagina=10)
        s = self.client.session; s.pop("registros_por_pagina", None); s.save()
        r = self.client.get(reverse("miembro_list"), {"q": "ana", "page": 3})
        self.assertEqual(len(r.context["miembros"]), 10)
        self.assertContains(r, "21–30 de 30")

    def test_editar_conserva_usuario(self):
        m = self._crear()
        r = self.client.get(reverse("miembro_update", args=[m.pk]))
        self.assertEqual(r.context["form"]["usuario"].value(), m.id_usuario.username)
        d = self._datos(identificacion=m.identificacion, usuario=m.id_usuario.username,
                        password1="", password2="", nombre="ana maría")
        r = self.client.post(reverse("miembro_update", args=[m.pk]), d)
        self.assertEqual(r.status_code, 302)
        m.refresh_from_db()
        self.assertEqual(m.nombre, "Ana María")

    def test_no_accede_a_miembro_de_otro_presbiterio(self):
        ajeno = self._crear(presb=crear_presbiterio("Otro"))
        for nombre in ("miembro_detail", "miembro_update", "miembro_delete"):
            self.assertEqual(self.client.get(reverse(nombre, args=[ajeno.pk])).status_code, 404)

    def test_eliminar(self):
        m = self._crear()
        r = self.client.get(reverse("miembro_delete", args=[m.pk]))
        self.assertContains(r, "Va a eliminar")
        self.client.post(reverse("miembro_delete", args=[m.pk]))
        self.assertFalse(Miembro.objects.filter(pk=m.pk).exists())
        self.assertTrue(User.objects.filter(username="u111").exists())  # la cuenta se conserva

    def test_no_elimina_miembro_con_registros(self):
        m = self._crear()
        Asistente.objects.create(id_miembro=m, id_estado=Estado_asistente.objects.create(codigo="1", descripcion="Activo"),
                                 id_tipo=Tipo_asistente.objects.get(descripcion="Presencial"))
        r = self.client.get(reverse("miembro_delete", args=[m.pk]))
        self.assertContains(r, "1 asistencias a asambleas")
        self.assertNotContains(r, 'id="eliminar"')   # sin botón de eliminar
        self.client.post(reverse("miembro_delete", args=[m.pk]))
        self.assertTrue(Miembro.objects.filter(pk=m.pk).exists())
        r = self.client.get(reverse("miembro_detail", args=[m.pk]))
        self.assertContains(r, "Sin cargos registrados")

    def test_superusuario_elige_organizacion(self):
        su = User.objects.create_superuser("root", password="x")
        self.client.force_login(su)
        r = self.client.get(reverse("miembro_create"))      # sin organización elegida: va al selector
        self.assertTrue(r.url.startswith(reverse("seleccionar_organizacion")))
        self.client.post(reverse("seleccionar_organizacion"), {"organizacion": self.presb.id})
        r = self.client.get(reverse("miembro_create"))
        self.assertNotIn("organizacion", r.context["form"].fields)   # la toma de la sesión
        r = self.client.post(reverse("miembro_create"), self._datos())
        self.assertEqual(r.status_code, 302)
        self.assertEqual(Miembro.objects.get(identificacion="1020304050").organizacion, self.presb)

    def test_usuario_sin_presbiterio_no_ve_miembros(self):
        self._crear()
        self.client.force_login(User.objects.create_user("suelto"))
        # Sin vínculo activo con ninguna organización: se cierra su sesión
        r = self.client.get(reverse("miembro_list"))
        self.assertRedirects(r, reverse("login_presbiterio") + "?motivo=inactivo", fetch_redirect_response=False)
        self.assertEqual(self.client.get(reverse("miembro_create")).status_code, 302)


#==================================
#                        ASISTENTES
#==================================
import json as _json

from .models import (Mocion, Opcion_votacion_mocion, Tipo_mocion, Tipo_presenta_mocion, Estado_mocion,
                     Votacion_mocion)


class EscenarioAsistentes(TestCase):
    """Datos comunes: presbiterio, catálogos y miembros (sin pruebas propias)."""
    def setUp(self):
        self.user = User.objects.create_user("secre", password="x")
        self.presb = crear_presbiterio("Central")
        Usuario_presbiterio.objects.create(presbiterio=self.presb, usuario=self.user)
        self.abierta = Estado_asamblea.objects.create(codigo="1", descripcion="Abierta")
        self.cerrada = Estado_asamblea.objects.create(codigo="3", descripcion="Cerrada")
        self.mod = {d: Modalidad_asamblea.objects.create(codigo=str(i), descripcion=d)
                    for i, d in enumerate(["Presencial", "Virtual", "Mixta"], 1)}
        # Los crea la migración 0002_tipo_asistente
        self.pres = Tipo_asistente.objects.get(descripcion="Presencial")
        self.virt = Tipo_asistente.objects.get(descripcion="Virtual")
        self.est_activo = Estado_asistente.objects.create(codigo="1", descripcion="Activo")
        self.est_inactivo = Estado_asistente.objects.create(codigo="2", descripcion="Inactivo")
        self.m_activo = Estado_miembro.objects.create(codigo="A", descripcion="Activo")
        self.m_inactivo = Estado_miembro.objects.create(codigo="I", descripcion="Inactivo")
        self.ministro = Tipo_miembro.objects.create(codigo="MI", descripcion="Ministro")
        self.anciano = Tipo_miembro.objects.create(codigo="AN", descripcion="Anciano")
        self.ana = self._miembro("Ana", "Pérez", self.ministro)
        self.luis = self._miembro("Luis", "Rojas", self.anciano)
        self.inactivo = self._miembro("Zoe", "Inactiva", self.anciano, estado=self.m_inactivo)
        self.ajeno = self._miembro("Ajeno", "Otro", self.anciano, presb=crear_presbiterio("Otro"))
        self.client.force_login(self.user)
        s = self.client.session
        s.update({"presbiterio_id": self.presb.id})
        s.save()

    def _miembro(self, nombre, apellido, tipo, estado=None, presb=None):
        return Miembro.objects.create(
            id_usuario=User.objects.create_user(f"{nombre}{apellido}"), organizacion=presb or self.presb,
            identificacion=nombre[:3].upper() + "1", celular="3000000000", nombre=nombre, apellido=apellido,
            id_estado=estado or self.m_activo, id_tipo=tipo)

    def _asamblea(self, modalidad="Presencial", estado=None, presb=None):
        return Asamblea.objects.create(
            id_usuario=self.user, organizacion=presb or self.presb, numero=1, titulo=f"Asamblea {modalidad}",
            fecha_inicio=datetime.date(2026, 12, 1), fecha_fin=datetime.date(2026, 12, 2),
            hora_inicio=datetime.time(8), hora_fin=datetime.time(18),
            id_estado=estado or self.abierta, id_modalidad=self.mod[modalidad])

    def _post(self, nombre, args, datos=None):
        return self.client.post(reverse(nombre, args=args), _json.dumps(datos or {}), content_type="application/json")


class AsistentesModuloTests(EscenarioAsistentes):
    def test_pagina_y_disponibles(self):
        a = self._asamblea()
        r = self.client.get(reverse("asistentes", args=[a.id]))
        self.assertEqual(r.status_code, 200)
        nombres = [m["nombre"] for m in r.context["datos"]["disponibles"]]
        self.assertEqual(nombres, ["Ana", "Luis"])   # sin inactivos ni de otro presbiterio
        self.assertContains(r, "Marcar todos los visibles")
        self.assertContains(r, 'id="asis-datos"')

    def test_sin_asamblea_abre_la_activa(self):
        a = self._asamblea()
        self.assertRedirects(self.client.get(reverse("asistentes_inicio")), reverse("asistentes", args=[a.id]))

    def test_presencial_fuerza_tipo(self):
        a = self._asamblea("Presencial")
        r = self._post("asistentes_agregar", [a.id], {"miembros": [self.ana.id, self.luis.id]})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(len(r.json()["asistentes"]), 2)
        self.assertEqual(r.json()["disponibles"], [])
        asis = Asistente.objects.filter(id_asamblea=a)
        self.assertTrue(all(x.id_tipo == self.pres and x.id_estado == self.est_activo for x in asis))
        # no se puede cambiar a virtual
        r = self._post("asistentes_actualizar", [a.id, asis[0].id], {"id_tipo": self.virt.id})
        self.assertEqual(r.status_code, 400)
        # el estado sí
        r = self._post("asistentes_actualizar", [a.id, asis[0].id], {"id_estado": self.est_inactivo.id})
        self.assertEqual(r.json()["asistente"]["estado"], "Inactivo")

    def test_virtual_fuerza_tipo(self):
        a = self._asamblea("Virtual")
        self._post("asistentes_agregar", [a.id], {"miembros": [self.ana.id]})
        self.assertEqual(Asistente.objects.get(id_asamblea=a).id_tipo, self.virt)

    def test_mixta_permite_elegir_tipo(self):
        a = self._asamblea("Mixta")
        r = self.client.get(reverse("asistentes", args=[a.id]))
        self.assertContains(r, "Asamblea mixta")
        self._post("asistentes_agregar", [a.id], {"miembros": [self.ana.id]})
        asis = Asistente.objects.get(id_asamblea=a)
        self.assertEqual(asis.id_tipo, self.pres)    # por defecto presencial
        r = self._post("asistentes_actualizar", [a.id, asis.id], {"id_tipo": self.virt.id})
        self.assertEqual(r.status_code, 200)
        asis.refresh_from_db()
        self.assertEqual(asis.id_tipo, self.virt)

    def test_no_agrega_duplicados_ni_ajenos(self):
        a = self._asamblea()
        self._post("asistentes_agregar", [a.id], {"miembros": [self.ana.id]})
        r = self._post("asistentes_agregar", [a.id], {"miembros": [self.ana.id, self.luis.id]})
        self.assertEqual(r.json()["message"], "1 asistente agregado.")
        self.assertEqual(Asistente.objects.filter(id_asamblea=a).count(), 2)
        r = self._post("asistentes_agregar", [a.id], {"miembros": [self.ajeno.id]})
        self.assertEqual(r.status_code, 400)
        r = self._post("asistentes_agregar", [a.id], {"miembros": [self.inactivo.id]})
        self.assertEqual(r.status_code, 400)
        self.assertEqual(self._post("asistentes_agregar", [a.id], {"miembros": []}).status_code, 400)

    def test_quitar(self):
        a = self._asamblea()
        self._post("asistentes_agregar", [a.id], {"miembros": [self.ana.id]})
        asis = Asistente.objects.get(id_asamblea=a)
        r = self._post("asistentes_quitar", [a.id, asis.id])
        self.assertEqual(r.status_code, 200)
        self.assertEqual([m["nombre"] for m in r.json()["disponibles"]], ["Ana", "Luis"])

    def test_no_quita_asistente_con_votos(self):
        a = self._asamblea()
        self._post("asistentes_agregar", [a.id], {"miembros": [self.ana.id]})
        asis = Asistente.objects.get(id_asamblea=a)
        mocion = Mocion.objects.create(
            id_asamblea=a, titulo="M1",
            id_tipo_presenta=Tipo_presenta_mocion.objects.create(codigo="1", descripcion="Órgano"),
            id_estado=Estado_mocion.objects.create(codigo="1", descripcion="Abierta"),
            id_tipo=Tipo_mocion.objects.create(codigo="1", descripcion="Simple", umbral_aprobacion=50))
        Votacion_mocion.objects.create(id_asamblea=a, id_mocion=mocion, id_asistente=asis,
                                       id_opcion=Opcion_votacion_mocion.objects.create(codigo="1", descripcion="A favor"))
        r = self._post("asistentes_quitar", [a.id, asis.id])
        self.assertEqual(r.status_code, 400)
        self.assertIn("1 votos en mociones", r.json()["message"])
        self.assertTrue(Asistente.objects.filter(pk=asis.pk).exists())

    def test_asamblea_cerrada_solo_consulta(self):
        a = self._asamblea()
        self._post("asistentes_agregar", [a.id], {"miembros": [self.ana.id]})
        asis = Asistente.objects.get(id_asamblea=a)
        a.id_estado = self.cerrada
        a.save()
        r = self.client.get(reverse("asistentes", args=[a.id]))
        self.assertContains(r, "solo se pueden consultar")
        self.assertTrue(r.context["asamblea_fuera_del_selector"])        # no aparece en el selector...
        self.assertNotIn(a, list(r.context["asambleas"]))
        self.assertContains(r, f'value="{reverse("asistentes", args=[a.id])}" selected')   # ...pero queda seleccionada
        self.assertNotContains(r, "Miembros disponibles")
        self.assertEqual(self._post("asistentes_agregar", [a.id], {"miembros": [self.luis.id]}).status_code, 400)
        self.assertEqual(self._post("asistentes_actualizar", [a.id, asis.id], {"id_estado": self.est_inactivo.id}).status_code, 400)
        self.assertEqual(self._post("asistentes_quitar", [a.id, asis.id]).status_code, 400)
        # una asamblea finalizada también queda en solo consulta
        a.id_estado, a.finalizada = self.abierta, True
        a.save()
        self.assertEqual(self._post("asistentes_agregar", [a.id], {"miembros": [self.luis.id]}).status_code, 400)

    def test_aislamiento_entre_presbiterios(self):
        ajena = self._asamblea(presb=self.ajeno.organizacion)
        self.assertEqual(self.client.get(reverse("asistentes", args=[ajena.id])).status_code, 404)
        self.assertEqual(self._post("asistentes_agregar", [ajena.id], {"miembros": [self.ajeno.id]}).status_code, 404)

    def test_catalogo_incompleto_muestra_aviso(self):
        self.virt.delete()
        a = self._asamblea("Virtual")
        r = self.client.get(reverse("asistentes", args=[a.id]))
        self.assertContains(r, "Falta el tipo de asistente")

    def test_crear_asistente_antiguo_redirige(self):
        a = self._asamblea()
        self.assertRedirects(self.client.get(reverse("crear-asistente", args=[a.id])), reverse("asistentes", args=[a.id]))

    def test_get_no_permitido(self):
        a = self._asamblea()
        self.assertEqual(self.client.get(reverse("asistentes_agregar", args=[a.id])).status_code, 405)


#==================================
#                        QUÓRUM
#==================================
class QuorumTests(EscenarioAsistentes):
    """Reutiliza el escenario de asistentes (presbiterio, catálogos, miembros)."""

    def setUp(self):
        super().setUp()
        self.asamblea = self._asamblea("Presencial")
        extras = [self._miembro(f"Extra{i}", "Apellido", self.anciano) for i in range(3)]
        ids = [self.ana.id, self.luis.id] + [m.id for m in extras]
        self._post("asistentes_agregar", [self.asamblea.id], {"miembros": ids})
        # uno de los 5 queda inactivo: el quórum se calcula sobre 4 activos
        inactivo = Asistente.objects.get(id_asamblea=self.asamblea, id_miembro=extras[2])
        inactivo.id_estado = self.est_inactivo
        inactivo.save()
        self.activos = list(Asistente.objects.filter(id_asamblea=self.asamblea, id_estado=self.est_activo).order_by("id"))
        self.sesion = Sesion.objects.create(asamblea=self.asamblea, nombre="Apertura")
        self.sesion.iniciar(self.user)
        self.url = reverse("quorum_sesion", args=[self.sesion.id])

    def _verificar(self, asistentes):
        return self.client.post(self.url, _json.dumps({"asistentes": [a.id for a in asistentes]}),
                                content_type="application/json")

    def test_lista_solo_asistentes_activos(self):
        r = self.client.get(self.url).json()
        self.assertEqual(r["total"], 4)
        self.assertEqual(r["requeridos"], 3)      # más de la mitad de 4
        self.assertEqual(len(r["asistentes"]), 4)

    def test_requeridos(self):
        from . import asistencia
        self.assertEqual([asistencia.requeridos_quorum(n) for n in (1, 2, 3, 4, 5, 10, 11)], [1, 2, 2, 3, 3, 6, 6])

    def test_quorum_aprobado_y_asistentes_asociados(self):
        r = self._verificar(self.activos[:3])
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.json()["quorum"]["aprobado"])
        v = self.sesion.ultima_verificacion_quorum
        self.assertEqual(set(v.asistentes.all()), set(self.activos[:3]))
        self.assertEqual((v.presentes, v.total_activos, v.requeridos), (3, 4, 3))
        self.assertTrue(self.sesion.quorum_aprobado)

    def test_sin_quorum_bloquea_actividades_y_votacion(self):
        r = self._verificar(self.activos[:2])
        self.assertFalse(r.json()["quorum"]["aprobado"])
        self.assertIn("No hay quórum", r.json()["message"])
        act = Sesion_asamblea.objects.create(codigo="4", descripcion="Moción")
        self.assertEqual(self.client.post(reverse("cambiar_sesion"), {"sesion_id": act.id}).status_code, 400)
        self.assertEqual(self.client.post(reverse("cambiar_estado_votacion")).status_code, 400)

    def test_verificacion_registra_exactamente_los_marcados(self):
        self._verificar(self.activos[:3])                     # 3 de 4: hay quórum
        r = self.client.get(self.url).json()
        self.assertEqual(r["asociados"], 3)
        self.assertEqual({a["id"] for a in r["asistentes"] if a["asociado"]}, {a.id for a in self.activos[:3]})
        self.assertTrue(all(a["desde"] for a in r["asistentes"] if a["asociado"]))
        self.assertTrue(r["ultima"]["aprobado"])
        # retirar a uno (se desmarca): queda sin quórum y fuera de la sesión
        r = self._verificar(self.activos[:2])
        self.assertFalse(r.json()["quorum"]["aprobado"])
        self.assertEqual(set(self.sesion.ultima_verificacion_quorum.asistentes.all()), set(self.activos[:2]))
        self.assertFalse(self.sesion.quorum_aprobado)
        r = self.client.get(self.url).json()
        self.assertEqual(r["asociados"], 2)
        self.assertFalse(next(a for a in r["asistentes"] if a["id"] == self.activos[2].id)["asociado"])

    def test_reasociado_cuenta_desde_nueva_asociacion(self):
        from . import asistencia
        t = timezone.now()
        for minutos, lista in ((0, self.activos[:3]), (10, self.activos[:2]), (20, self.activos[:3])):
            with mock.patch("django.utils.timezone.now", return_value=t + datetime.timedelta(minutes=minutos)):
                self._verificar(lista)
        desde = asistencia.asociados_sesion(self.sesion)
        self.assertEqual(desde[self.activos[0].id], t)                                   # nunca salió
        self.assertEqual(desde[self.activos[2].id], t + datetime.timedelta(minutes=20))  # volvió a entrar

    def test_reverificar_sin_quorum_deshabilita_votacion(self):
        self._verificar(self.activos)
        actividad = Sesion_asamblea.objects.create(codigo="5", descripcion="Votación")
        self.client.post(reverse("cambiar_sesion"), {"sesion_id": actividad.id})
        self.assertTrue(self.client.post(reverse("cambiar_estado_votacion")).json()["habilita_votacion"])
        self._verificar(self.activos[:1])
        self.asamblea.refresh_from_db()
        self.assertFalse(self.asamblea.habilita_votacion)

    def test_sin_quorum_inicial_deshabilita_votacion(self):
        self.asamblea.habilita_votacion = True
        self.asamblea.save()
        self._verificar(self.activos[:1])
        self.asamblea.refresh_from_db()
        self.assertFalse(self.asamblea.habilita_votacion)

    def test_asociados_son_por_sesion(self):
        self._verificar(self.activos)
        self.sesion.cerrar(self.user)
        otra = Sesion.objects.create(asamblea=self.asamblea, nombre="Segunda")
        otra.iniciar(self.user)
        r = self.client.get(reverse("quorum_sesion", args=[otra.id])).json()
        self.assertEqual(r["asociados"], 0)
        self.assertIsNone(r["ultima"])

    def test_tablero_tiene_boton_ver_quorum(self):
        r = self.client.get(reverse("tablero_asamblea"))
        self.assertContains(r, 'id="ver-quorum"')
        self.assertContains(r, 'id="dialogo-ver-quorum"')

    def test_rechaza_asistentes_inactivos_o_ajenos(self):
        inactivo = Asistente.objects.get(id_asamblea=self.asamblea, id_estado=self.est_inactivo)
        self.assertEqual(self._verificar([inactivo]).status_code, 400)

    def test_requiere_sesion_activa(self):
        self.sesion.cerrar(self.user)
        self.assertEqual(self._verificar(self.activos).status_code, 400)

    def test_tablero_muestra_estado_del_quorum(self):
        url = reverse("tablero_asamblea")
        r = self.client.get(url)
        self.assertContains(r, "Pendiente de verificación")
        self.assertContains(r, 'id="verificar-quorum"')
        self._verificar(self.activos[:2])
        self.assertContains(self.client.get(url), "No hay quórum")
        self._verificar(self.activos)
        r = self.client.get(url)
        self.assertContains(r, "Hay quórum")
        self.assertContains(r, "4 de 4 asistentes activos presentes")

    def test_otro_presbiterio_no_accede(self):
        otro = User.objects.create_user("otro")
        presb = crear_presbiterio("Ajeno")
        Usuario_presbiterio.objects.create(presbiterio=presb, usuario=otro)
        self.client.force_login(otro)
        s = self.client.session
        s.update({"presbiterio_id": presb.id})
        s.save()
        self.assertEqual(self.client.get(self.url).status_code, 404)


#==================================
#                        ÓRGANOS
#==================================
from .models import (Acta, Cargo_organo, Estado_miembro_organo, Estado_organo, Miembro_organo, Organo,
                     OrganoCargo, Tipo_organo)


class OrganosTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("secre", password="x")
        self.presb = crear_presbiterio("Central")
        Usuario_presbiterio.objects.create(presbiterio=self.presb, usuario=self.user)
        self.tipo = Tipo_organo.objects.create(organizacion=self.presb, codigo="CO", descripcion="Comisión")
        self.tipo_ajeno = Tipo_organo.objects.create(organizacion=crear_presbiterio("Otro"), codigo="CO", descripcion="Comisión ajena")
        self.activo = Estado_organo.objects.create(codigo="AC", descripcion="Activo")
        self.cargo = Cargo_organo.objects.create(codigo="PR", descripcion="Presidente")
        self.vocal = Cargo_organo.objects.create(codigo="VO", descripcion="Vocal")
        self.est_mo = Estado_miembro_organo.objects.create(codigo="1", descripcion="Activo")
        em = Estado_miembro.objects.create(codigo="A", descripcion="Activo")
        ministro = Tipo_miembro.objects.create(codigo="MI", descripcion="Ministro")
        anciano = Tipo_miembro.objects.create(codigo="AN", descripcion="Anciano")
        self.miembros = [
            Miembro.objects.create(id_usuario=User.objects.create_user(f"u{i}"), organizacion=self.presb,
                                   identificacion=str(100 + i), celular="3000000000", nombre=f"Nombre{i}",
                                   apellido=f"Apellido{i}", id_estado=em, id_tipo=ministro if i < 2 else anciano)
            for i in range(4)]
        self.ajeno = Miembro.objects.create(id_usuario=User.objects.create_user("ajeno"), organizacion=self.tipo_ajeno.organizacion,
                                            identificacion="999", celular="3000000000", nombre="Ajeno", apellido="X",
                                            id_estado=em, id_tipo=anciano)
        self.organo = Organo.objects.create(organizacion=self.presb, codigo="CE", descripcion="Comisión de educación",
                                            id_tipo=self.tipo, id_estado=self.activo, cantidad_miembros=3, cantidad_ministro=1)
        self.client.force_login(self.user)
        s = self.client.session
        s.update({"presbiterio_id": self.presb.id})
        s.save()

    def _datos_organo(self, **extra):
        d = {"codigo": "cf", "descripcion": "Comisión de finanzas", "id_tipo": self.tipo.id, "id_estado": self.activo.id,
             "funcion": "", "cantidad_miembros": "5", "cantidad_ministro": "2", "presenta_mocion": "on",
             # bloque de cargos requeridos (formset) vacío
             "cargos-TOTAL_FORMS": "0", "cargos-INITIAL_FORMS": "0", "cargos-MIN_NUM_FORMS": "0", "cargos-MAX_NUM_FORMS": "1000"}
        d.update(extra)
        return d

    def _guardar(self, organo=None, **datos):
        cuerpo = {"id_cargo": self.vocal.id, "id_estado": self.est_mo.id, "fecha_inicio": "2026-01-01",
                  "fecha_fin": "", "observacion": ""}
        cuerpo.update(datos)
        return self.client.post(reverse("miembro_organo_guardar", args=[(organo or self.organo).id]),
                                _json.dumps(cuerpo), content_type="application/json")

    # ---------- CRUD de órganos ----------
    def test_crear_organo(self):
        r = self.client.get(reverse("gestion_organo_create"))
        self.assertEqual(r.context["form"].initial["id_estado"], self.activo.pk)
        self.assertEqual(list(r.context["form"].fields["id_tipo"].queryset), [self.tipo])
        r = self.client.post(reverse("gestion_organo_create"), self._datos_organo())
        self.assertRedirects(r, reverse("gestion_organo_list"))
        o = Organo.objects.get(codigo="CF")
        self.assertEqual((o.organizacion, o.presenta_mocion, o.elegible_asamblea, o.estado_postulacion), (self.presb, True, False, 0))

    def test_validaciones_organo(self):
        r = self.client.post(reverse("gestion_organo_create"), self._datos_organo(
            codigo="ce", cantidad_ministro="9", id_tipo=self.tipo_ajeno.id))
        errores = r.context["form"].errors
        self.assertIn("codigo", errores)
        self.assertIn("cantidad_ministro", errores)
        self.assertIn("id_tipo", errores)
        # cantidades opcionales
        r = self.client.post(reverse("gestion_organo_create"), self._datos_organo(cantidad_miembros="", cantidad_ministro=""))
        self.assertEqual(r.status_code, 302)

    def test_no_reducir_capacidad_por_debajo_de_vigentes(self):
        self.organo.cantidad_ministro = None     # dos de estos miembros son ministros
        self.organo.save()
        for m in self.miembros[:3]:
            self._guardar(id_miembro=m.id)
        r = self.client.post(reverse("gestion_organo_update", args=[self.organo.id]),
                             self._datos_organo(codigo="CE", cantidad_miembros="2", cantidad_ministro="1"))
        self.assertIn("cantidad_miembros", r.context["form"].errors)

    def test_listado_y_aislamiento(self):
        Organo.objects.create(organizacion=self.tipo_ajeno.organizacion, codigo="ZZ", descripcion="Ajeno", id_tipo=self.tipo_ajeno)
        self._guardar(id_miembro=self.miembros[0].id)
        r = self.client.get(reverse("gestion_organo_list"))
        self.assertEqual([o.descripcion for o in r.context["organos"]], ["Comisión de educación"])
        self.assertEqual(r.context["organos"][0].vigentes, 1)
        self.assertContains(r, "1 / 3")
        ajeno = Organo.objects.get(codigo="ZZ")
        for nombre in ("gestion_organo_update", "gestion_organo_delete", "miembros_organo"):
            kw = {"organo_id": ajeno.id} if nombre == "miembros_organo" else {"pk": ajeno.id}
            self.assertEqual(self.client.get(reverse(nombre, kwargs=kw)).status_code, 404)

    def test_eliminar_organo(self):
        vacio = Organo.objects.create(organizacion=self.presb, codigo="VA", descripcion="Vacío", id_tipo=self.tipo)
        self.client.post(reverse("gestion_organo_delete", args=[vacio.id]))
        self.assertFalse(Organo.objects.filter(pk=vacio.pk).exists())
        # con miembros: bloqueado
        self._guardar(id_miembro=self.miembros[0].id)
        r = self.client.get(reverse("gestion_organo_delete", args=[self.organo.id]))
        self.assertContains(r, "1 miembros registrados")
        self.client.post(reverse("gestion_organo_delete", args=[self.organo.id]))
        self.assertTrue(Organo.objects.filter(pk=self.organo.pk).exists())

    # ---------- Miembros del órgano ----------
    def test_pagina_y_selector(self):
        self.assertRedirects(self.client.get(reverse("miembros_organo_inicio")), reverse("miembros_organo", args=[self.organo.id]))
        r = self.client.get(reverse("miembros_organo", args=[self.organo.id]))
        self.assertEqual(len(r.context["miembros_opciones"]), 4)   # sin el miembro de otro presbiterio
        self.assertContains(r, 'id="org-datos"')

    def test_agregar_editar_finalizar_eliminar(self):
        r = self._guardar(id_miembro=self.miembros[0].id, id_cargo=self.cargo.id)
        self.assertEqual(r.status_code, 200)
        j = r.json()
        r = j["resumen"]
        self.assertEqual((r["vigentes"], r["capacidad"], r["ministros"], r["cantidad_ministro"]), (1, 3, 1, 1))
        mo_id = j["miembros"][0]["id"]
        self.assertEqual(j["miembros"][0]["cargo"], "Presidente")
        # editar
        r = self._guardar(id=mo_id, id_miembro=self.miembros[0].id, id_cargo=self.vocal.id, observacion="Reelegido")
        self.assertEqual(r.json()["miembros"][0]["cargo"], "Vocal")
        # finalizar: queda en historial
        r = self.client.post(reverse("miembro_organo_finalizar", args=[self.organo.id, mo_id]))
        self.assertEqual(r.json()["resumen"]["vigentes"], 0)
        self.assertFalse(r.json()["miembros"][0]["vigente"])
        self.assertEqual(self.client.post(reverse("miembro_organo_finalizar", args=[self.organo.id, mo_id])).status_code, 400)
        # eliminar
        r = self.client.post(reverse("miembro_organo_eliminar", args=[self.organo.id, mo_id]))
        self.assertEqual(r.json()["miembros"], [])

    def test_validaciones_miembro(self):
        r = self._guardar(id_miembro=self.ajeno.id)
        self.assertIn("id_miembro", r.json()["errores"])
        r = self._guardar(id_miembro=self.miembros[0].id, fecha_inicio="2026-05-01", fecha_fin="2026-01-01")
        self.assertIn("fecha_fin", r.json()["errores"])
        r = self._guardar(id_miembro=self.miembros[0].id, id_cargo="")
        self.assertIn("id_cargo", r.json()["errores"])
        # duplicado vigente
        self._guardar(id_miembro=self.miembros[0].id)
        r = self._guardar(id_miembro=self.miembros[0].id)
        self.assertIn("id_miembro", r.json()["errores"])
        # pero puede volver si el período anterior terminó
        mo = Miembro_organo.objects.get(id_organo=self.organo)
        mo.fecha_fin = datetime.date(2026, 2, 1)
        mo.save()
        self.assertEqual(self._guardar(id_miembro=self.miembros[0].id, fecha_inicio="2026-03-01").status_code, 200)

    def test_capacidad(self):
        self.organo.cantidad_ministro = None     # aquí solo se prueba el total de miembros
        self.organo.save()
        for m in self.miembros[:3]:
            self.assertEqual(self._guardar(id_miembro=m.id).status_code, 200)
        r = self._guardar(id_miembro=self.miembros[3].id)
        self.assertEqual(r.status_code, 400)
        self.assertIn("__all__", r.json()["errores"])
        # un período ya terminado no ocupa cupo
        r = self._guardar(id_miembro=self.miembros[3].id, fecha_inicio="2020-01-01", fecha_fin="2021-01-01")
        self.assertEqual(r.status_code, 200)
        # editar a un vigente no cuenta como nuevo cupo
        mo = Miembro_organo.objects.filter(id_organo=self.organo, fecha_fin__isnull=True).first()
        r = self._guardar(id=mo.id, id_miembro=mo.id_miembro_id, observacion="ok")
        self.assertEqual(r.status_code, 200)

    def test_no_modifica_registro_de_otro_organo(self):
        otro = Organo.objects.create(organizacion=self.presb, codigo="OT", descripcion="Otro", id_tipo=self.tipo)
        self._guardar(organo=otro, id_miembro=self.miembros[0].id)
        mo = Miembro_organo.objects.get(id_organo=otro)
        r = self._guardar(id=mo.id, id_miembro=self.miembros[0].id)   # vía el órgano equivocado
        self.assertEqual(r.status_code, 404)
        self.assertEqual(self.client.post(reverse("miembro_organo_eliminar", args=[self.organo.id, mo.id])).status_code, 404)


#==================================
#            ASAMBLEAS → SESIONES → ASISTENTES
#==================================
class SesionesYAsistentesTests(EscenarioAsistentes):
    def setUp(self):
        super().setUp()
        self.asamblea = self._asamblea("Presencial")
        self.delegado = Tipo_miembro.objects.create(codigo="DE", descripcion="Delegado")
        self.delegada = self._miembro("Dora", "Delgado", self.delegado)
        self._post("asistentes_agregar", [self.asamblea.id],
                   {"miembros": [self.ana.id, self.luis.id, self.delegada.id]})
        self.asis = {a.id_miembro.nombre: a for a in Asistente.objects.filter(id_asamblea=self.asamblea)}
        self.s1 = Sesion.objects.create(asamblea=self.asamblea, nombre="Apertura")
        self.s2 = Sesion.objects.create(asamblea=self.asamblea, nombre="Clausura")
        self.s1.iniciar(self.user)
        self.client.post(reverse("quorum_sesion", args=[self.s1.id]),
                         _json.dumps({"asistentes": [a.id for a in self.asis.values()]}), content_type="application/json")

    def test_listado_de_asambleas_muestra_cantidad_de_sesiones(self):
        otra = self._asamblea("Virtual")
        r = self.client.get(reverse("asambleas"))
        cantidades = {a.id: a.num_sesiones for a in r.context["asambleas"]}
        self.assertEqual(cantidades, {self.asamblea.id: 2, otra.id: 0})
        self.assertContains(r, "2 sesiones")
        self.assertContains(r, "0 sesiones")
        self.assertContains(r, reverse("sesiones", args=[self.asamblea.id]))

    def test_busqueda_por_fecha_no_falla(self):
        r = self.client.get(reverse("asambleas"), {"fecha-buscar": "2026-12"})
        self.assertEqual(r.status_code, 200)

    def test_sesiones_muestran_cantidad_de_asistentes(self):
        r = self.client.get(reverse("sesiones", args=[self.asamblea.id]))
        cantidades = {s.nombre: s.num_asistentes for s in r.context["sesiones"]}
        self.assertEqual(cantidades, {"Apertura": 3, "Clausura": 0})
        self.assertContains(r, reverse("asistentes_sesion", args=[self.s1.id]))

    def test_cantidad_usa_la_ultima_verificacion(self):
        self.client.post(reverse("quorum_sesion", args=[self.s1.id]),
                         _json.dumps({"asistentes": [self.asis["Ana"].id]}), content_type="application/json")
        r = self.client.get(reverse("sesiones", args=[self.asamblea.id]))
        self.assertEqual({s.nombre: s.num_asistentes for s in r.context["sesiones"]}["Apertura"], 1)

    def test_asistentes_de_la_sesion_agrupados(self):
        r = self.client.get(reverse("asistentes_sesion", args=[self.s1.id]))
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.context["total"], 3)
        # Ministro, luego Anciano, luego los demás
        self.assertEqual([t for t, _ in r.context["grupos"]], ["Ministro", "Anciano", "Delegado"])
        self.assertContains(r, "Pérez, Ana")
        self.assertContains(r, "Hay quórum")   # sesión en curso
        self.s1.cerrar(self.user)
        self.assertContains(self.client.get(reverse("asistentes_sesion", args=[self.s1.id])), "Hubo quórum")
        self.assertEqual(r.context["siguiente"], self.s2)

    def test_sesion_sin_verificar(self):
        r = self.client.get(reverse("asistentes_sesion", args=[self.s2.id]))
        self.assertEqual(r.context["total"], 0)
        self.assertContains(r, "aún no tiene asistentes")
        self.assertContains(r, "Quórum sin verificar")

    def test_otro_presbiterio_no_accede(self):
        otro = User.objects.create_user("otro")
        presb = crear_presbiterio("Ajeno")
        Usuario_presbiterio.objects.create(presbiterio=presb, usuario=otro)
        self.client.force_login(otro)
        s = self.client.session
        s.update({"presbiterio_id": presb.id})
        s.save()
        self.assertEqual(self.client.get(reverse("asistentes_sesion", args=[self.s1.id])).status_code, 404)


#==================================
#                        MOCIONES
#==================================
from . import mociones as reglas_mocion


class EscenarioMociones(EscenarioAsistentes):
    """Datos comunes de mociones (sin pruebas propias)."""
    def setUp(self):
        super().setUp()
        self.asamblea = self._asamblea("Presencial")
        extra = self._miembro("Eva", "Ruiz", self.anciano)
        self._post("asistentes_agregar", [self.asamblea.id], {"miembros": [self.ana.id, self.luis.id, extra.id]})
        self.asis = list(Asistente.objects.filter(id_asamblea=self.asamblea).order_by("id"))
        tipo_org = Tipo_organo.objects.create(organizacion=self.presb, codigo="CO", descripcion="Comisión")
        self.organo = Organo.objects.create(organizacion=self.presb, codigo="CE", descripcion="Comisión de educación",
                                            id_tipo=tipo_org, presenta_mocion=True)
        self.enmienda = Tipo_mocion.objects.create(codigo="EN", descripcion="Enmienda", umbral_aprobacion=50)
        self.sesion = Sesion.objects.create(asamblea=self.asamblea, nombre="Apertura")

    # ---- helpers ----
    def _abrir_sesion(self, quorum=True):
        self.sesion.iniciar(self.user)
        presentes = self.asis if quorum else self.asis[:1]
        self.client.post(reverse("quorum_sesion", args=[self.sesion.id]),
                         _json.dumps({"asistentes": [a.id for a in presentes]}), content_type="application/json")

    def _crear(self, **datos):
        base = {"titulo": "Moción de prueba", "descripcion": "Texto", "presenta": "organo", "id_organo": self.organo.id}
        base.update(datos)
        return self.client.post(reverse("mocion_crear", args=[self.asamblea.id]), _json.dumps(base),
                                content_type="application/json")

    def _accion(self, mocion_id, accion, **datos):
        return self.client.post(reverse("mocion_accion", args=[self.asamblea.id, mocion_id, accion]),
                                _json.dumps(datos), content_type="application/json")

    def _derivada(self, padre_id, **datos):
        base = {"id_tipo": self.enmienda.id, "titulo": "Enmienda 1", "descripcion": "Cambiar el texto",
                "id_proponente": self.asis[0].id, "id_secunda": self.asis[1].id}
        base.update(datos)
        return self._accion(padre_id, "derivada", **base)

    def _m(self, pk):
        return Mocion.objects.select_related("id_estado", "id_tipo").get(pk=pk)


class MocionesTests(EscenarioMociones):
    # ---- 1. listado y asamblea cerrada ----
    def test_listado_de_asambleas_muestra_total_de_mociones(self):
        self._crear()
        self._crear(titulo="Otra")
        r = self.client.get(reverse("asambleas"))
        self.assertEqual({a.id: a.num_mociones for a in r.context["asambleas"]}[self.asamblea.id], 2)
        self.assertContains(r, "2 mociones")
        self.assertContains(r, reverse("mociones", args=[self.asamblea.id]))

    def test_asamblea_cerrada_no_permite_cambios(self):
        mid = self._crear().json()["id"]
        cerrada = Estado_asamblea.objects.create(codigo="3", descripcion="Cerrada")
        self.asamblea.id_estado = cerrada
        self.asamblea.save()
        self.assertEqual(self._crear().status_code, 400)
        for accion, datos in (("descripcion", {"descripcion": "x"}), ("retirar", {}), ("eliminar", {}), ("activar", {})):
            r = self._accion(mid, accion, **datos)
            self.assertEqual(r.status_code, 400, accion)
            self.assertIn("cerrada", r.json()["message"])
        r = self.client.get(reverse("mociones", args=[self.asamblea.id]))
        self.assertFalse(r.context["datos"]["editable"])

    # ---- 2. creación ----
    def test_crear_por_organo_sin_sesion(self):
        r = self._crear()
        self.assertEqual(r.status_code, 200)
        m = self._m(r.json()["id"])
        self.assertEqual(m.id_tipo, reglas_mocion.tipo_principal())
        self.assertEqual((m.id_estado.descripcion, m.votada, m.activa), ("Sin tratamiento", False, False))
        self.assertEqual(m.id_organo_presenta, self.organo)
        self.assertIsNone(m.id_asistente_secunda)
        self.assertIsNone(m.sesion)

    def test_asistente_requiere_sesion_abierta(self):
        r = self._crear(presenta="asistente", id_proponente=self.asis[0].id, id_secunda=self.asis[1].id)
        self.assertEqual(r.status_code, 400)
        self.assertIn("solo los órganos", r.json()["message"])

    def test_crear_por_asistente_con_secunda(self):
        self._abrir_sesion()
        r = self._crear(presenta="asistente", id_proponente=self.asis[0].id, id_secunda=self.asis[1].id)
        self.assertEqual(r.status_code, 200)
        m = self._m(r.json()["id"])
        self.assertEqual((m.id_asistente_presenta, m.id_asistente_secunda, m.sesion), (self.asis[0], self.asis[1], self.sesion))
        # misma persona / sin secunda / ausente de la sesión
        self.assertEqual(self._crear(presenta="asistente", id_proponente=self.asis[0].id, id_secunda=self.asis[0].id).status_code, 400)
        self.assertEqual(self._crear(presenta="asistente", id_proponente=self.asis[0].id).status_code, 400)

    def test_proponente_debe_estar_en_la_sesion(self):
        self.sesion.iniciar(self.user)
        self.client.post(reverse("quorum_sesion", args=[self.sesion.id]),
                         _json.dumps({"asistentes": [self.asis[0].id, self.asis[1].id]}), content_type="application/json")
        r = self._crear(presenta="asistente", id_proponente=self.asis[0].id, id_secunda=self.asis[2].id)
        self.assertEqual(r.status_code, 400)
        self.assertIn("presentes", r.json()["message"])

    def test_organo_debe_poder_presentar(self):
        self.organo.presenta_mocion = False
        self.organo.save()
        self.assertEqual(self._crear().status_code, 400)

    # ---- 3. activar / desactivar: solo una activa ----
    def test_activar_requiere_sesion_con_quorum(self):
        mid = self._crear().json()["id"]
        self.assertIn("sesión en curso", self._accion(mid, "activar").json()["message"])
        self._abrir_sesion(quorum=False)
        self.assertIn("quórum", self._accion(mid, "activar").json()["message"])

    def test_solo_una_activa(self):
        self._abrir_sesion()
        a = self._crear(titulo="A").json()["id"]
        b = self._crear(titulo="B").json()["id"]
        self.assertEqual(self._accion(a, "activar").status_code, 200)
        self.assertEqual(self._m(a).id_estado.descripcion, "Tratamiento")
        self.assertTrue(self._m(a).encurso)          # la votación usa 'encurso'
        self._accion(b, "activar")
        ma, mb = self._m(a), self._m(b)
        self.assertEqual((ma.activa, ma.encurso, ma.id_estado.descripcion), (False, False, "Sin tratamiento"))
        self.assertEqual((mb.activa, mb.encurso, mb.id_estado.descripcion), (True, True, "Tratamiento"))
        self._accion(b, "desactivar")
        self.assertEqual((self._m(b).activa, self._m(b).id_estado.descripcion), (False, "Sin tratamiento"))
        self.assertEqual(Mocion.objects.filter(id_asamblea=self.asamblea, activa=True).count(), 0)

    # ---- 4-7. derivadas ----
    def test_derivada_toma_prioridad(self):
        self._abrir_sesion()
        p = self._crear().json()["id"]
        self._accion(p, "activar")
        r = self._derivada(p)
        self.assertEqual(r.status_code, 200)
        d = self._m(r.json()["id"])
        self.assertEqual((d.mocion_padre_id, d.id_tipo, d.activa, d.votada), (p, self.enmienda, True, False))
        self.assertEqual((d.id_asistente_presenta, d.id_asistente_secunda), (self.asis[0], self.asis[1]))
        self.assertFalse(self._m(p).activa)              # la principal quedó desactivada
        # la principal no se puede activar mientras haya derivadas pendientes
        self.assertIn("derivadas", self._accion(p, "activar").json()["message"])
        principal = next(x for x in r.json()["mociones"] if x["id"] == p)
        self.assertTrue(principal["bloqueada_por_derivadas"])
        self.assertEqual(len(principal["derivadas"]), 1)
        # varias derivadas
        d2 = self._derivada(p, titulo="Enmienda 2").json()["id"]
        self.assertFalse(self._m(d.id).activa)
        self.assertTrue(self._m(d2).activa)
        # resolver las derivadas (retirar) habilita la principal
        self._accion(d.id, "retirar")
        self.assertEqual(self._accion(p, "activar").status_code, 400)
        self._accion(d2, "retirar")
        self.assertEqual(self._m(d2).id_estado.descripcion, "Retirada")
        self.assertEqual(self._accion(p, "activar").status_code, 200)

    def test_derivada_validaciones(self):
        self._abrir_sesion()
        p = self._crear().json()["id"]
        principal_tipo = reglas_mocion.tipo_principal()
        self.assertEqual(self._derivada(p, id_tipo=principal_tipo.id).status_code, 400)
        self.assertEqual(self._derivada(p, id_secunda="").status_code, 400)
        d = self._derivada(p).json()["id"]
        self.assertIn("principal", self._derivada(d).json()["message"])   # no derivadas de derivadas

    def test_derivada_requiere_quorum(self):
        p = self._crear().json()["id"]
        self.assertEqual(self._derivada(p).status_code, 400)

    # ---- 8. retirar ----
    def test_retirar_principal_retira_derivadas_pendientes(self):
        self._abrir_sesion()
        p = self._crear().json()["id"]
        d = self._derivada(p).json()["id"]
        self._accion(p, "retirar")
        self.assertEqual(self._m(p).id_estado.descripcion, "Retirada")
        self.assertEqual(self._m(d).id_estado.descripcion, "Retirada")
        self.assertFalse(self._m(d).activa)
        self.assertEqual(self._accion(p, "activar").status_code, 400)
        self.assertEqual(self._accion(p, "descripcion", descripcion="x").status_code, 400)

    def test_actualizar_solo_descripcion(self):
        p = self._crear().json()["id"]
        self._accion(p, "descripcion", descripcion="Nueva redacción", titulo="no cambia")
        m = self._m(p)
        self.assertEqual((m.mocion, m.titulo), ("Nueva redacción", "Moción de prueba"))
        self.assertEqual(self._accion(p, "descripcion", descripcion="  ").status_code, 400)

    def test_eliminar(self):
        self._abrir_sesion()
        a = self._crear().json()["id"]
        self.assertEqual(self._accion(a, "eliminar").status_code, 200)
        b = self._crear().json()["id"]
        self._accion(b, "activar")
        self.assertIn("activa", self._accion(b, "eliminar").json()["message"])
        self._derivada(b)
        self._accion(b, "desactivar")
        self.assertIn("derivadas", self._accion(b, "eliminar").json()["message"])

    # ---- 9. tablero de la asamblea ----
    def test_tablero_asamblea_muestra_mocion_en_tratamiento(self):
        self._abrir_sesion()
        url = reverse("tablero_asamblea")
        self.assertContains(self.client.get(url), "No hay ninguna moción en tratamiento")
        p = self._crear(titulo="Presupuesto 2027").json()["id"]
        self._accion(p, "activar")
        r = self.client.get(url)
        principal, derivadas, activa = r.context["mocion_tratamiento"]
        self.assertEqual((principal.id, activa.id, derivadas), (p, p, []))
        self.assertContains(r, "EN TRATAMIENTO")
        d = self._derivada(p, titulo="Enmienda al presupuesto").json()["id"]
        r = self.client.get(url)
        principal, derivadas, activa = r.context["mocion_tratamiento"]
        self.assertEqual((principal.id, activa.id, [x.id for x in derivadas]), (p, d, [d]))
        self.assertContains(r, "Presupuesto 2027")
        self.assertContains(r, "Enmienda al presupuesto")

    # ---- vistas antiguas y aislamiento ----
    def test_vistas_antiguas_redirigen(self):
        p = self._crear().json()["id"]
        destino = reverse("mociones", args=[self.asamblea.id])
        self.assertRedirects(self.client.get(reverse("crear-mocion", args=[self.asamblea.id])), destino)
        self.assertRedirects(self.client.get(reverse("editar-mocion", args=[p])), destino)
        self.assertRedirects(self.client.get(reverse("eliminar-mocion", args=[p])), destino)

    def test_tablero_mociones_y_aislamiento(self):
        self._crear()
        r = self.client.get(reverse("mociones", args=[self.asamblea.id]))
        self.assertEqual(r.status_code, 200)
        self.assertEqual(len(r.context["datos"]["mociones"]), 1)
        otro = User.objects.create_user("otro")
        presb = crear_presbiterio("Ajeno")
        Usuario_presbiterio.objects.create(presbiterio=presb, usuario=otro)
        self.client.force_login(otro)
        s = self.client.session
        s.update({"presbiterio_id": presb.id})
        s.save()
        self.assertEqual(self.client.get(reverse("mociones", args=[self.asamblea.id])).status_code, 404)
        self.assertEqual(self._crear().status_code, 404)


#==================================
#                  CLASES DE MOCIONES
#==================================
from django.core.management import call_command
from io import StringIO
from .models import Clase_mocion


class ClasesMocionTests(MocionesTests):
    """Reutiliza el escenario de mociones, con el catálogo del cuadro cargado."""

    def setUp(self):
        super().setUp()
        call_command("cargar_clases_mociones", stdout=StringIO())

    def test_carga_clases_y_tipos(self):
        self.assertEqual(list(Clase_mocion.objects.values_list("descripcion", flat=True)),
                         ["Principal", "Auxiliares", "Privilegiadas", "Contingentes", "Para reconsiderar asuntos"])
        self.assertEqual(Tipo_mocion.objects.filter(clase__isnull=False).count(), 24)
        # la "Enmienda" que ya existía se reconoce y se completa, sin duplicarse
        self.assertEqual(Tipo_mocion.objects.filter(descripcion__in=["Enmienda", "Enmendar"]).count(), 1)
        self.enmienda.refresh_from_db()
        self.assertEqual((self.enmienda.clase.descripcion, self.enmienda.debatible), ("Auxiliares", Tipo_mocion.SI))
        # se puede ejecutar de nuevo sin duplicar
        call_command("cargar_clases_mociones", stdout=StringIO())
        self.assertEqual(Clase_mocion.objects.count(), 5)
        self.assertEqual(Tipo_mocion.objects.filter(clase__isnull=False).count(), 24)

    def test_caracteristicas_y_umbral(self):
        previa = Tipo_mocion.objects.get(descripcion="Cuestión previa")
        self.assertEqual((previa.votacion, previa.debatible, previa.requiere_secundar), (Tipo_mocion.DOS_TERCIOS, "N", True))
        self.assertAlmostEqual(previa.umbral_aprobacion, 200 / 3)
        orden = Tipo_mocion.objects.get(descripcion="Pedir el orden del día")
        self.assertEqual((orden.se_vota, orden.umbral_aprobacion, orden.requiere_secundar), (False, None, False))
        self.assertTrue(Tipo_mocion.objects.get(descripcion="Reconsiderar").sobre_presentes)
        self.assertEqual(reglas_mocion.tipo_principal().clase.codigo, "PR")

    def test_derivada_sin_secundar_si_el_tipo_no_lo_requiere(self):
        self._abrir_sesion()
        p = self._crear().json()["id"]
        punto = Tipo_mocion.objects.get(descripcion="Punto de orden")
        r = self._derivada(p, id_tipo=punto.id, id_secunda="")
        self.assertEqual(r.status_code, 200)
        self.assertIsNone(self._m(r.json()["id"]).id_asistente_secunda)
        # un tipo que sí lo requiere exige quien secunde
        receso = Tipo_mocion.objects.get(descripcion="Receso")
        r = self._derivada(p, id_tipo=receso.id, id_secunda="")
        self.assertIn("requiere ser secundada", r.json()["message"])

    def test_tablero_muestra_clase_y_caracteristicas(self):
        p = self._crear().json()["id"]
        r = self.client.get(reverse("mociones", args=[self.asamblea.id]))
        tipos = r.context["datos"]["tipos_derivados"]
        self.assertNotIn("Principal", [t["clase"] for t in tipos])
        self.assertEqual(tipos[0]["clase"], "Auxiliares")
        m = r.context["datos"]["mociones"][0]
        self.assertEqual(m["caracteristicas"]["clase"], "Principal")
        self.assertEqual(m["caracteristicas"]["votacion"], "Mayoría sencilla")
        self.assertEqual(r.context["datos"]["caracteristicas_principal"]["debatible"], "Sí")


#==================================
#              VOTACIÓN DE MOCIONES
#==================================
from django.template import Context, Template
from django.test import RequestFactory
from . import votacion as reglas_votacion
from .models import ProcesoVotacion, VotoAsistente


class EscenarioVotacion(EscenarioMociones):
    """Escenario: catálogo cargado, sesión en curso con quórum, actividad 'Moción' y una moción principal."""

    def setUp(self):
        super().setUp()
        call_command("cargar_clases_mociones", stdout=StringIO())
        self._abrir_sesion()
        self.act_mocion = Sesion_asamblea.objects.create(codigo="4", descripcion="Moción")
        self.client.post(reverse("cambiar_sesion"), {"sesion_id": self.act_mocion.id})
        self.mid = self._crear(titulo="Presupuesto").json()["id"]

    def _habilitar(self):
        return self.client.post(reverse("cambiar_estado_votacion"))

    def _post_json(self, nombre, datos=None, cliente=None):
        return (cliente or self.client).post(reverse(nombre), _json.dumps(datos or {}), content_type="application/json")

    def _cliente_de(self, asistente):
        from django.test import Client
        c = Client()
        c.force_login(asistente.id_miembro.id_usuario)
        return c


class VotacionMocionesTests(EscenarioVotacion):
    # ---- 1. habilitar según la actividad ----
    def test_mocion_sin_activa_no_habilita(self):
        r = self._habilitar()
        self.assertEqual(r.status_code, 400)
        self.assertIn("No hay moción activa", r.json()["message"])
        r = self.client.get(reverse("tablero_asamblea"))
        self.assertTrue(r.context["actividad_es_mocion"])
        self.assertContains(r, "No hay moción activa")

    def test_habilitar_abre_proceso_manual_por_defecto(self):
        self._accion(self.mid, "activar")
        r = self._habilitar()
        self.assertTrue(r.json()["habilita_votacion"])
        p = reglas_votacion.proceso_abierto(self.asamblea)
        self.assertEqual((p.mocion_id, p.modalidad, p.sesion), (self.mid, ProcesoVotacion.MANUAL, self.sesion))
        r = self.client.get(reverse("tablero_asamblea"))
        self.assertContains(r, "Ir a votación")
        self.assertEqual(r.context["proceso_votacion"]["modalidad"], "M")
        # con la votación abierta no se puede tocar la moción ni cambiar de actividad
        self.assertIn("votación en curso", self._accion(self.mid, "desactivar").json()["message"])
        otra = Sesion_asamblea.objects.create(codigo="6", descripcion="Informes")
        self.assertEqual(self.client.post(reverse("cambiar_sesion"), {"sesion_id": otra.id}).status_code, 400)

    def test_deshabilitar_cancela_sin_resultado(self):
        self._accion(self.mid, "activar")
        self._habilitar()
        self._habilitar()   # segundo clic = deshabilitar
        p = ProcesoVotacion.objects.get()
        self.assertEqual((p.abierta, p.cancelada), (False, True))
        self.assertFalse(self._m(self.mid).votada)
        self.assertTrue(self._m(self.mid).activa)

    # ---- 2. registro manual ----
    def test_registro_manual(self):
        self._accion(self.mid, "activar")
        self._habilitar()
        r = self._post_json("votacion_registrar", {"a_favor": 2, "en_contra": 1, "en_blanco": 0,
                                                   "aprobada": True, "nota": "Votación a mano alzada"})
        self.assertEqual(r.status_code, 200)
        m = self._m(self.mid)
        self.assertEqual((m.afavor, m.encontra, m.enblanco, m.votada, m.activa, m.encurso), (2, 1, 0, True, False, False))
        self.assertEqual(m.id_estado.descripcion, "Aprobada")
        self.assertIn("Votación a mano alzada", m.resultado)
        self.asamblea.refresh_from_db()
        self.assertFalse(self.asamblea.habilita_votacion)
        self.assertIsNone(reglas_votacion.proceso_abierto(self.asamblea))

    def test_registro_manual_validaciones(self):
        self._accion(self.mid, "activar")
        self._habilitar()
        self.assertIn("aprobada", self._post_json("votacion_registrar", {"a_favor": 2}).json()["message"])
        self.assertIn("negativo", self._post_json("votacion_registrar", {"a_favor": -1, "aprobada": True}).json()["message"])
        self.assertIn("cantidad", self._post_json("votacion_registrar", {"aprobada": True}).json()["message"])
        # 3 asistentes habilitados en la sesión: 4 votos superan el máximo
        r = self._post_json("votacion_registrar", {"a_favor": 2, "en_contra": 1, "en_blanco": 1, "aprobada": True})
        self.assertIn("supera la cantidad de asistentes habilitados", r.json()["message"])
        self.assertEqual(self._post_json("votacion_registrar", {"a_favor": 2, "en_contra": 1, "aprobada": True}).status_code, 200)

    def test_derivada_votada_desbloquea_la_principal(self):
        self._accion(self.mid, "activar")
        d = self._derivada(self.mid).json()["id"]           # Enmienda activa
        self._habilitar()
        self._post_json("votacion_registrar", {"a_favor": 1, "en_contra": 2, "aprobada": False})
        self.assertEqual(self._m(d).id_estado.descripcion, "No aprobada")
        self.assertEqual(self._accion(self.mid, "activar").status_code, 200)   # ya no tiene derivadas pendientes

    # ---- 3 y 4. sistema de votación ----
    def test_sistema_de_votacion(self):
        self._accion(self.mid, "activar")
        self._habilitar()
        self.assertEqual(self._post_json("votacion_modalidad", {"modalidad": "S"}).status_code, 200)
        a1, a2, a3 = self.asis
        c1 = self._cliente_de(a1)
        estado = c1.get(reverse("mi_votacion_estado")).json()
        self.assertTrue(estado["habilitado"])
        self.assertEqual(estado["proceso"]["mocion"]["titulo"], "Presupuesto")
        # se vota una sola opción
        self.assertIn("Seleccione una opción", self._post_json("mi_votacion_votar", {"a_favor": 3}, c1).json()["message"])
        r = self._post_json("mi_votacion_votar", {"opcion": "a_favor"}, c1)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["mi_voto"]["opcion_display"], "A favor")
        self.assertIn("ya registró", self._post_json("mi_votacion_votar", {"opcion": "en_contra"}, c1).json()["message"])
        self._post_json("mi_votacion_votar", {"opcion": "en_blanco"}, self._cliente_de(a2))
        self._post_json("mi_votacion_votar", {"opcion": "a_favor"}, self._cliente_de(a3))
        # la mesa ve en tiempo real
        v = self.client.get(reverse("votacion_estado")).json()["proceso"]
        self.assertEqual(v["totales"], {"a_favor": 2, "en_contra": 0, "en_blanco": 1})
        self.assertEqual((v["votaron"], v["presentes"]), (3, 3))
        self.assertTrue(v["sugerida"])
        self.assertEqual(sorted(f["opcion_display"] for f in v["votos"]), ["A favor", "A favor", "En blanco"])
        # ya hay votos: no se puede volver a manual
        self.assertEqual(self._post_json("votacion_modalidad", {"modalidad": "M"}).status_code, 400)
        # cerrar: los conteos salen del sistema, no de lo enviado
        self._post_json("votacion_registrar", {"a_favor": 99, "aprobada": True})
        m = self._m(self.mid)
        self.assertEqual((m.afavor, m.encontra, m.enblanco, m.votada), (2, 0, 1, True))

    def test_manual_no_acepta_votos_de_asistentes(self):
        self._accion(self.mid, "activar")
        self._habilitar()
        r = self._post_json("mi_votacion_votar", {"opcion": "a_favor"}, self._cliente_de(self.asis[0]))
        self.assertIn("manualmente", r.json()["message"])

    def test_asistente_fuera_del_quorum_no_vota(self):
        # nuevo quórum sin el tercer asistente
        self.client.post(reverse("quorum_sesion", args=[self.sesion.id]),
                         _json.dumps({"asistentes": [self.asis[0].id, self.asis[1].id]}), content_type="application/json")
        self._accion(self.mid, "activar")
        self._habilitar()
        self._post_json("votacion_modalidad", {"modalidad": "S"})
        c3 = self._cliente_de(self.asis[2])
        estado = c3.get(reverse("mi_votacion_estado")).json()
        self.assertFalse(estado["habilitado"])
        self.assertIn("quórum", estado["motivo"])
        self.assertEqual(self._post_json("mi_votacion_votar", {"opcion": "a_favor"}, c3).status_code, 403)

    def test_tipo_que_no_se_vota_solo_manual(self):
        self._accion(self.mid, "activar")
        punto = Tipo_mocion.objects.get(descripcion="Punto de orden")
        self._derivada(self.mid, id_tipo=punto.id, id_secunda="")
        self._habilitar()
        r = self._post_json("votacion_modalidad", {"modalidad": "S"})
        self.assertIn("no se somete a votación", r.json()["message"])
        # se registra la decisión sin votos
        self.assertEqual(self._post_json("votacion_registrar", {"aprobada": True, "nota": "El moderador acepta el punto"}).status_code, 200)

    def test_pausar_sesion_cancela_votacion(self):
        self._accion(self.mid, "activar")
        self._habilitar()
        self.sesion.pausar(self.user)
        self.assertIsNone(reglas_votacion.proceso_abierto(self.asamblea))
        self.assertTrue(ProcesoVotacion.objects.get().cancelada)

    # ---- cálculo según la regla ----
    def test_resultado_sugerido(self):
        t = lambda d: Tipo_mocion.objects.get(descripcion=d)
        principal = reglas_mocion.tipo_principal()
        self.assertEqual(reglas_votacion.resultado_sugerido(principal, 5, 5, 3, 13)[0], False)   # empate no aprueba
        self.assertEqual(reglas_votacion.resultado_sugerido(principal, 6, 5, 0, 11)[0], True)
        previa = t("Cuestión previa")                                                              # 2/3 de válidos
        self.assertEqual(reglas_votacion.resultado_sugerido(previa, 6, 3, 0, 9)[0], True)
        self.assertEqual(reglas_votacion.resultado_sugerido(previa, 5, 3, 0, 8)[0], False)
        reconsiderar = t("Reconsiderar")                                                           # mayoría de presentes
        self.assertEqual(reglas_votacion.resultado_sugerido(reconsiderar, 5, 0, 0, 10)[0], False)
        self.assertEqual(reglas_votacion.resultado_sugerido(reconsiderar, 6, 0, 0, 10)[0], True)
        self.assertIsNone(reglas_votacion.resultado_sugerido(t("Punto de orden"), 0, 0, 0, 10)[0])

    # ---- botón del módulo de asistente ----
    def _boton(self, usuario):
        req = RequestFactory().get("/")
        req.user = usuario
        req.session = {"presbiterio_id": self.presb.id}
        return Template("{% load votacion_tags %}{% boton_votacion %}").render(Context({"request": req}))

    def test_boton_modulo_asistente(self):
        from django.contrib.auth.models import AnonymousUser
        self.assertEqual(self._boton(AnonymousUser()).strip(), "")
        habilitado = self._boton(self.asis[0].id_miembro.id_usuario)
        self.assertIn('href="/presbiterio/mi-votacion/"', habilitado)
        sin_asistencia = self._boton(User.objects.create_user("visitante"))
        self.assertIn("disabled", sin_asistencia)
        self.assertIn("no está registrado como asistente", sin_asistencia)

    def test_pagina_modulo_asistente(self):
        r = self._cliente_de(self.asis[0]).get(reverse("mi_votacion"))
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.context["estado"]["habilitado"])


class ReiniciarVotacionTests(EscenarioVotacion):

    def test_reiniciar_sistema_descarta_votos_y_permite_votar_de_nuevo(self):
        self._accion(self.mid, "activar")
        self._habilitar()
        self._post_json("votacion_modalidad", {"modalidad": "S"})
        c1 = self._cliente_de(self.asis[0])
        self._post_json("mi_votacion_votar", {"opcion": "en_contra"}, c1)
        r = self._post_json("votacion_reiniciar")
        self.assertEqual(r.status_code, 200)
        nuevo = r.json()["proceso"]
        self.assertEqual((nuevo["intento"], nuevo["modalidad"], nuevo["votaron"]), (2, "S", 0))
        self.assertEqual(nuevo["totales"], {"a_favor": 0, "en_contra": 0, "en_blanco": 0})
        viejo = ProcesoVotacion.objects.get(intento=1)
        self.assertEqual((viejo.abierta, viejo.reiniciada, viejo.estado_display), (False, True, "Reiniciada"))
        self.assertEqual(viejo.votos.count(), 1)                       # queda como historial
        # la moción sigue activa y la votación habilitada; el asistente vota de nuevo
        self.assertTrue(self._m(self.mid).activa)
        self.asamblea.refresh_from_db()
        self.assertTrue(self.asamblea.habilita_votacion)
        estado = c1.get(reverse("mi_votacion_estado")).json()
        self.assertIsNone(estado["mi_voto"])
        self.assertEqual(estado["proceso"]["intento"], 2)
        self.assertEqual(self._post_json("mi_votacion_votar", {"opcion": "a_favor"}, c1).status_code, 200)
        # cerrar votación: definitivo, con los votos del intento 2
        self._post_json("votacion_registrar", {"aprobada": True})
        m = self._m(self.mid)
        self.assertEqual((m.afavor, m.encontra, m.votada), (1, 0, True))
        self.assertEqual(self._post_json("votacion_reiniciar").status_code, 400)   # ya no hay votación abierta
        # historial en el tablero de mociones
        datos = self.client.get(reverse("mociones", args=[self.asamblea.id])).context["datos"]
        hist = datos["mociones"][0]["votaciones"]
        self.assertEqual([(h["intento"], h["estado"], h["en_contra"], h["a_favor"]) for h in hist],
                         [(1, "Reiniciada", 1, 0), (2, "Aprobada", 0, 1)])

    def test_reiniciar_manual(self):
        self._accion(self.mid, "activar")
        self._habilitar()
        self._post_json("votacion_reiniciar")
        p = reglas_votacion.proceso_abierto(self.asamblea)
        self.assertEqual((p.intento, p.modalidad), (2, ProcesoVotacion.MANUAL))
        self.assertEqual(self._post_json("votacion_registrar", {"a_favor": 2, "en_contra": 1, "aprobada": True}).status_code, 200)
        self.assertEqual(ProcesoVotacion.objects.get(intento=2).estado_display, "Aprobada")

    def test_nueva_habilitacion_continua_la_numeracion(self):
        self._accion(self.mid, "activar")
        self._habilitar()
        self._habilitar()          # deshabilitar (cancela el intento 1)
        self._habilitar()
        self.assertEqual(reglas_votacion.proceso_abierto(self.asamblea).intento, 2)
        self.assertEqual(ProcesoVotacion.objects.get(intento=1).estado_display, "Cancelada")


class UnanimidadYCatalogoTests(EscenarioVotacion):
    def test_unanimidad_aprueba_sin_conteo(self):
        self._accion(self.mid, "activar")
        self._habilitar()
        r = self._post_json("votacion_registrar", {"unanimidad": True, "nota": "Sin objeciones"})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["message"], "Moción aprobada por unanimidad.")
        p = ProcesoVotacion.objects.get()
        self.assertEqual((p.aprobada, p.unanimidad, p.a_favor, p.en_contra, p.en_blanco), (True, True, 0, 0, 0))
        self.assertEqual(p.estado_display, "Aprobada por unanimidad")
        m = self._m(self.mid)
        self.assertEqual((m.votada, m.activa, m.id_estado.descripcion), (True, False, "Aprobada"))
        self.assertEqual(m.resultado, "Aprobada por unanimidad. Sin objeciones")
        hist = self.client.get(reverse("mociones", args=[self.asamblea.id])).context["datos"]["mociones"][0]["votaciones"]
        self.assertEqual((hist[0]["estado"], hist[0]["unanimidad"]), ("Aprobada por unanimidad", True))

    def test_unanimidad_solo_en_registro_manual(self):
        self._accion(self.mid, "activar")
        self._habilitar()
        self._post_json("votacion_modalidad", {"modalidad": "S"})
        r = self._post_json("votacion_registrar", {"unanimidad": True})
        self.assertIn("registro manual", r.json()["message"])

    def test_unanimidad_no_se_confunde_con_aprobada_falsa(self):
        # aunque se envíe aprobada=False, la unanimidad registra aprobada
        self._accion(self.mid, "activar")
        self._habilitar()
        self._post_json("votacion_registrar", {"unanimidad": True, "aprobada": False})
        self.assertTrue(ProcesoVotacion.objects.get().aprobada)


class CatalogoAutomaticoTests(TestCase):
    def test_principal_tiene_clase_sin_ejecutar_el_comando(self):
        Tipo_mocion.objects.create(codigo="PR", descripcion="Principal")
        Tipo_mocion.objects.create(codigo="MP", descripcion="Moción Principal")   # equivalente duplicado
        principal = reglas_mocion.tipo_principal()
        c = reglas_mocion.caracteristicas_json(principal)
        self.assertEqual((c["clase"], c["referencia"], c["debatible"], c["enmendable"], c["reconsiderable"]),
                         ("Principal", "8.31", "Sí", "Sí", "Sí"))
        self.assertEqual(Tipo_mocion.objects.filter(descripcion__in=["Principal", "Moción Principal"], clase__codigo="PR").count(), 2)
        self.assertEqual(Clase_mocion.objects.count(), 5)
        # solo carga una vez
        reglas_mocion.tipo_principal()
        self.assertEqual(Clase_mocion.objects.count(), 5)


class MiembrosOrganoDisponiblesTests(OrganosTests):
    def test_no_ofrece_miembros_ya_asociados(self):
        self._guardar(id_miembro=self.miembros[0].id)
        r = self.client.get(reverse("miembros_organo", args=[self.organo.id]))
        ids = [o["id"] for o in r.context["miembros_opciones"]]
        self.assertNotIn(self.miembros[0].id, ids)
        self.assertEqual(len(ids), 3)
        # y el servidor no lo acepta
        r = self._guardar(id_miembro=self.miembros[0].id)
        self.assertIn("ya está asociado", " ".join(r.json()["errores"]["id_miembro"]))

    def test_al_editar_conserva_su_propio_miembro(self):
        mo_id = self._guardar(id_miembro=self.miembros[0].id).json()["miembros"][0]["id"]
        r = self._guardar(id=mo_id, id_miembro=self.miembros[0].id, observacion="ok")
        self.assertEqual(r.status_code, 200)

    def test_quien_termino_su_periodo_vuelve_a_estar_disponible(self):
        mo_id = self._guardar(id_miembro=self.miembros[0].id).json()["miembros"][0]["id"]
        self.client.post(reverse("miembro_organo_finalizar", args=[self.organo.id, mo_id]))
        r = self.client.get(reverse("miembros_organo", args=[self.organo.id]))
        self.assertIn(self.miembros[0].id, [o["id"] for o in r.context["miembros_opciones"]])


class ClasePrincipalPropiaTests(TestCase):
    """Catálogo propio: tipo 'principal' asociado a la clase 'principal', con códigos que no son los del cuadro."""

    def setUp(self):
        self.clase = Clase_mocion.objects.create(codigo="01", descripcion="principal", orden=1, proposito="Introducir un asunto.")
        self.tipo = Tipo_mocion.objects.create(codigo="01", descripcion="principal", clase=self.clase,
                                               debatible="S", enmendable="S", reconsiderable="S")

    def test_reconoce_la_clase_por_nombre_sin_cambiar_codigos(self):
        tp = reglas_mocion.tipo_principal()
        self.assertEqual(tp, self.tipo)
        c = reglas_mocion.caracteristicas_json(tp)
        self.assertEqual((c["clase"], c["debatible"]), ("principal", "Sí"))
        self.clase.refresh_from_db()
        self.assertEqual(self.clase.codigo, "01")                 # no se modificó
        self.assertEqual(Clase_mocion.objects.count(), 1)          # no se cargó el cuadro encima
        self.assertNotIn(self.tipo, reglas_mocion.tipos_derivados())

    def test_tablero_envia_las_caracteristicas_en_los_datos(self):
        user = User.objects.create_user("s")
        presb = crear_presbiterio("P")
        Usuario_presbiterio.objects.create(presbiterio=presb, usuario=user)
        asamblea = Asamblea.objects.create(
            id_usuario=user, organizacion=presb, numero=1, titulo="A", fecha_inicio=datetime.date(2026, 12, 1),
            fecha_fin=datetime.date(2026, 12, 2), hora_inicio=datetime.time(8), hora_fin=datetime.time(18),
            id_estado=Estado_asamblea.objects.create(codigo="1", descripcion="Abierta"),
            id_modalidad=Modalidad_asamblea.objects.create(codigo="1", descripcion="Presencial"))
        self.client.force_login(user)
        s = self.client.session
        s.update({"presbiterio_id": presb.id})
        s.save()
        r = self.client.get(reverse("mociones", args=[asamblea.id]))
        self.assertEqual(r.context["datos"]["caracteristicas_principal"]["clase"], "principal")
        self.assertContains(r, '"caracteristicas_principal"')



class ComposicionOrganoTests(OrganosTests):
    """Ancianos, elección por cargo, postulación y cargos requeridos (además de las pruebas heredadas)."""

    def _cargos(self, filas, iniciales=0):
        d = {"cargos-TOTAL_FORMS": str(len(filas)), "cargos-INITIAL_FORMS": str(iniciales),
             "cargos-MIN_NUM_FORMS": "0", "cargos-MAX_NUM_FORMS": "1000"}
        for i, f in enumerate(filas):
            d.update({f"cargos-{i}-{k}": v for k, v in f.items()})
        return d

    def test_crear_con_composicion_y_cargos(self):
        datos = self._datos_organo(cantidad_ancianos="2", elegible_asamblea="on", eleccion_por_cargo="on")
        datos.update(self._cargos([{"cargo": self.cargo.id, "cantidad": "1"}, {"cargo": self.vocal.id, "cantidad": "3"}]))
        r = self.client.post(reverse("gestion_organo_create"), datos)
        self.assertEqual(r.status_code, 302)
        o = Organo.objects.get(codigo="CF")
        self.assertEqual((o.cantidad_ancianos, o.elegible_asamblea, o.eleccion_por_cargo), (2, True, True))
        self.assertEqual({(oc.cargo.descripcion, oc.cantidad) for oc in o.cargos_requeridos.all()},
                         {("Presidente", 1), ("Vocal", 3)})

    def test_validaciones_de_composicion(self):
        datos = self._datos_organo(cantidad_ministro="3", cantidad_ancianos="3")       # 3 + 3 > 5
        datos.update(self._cargos([{"cargo": self.cargo.id, "cantidad": "1"}]))
        self.assertIn("cantidad_ancianos", self.client.post(reverse("gestion_organo_create"), datos).context["form"].errors)
        datos = self._datos_organo()
        datos.update(self._cargos([{"cargo": self.cargo.id, "cantidad": "2"}, {"cargo": self.cargo.id, "cantidad": "1"}]))
        r = self.client.post(reverse("gestion_organo_create"), datos)
        self.assertTrue(r.context["cargos_formset"].non_form_errors())          # cargo repetido
        self.assertFalse(Organo.objects.filter(codigo="CF").exists())
        datos = self._datos_organo()
        datos.update(self._cargos([{"cargo": self.cargo.id, "cantidad": "4"}, {"cargo": self.vocal.id, "cantidad": "2"}]))
        r = self.client.post(reverse("gestion_organo_create"), datos)
        self.assertIn("supera la cantidad de miembros", str(r.context["cargos_formset"].non_form_errors()))

    def test_cupo_por_cargo(self):
        self.organo.cantidad_ministro = None
        self.organo.save()
        OrganoCargo.objects.create(organo=self.organo, cargo=self.cargo, cantidad=1)
        self.assertEqual(self._guardar(id_miembro=self.miembros[0].id, id_cargo=self.cargo.id).status_code, 200)
        r = self._guardar(id_miembro=self.miembros[1].id, id_cargo=self.cargo.id)
        self.assertIn("ya tiene sus 1 miembro", " ".join(r.json()["errores"]["id_cargo"]))
        # un cargo sin cupo definido no tiene límite propio
        self.assertEqual(self._guardar(id_miembro=self.miembros[1].id, id_cargo=self.vocal.id).status_code, 200)
        resumen = self.client.get(reverse("miembros_organo", args=[self.organo.id])).context["datos"]["resumen"]
        self.assertEqual(resumen["cargos"], [{"id": self.cargo.id, "cargo": "Presidente", "cantidad": 1, "ocupados": 1}])

    def test_cupo_de_ministros_y_ancianos(self):
        self.organo.cantidad_ancianos = 1
        self.organo.save()
        self._guardar(id_miembro=self.miembros[0].id)                  # ministro (cupo 1)
        r = self._guardar(id_miembro=self.miembros[1].id)              # segundo ministro
        self.assertIn("ministros", " ".join(r.json()["errores"]["id_miembro"]))
        self._guardar(id_miembro=self.miembros[2].id)                  # anciano (cupo 1)
        r = self._guardar(id_miembro=self.miembros[3].id)              # segundo anciano
        self.assertIn("ancianos", " ".join(r.json()["errores"]["id_miembro"]))

    def test_no_reducir_cupos_por_debajo_de_ocupados(self):
        oc = OrganoCargo.objects.create(organo=self.organo, cargo=self.cargo, cantidad=2)
        self._guardar(id_miembro=self.miembros[0].id, id_cargo=self.cargo.id)
        self._guardar(id_miembro=self.miembros[2].id, id_cargo=self.cargo.id)
        datos = self._datos_organo(codigo="CE", cantidad_miembros="3", cantidad_ministro="1", cantidad_ancianos="0")
        datos.update(self._cargos([{"id": oc.id, "organo": self.organo.id, "cargo": self.cargo.id, "cantidad": "1"}], iniciales=1))
        r = self.client.post(reverse("gestion_organo_update", args=[self.organo.id]), datos)
        # ancianos = 0 es "sin distingo del tipo de miembro": no choca con el anciano vigente
        self.assertNotIn("cantidad_ancianos", r.context["form"].errors)
        self.assertIn("Hay 2 miembros vigentes", str(r.context["cargos_formset"].errors))

    def test_listado_muestra_composicion(self):
        self.organo.cantidad_ancianos = 2
        self.organo.elegible_asamblea = True
        self.organo.save()
        OrganoCargo.objects.create(organo=self.organo, cargo=self.vocal, cantidad=2)
        r = self.client.get(reverse("gestion_organo_list"))
        self.assertContains(r, "2 ancianos")
        self.assertContains(r, "2 Vocal")


#==================================
#            CONFIGURACIÓN DEL PRESBITERIO
#==================================
from .models import ConfiPresbiterio


class ConfiguracionPresbiterioTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("secre")
        self.presb = crear_presbiterio("Central")
        Usuario_presbiterio.objects.create(presbiterio=self.presb, usuario=self.user)
        self.client.force_login(self.user)
        s = self.client.session
        s.update({"presbiterio_id": self.presb.id})
        s.save()
        self.url = reverse("configuracion_presbiterio")

    def _datos(self, **extra):
        d = {"fecha_reporte": "2027-03-31", "cantidad_anios": "3", "periodo_miembros_organo": "4",
             "tipo_votacion_postulacion": "U", "voto_limitado": "2"}
        d.update(extra)
        return d

    def test_crea_y_luego_edita_el_unico_registro(self):
        r = self.client.get(self.url)
        self.assertTrue(r.context["nueva"])
        self.assertEqual([d for _, d in r.context["opciones_votacion"]][0][:20], "El elector dispone d")
        self.assertRedirects(self.client.post(self.url, self._datos()), self.url)
        self.assertEqual(ConfiPresbiterio.objects.filter(presbiterio=self.presb).count(), 1)
        self.client.post(self.url, self._datos(tipo_votacion_postulacion="L", voto_limitado="3", periodo_miembros_organo="2"))
        c = ConfiPresbiterio.objects.get(presbiterio=self.presb)       # sigue siendo uno solo
        self.assertEqual((c.tipo_votacion_postulacion, c.voto_limitado, c.periodo_miembros_organo), ("L", 3, 2))
        self.assertFalse(self.client.get(self.url).context["nueva"])

    def test_validaciones(self):
        r = self.client.post(self.url, self._datos(tipo_votacion_postulacion="L", voto_limitado="1", periodo_miembros_organo="0"))
        errores = r.context["form"].errors
        self.assertIn("voto_limitado", errores)
        self.assertIn("periodo_miembros_organo", errores)
        # con voto único, la cantidad de votos limitados no importa
        self.assertEqual(self.client.post(self.url, self._datos(voto_limitado="0")).status_code, 302)

    def test_valores_por_defecto(self):
        c = ConfiPresbiterio.objects.create(presbiterio=self.presb, fecha_reporte=datetime.date(2027, 3, 31))
        self.assertEqual((c.tipo_votacion_postulacion, c.voto_limitado, c.periodo_miembros_organo), ("U", 2, 3))

    def test_un_solo_registro_por_presbiterio_en_la_base(self):
        from django.db import IntegrityError, transaction as tx
        ConfiPresbiterio.objects.create(presbiterio=self.presb, fecha_reporte=datetime.date(2027, 3, 31))
        with self.assertRaises(IntegrityError), tx.atomic():
            ConfiPresbiterio.objects.create(presbiterio=self.presb, fecha_reporte=datetime.date(2027, 3, 31))

    def test_usuario_sin_presbiterio(self):
        self.client.force_login(User.objects.create_user("suelto"))
        self.assertEqual(self.client.get(self.url).status_code, 302)

    def test_periodo_se_ofrece_al_registrar_miembros_de_organo(self):
        ConfiPresbiterio.objects.create(presbiterio=self.presb, fecha_reporte=datetime.date(2027, 3, 31),
                                        periodo_miembros_organo=4)
        tipo = Tipo_organo.objects.create(organizacion=self.presb, codigo="CO", descripcion="Comisión")
        organo = Organo.objects.create(organizacion=self.presb, codigo="CE", descripcion="Educación", id_tipo=tipo)
        r = self.client.get(reverse("miembros_organo", args=[organo.id]))
        self.assertEqual(r.context["periodo_anios"], 4)
        self.assertContains(r, "const PERIODO_ANIOS = 4;")


#==================================
#            POSTULACIONES
#==================================
from . import organos as reglas_organo_t
from . import postulaciones as reglas_post
from . import votacion_postulacion as reglas_vpost
from .models import (Candidato, EleccionPostulacion, OrganoCargo, ProcesoVotacionPostulacion, VacantePostulacion,
                     VotoPostulacion)


class EscenarioPostulaciones(EscenarioMociones):
    """
    Órgano 'Junta' de postulación (2 ministros, 1 anciano) con 4 miembros vigentes:
    Ana (ministro) y Luis (anciano) cumplen período este año; Eva (anciano) y Pío (ministro) continúan.
    Sesión en curso con quórum y actividad 'Postulación'.
    """
    def setUp(self):
        super().setUp()
        hoy = reglas_organo_t.hoy()
        self.fin_este = hoy + datetime.timedelta(days=1)
        self.fin_luego = datetime.date(hoy.year + 2, 6, 30)
        self.eva = Miembro.objects.get(nombre="Eva")
        self.pio = self._miembro("Pío", "Díaz", self.ministro)
        self.rut = self._miembro("Rut", "Gil", self.ministro)
        self.tom = self._miembro("Tom", "Paz", self.anciano)
        tipo = Tipo_organo.objects.create(organizacion=self.presb, codigo="JU", descripcion="Junta")
        self.junta = Organo.objects.create(organizacion=self.presb, codigo="JD", descripcion="Junta directiva", id_tipo=tipo,
                                           elegible_asamblea=True, cantidad_miembros=4, cantidad_ministro=2, cantidad_ancianos=1)
        inicio = datetime.date(hoy.year - 3, 1, 1)
        self.mo = {m.nombre: Miembro_organo.objects.create(id_miembro=m, id_organo=self.junta, fecha_inicio=inicio, fecha_fin=f)
                   for m, f in ((self.ana, self.fin_este), (self.luis, self.fin_este),
                                (self.eva, self.fin_luego), (self.pio, self.fin_luego))}
        self._abrir_sesion()
        self.act_post = Sesion_asamblea.objects.create(codigo="7", descripcion="Postulación")
        self.client.post(reverse("cambiar_sesion"), {"sesion_id": self.act_post.id})

    def _guardar(self, ids):
        return self._post("postulacion_configurar", [self.asamblea.id], {"vacantes": ids})

    def _accion_p(self, accion, **datos):
        return self._post("postulacion_accion", [self.asamblea.id, accion], datos)

    def _pj(self, nombre, datos=None, cliente=None):
        return (cliente or self.client).post(reverse(nombre), _json.dumps(datos or {}), content_type="application/json")

    def _eleccion(self):
        return EleccionPostulacion.objects.get(asamblea=self.asamblea, organo=self.junta)

    def _preparar(self, candidatos=None):
        """Configura las 2 vacantes por defecto, postula y activa."""
        self._guardar([self.mo["Ana"].id, self.mo["Luis"].id])
        e = self._eleccion()
        for m in candidatos or (self.ana, self.rut, self.tom):
            self.assertEqual(self._accion_p("agregar", eleccion=e.id, miembro=m.id).status_code, 200)
        self.assertEqual(self._accion_p("activar", eleccion=e.id).status_code, 200)
        return e

    def _cliente_de(self, asistente):
        from django.test import Client
        c = Client()
        c.force_login(asistente.id_miembro.id_usuario)
        return c


class ConfigurarPostulacionesTests(EscenarioPostulaciones):
    def test_marca_por_defecto_quienes_cumplen_periodo(self):
        r = self.client.get(reverse("postulacion_configurar", args=[self.asamblea.id]))
        self.assertEqual(r.status_code, 200)
        org = r.context["datos"]["organos"][0]
        marcados = {m["nombre"]: (m["cumple"], m["seleccionado"]) for m in org["miembros"]}
        self.assertEqual(marcados["Ana Pérez"], (True, True))
        self.assertEqual(marcados["Eva Ruiz"], (False, False))
        self.assertFalse(r.context["datos"]["guardada"])

    def test_guardar_crea_vacantes_y_eleccion(self):
        r = self._guardar([self.mo["Ana"].id, self.mo["Luis"].id, self.mo["Eva"].id])
        self.assertEqual(r.status_code, 200)
        self.assertIn("3 postulaciones", r.json()["message"])
        self.assertEqual(VacantePostulacion.objects.filter(asamblea=self.asamblea).count(), 3)
        self.assertEqual(reglas_post.puestos(self._eleccion()), 3)
        self.assertTrue(r.json()["guardada"])
        # quitar todas elimina la elección (sin postulados)
        self._guardar([])
        self.assertFalse(EleccionPostulacion.objects.filter(asamblea=self.asamblea).exists())

    def test_por_cargo_crea_una_eleccion_por_cargo(self):
        pres, secr = Cargo_organo.objects.create(descripcion="Presidente"), Cargo_organo.objects.create(descripcion="Secretario")
        self.junta.eleccion_por_cargo = True
        self.junta.save()
        Miembro_organo.objects.filter(pk=self.mo["Ana"].pk).update(id_cargo=pres)
        Miembro_organo.objects.filter(pk=self.mo["Luis"].pk).update(id_cargo=secr)
        self._guardar([self.mo["Ana"].id, self.mo["Luis"].id])
        cargos = set(EleccionPostulacion.objects.filter(asamblea=self.asamblea).values_list("cargo__descripcion", flat=True))
        self.assertEqual(cargos, {"Presidente", "Secretario"})
        self.assertEqual({reglas_post.puestos(e) for e in EleccionPostulacion.objects.filter(asamblea=self.asamblea)}, {1})

    def test_no_acepta_ajenos_ni_cambios_tras_activar(self):
        otro = Miembro_organo.objects.create(id_miembro=self.rut, id_organo=self.organo,   # órgano sin postulación
                                             fecha_inicio=datetime.date(2020, 1, 1), fecha_fin=self.fin_este)
        self.assertEqual(self._guardar([otro.id]).status_code, 400)
        self._preparar()
        r = self._guardar([self.mo["Ana"].id])
        self.assertEqual(r.status_code, 400)
        self.assertIn("ya se activó", r.json()["message"])

    def test_no_quita_vacantes_con_postulados(self):
        self._guardar([self.mo["Ana"].id])
        self._accion_p("agregar", eleccion=self._eleccion().id, miembro=self.rut.id)
        r = self._guardar([])
        self.assertIn("ya tiene postulados", r.json()["message"])

    def test_asamblea_cerrada_no_se_gestiona(self):
        Asamblea.objects.filter(pk=self.asamblea.pk).update(id_estado=self.cerrada)
        self.assertEqual(self._guardar([self.mo["Ana"].id]).status_code, 400)
        for paso, nombre in (("configurar", "postulacion_configurar"), ("hacer", "postulacion_hacer")):
            r = self.client.get(reverse(nombre, args=[self.asamblea.id]))
            self.assertRedirects(r, reverse(f"postulacion_inicio_{paso}"), fetch_redirect_response=False)
        r = self.client.get(reverse("postulacion_inicio_configurar"))
        self.assertNotIn(self.asamblea, r.context["asambleas"])

    def test_selector_de_asamblea(self):
        r = self.client.get(reverse("postulacion_inicio_hacer"))
        self.assertIn(self.asamblea, r.context["asambleas"])
        r = self.client.get(reverse("postulacion_inicio_hacer"), {"asamblea": self.asamblea.id})
        self.assertRedirects(r, reverse("postulacion_hacer", args=[self.asamblea.id]), fetch_redirect_response=False)
        r = self.client.get(reverse("postulacion_configurar", args=[self.asamblea.id]))
        self.assertContains(r, 'id="pos-sel-asamblea"')


class HacerPostulacionesTests(EscenarioPostulaciones):
    def setUp(self):
        super().setUp()
        self._guardar([self.mo["Ana"].id, self.mo["Luis"].id])
        self.e = self._eleccion()

    def test_requisitos_lo_que_falta(self):
        # 2 ministros y 1 anciano; permanecen Pío (ministro) y Eva (anciana) → falta 1 ministro, 0 ancianos
        req = reglas_post.requisitos_organo(self.asamblea, self.junta)
        self.assertEqual((req["ministros"], req["ancianos"], req["permanecen"]), (1, 0, 2))
        alertas = reglas_post.faltantes(self.e)
        self.assertIn("Faltan 2 postulados para 2 puestos", alertas[0])
        self.assertIn("falta 1 ministro", alertas[1])

    def test_postular_y_validaciones(self):
        # quien permanece no es postulable; quien sale sí (reelección)
        r = self.client.get(reverse("postulacion_hacer", args=[self.asamblea.id]))
        disponibles = {m["nombre"] for m in r.context["datos"]["organos"][0]["elecciones"][0]["disponibles"]}
        self.assertIn("Ana Pérez", disponibles)
        self.assertNotIn("Pío Díaz", disponibles)
        self.assertEqual(self._accion_p("agregar", eleccion=self.e.id, miembro=self.pio.id).status_code, 400)
        self.assertEqual(self._accion_p("agregar", eleccion=self.e.id, miembro=self.tom.id).status_code, 200)
        r = self._accion_p("agregar", eleccion=self.e.id, miembro=self.tom.id)
        self.assertIn("ya está postulado", r.json()["message"])
        # aún falta: 1 postulado y 1 ministro → no se activa
        r = self._accion_p("activar", eleccion=self.e.id)
        self.assertIn("No se puede activar", r.json()["message"])
        self._accion_p("agregar", eleccion=self.e.id, miembro=self.luis.id)
        self.assertIn("falta 1 ministro", " ".join(reglas_post.faltantes(self.e)))
        r = self._accion_p("agregar", eleccion=self.e.id, miembro=self.rut.id)
        org = r.json()["organos"][0]
        self.assertEqual((org["postulados"], org["postulados_ministros"]), (3, 1))
        self.assertEqual(org["elecciones"][0]["alertas"], [])
        self.assertEqual(self._accion_p("activar", eleccion=self.e.id).status_code, 200)
        self.e.refresh_from_db()
        self.assertTrue(self.e.activa)
        # activa: no se cambian sus postulados
        c = self.e.candidatos.first()
        self.assertIn("está activa", self._accion_p("quitar", candidato=c.id).json()["message"])
        # el tablero muestra la postulación activa
        r = self.client.get(reverse("tablero_asamblea"))
        self.assertEqual(r.context["postulacion_activa"]["id"], self.e.id)
        self.assertContains(r, "EN VOTACIÓN")

    def test_activar_exige_quorum(self):
        for m in (self.ana, self.rut):
            self._accion_p("agregar", eleccion=self.e.id, miembro=m.id)
        self.sesion.cerrar(self.user)
        self.assertIn("sesión en curso", self._accion_p("activar", eleccion=self.e.id).json()["message"])


class VotacionPostulacionTests(EscenarioPostulaciones):
    def _habilitar(self):
        return self.client.post(reverse("cambiar_estado_votacion"))

    def test_sin_postulacion_activa_no_habilita(self):
        r = self._habilitar()
        self.assertIn("No hay postulación activa", r.json()["message"])
        r = self.client.get(reverse("tablero_asamblea"))
        self.assertTrue(r.context["actividad_es_postulacion"])
        self.assertContains(r, "No hay postulación activa")

    def test_regla_segun_configuracion(self):
        self.assertEqual(reglas_vpost.regla(self.asamblea, 3, 5), ("U", 1))
        cfg = ConfiPresbiterio.objects.create(presbiterio=self.presb, fecha_reporte=datetime.date(2027, 3, 31),
                                              tipo_votacion_postulacion="L", voto_limitado=2)
        self.assertEqual(reglas_vpost.regla(self.asamblea, 3, 5), ("L", 2))
        self.assertEqual(reglas_vpost.regla(self.asamblea, 2, 5), ("L", 1))   # menos votos que puestos
        cfg.tipo_votacion_postulacion = "A"
        cfg.save()
        self.assertEqual(reglas_vpost.regla(self.asamblea, 2, 5), ("A", 0))

    def test_manual_elige_a_los_mas_votados(self):
        e = self._preparar()
        self.assertTrue(self._habilitar().json()["habilita_votacion"])
        p = reglas_vpost.proceso_abierto(self.asamblea)
        self.assertEqual((p.eleccion_id, p.modalidad, p.puestos, p.tipo_votacion), (e.id, "M", 2, "U"))
        c = {x.miembro.nombre: x.id for x in e.candidatos.select_related("miembro")}
        r = self.client.get(reverse("tablero_asamblea"))
        self.assertContains(r, "ir-votacion-postulacion")
        # empate por el último puesto → no cierra
        r = self._pj("votacion_postulacion_registrar", {"votos": {c["Ana"]: 1, c["Rut"]: 1, c["Tom"]: 1}})
        self.assertIn("empate", r.json()["message"])
        # más votos que asistentes habilitados (3) → no cierra
        r = self._pj("votacion_postulacion_registrar", {"votos": {c["Ana"]: 4}})
        self.assertIn("asistentes habilitados", r.json()["message"])
        r = self._pj("votacion_postulacion_registrar", {"votos": {c["Ana"]: 2, c["Rut"]: 1, c["Tom"]: 0}, "en_blanco": 0})
        self.assertEqual(r.status_code, 200, r.content)
        self.assertIn("Elegidos: Ana Pérez, Rut Gil", r.json()["message"])
        e.refresh_from_db()
        self.assertTrue(e.votada and not e.activa)
        self.assertEqual(set(e.candidatos.filter(elegido=True).values_list("miembro__nombre", flat=True)), {"Ana", "Rut"})
        self.assertFalse(Asamblea.objects.get(pk=self.asamblea.pk).habilita_votacion)

    def test_sistema_voto_unico_y_cierre(self):
        e = self._preparar()
        self._habilitar()
        self._pj("votacion_postulacion_modalidad", {"modalidad": "S"})
        c = {x.miembro.nombre: x.id for x in e.candidatos.select_related("miembro")}
        a1, a2, a3 = (self._cliente_de(a) for a in self.asis)
        # el asistente ve la postulación en su módulo
        estado = a1.get(reverse("mi_votacion_estado")).json()
        self.assertEqual(estado["postulacion"]["eleccion"]["organo"], "Junta directiva")
        self.assertEqual(estado["postulacion"]["max_votos"], 1)
        r = self._pj("mi_votacion_votar", {"candidatos": [c["Ana"], c["Rut"]]}, a1)
        self.assertIn("como máximo 1", r.json()["message"])
        self.assertEqual(self._pj("mi_votacion_votar", {"candidatos": [c["Ana"]]}, a1).status_code, 200)
        self.assertIn("ya registró", self._pj("mi_votacion_votar", {"candidatos": [c["Rut"]]}, a1).json()["message"])
        self._pj("mi_votacion_votar", {"candidatos": [c["Rut"]]}, a2)
        self._pj("mi_votacion_votar", {"en_blanco": True}, a3)
        self.assertTrue(a3.get(reverse("mi_votacion_estado")).json()["mi_voto_postulacion"]["en_blanco"])
        # la mesa ve el conteo en vivo, pero no por quién votó cada uno
        p = self.client.get(reverse("votacion_postulacion_estado")).json()["proceso"]
        self.assertEqual({x["nombre"]: x["votos"] for x in p["candidatos"]}["Ana Pérez"], 1)
        self.assertEqual((p["votaron"], p["en_blanco"]), (3, 1))
        self.assertNotIn("opcion", p["votos"][0])
        # no se cambia la modalidad con votos
        self.assertEqual(self._pj("votacion_postulacion_modalidad", {"modalidad": "M"}).status_code, 400)
        r = self._pj("votacion_postulacion_registrar", {"nota": "Escrutinio"})
        self.assertEqual(r.status_code, 200, r.content)
        e.refresh_from_db()
        self.assertTrue(e.votada)
        self.assertEqual(Candidato.objects.get(pk=c["Ana"]).votos, 1)

    def test_aprobacion_y_limitado(self):
        ConfiPresbiterio.objects.create(presbiterio=self.presb, fecha_reporte=datetime.date(2027, 3, 31),
                                        tipo_votacion_postulacion="A")
        e = self._preparar()
        self._habilitar()
        self._pj("votacion_postulacion_modalidad", {"modalidad": "S"})
        ids = list(e.candidatos.values_list("id", flat=True))
        a1 = self._cliente_de(self.asis[0])
        self.assertEqual(self._pj("mi_votacion_votar", {"candidatos": ids}, a1).status_code, 200)
        self.assertEqual(VotoPostulacion.objects.get().candidatos.count(), 3)

    def test_reiniciar_y_cambiar_actividad_bloqueada(self):
        e = self._preparar()
        self._habilitar()
        self._pj("votacion_postulacion_modalidad", {"modalidad": "S"})
        c = e.candidatos.first()
        a1 = self._cliente_de(self.asis[0])
        self._pj("mi_votacion_votar", {"candidatos": [c.id]}, a1)
        # con la votación abierta no se cambia la actividad
        otra = Sesion_asamblea.objects.create(codigo="8", descripcion="Informes")
        r = self.client.post(reverse("cambiar_sesion"), {"sesion_id": otra.id})
        self.assertIn("votación en curso", r.json()["message"])
        r = self._pj("votacion_postulacion_reiniciar")
        self.assertEqual(r.json()["proceso"]["intento"], 2)
        self.assertEqual(r.json()["proceso"]["votaron"], 0)
        self.assertEqual(self._pj("mi_votacion_votar", {"candidatos": [c.id]}, a1).status_code, 200)
        self.assertTrue(ProcesoVotacionPostulacion.objects.get(intento=1).reiniciada)

    def test_deshabilitar_cancela(self):
        self._preparar()
        self._habilitar()
        self._habilitar()   # segundo clic: deshabilita
        self.assertTrue(ProcesoVotacionPostulacion.objects.get().cancelada)
        self.assertIsNone(reglas_vpost.proceso_abierto(self.asamblea))

    def test_calcular_elegidos(self):
        self.assertEqual(reglas_vpost.calcular_elegidos({1: 5, 2: 3, 3: 3, 4: 0}, 1), ([1], []))
        self.assertEqual(reglas_vpost.calcular_elegidos({1: 5, 2: 3, 3: 3}, 2), ([1], [2, 3]))
        self.assertEqual(reglas_vpost.calcular_elegidos({1: 2, 2: 0}, 2), ([1], []))   # sin votos no se elige


class SinDistingoTipoTests(EscenarioPostulaciones):
    """cantidad_ministro = 0 o cantidad_ancianos = 0: sin distingo del tipo de miembro."""
    def setUp(self):
        super().setUp()
        Organo.objects.filter(pk=self.junta.pk).update(cantidad_ministro=0, cantidad_ancianos=3)
        self.junta.refresh_from_db()

    def test_propiedad(self):
        self.assertTrue(self.junta.sin_distingo_tipo)
        self.junta.cantidad_ministro, self.junta.cantidad_ancianos = 2, 0
        self.assertTrue(self.junta.sin_distingo_tipo)
        self.junta.cantidad_ancianos = None
        self.assertFalse(self.junta.sin_distingo_tipo)

    def test_postulaciones_sin_requisito_por_tipo(self):
        self._guardar([self.mo["Ana"].id, self.mo["Luis"].id])
        e = self._eleccion()
        req = reglas_post.requisitos_organo(self.asamblea, self.junta)
        self.assertEqual((req["ministros"], req["ancianos"], req["sin_distingo_tipo"]), (0, 0, True))
        # basta con tantos postulados como puestos, de cualquier tipo
        for m in (self.rut, self.pio if False else self.ana):
            self._accion_p("agregar", eleccion=e.id, miembro=m.id)
        self.assertEqual(reglas_post.faltantes(e), [])
        self.assertEqual(self._accion_p("activar", eleccion=e.id).status_code, 200)

    def test_miembros_sin_cupo_por_tipo(self):
        from .forms import MiembroOrganoForm
        hoy = reglas_organo_t.hoy()
        # con cantidad_ministro = 0, igual se puede registrar un ministro (Rut)
        f = MiembroOrganoForm({"id_miembro": self.rut.id, "fecha_inicio": hoy.isoformat(),
                               "fecha_fin": (hoy + datetime.timedelta(days=400)).isoformat()}, organo=self.junta)
        f.is_valid()
        self.assertNotIn("ministros", " ".join(f.errors.get("id_miembro", [])))


class PuestosSinOcuparTests(EscenarioPostulaciones):
    """Un órgano con composición puede elegir miembros hasta completarla, aunque no tenga vigentes."""
    def test_organo_sin_miembros_vigentes(self):
        tipo = Tipo_organo.objects.create(organizacion=self.presb, codigo="CO", descripcion="Comisión")
        nuevo = Organo.objects.create(organizacion=self.presb, codigo="CN", descripcion="Comisión nueva", id_tipo=tipo,
                                      elegible_asamblea=True, cantidad_miembros=3)
        r = self.client.get(reverse("postulacion_configurar", args=[self.asamblea.id]))
        org = next(o for o in r.context["datos"]["organos"] if o["id"] == nuevo.id)
        self.assertEqual((org["miembros"], org["cupos_libres"]), ([], 3))
        r = self._guardar([])
        self.assertIn("3 postulaciones", r.json()["message"])
        e = EleccionPostulacion.objects.get(asamblea=self.asamblea, organo=nuevo)
        self.assertEqual(reglas_post.puestos(e), 3)

    def test_vacantes_mas_puestos_libres(self):
        Organo.objects.filter(pk=self.junta.pk).update(cantidad_miembros=6)   # 4 vigentes → 2 sin ocupar
        self._guardar([self.mo["Ana"].id])
        self.assertEqual(reglas_post.puestos(self._eleccion()), 3)
        self.assertEqual(reglas_post.requisitos_organo(self.asamblea, Organo.objects.get(pk=self.junta.pk))["sin_ocupar"], 2)

    def test_por_cargo_usa_cupo_de_cada_cargo(self):
        pres = Cargo_organo.objects.create(descripcion="Presidente")
        voc = Cargo_organo.objects.create(descripcion="Vocal")
        Organo.objects.filter(pk=self.junta.pk).update(eleccion_por_cargo=True, cantidad_miembros=7)
        OrganoCargo.objects.create(organo=self.junta, cargo=pres, cantidad=1)
        OrganoCargo.objects.create(organo=self.junta, cargo=voc, cantidad=2)
        Miembro_organo.objects.filter(pk=self.mo["Ana"].pk).update(id_cargo=voc)
        junta = Organo.objects.get(pk=self.junta.pk)
        # Presidente 1 libre, Vocal 1 libre, resto del total: 7 - 4 vigentes - 2 = 1 sin cargo
        self.assertEqual(reglas_organo_t.cupos_libres(junta), {pres.id: 1, voc.id: 1, None: 1})
        self._guardar([])
        puestos = {(e.cargo.descripcion if e.cargo_id else None): reglas_post.puestos(e)
                   for e in EleccionPostulacion.objects.filter(asamblea=self.asamblea, organo=junta)}
        self.assertEqual(puestos, {"Presidente": 1, "Vocal": 1, None: 1})

    def test_por_cargo_no_supera_el_total(self):
        # 4 vigentes sin cargo y total 4: aunque los cargos estén "vacíos", el órgano está completo
        pres = Cargo_organo.objects.create(descripcion="Presidente")
        Organo.objects.filter(pk=self.junta.pk).update(eleccion_por_cargo=True, cantidad_miembros=4)
        OrganoCargo.objects.create(organo=self.junta, cargo=pres, cantidad=1)
        self.assertEqual(reglas_organo_t.cupos_libres(Organo.objects.get(pk=self.junta.pk)), {})


class TipoVotacionPostulacionTests(EscenarioPostulaciones):
    """El módulo del asistente aplica el tipo de votación de ConfiPresbiterio."""
    def setUp(self):
        super().setUp()
        self.cfg = ConfiPresbiterio.objects.create(presbiterio=self.presb, fecha_reporte=datetime.date(2027, 3, 31))
        Organo.objects.filter(pk=self.junta.pk).update(cantidad_miembros=5)   # 2 salen + 1 sin ocupar = 3 puestos
        self.e = self._preparar(candidatos=(self.ana, self.rut, self.tom, self.luis))
        self.client.post(reverse("cambiar_estado_votacion"))
        self._pj("votacion_postulacion_modalidad", {"modalidad": "S"})
        self.a1 = self._cliente_de(self.asis[0])

    def _regla(self):
        p = self.a1.get(reverse("mi_votacion_estado")).json()["postulacion"]
        return p["tipo_votacion"], p["max_votos"], p["instruccion"]

    def test_cambio_de_configuracion_se_aplica_mientras_nadie_vota(self):
        self.assertEqual(self._regla()[:2], ("U", 1))
        self.cfg.tipo_votacion_postulacion = "A"
        self.cfg.save()
        self.assertEqual(self._regla()[:2], ("A", 0))
        self.cfg.tipo_votacion_postulacion, self.cfg.voto_limitado = "L", 2
        self.cfg.save()
        tipo, maximo, instr = self._regla()
        self.assertEqual((tipo, maximo), ("L", 2))
        self.assertIn("menos que los 3 puestos", instr)
        ids = list(self.e.candidatos.values_list("id", flat=True))
        self.assertIn("como máximo 2", self._pj("mi_votacion_votar", {"candidatos": ids[:3]}, self.a1).json()["message"])
        self.assertEqual(self._pj("mi_votacion_votar", {"candidatos": ids[:2]}, self.a1).status_code, 200)
        # con votos registrados la regla queda fija
        self.cfg.tipo_votacion_postulacion = "U"
        self.cfg.save()
        self.assertEqual(self._regla()[:2], ("L", 2))
        # al reiniciar, el nuevo intento toma la configuración vigente
        self.assertEqual(self._pj("votacion_postulacion_reiniciar").json()["proceso"]["tipo_votacion"], "U")


#==================================
#            RECIBIR INFORMES
#==================================
import shutil
import tempfile
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from . import informes as reglas_informe
from .models import ArchivoInforme, InformeAsamblea, ProcesoVotacion

MEDIA_PRUEBAS = tempfile.mkdtemp(prefix="informes_pruebas_")


@override_settings(MEDIA_ROOT=MEDIA_PRUEBAS)
class InformesTests(EscenarioMociones):
    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(MEDIA_PRUEBAS, ignore_errors=True)

    def setUp(self):
        super().setUp()
        self._abrir_sesion()
        self.act = Sesion_asamblea.objects.create(codigo="9", descripcion="Recibir informes de los comités")
        self.client.post(reverse("cambiar_sesion"), {"sesion_id": self.act.id})
        self.eva = Miembro.objects.get(nombre="Eva")   # anciana

    def _archivo(self, nombre="informe.pdf", contenido=b"%PDF-1.4 prueba"):
        return SimpleUploadedFile(nombre, contenido, content_type="application/pdf")

    def _accion(self, accion, archivos=(), **campos):
        datos = dict(campos)
        if archivos:
            datos["archivos"] = list(archivos)
        return self.client.post(reverse("informe_accion", args=[self.asamblea.id, accion]), datos)

    def _crear_organo(self, **extra):
        r = self._accion("crear", [self._archivo()], tipo="organo", presentador=self.organo.id, titulo="Informe anual", **extra)
        self.assertEqual(r.status_code, 200, r.content)
        return InformeAsamblea.objects.latest("id")

    def test_presentadores(self):
        r = self.client.get(reverse("informes_asamblea", args=[self.asamblea.id]))
        self.assertEqual(r.status_code, 200)
        miembros = {m["nombre"] for m in r.context["datos"]["miembros"]}
        self.assertIn("Ana Pérez", miembros)          # ministra
        self.assertNotIn("Eva Ruiz", miembros)        # anciana sin 'presenta_informe'
        Miembro.objects.filter(pk=self.eva.pk).update(presenta_informe=True)
        self.assertIn("Eva Ruiz", {m.nombre_completo for m in reglas_informe.miembros_que_informan(self.asamblea)})
        self.assertIn(str(self.organo), {o["nombre"] for o in r.context["datos"]["organos"]})

    def test_crear_exige_archivo_y_guarda_en_su_carpeta(self):
        r = self._accion("crear", tipo="organo", presentador=self.organo.id)
        self.assertIn("al menos un archivo", r.json()["message"])
        r = self._accion("crear", [self._archivo("virus.exe")], tipo="organo", presentador=self.organo.id)
        self.assertIn("no permitido", r.json()["message"])
        r = self._accion("crear", [self._archivo(), self._archivo("Anexo financiero.xlsx", b"x")],
                         tipo="organo", presentador=self.organo.id, titulo="Informe anual")
        self.assertEqual(r.status_code, 200, r.content)
        inf = InformeAsamblea.objects.get()
        rutas = [a.archivo.name for a in inf.archivos.all()]
        self.assertEqual(len(rutas), 2)
        self.assertTrue(rutas[0].startswith(f"informes/presbiterio_{self.presb.id}/asamblea_{self.asamblea.id}/organos/"))
        self.assertIn(f"informe{inf.id}_2_anexo-financiero.xlsx", rutas[1])
        # varios informes por órgano y por miembro
        self._crear_organo()
        r = self._accion("crear", [self._archivo()], tipo="miembro", presentador=self.ana.id)
        self.assertEqual(r.status_code, 200)
        self.assertIn("/miembros/", InformeAsamblea.objects.get(miembro=self.ana).archivos.first().archivo.name)
        org = next(o for o in r.json()["organos"] if o["id"] == self.organo.id)
        self.assertEqual(len(org["informes"]), 2)
        # un miembro que no presenta informe
        self.assertEqual(self._accion("crear", [self._archivo()], tipo="miembro", presentador=self.eva.id).status_code, 400)

    def test_descarga_protegida(self):
        inf = self._crear_organo()
        a = inf.archivos.first()
        r = self.client.get(reverse("informe_archivo", args=[a.id]))
        self.assertEqual(r.status_code, 200)
        self.assertEqual(b"".join(r.streaming_content), b"%PDF-1.4 prueba")
        otro = User.objects.create_user("ajeno")
        otro_presb = crear_presbiterio("Otro")
        Usuario_presbiterio.objects.create(presbiterio=otro_presb, usuario=otro)
        self.client.force_login(otro)
        s = self.client.session; s["presbiterio_id"] = otro_presb.id; s.save()
        self.assertEqual(self.client.get(reverse("informe_archivo", args=[a.id])).status_code, 404)

    def test_archivos_y_eliminar(self):
        inf = self._crear_organo()
        self._accion("archivos", [self._archivo("b.docx", b"y")], informe=inf.id)
        self.assertEqual(inf.archivos.count(), 2)
        primero = inf.archivos.first()
        self.assertEqual(self._accion("quitar_archivo", archivo=primero.id).status_code, 200)
        r = self._accion("quitar_archivo", archivo=inf.archivos.first().id)
        self.assertIn("al menos un archivo", r.json()["message"])
        self.assertEqual(self._accion("eliminar", informe=inf.id).status_code, 200)
        self.assertFalse(InformeAsamblea.objects.exists())

    def test_recibir_votar_y_cerrar(self):
        inf = self._crear_organo()
        r = self.client.get(reverse("tablero_asamblea"))
        self.assertTrue(r.context["actividad_es_informe"])
        self.assertContains(r, "No se está recibiendo ningún informe")
        self.assertIn("No hay informe en recepción", self.client.post(reverse("cambiar_estado_votacion")).json()["message"])
        self.assertEqual(self._accion("activar", informe=inf.id).status_code, 200)
        r = self.client.get(reverse("tablero_asamblea"))
        self.assertContains(r, "Se está recibiendo el informe de órgano")
        self.assertTrue(self.client.post(reverse("cambiar_estado_votacion")).json()["habilita_votacion"])
        p = ProcesoVotacion.objects.get()
        self.assertEqual((p.informe_id, p.mocion_id), (inf.id, None))
        # con la votación abierta, el informe no se modifica
        self.assertIn("en votación", self._accion("archivos", [self._archivo()], informe=inf.id).json()["message"])
        # el asistente vota a favor / en contra / en blanco desde su módulo
        self.client.post(reverse("votacion_modalidad"), _json.dumps({"modalidad": "S"}), content_type="application/json")
        from django.test import Client
        c = Client(); c.force_login(self.asis[0].id_miembro.id_usuario)
        estado = c.get(reverse("mi_votacion_estado")).json()
        self.assertIn("Informe de", estado["proceso"]["mocion"]["titulo"])
        r = c.post(reverse("mi_votacion_votar"), _json.dumps({"opcion": "a_favor"}), content_type="application/json")
        self.assertEqual(r.status_code, 200, r.content)
        r = self.client.post(reverse("votacion_registrar"), _json.dumps({"aprobada": True}), content_type="application/json")
        self.assertEqual(r.status_code, 200, r.content)
        inf.refresh_from_db()
        self.assertTrue(inf.votada and inf.aprobada and not inf.activa)
        self.assertIn("Aprobado: 1 a favor", inf.resultado)
        self.assertIsNone(ProcesoVotacion.objects.filter(abierta=True).first())

    def test_manual_unanimidad_y_reiniciar(self):
        inf = self._crear_organo()
        self._accion("activar", informe=inf.id)
        self.client.post(reverse("cambiar_estado_votacion"))
        r = self.client.post(reverse("votacion_reiniciar"))
        self.assertEqual(r.json()["proceso"]["intento"], 2)
        r = self.client.post(reverse("votacion_registrar"), _json.dumps({"unanimidad": True}), content_type="application/json")
        self.assertEqual(r.status_code, 200, r.content)
        inf.refresh_from_db()
        self.assertEqual(inf.resultado, "Aprobado por unanimidad.")

    def test_recibir_exige_quorum_y_sin_votacion_abierta(self):
        inf = self._crear_organo()
        self.sesion.cerrar(self.user)
        self.assertIn("sesión en curso", self._accion("activar", informe=inf.id).json()["message"])


class DesbloquearVotacionTests(EscenarioPostulaciones):
    def test_lista_y_desbloquea_una_votacion(self):
        e = self._preparar()
        self.client.post(reverse("cambiar_estado_votacion"))
        r = self.client.get(reverse("configuracion_presbiterio"))
        items = r.context["votaciones_en_curso"]
        self.assertEqual([(i["tipo"], i["asunto"]) for i in items], [("Postulación", "Junta directiva")])
        self.assertContains(r, "Desbloquear")
        r = self.client.post(reverse("desbloquear_votacion"), {"clave": items[0]["clave"]})
        self.assertEqual(r.status_code, 302)
        p = ProcesoVotacionPostulacion.objects.get()
        self.assertTrue(p.cancelada and not p.abierta)
        self.assertFalse(Asamblea.objects.get(pk=self.asamblea.pk).habilita_votacion)
        e.refresh_from_db()
        self.assertTrue(e.activa)    # la postulación sigue activa: se puede volver a votar
        self.assertEqual(self.client.get(reverse("configuracion_presbiterio")).context["votaciones_en_curso"], [])
        self.assertTrue(self.client.post(reverse("cambiar_estado_votacion")).json()["habilita_votacion"])

    def test_desbloquear_todas_y_bandera_huerfana(self):
        Asamblea.objects.filter(pk=self.asamblea.pk).update(habilita_votacion=True)   # sin proceso abierto
        items = reglas_votacion_t.votaciones_en_curso(self.presb.id)
        self.assertEqual(items[0]["tipo"], "Votación habilitada")
        self.client.post(reverse("desbloquear_votacion"))
        self.assertFalse(Asamblea.objects.get(pk=self.asamblea.pk).habilita_votacion)

    def test_no_toca_otro_presbiterio(self):
        e = self._preparar()
        self.client.post(reverse("cambiar_estado_votacion"))
        clave = reglas_votacion_t.votaciones_en_curso(self.presb.id)[0]["clave"]
        otro = crear_presbiterio("Otro")
        self.assertEqual(reglas_votacion_t.votaciones_en_curso(otro.id), [])
        from django.core.exceptions import ValidationError as VE
        with self.assertRaises(VE):
            reglas_votacion_t.desbloquear(otro.id, self.user, clave)
        self.assertTrue(ProcesoVotacionPostulacion.objects.get().abierta)


from . import votacion as reglas_votacion_t


@override_settings(MEDIA_ROOT=MEDIA_PRUEBAS)
class DocumentosAsambleaTests(EscenarioMociones):
    def _subir(self, **datos):
        return self.client.post(reverse("documentos_asamblea", args=[self.asamblea.id]), datos)

    def _f(self, nombre="acta.pdf", contenido=b"%PDF acta"):
        return SimpleUploadedFile(nombre, contenido)

    def test_acta_unica_se_reemplaza(self):
        from .models import DocumentoAsamblea
        self.assertEqual(self.client.get(reverse("documentos_asamblea", args=[self.asamblea.id])).status_code, 200)
        self._subir(accion="acta", archivo=self._f("Acta final.pdf"))
        acta = DocumentoAsamblea.objects.get(tipo="A")
        self.assertIn(f"asambleas/presbiterio_{self.presb.id}/asamblea_{self.asamblea.id}/acta/acta_asamblea", acta.archivo.name)
        self.assertTrue(acta.archivo.name.endswith("acta-final.pdf"))
        self._subir(accion="acta", archivo=self._f("Acta corregida.pdf", b"v2"))
        self.assertEqual(DocumentoAsamblea.objects.filter(tipo="A").count(), 1)
        nueva = DocumentoAsamblea.objects.get(tipo="A")
        self.assertEqual(nueva.nombre_original, "Acta corregida.pdf")
        r = self.client.get(reverse("documento_asamblea", args=[nueva.id]))
        self.assertEqual(b"".join(r.streaming_content), b"v2")

    def test_varios_soportes_validacion_y_eliminar(self):
        from .models import DocumentoAsamblea
        r = self._subir(accion="soportes", descripcion="Anexos", archivos=[self._f("lista.xlsx", b"1"), self._f("foto.jpg", b"2")])
        self.assertEqual(r.status_code, 302)
        self.assertEqual(DocumentoAsamblea.objects.filter(tipo="S").count(), 2)
        self.assertIn("/soportes/soporte_lista.xlsx", DocumentoAsamblea.objects.get(nombre_original="lista.xlsx").archivo.name)
        r = self.client.post(reverse("documentos_asamblea", args=[self.asamblea.id]),
                             {"accion": "soportes", "archivos": [self._f("x.exe")]}, follow=True)
        self.assertContains(r, "no permitido")
        d = DocumentoAsamblea.objects.filter(tipo="S").first()
        self._subir(accion="eliminar", documento=d.id)
        self.assertEqual(DocumentoAsamblea.objects.filter(tipo="S").count(), 1)

    def test_asamblea_cerrada_y_otro_presbiterio(self):
        from .models import DocumentoAsamblea
        Asamblea.objects.filter(pk=self.asamblea.pk).update(id_estado=self.cerrada)
        self._subir(accion="acta", archivo=self._f())      # el acta se carga también con la asamblea cerrada
        doc = DocumentoAsamblea.objects.get()
        otro = User.objects.create_user("ajeno2")
        otro_presb = crear_presbiterio("Otro2")
        Usuario_presbiterio.objects.create(presbiterio=otro_presb, usuario=otro)
        self.client.force_login(otro)
        s = self.client.session; s["presbiterio_id"] = otro_presb.id; s.save()
        self.assertEqual(self.client.get(reverse("documento_asamblea", args=[doc.id])).status_code, 404)
        self.assertEqual(self.client.get(reverse("documentos_asamblea", args=[self.asamblea.id])).status_code, 404)


#==================================
#            ACTAS DE LOS ÓRGANOS
#==================================
from .models import Acta, ArchivoActa


@override_settings(MEDIA_ROOT=MEDIA_PRUEBAS)
class ActasOrganoTests(EscenarioMociones):
    def setUp(self):
        super().setUp()
        hoy = reglas_organo_t.hoy()
        self.secretario = Cargo_organo.objects.create(codigo="SE", descripcion="Secretario")
        self.moderador = Cargo_organo.objects.create(codigo="XX", descripcion="Moderadora")   # se reconoce por el nombre
        self.vocal = Cargo_organo.objects.create(codigo="VO", descripcion="Vocal")
        fin = hoy + datetime.timedelta(days=300)
        Miembro_organo.objects.create(id_miembro=self.ana, id_organo=self.organo, id_cargo=self.secretario,
                                      fecha_inicio=datetime.date(2024, 1, 1), fecha_fin=fin)
        Miembro_organo.objects.create(id_miembro=self.luis, id_organo=self.organo, id_cargo=self.vocal,
                                      fecha_inicio=datetime.date(2024, 1, 1), fecha_fin=fin)
        self.u_ana, self.u_luis = self.ana.id_usuario, self.luis.id_usuario
        self.client.force_login(self.u_ana)

    def _crear(self, **extra):
        datos = {"fecha": "2026-11-20", "tipo_reunion": "O", "modalidad": "P", "titulo": "Reunión ordinaria",
                 "asunto": "Informe de tesorería", "hora_inicio": "18:00", "hora_fin": "20:00", "lugar": "Templo"}
        datos.update(extra)
        return self.client.post(reverse("acta_create", args=[self.organo.id]), datos)

    def _f(self, nombre="acta.pdf", contenido=b"%PDF acta"):
        return SimpleUploadedFile(nombre, contenido)

    def test_solo_secretario_o_moderador(self):
        r = self.client.get(reverse("organo_acta_list"))
        self.assertEqual([o.id for o in r.context["organos"]], [self.organo.id])
        self.assertEqual(self.client.get(reverse("acta_list", args=[self.organo.id])).status_code, 200)
        self.client.force_login(self.u_luis)                       # vocal
        self.assertEqual(list(self.client.get(reverse("organo_acta_list")).context["organos"]), [])
        self.assertEqual(self.client.get(reverse("acta_list", args=[self.organo.id])).status_code, 403)
        self.assertEqual(self._crear().status_code, 403)
        # cargo de moderador (reconocido por el nombre) sí gestiona
        Miembro_organo.objects.filter(id_miembro=self.luis).update(id_cargo=self.moderador)
        self.assertEqual(self.client.get(reverse("acta_list", args=[self.organo.id])).status_code, 200)
        # período vencido: ya no gestiona
        Miembro_organo.objects.filter(id_miembro=self.luis).update(fecha_fin=datetime.date(2025, 1, 1))
        self.assertEqual(self.client.get(reverse("acta_list", args=[self.organo.id])).status_code, 403)

    def test_numero_automatico_por_organo(self):
        self.assertNotIn("numero", self.client.get(reverse("acta_create", args=[self.organo.id])).context["form"].fields)
        self._crear(); self._crear(numero=99)                     # el número enviado se ignora
        self.assertEqual(list(Acta.objects.filter(id_organo=self.organo).values_list("numero", flat=True).order_by("numero")), [1, 2])
        tipo = Tipo_organo.objects.create(organizacion=self.presb, codigo="OT", descripcion="Otro")
        otro = Organo.objects.create(organizacion=self.presb, codigo="O2", descripcion="Otro órgano", id_tipo=tipo)
        Miembro_organo.objects.create(id_miembro=self.ana, id_organo=otro, id_cargo=self.secretario,
                                      fecha_inicio=datetime.date(2024, 1, 1))
        self.client.post(reverse("acta_create", args=[otro.id]), {"fecha": "2026-11-21", "tipo_reunion": "E",
                                                                  "modalidad": "V", "titulo": "Extraordinaria"})
        self.assertEqual(Acta.objects.get(id_organo=otro).numero, 1)
        r = self._crear(hora_inicio="20:00", hora_fin="19:00")
        self.assertIn("hora_fin", r.context["form"].errors)

    def test_archivo_del_acta_y_soportes(self):
        self._crear()
        acta = Acta.objects.get()
        url = reverse("archivo_subir", args=[acta.id])
        self.client.post(url, {"accion": "acta", "archivo": self._f("Acta reunión.pdf")})
        self.client.post(url, {"accion": "acta", "archivo": self._f("Acta corregida.pdf", b"v2")})   # reemplaza
        principal = ArchivoActa.objects.get(id_acta=acta, principal=True)
        self.assertEqual(principal.nombre_original, "Acta corregida.pdf")
        self.assertIn(f"actas/presbiterio_{self.presb.id}/", principal.archivo.name)
        self.assertIn("/acta_1/acta_1_2026-11-20_acta-corregida.pdf", principal.archivo.name)
        self.client.post(url, {"accion": "soportes", "descripcion": "Anexos",
                               "archivos": [self._f("lista.xlsx", b"1"), self._f("foto.jpg", b"2")]})
        self.assertEqual(ArchivoActa.objects.filter(id_acta=acta, principal=False).count(), 2)
        r = self.client.get(reverse("acta_archivo", args=[principal.id]))
        self.assertEqual(b"".join(r.streaming_content), b"v2")
        r = self.client.get(reverse("acta_detail", args=[acta.id]))
        self.assertEqual(len(r.context["soportes"]), 2)
        self.client.force_login(self.u_luis)                      # vocal: no descarga
        self.assertEqual(self.client.get(reverse("acta_archivo", args=[principal.id])).status_code, 403)

    def test_confirmar_bloquea_cambios(self):
        self._crear()
        acta = Acta.objects.get()
        r = self.client.post(reverse("acta_confirmar", args=[acta.id]), follow=True)
        self.assertContains(r, "Cargue el archivo del acta")
        self.client.post(reverse("archivo_subir", args=[acta.id]), {"accion": "acta", "archivo": self._f()})
        self.client.post(reverse("acta_confirmar", args=[acta.id]))
        acta.refresh_from_db()
        self.assertTrue(acta.confirmada)
        r = self.client.post(reverse("archivo_subir", args=[acta.id]), {"accion": "soportes", "archivos": [self._f()]}, follow=True)
        self.assertContains(r, "está confirmada")
        self.assertEqual(self.client.get(reverse("acta_update", args=[self.organo.id, acta.id])).status_code, 403)
        self.client.post(reverse("acta_desconfirmar", args=[acta.id]))
        self.client.post(reverse("acta_delete", args=[acta.id]))
        self.assertFalse(Acta.objects.exists())


#==================================
#            MODERADORES DE IGLESIAS
#==================================
from base.models import Categoria_iglesia, Iglesia
from .models import ArchivoReporteModeracion, ModeracionIglesia, ReporteModeracion


@override_settings(MEDIA_ROOT=MEDIA_PRUEBAS)
class ModeradoresIglesiasTests(EscenarioMociones):
    def setUp(self):
        super().setUp()
        cat = Categoria_iglesia.objects.create(presbiterio=self.presb, descripcion="IGLESIA")
        mision = Categoria_iglesia.objects.create(presbiterio=self.presb, descripcion="Misión")
        self.ig = Iglesia.objects.create(presbiterio=self.presb, nombre="Iglesia Central", categoria=cat)
        Iglesia.objects.create(presbiterio=self.presb, nombre="Misión Norte", categoria=mision)
        Iglesia.objects.create(presbiterio=self.presb, nombre="Iglesia cerrada", categoria=cat, activa=False)
        self.pio = self._miembro("Pío", "Díaz", self.ministro)

    def _asignar(self, miembro, **extra):
        return self.client.post(reverse("moderadores_asignacion"), {"iglesia": self.ig.id, "accion": "asignar",
                                                                     "miembro": miembro.id, **extra}, follow=True)

    def _f(self, nombre="informe.pdf", contenido=b"%PDF"):
        return SimpleUploadedFile(nombre, contenido)

    def test_lista_y_ministros(self):
        r = self.client.get(reverse("moderadores_asignacion"))
        self.assertEqual([f["iglesia"].nombre for f in r.context["filas"]], ["Iglesia Central"])
        self.assertEqual({m.nombre for m in r.context["ministros"]}, {"Ana", "Pío"})
        self.assertEqual(r.context["sin_moderador"], 1)

    def test_asignar_cambiar_quitar_con_historial(self):
        self.assertContains(self._asignar(self.luis), "Seleccione un ministro")          # anciano
        self.assertContains(self._asignar(self.ana), "es ahora el moderador")
        self.assertContains(self._asignar(self.ana), "ya es el moderador")
        self._asignar(self.pio)
        hist = list(ModeracionIglesia.objects.filter(iglesia=self.ig).order_by("id"))
        self.assertEqual(len(hist), 2)
        self.assertIsNotNone(hist[0].fecha_fin)
        self.assertIn("Cambio de moderador a Pío Díaz", hist[0].motivo_fin)
        self.assertIsNone(hist[1].fecha_fin)
        self.client.post(reverse("moderadores_asignacion"), {"iglesia": self.ig.id, "accion": "quitar"})
        self.assertFalse(ModeracionIglesia.objects.filter(iglesia=self.ig, fecha_fin__isnull=True).exists())
        r = self.client.get(reverse("moderadores_historial", args=[self.ig.id]))
        self.assertEqual(len(r.context["historial"]), 2)
        self.assertEqual(self.client.get(reverse("moderadores_asignacion")).context["filas"][0]["num_moderadores"], 2)

    def test_moderador_registra_reportes(self):
        self._asignar(self.ana)
        admin = self.client
        from django.test import Client
        c = Client(); c.force_login(self.ana.id_usuario)
        r = c.get(reverse("mis_iglesias_moderadas"))
        mod = r.context["moderaciones"][0]
        self.assertEqual(mod.iglesia, self.ig)
        url = reverse("mis_iglesias_moderadas")
        base = {"accion": "reporte", "moderacion": mod.id, "fecha": "2026-11-30", "descripcion": "Visita pastoral"}
        self.assertContains(c.post(url, base, follow=True), "Cargue el archivo del informe")
        self.assertContains(c.post(url, {**base, "fecha": "2099-01-01", "informe": self._f()}, follow=True), "no puede ser futura")
        c.post(url, {**base, "informe": self._f("Informe visita.pdf"), "soportes": [self._f("foto.jpg", b"1"), self._f("lista.xlsx", b"2")]})
        rep = ReporteModeracion.objects.get()
        self.assertEqual(rep.archivos.filter(principal=True).count(), 1)
        self.assertEqual(rep.archivos.filter(principal=False).count(), 2)
        informe = rep.archivos.get(principal=True)
        self.assertEqual(informe.archivo.name,
                         f"iglesias/{self.ig.codigo}/moderacion/reporte_{rep.id}_2026-11-30/informe_informe-visita.pdf")
        c.post(url, {"accion": "soportes", "reporte": rep.id, "soportes": [self._f("acta.docx", b"3")]})
        self.assertEqual(rep.archivos.count(), 4)
        # descargan el moderador y el presbiterio; otro usuario no
        self.assertEqual(c.get(reverse("moderacion_archivo", args=[informe.id])).status_code, 200)
        self.assertEqual(admin.get(reverse("moderacion_archivo", args=[informe.id])).status_code, 200)
        otro = Client(); otro.force_login(self.luis.id_usuario)
        self.assertEqual(otro.get(reverse("moderacion_archivo", args=[informe.id])).status_code, 404)
        self.assertEqual(list(otro.get(url).context["moderaciones"]), [])
        # al cambiar de moderador, Ana ya no ve la iglesia y su reporte queda en el historial
        self._asignar(self.pio)
        self.assertEqual(list(c.get(url).context["moderaciones"]), [])
        self.assertEqual(c.post(url, {"accion": "eliminar", "reporte": rep.id}).status_code, 404)
        hist = admin.get(reverse("moderadores_historial", args=[self.ig.id])).context["historial"]
        self.assertEqual(sum(len(m.reportes.all()) for m in hist), 1)


#==================================
#            REPORTES DE HISTORIAL
#==================================
from .models import ProcesoVotacion, VotoAsistente


@override_settings(MEDIA_ROOT=MEDIA_PRUEBAS)
class ReportesHistorialTests(EscenarioMociones):
    def setUp(self):
        super().setUp()
        self._abrir_sesion()   # Ana, Luis y Eva asociados al quórum de la sesión 1
        self._crear(titulo="Comprar sillas", descripcion="Para el templo")
        self.mocion = Mocion.objects.get(titulo="Comprar sillas")
        from . import mociones as rm
        Mocion.objects.filter(pk=self.mocion.pk).update(votada=True, id_estado=rm.estado(("Aprobada", "AP")))
        self.mocion.refresh_from_db()
        p = ProcesoVotacion.objects.create(mocion=self.mocion, sesion=self.sesion, modalidad="S", abierta=False,
                                           inicio=timezone.now())
        VotoAsistente.objects.create(proceso=p, asistente=self.asis[0], a_favor=1)

    def test_asambleas_filtros_y_asistentes(self):
        r = self.client.get(reverse("reporte_asambleas"), {"numero": self.asamblea.numero, "q": self.asamblea.titulo[:5]})
        self.assertEqual(list(r.context["pagina"]), [self.asamblea])
        self.assertEqual(self.client.get(reverse("reporte_asambleas"), {"numero": 999}).context["pagina"].paginator.count, 0)
        self.assertEqual(self.client.get(reverse("reporte_asambleas"), {"hasta": "2000-01-01"}).context["pagina"].paginator.count, 0)
        r = self.client.get(reverse("reporte_asamblea_asistentes", args=[self.asamblea.id]))
        fila = next(f for f in r.context["filas"] if f["asistente"].id == self.asis[0].id)
        self.assertEqual([s.id for s in fila["sesiones"]], [self.sesion.id])
        self.assertEqual(fila["votos"][0]["asunto"], "Comprar sillas")
        self.assertEqual(fila["votos"][0]["voto"], "A favor")
        self.assertContains(r, "Sesión 1")

    def test_asistentes(self):
        ana = self.asis[0].id_miembro
        r = self.client.get(reverse("reporte_asistentes"), {"apellido": ana.apellido})
        miembros = list(r.context["pagina"])
        self.assertEqual(miembros, [ana])
        self.assertEqual(miembros[0].asistencias[0]["votos"][0]["tipo"], "Moción")
        r = self.client.get(reverse("reporte_asistentes"), {"tipo": self.anciano.id})
        self.assertNotIn(ana, list(r.context["pagina"]))

    def test_mociones(self):
        r = self.client.get(reverse("reporte_mociones"), {"resultado": "aprobada", "numero": self.asamblea.numero})
        self.assertEqual(list(r.context["pagina"]), [self.mocion])
        self.assertEqual(self.client.get(reverse("reporte_mociones"), {"resultado": "no_aprobada"}).context["pagina"].paginator.count, 0)
        self.assertEqual(self.client.get(reverse("reporte_mociones"), {"q": "sillas"}).context["pagina"].paginator.count, 1)

    def test_organos_y_actas(self):
        from .models import Estado_organo
        activo = Estado_organo.objects.create(codigo="AC", descripcion="Activo")
        inactivo = Estado_organo.objects.create(codigo="IN", descripcion="Inactivo")
        Organo.objects.filter(pk=self.organo.pk).update(id_estado=activo)
        tipo = Tipo_organo.objects.create(organizacion=self.presb, codigo="X", descripcion="X")
        Organo.objects.create(organizacion=self.presb, codigo="VI", descripcion="Viejo", id_tipo=tipo, id_estado=inactivo)
        acta = Acta.objects.create(id_organo=self.organo, numero=1, fecha=datetime.date(2026, 1, 5), titulo="Primera",
                                   id_miembro=self.ana, confirmada=True)
        archivo = ArchivoActa(id_acta=acta, id_organo=self.organo, principal=True, nombre_original="a.pdf")
        archivo.archivo.save("a.pdf", SimpleUploadedFile("a.pdf", b"pdf"), save=True)
        borrador = Acta.objects.create(id_organo=self.organo, numero=2, fecha=datetime.date(2026, 2, 5), titulo="Borrador",
                                       id_miembro=self.ana)
        archivo_borrador = ArchivoActa(id_acta=borrador, id_organo=self.organo, principal=True, nombre_original="b.pdf")
        archivo_borrador.archivo.save("b.pdf", SimpleUploadedFile("b.pdf", b"pdf"), save=True)
        # Un borrador no se lista ni se descarga desde el reporte (el usuario no gestiona el órgano)
        self.assertEqual(self.client.get(reverse("reporte_acta_archivo", args=[archivo_borrador.id])).status_code, 404)
        r = self.client.get(reverse("reporte_organos"))
        self.assertEqual([o.descripcion for o in r.context["organos"]], [self.organo.descripcion])
        self.assertEqual(len(r.context["organos"][0].actas), 1)
        self.assertEqual(len(self.client.get(reverse("reporte_organos"), {"estado": ""}).context["organos"]), 2)
        self.assertEqual(self.client.get(reverse("reporte_acta_archivo", args=[archivo.id])).status_code, 200)
        from django.test import Client
        c = Client(); c.force_login(self.luis.id_usuario)   # sin presbiterio en sesión ni cargo
        self.assertEqual(c.get(reverse("reporte_acta_archivo", args=[archivo.id])).status_code, 404)

    def test_moderadores_solo_evangelismo(self):
        from base.models import Categoria_iglesia, Iglesia
        from .models import ModeracionIglesia, ReporteModeracion
        cat = Categoria_iglesia.objects.create(presbiterio=self.presb, descripcion="Iglesia")
        ig = Iglesia.objects.create(presbiterio=self.presb, nombre="Central", categoria=cat)
        mod = ModeracionIglesia.objects.create(iglesia=ig, moderador=self.ana, fecha_inicio=datetime.date(2026, 1, 1))
        ReporteModeracion.objects.create(moderacion=mod, fecha=datetime.date(2026, 3, 1), descripcion="Visita")
        ReporteModeracion.objects.create(moderacion=mod, fecha=datetime.date(2026, 9, 1), descripcion="Segunda visita")
        from django.test import Client
        c = Client(); c.force_login(self.luis.id_usuario)
        self.assertEqual(c.get(reverse("reporte_moderadores")).status_code, 403)
        tipo = Tipo_organo.objects.create(organizacion=self.presb, codigo="EV", descripcion="Comité")
        evang = Organo.objects.create(organizacion=self.presb, codigo="EV", descripcion="Comité de Evangelismo", id_tipo=tipo)
        Miembro_organo.objects.create(id_miembro=self.luis, id_organo=evang, fecha_inicio=datetime.date(2025, 1, 1))
        r = c.get(reverse("reporte_moderadores"), {"desde": "2026-06-01"})
        self.assertEqual([(f["miembro"], f["num_reportes"]) for f in r.context["filas"]], [(self.ana, 1)])
        r = c.get(reverse("reporte_moderador", args=[self.ana.id]))
        self.assertEqual(len(r.context["reportes"]), 2)
        self.assertContains(c.get(reverse("reportes_historial")), "Moderadores")


class ReportePostulacionesTests(EscenarioPostulaciones):
    def test_postulados_y_elegidos_por_asamblea(self):
        e = self._preparar()
        self.client.post(reverse("cambiar_estado_votacion"))
        c = {x.miembro.nombre: x.id for x in e.candidatos.select_related("miembro")}
        r = self._pj("votacion_postulacion_registrar", {"votos": {c["Ana"]: 2, c["Rut"]: 1, c["Tom"]: 0}})
        self.assertEqual(r.status_code, 200, r.content)
        r = self.client.get(reverse("reporte_postulaciones"), {"asamblea": self.asamblea.id})
        g = r.context["grupos"][0]
        self.assertEqual((g["postulados"], g["elegidos"]), (3, 2))
        el = g["elecciones"][0]
        self.assertEqual((el["puestos"], el["estado"]), (2, "Votada"))
        self.assertEqual([x.miembro.nombre for x in el["candidatos"]], ["Ana", "Rut", "Tom"])
        r = self.client.get(reverse("reporte_postulaciones"), {"asamblea": self.asamblea.id, "elegidos": "1"})
        self.assertEqual([x.miembro.nombre for x in r.context["grupos"][0]["elecciones"][0]["candidatos"]], ["Ana", "Rut"])
        self.assertContains(r, "Elegido")
        self.assertEqual(self.client.get(reverse("reporte_postulaciones"), {"asamblea": 99999}).context["grupos"].object_list, [])


class TableroAsambleaTests(EscenarioMociones):
    def test_solo_asambleas_abiertas_y_selector(self):
        r = self.client.get(reverse("tablero_asamblea"))
        self.assertEqual(r.context["asamblea"], self.asamblea)
        self.assertContains(r, 'id="cerrar-asamblea"')
        otra = self._asamblea("Virtual")
        Asamblea.objects.filter(pk=otra.pk).update(fecha_inicio=datetime.date(2025, 1, 1))
        r = self.client.get(reverse("tablero_asamblea"), {"asamblea": otra.id})
        self.assertEqual(self.client.get(reverse("tablero_asamblea")).context["asamblea"].id, otra.id)
        self.assertEqual(len(self.client.get(reverse("tablero_asamblea")).context["asambleas_abiertas"]), 2)
        # una asamblea en otro estado (no «Abierta») no aparece en el tablero
        Asamblea.objects.filter(pk__in=[otra.pk, self.asamblea.pk]).update(id_estado=self.cerrada)
        r = self.client.get(reverse("tablero_asamblea"))
        self.assertIsNone(r.context["asamblea"])
        self.assertContains(r, "No hay una asamblea abierta")

    def test_cerrar_asamblea(self):
        self._abrir_sesion()
        r = self.client.post(reverse("cerrar_asamblea"), {"asamblea": self.asamblea.id})
        self.assertIn("Cierre la sesión en curso", r.json()["message"])
        self.assertTrue(self.client.get(reverse("tablero_asamblea")).context["cierre"]["sesiones_activas"])
        self.sesion.cerrar(self.user)
        r = self.client.post(reverse("cerrar_asamblea"), {"asamblea": self.asamblea.id})
        self.assertEqual(r.status_code, 200, r.content)
        a = Asamblea.objects.get(pk=self.asamblea.pk)
        self.assertTrue(a.finalizada)
        self.assertEqual(a.id_estado.descripcion, "Cerrada")
        self.assertIsNone(self.client.get(reverse("tablero_asamblea")).context["asamblea"])


class FichaAsambleaTests(EscenarioMociones):
    def test_ficha_con_indicadores_y_alcance(self):
        r = self.client.get(reverse("asamblea", args=[self.asamblea.id]))
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.context["en_tablero"])
        self.assertEqual(r.context["num_asistentes"], len(self.asis))
        self.assertContains(r, "Abrir tablero")
        Asamblea.objects.filter(pk=self.asamblea.pk).update(id_estado=self.cerrada)
        r = self.client.get(reverse("asamblea", args=[self.asamblea.id]))
        self.assertTrue(r.context["cerrada"])
        self.assertNotContains(r, "Abrir tablero")
        otro = User.objects.create_user("ajeno3")
        p2 = crear_presbiterio("Otro3")
        Usuario_presbiterio.objects.create(presbiterio=p2, usuario=otro)
        self.client.force_login(otro)
        s = self.client.session; s["presbiterio_id"] = p2.id; s.save()
        self.assertEqual(self.client.get(reverse("asamblea", args=[self.asamblea.id])).status_code, 404)


class PlantillasAsambleaTests(EscenarioMociones):
    def test_listado_formulario_y_eliminar(self):
        r = self.client.get(reverse("asambleas"), {"titulo-buscar": self.asamblea.titulo[:4]})
        self.assertEqual([a.id for a in r.context["asambleas"]], [self.asamblea.id])
        self.assertContains(r, "Nueva asamblea")
        r = self.client.get(reverse("editar-asamblea", args=[self.asamblea.id]))
        self.assertContains(r, 'type="date"')
        datos = {"numero": 5, "titulo": "X", "fecha_inicio": "2026-12-05", "fecha_fin": "2026-12-01",
                 "hora_inicio": "08:00", "hora_fin": "10:00", "id_estado": self.abierta.id, "id_modalidad": self.asamblea.id_modalidad_id}
        r = self.client.post(reverse("editar-asamblea", args=[self.asamblea.id]), datos)
        self.assertIn("fecha_fin", r.context["form"].errors)
        r = self.client.get(reverse("eliminar-asamblea", args=[self.asamblea.id]))
        self.assertTrue(any("asistente" in b for b in r.context["borrara"]))
        self.assertContains(r, "no se puede deshacer")


#==================================
#  CARGAR MOCIONES DESDE EXCEL
#==================================
import io as _io
import os as _os
from django.core.files.uploadedfile import SimpleUploadedFile
from . import importar_mociones as reglas_importar

EJEMPLO_XLSX = _os.path.join(_os.path.dirname(__file__), "test_data", "Mociones_Asamblea_Acta_165.xlsx")


def _xlsx(filas, nombre="acta.xlsx"):
    import openpyxl
    wb = openpyxl.Workbook()
    for f in filas:
        wb.active.append(f)
    buf = _io.BytesIO()
    wb.save(buf)
    return SimpleUploadedFile(nombre, buf.getvalue())


class ImportarMocionesTests(EscenarioMociones):
    def _ejemplo(self):
        with open(EJEMPLO_XLSX, "rb") as f:
            return SimpleUploadedFile("Mociones_Asamblea_Acta_165.xlsx", f.read())

    def test_lee_archivo_de_ejemplo(self):
        d = reglas_importar.leer(self._ejemplo())
        self.assertEqual(d["numero"], 165)
        self.assertEqual((d["fecha_inicio"], d["fecha_fin"]), ("2026-11-13", "2026-11-16"))
        self.assertEqual(len(d["sesiones"]), 4)
        self.assertEqual(len(d["mociones"]), 111)
        self.assertEqual(d["resumen"], {"aprobada": 95, "no_aprobada": 4, "eleccion": 9, "sin_resultado": 3})

    def test_fechas_en_texto(self):
        self.assertEqual(reglas_importar.fechas_de("Fecha: 2 y 3 de marzo de 2025"),
                         (datetime.date(2025, 3, 2), datetime.date(2025, 3, 3)))
        self.assertEqual(reglas_importar.fechas_de("05/04/2025")[0], datetime.date(2025, 4, 5))

    def test_flujo_completo_crea_asamblea_sesiones_y_mociones(self):
        url = reverse("importar_mociones")
        self.client.post(url, {"accion": "previsualizar", "archivo": self._ejemplo()})
        r = self.client.get(url)
        self.assertContains(r, "Vista previa")
        self.assertContains(r, "se creará cerrada")
        r = self.client.post(url, {"accion": "confirmar", "omitir": "1"})
        a = Asamblea.objects.get(organizacion=self.presb, numero=165)
        self.assertRedirects(r, reverse("asamblea", args=[a.id]), fetch_redirect_response=False)
        self.assertTrue(a.finalizada)
        self.assertEqual(a.sesiones.count(), 4)
        self.assertEqual(Mocion.objects.filter(id_asamblea=a).count(), 111)
        m = Mocion.objects.get(id_asamblea=a, mocion__startswith="Recibir excusa del P. Ariel Vallejo por el viernes")
        self.assertEqual((m.afavor, m.encontra, m.enblanco, m.votada), (38, 1, 0, True))
        self.assertEqual(m.id_estado.descripcion, "Aprobada")
        self.assertEqual(m.sesion.numero, 1)
        self.assertEqual(Mocion.objects.filter(id_asamblea=a, resultado__icontains="unanimidad").count(), 55)
        self.assertEqual(Mocion.objects.filter(id_asamblea=a, votada=False).count(), 3)
        self.assertIsNone(self.client.session.get("importar_mociones"))
        # Reimportar el mismo archivo no duplica
        self.client.post(url, {"accion": "previsualizar", "archivo": self._ejemplo()})
        self.assertContains(self.client.get(url), "ya existe")
        self.client.post(url, {"accion": "confirmar", "omitir": "1"})
        self.assertEqual(Mocion.objects.filter(id_asamblea=a).count(), 111)
        self.assertEqual(a.sesiones.count(), 4)

    def test_agrega_a_asamblea_existente(self):
        a = self._asamblea()
        a.numero = 77
        a.save()
        datos = reglas_importar.leer(_xlsx([["Asamblea – Acta No. 77", "Fecha: 1 de diciembre de 2026"],
                                            ["Descripción", "Aprobada", "A favor", "En contra", "En blanco"],
                                            ["Moción uno", "No aprobada", 3, 9, 1]]))
        asamblea, creadas, omitidas, nueva = reglas_importar.registrar(self.presb, datos, self.user)
        self.assertEqual((asamblea.id, creadas, omitidas, nueva), (a.id, 1, 0, False))
        m = Mocion.objects.get(id_asamblea=a)
        self.assertEqual(m.id_estado.descripcion, "No aprobada")
        self.assertIn("3 a favor, 9 en contra", m.resultado)

    def test_errores_de_formato(self):
        url = reverse("importar_mociones")
        r = self.client.post(url, {"accion": "previsualizar", "archivo": SimpleUploadedFile("a.csv", b"x")}, follow=True)
        self.assertContains(r, ".xlsx")
        r = self.client.post(url, {"accion": "previsualizar", "archivo": _xlsx([["Sin número"], ["Descripción"], ["x"]])}, follow=True)
        self.assertContains(r, "número de la asamblea")
        r = self.client.post(url, {"accion": "previsualizar", "archivo": _xlsx([["Acta No. 5", "1 de mayo de 2026"], ["Descripción"]])}, follow=True)
        self.assertContains(r, "No se encontraron mociones")
        self.assertFalse(Asamblea.objects.filter(numero=5).exists())

    def test_cancelar_y_enlace_en_configuracion(self):
        self.assertContains(self.client.get(reverse("configuracion_presbiterio")), reverse("importar_mociones"))
        self.client.post(reverse("importar_mociones"), {"accion": "previsualizar", "archivo": self._ejemplo()})
        self.client.post(reverse("importar_mociones"), {"accion": "cancelar"})
        self.assertIsNone(self.client.session.get("importar_mociones"))
        self.assertFalse(Asamblea.objects.filter(numero=165).exists())


#==================================
#  ORGANIZACIONES (General / Sínodo / Presbiterio) Y SUS CARPETAS
#==================================
import shutil as _shutil
import tempfile as _tempfile
from django.test import override_settings as _override
from . import models as _modelos
from . import organizaciones as reglas_org

_GENERAR_REAL = _modelos.generar_carpetas_presbiterios   # antes de que setUpModule lo desactive


class _BaseOrganizaciones(TestCase):
    def setUp(self):
        self.tmp = _tempfile.mkdtemp()
        _os.makedirs(_os.path.join(self.tmp, "base", "templates", "plantillas", "plantilla_general"))
        open(_os.path.join(self.tmp, "base", "templates", "plantillas", "plantilla_general", "base.html"), "w").write("x")
        self.ajustes = _override(MEDIA_ROOT=_os.path.join(self.tmp, "media"), BASE_DIR=self.tmp)
        self.ajustes.enable()
        self.carpetas = mock.patch("presbiterio.models.generar_carpetas_presbiterios", _GENERAR_REAL)
        self.carpetas.start()
        self.admin = User.objects.create_superuser("root", password="x")
        self.client.force_login(self.admin)
        self.general = Presbiterio.objects.create(tipo="G", nombre="Iglesia General")
        self.sinodo = Presbiterio.objects.create(tipo="S", nombre="Sínodo Andino", organizacion_padre=self.general)

    def tearDown(self):
        self.carpetas.stop()
        self.ajustes.disable()
        _shutil.rmtree(self.tmp, ignore_errors=True)

    def _crear(self, **extra):
        datos = {"tipo": "P", "organizacion_padre": self.sinodo.id, "nombre": "Presbiterio Norte", "activo": "on",
                 "correo": "norte@ejemplo.org"}
        datos.update(extra)
        return self.client.post(reverse("organizacion_crear"), datos)


class OrganizacionesTests(_BaseOrganizaciones):

    def test_crear_presbiterio_genera_carpetas_y_plantilla(self):
        r = self._crear()
        p = Presbiterio.objects.get(nombre="Presbiterio Norte")
        self.assertRedirects(r, reverse("organizacion", args=[p.id]), fetch_redirect_response=False)
        self.assertEqual(len(p.codigo), 5)
        estado = reglas_org.estado_carpetas(p)
        self.assertTrue(estado["completas"], estado)
        self.assertTrue(_os.path.isfile(_os.path.join(reglas_org.ruta_plantilla(p.codigo), "base.html")))
        self.assertTrue(_os.path.isdir(_os.path.join(reglas_org.ruta_media(p.codigo), "css", "banner")))
        self.assertContains(self.client.get(reverse("organizacion", args=[p.id])), "Completas")

    def test_validaciones_de_jerarquia_no_dejan_carpetas(self):
        r = self._crear(organizacion_padre=self.general.id)
        self.assertContains(r, "Un Presbiterio solo puede depender de un Sínodo.")
        r = self._crear(organizacion_padre="")
        self.assertContains(r, "Un Presbiterio debe pertenecer a un Sínodo.")
        self.assertFalse(Presbiterio.objects.filter(tipo="P").exists())
        # solo existen las carpetas de la General y el Sínodo creados en setUp
        self.assertEqual(sorted(_os.listdir(_os.path.join(self.tmp, "media", "presbiterios"))),
                         sorted([self.general.codigo, self.sinodo.codigo]))
        r = self.client.post(reverse("organizacion_crear"), {"tipo": "S", "nombre": "sínodo  andino"})
        self.assertContains(r, "Ya existe una organización de ese tipo con ese nombre.")

    def test_crear_carpetas_faltantes(self):
        self._crear()
        p = Presbiterio.objects.get(nombre="Presbiterio Norte")
        _shutil.rmtree(_os.path.join(reglas_org.ruta_media(p.codigo), "img"))
        self.assertEqual(reglas_org.estado_carpetas(p)["faltan"], 5)   # img + reportes, logos, banner, eventos
        self.client.post(reverse("organizacion_carpetas", args=[p.id]))
        self.assertTrue(reglas_org.estado_carpetas(p)["completas"])

    def test_sin_plantilla_general_avisa(self):
        _shutil.rmtree(_os.path.join(self.tmp, "base", "templates", "plantillas", "plantilla_general"))
        r = self._crear()
        p = Presbiterio.objects.get(nombre="Presbiterio Norte")   # el registro se guarda igual
        self.assertRedirects(r, reverse("organizacion", args=[p.id]), fetch_redirect_response=False)
        with self.assertRaises(ValidationError):
            reglas_org.crear_carpetas(p)

    def test_eliminar_con_confirmacion_y_carpetas(self):
        self._crear()
        p = Presbiterio.objects.get(nombre="Presbiterio Norte")
        url = reverse("organizacion_eliminar", args=[p.id])
        self.client.post(url, {"confirmar": "MAL", "carpetas": "1"})
        self.assertTrue(Presbiterio.objects.filter(pk=p.pk).exists())
        self.client.post(url, {"confirmar": p.codigo.lower(), "carpetas": "1"})
        self.assertFalse(Presbiterio.objects.filter(pk=p.pk).exists())
        self.assertFalse(_os.path.exists(reglas_org.ruta_media(p.codigo)))
        self.assertFalse(_os.path.exists(reglas_org.ruta_plantilla(p.codigo)))

    def test_no_elimina_con_datos_asociados(self):
        self.assertContains(self.client.get(reverse("organizacion_eliminar", args=[self.general.id])), "No se puede eliminar")
        self.client.post(reverse("organizacion_eliminar", args=[self.general.id]), {"confirmar": self.general.codigo})
        self.assertTrue(Presbiterio.objects.filter(pk=self.general.pk).exists())

    def test_activar_desactivar_y_cambio_de_tipo(self):
        self.client.post(reverse("organizacion_activar", args=[self.sinodo.id]))
        self.sinodo.refresh_from_db()
        self.assertFalse(self.sinodo.activo)
        r = self.client.post(reverse("organizacion_editar", args=[self.general.id]), {"tipo": "S", "nombre": "Iglesia General",
                                                                                      "organizacion_padre": ""})
        self.assertContains(r, "organizaciones dependientes")

    def test_lista_y_filtros(self):
        self._crear()
        r = self.client.get(reverse("organizaciones"), {"tipo": "P"})
        self.assertContains(r, "Presbiterio Norte")
        self.assertNotContains(r, 'Sínodo Andino</a>\n          <span class="og-tipo S">')
        self.assertContains(self.client.get(reverse("organizaciones"), {"q": "andino"}), "Sínodo Andino")

    def test_solo_superusuario(self):
        normal = User.objects.create_user("normal", password="x")
        Usuario_presbiterio.objects.create(usuario=normal, presbiterio=self.general, activo=True)
        self.client.force_login(normal)
        self.assertRedirects(self.client.get(reverse("organizaciones")), reverse("menu_principal_presbiterio"),
                             fetch_redirect_response=False)
        self.assertEqual(self.client.post(reverse("organizacion_crear"), {"tipo": "G", "nombre": "X"}).status_code, 302)
        self.assertFalse(Presbiterio.objects.filter(nombre="X").exists())

    def test_superusuario_del_presbiterio_edita_sus_datos(self):
        self._crear()
        p = Presbiterio.objects.get(nombre="Presbiterio Norte")
        u = User.objects.create_user("jefe", password="x")
        otro = User.objects.create_user("otro", password="x")
        Usuario_presbiterio.objects.create(presbiterio=p, usuario=u, superusuario=True)
        Usuario_presbiterio.objects.create(presbiterio=p, usuario=otro)
        for usuario, puede in ((otro, False), (u, True)):
            self.client.force_login(usuario)
            s = self.client.session
            s["presbiterio_id"] = p.id
            s.save()
            self.client.post(reverse("datos_presbiterio"), {"telefono": "6011234567", "correo": "nuevo@ejemplo.org"})
            p.refresh_from_db()
            self.assertEqual(p.telefono == "6011234567", puede)
        self.assertEqual(p.nombre, "Presbiterio Norte")

    def test_completar_carpetas_de_todas(self):
        _shutil.rmtree(_os.path.join(self.tmp, "media"))
        self.assertContains(self.client.get(reverse("organizaciones")), "no tienen sus carpetas completas")
        self.client.post(reverse("organizaciones_carpetas"))
        self.assertTrue(all(reglas_org.estado_carpetas(o)["completas"] for o in Presbiterio.objects.all()))
        self.assertNotContains(self.client.get(reverse("organizaciones")), "Crear carpetas faltantes")


#==================================
#  REGISTRO POR TOKEN Y BANNER DEL PRESBITERIO
#==================================
from django.core.files.uploadedfile import SimpleUploadedFile as _Archivo


def _png():
    from PIL import Image
    buf = _io.BytesIO()
    Image.new("RGB", (8, 4), (30, 60, 200)).save(buf, "PNG")
    return buf.getvalue()


class RegistroYBannerTests(_BaseOrganizaciones):
    def test_logo_de_la_organizacion_en_la_barra(self):
        self._crear()
        p = Presbiterio.objects.get(nombre="Presbiterio Norte")
        s = self.client.session; s["presbiterio_id"] = p.id; s.save()
        datos = {"fecha_reporte": "2026-03-31", "cantidad_anios": 3, "periodo_miembros_organo": 3,
                 "tipo_votacion_postulacion": "U", "voto_limitado": 2}
        url = reverse("configuracion_presbiterio")
        r = self.client.get(url)
        self.assertNotContains(r, "⛪")                      # ya no hay icono fijo
        self.assertNotContains(r, 'class="logo"')
        self.client.post(url, {**datos, "logo_presbiterio": _Archivo("escudo.png", _png(), "image/png")})
        c = ConfiPresbiterio.objects.get(presbiterio=p)
        self.assertEqual(c.logo_presbiterio.name, f"presbiterios/{p.codigo}/img/logos/logo.png")
        self.assertContains(self.client.get(url), f'src="/media/presbiterios/{p.codigo}/img/logos/logo.png?v=')
        self.client.post(url, {**datos, "logo_presbiterio": _Archivo("otro.png", _png(), "image/png")})
        carpeta = _os.path.join(reglas_org.ruta_media(p.codigo), "img", "logos")
        self.assertEqual(_os.listdir(carpeta), ["logo.png"])   # reemplazado, sin copias
        self.assertContains(self.client.post(url, {**datos, "logo_presbiterio": _Archivo("x.gif", b"GIF89a", "image/gif")}),
                            "JPG, PNG o WebP")
        self.client.post(url, {**datos, "logo_presbiterio-clear": "on"})
        self.assertEqual(_os.listdir(carpeta), [])
        self.assertNotContains(self.client.get(url), 'class="logo"')

    def test_enlace_de_registro_en_la_lista(self):
        self._crear()
        p = Presbiterio.objects.get(nombre="Presbiterio Norte")
        r = self.client.get(reverse("organizaciones"))
        self.assertContains(r, f"http://testserver/presbiterio/registro/{p.token}/")
        self.assertContains(r, "Copiar enlace de registro")

    def test_registro_por_token_deja_el_presbiterio_en_sesion(self):
        self._crear()
        p = Presbiterio.objects.get(nombre="Presbiterio Norte")
        self.client.logout()
        url = reverse("registro_presbiterio_token", args=[p.token])
        self.assertContains(self.client.get(url), "Presbiterio Norte")
        r = self.client.post(url, {"username": "nuevo", "first_name": "Ana", "last_name": "Ruiz", "email": "ana@ejemplo.org",
                                   "password1": "ClaveSegura.2026", "password2": "ClaveSegura.2026"})
        self.assertRedirects(r, reverse("menu_principal_presbiterio"), fetch_redirect_response=False)
        self.assertTrue(Usuario_presbiterio.objects.filter(presbiterio=p, usuario__username="nuevo").exists())
        self.assertEqual(self.client.session.get("presbiterio_id"), p.id)

    def test_registro_con_organizacion_inactiva_no_existe(self):
        self._crear(activo="")
        p = Presbiterio.objects.get(nombre="Presbiterio Norte")
        self.client.logout()
        self.assertEqual(self.client.get(reverse("registro_presbiterio_token", args=[p.token])).status_code, 404)

    def test_cargar_y_reemplazar_banner(self):
        self._crear()
        p = Presbiterio.objects.get(nombre="Presbiterio Norte")
        s = self.client.session
        s["presbiterio_id"] = p.id
        s.save()
        datos = {"fecha_reporte": "2026-03-31", "cantidad_anios": 3, "periodo_miembros_organo": 3,
                 "tipo_votacion_postulacion": "U", "voto_limitado": 2}
        url = reverse("configuracion_presbiterio")
        self.client.post(url, {**datos, "imagen_banner_presbiterio": _Archivo("foto.png", _png(), "image/png")})
        c = ConfiPresbiterio.objects.get(presbiterio=p)
        esperado = f"presbiterios/{p.codigo}/img/banner/general_imagen_banner.png"
        self.assertEqual(c.imagen_banner_presbiterio.name, esperado)
        self.client.post(url, {**datos, "imagen_banner_presbiterio": _Archivo("otra.png", _png(), "image/png")})
        c.refresh_from_db()
        self.assertEqual(c.imagen_banner_presbiterio.name, esperado)   # reemplazada, sin sufijos
        self.assertEqual(len(_os.listdir(_os.path.join(reglas_org.ruta_media(p.codigo), "img", "banner"))), 1)
        r = self.client.post(url, {**datos, "imagen_banner_presbiterio": _Archivo("x.gif", b"GIF89a", "image/gif")})
        self.assertContains(r, "JPG, PNG o WebP")
        self.client.post(url, {**datos, "imagen_banner_presbiterio-clear": "on"})
        c.refresh_from_db()
        self.assertFalse(c.imagen_banner_presbiterio)
        self.assertEqual(_os.listdir(_os.path.join(reglas_org.ruta_media(p.codigo), "img", "banner")), [])


#==================================
#  UN SOLO SUPERUSUARIO POR ORGANIZACIÓN
#==================================
from django.core.management import call_command as _call_command
from django.db import IntegrityError as _IntegrityError, transaction as _tx


class _BaseSuperusuario(_BaseOrganizaciones):
    def setUp(self):
        super().setUp()
        self._crear()
        self.p = Presbiterio.objects.get(nombre="Presbiterio Norte")
        self.ups = [Usuario_presbiterio.objects.create(presbiterio=self.p, usuario=User.objects.create_user(f"u{i}", password="x"))
                    for i in range(3)]

    def _supers(self, org=None):
        return list(Usuario_presbiterio.objects.filter(presbiterio=org or self.p, superusuario=True).values_list("usuario__username", flat=True))


class SuperusuarioUnicoTests(_BaseSuperusuario):

    def test_nombrar_otro_quita_el_rol_al_anterior(self):
        a, b, _ = self.ups
        a.superusuario = True; a.save()
        b.superusuario = True; b.save()
        self.assertEqual(self._supers(), ["u1"])
        Usuario_presbiterio.objects.create(presbiterio=self.p, usuario=User.objects.create_user("u9"), superusuario=True)
        self.assertEqual(self._supers(), ["u9"])

    def test_cada_organizacion_tiene_el_suyo(self):
        a = self.ups[0]
        a.superusuario = True; a.save()
        otra = Usuario_presbiterio.objects.create(presbiterio=self.sinodo, usuario=User.objects.create_user("s1"), superusuario=True)
        self.assertEqual(self._supers(), ["u0"])
        self.assertEqual(self._supers(self.sinodo), ["s1"])
        self.assertTrue(otra.superusuario)

    def test_la_base_de_datos_impide_dos_superusuarios(self):
        a, b, _ = self.ups
        a.superusuario = True; a.save()
        with self.assertRaises(_IntegrityError), _tx.atomic():
            Usuario_presbiterio.objects.filter(pk=b.pk).update(superusuario=True)   # salta save()
        self.assertEqual(self._supers(), ["u0"])

    def test_inactivo_no_puede_ser_superusuario(self):
        a = self.ups[0]
        a.superusuario = True; a.save()
        a.activo = False; a.save()
        a.refresh_from_db()
        self.assertFalse(a.superusuario)
        with self.assertRaises(ValidationError):
            reglas_org.hacer_superusuario(a)

    def test_pantalla_del_sistema(self):
        a, b, _ = self.ups
        url = lambda up, acc: reverse("organizacion_usuario", args=[self.p.id, up.id, acc])
        self.client.post(url(a, "superusuario"))
        self.client.post(url(b, "superusuario"))
        self.assertEqual(self._supers(), ["u1"])
        r = self.client.get(reverse("organizacion", args=[self.p.id]))
        self.assertContains(r, "★ Superusuario", count=1)
        self.client.post(url(b, "desactivar"))
        self.assertEqual(self._supers(), [])
        self.client.post(url(b, "superusuario"))   # inactivo: no se permite
        self.assertEqual(self._supers(), [])
        self.client.post(url(a, "superusuario"))
        self.client.post(url(a, "quitar_superusuario"))
        self.assertEqual(self._supers(), [])
        self.assertEqual(self.client.post(url(a, "otra")).status_code, 404)

    def test_traspaso_desde_el_presbiterio(self):
        a, b, c = self.ups
        a.superusuario = True; a.save()
        self.client.force_login(a.usuario)
        s = self.client.session; s["presbiterio_id"] = self.p.id; s.save()
        url = reverse("usuarios_presbiterio")
        self.assertContains(self.client.get(url), "Traspasar superusuario")
        self.client.post(url, {"usuario": a.id, "accion": "desactivar"})   # a sí mismo: no
        self.assertEqual(self._supers(), ["u0"])
        self.client.post(url, {"usuario": c.id, "accion": "desactivar"})
        c.refresh_from_db(); self.assertFalse(c.activo)
        r = self.client.post(url, {"usuario": b.id, "accion": "superusuario"})
        self.assertRedirects(r, reverse("configuracion_presbiterio"), fetch_redirect_response=False)
        self.assertEqual(self._supers(), ["u1"])
        r = self.client.get(url)   # ya no es superusuario
        self.assertRedirects(r, reverse("configuracion_presbiterio"), fetch_redirect_response=False)

    def test_otro_presbiterio_no_puede_tocar_usuarios_ajenos(self):
        a = self.ups[0]
        a.superusuario = True; a.save()
        ajeno = Usuario_presbiterio.objects.create(presbiterio=self.sinodo, usuario=User.objects.create_user("s2"))
        self.client.force_login(a.usuario)
        s = self.client.session; s["presbiterio_id"] = self.p.id; s.save()
        self.assertEqual(self.client.post(reverse("usuarios_presbiterio"), {"usuario": ajeno.id, "accion": "superusuario"}).status_code, 404)

    def test_comando_normaliza_datos_previos(self):
        a, b, c = self.ups
        # Simula datos anteriores a la restricción (el índice vuelve al deshacerse la transacción de la prueba)
        from django.db import connection
        with connection.cursor() as cur:
            cur.execute("DROP INDEX un_superusuario_por_organizacion")
        Usuario_presbiterio.objects.filter(pk__in=[a.pk, b.pk]).update(superusuario=True)
        Usuario_presbiterio.objects.filter(pk=c.pk).update(superusuario=True, activo=False)
        User.objects.filter(pk=b.usuario_id).update(last_login=timezone.now())
        salida = _io.StringIO()
        _call_command("normalizar_superusuarios", stdout=salida)
        self.assertEqual(len(self._supers()), 3)   # sin --aplicar no cambia nada
        self.assertIn("--aplicar", salida.getvalue())
        _call_command("normalizar_superusuarios", "--aplicar", stdout=salida)
        self.assertEqual(self._supers(), ["u1"])   # se conserva el que ingresó más recientemente


class EliminarUsuarioOrganizacionTests(_BaseSuperusuario):
    """Mismo escenario: un presbiterio con 3 usuarios."""

    def _sesion(self, user, org):
        from django.contrib.auth import SESSION_KEY
        from django.contrib.sessions.backends.db import SessionStore
        s = SessionStore()
        s[SESSION_KEY] = str(user.pk)
        s["presbiterio_id"] = org.id
        s.create()
        return s.session_key

    def test_sistema_confirma_y_elimina(self):
        a, b, _ = self.ups
        b.superusuario = True; b.save()
        url = reverse("organizacion_usuario_eliminar", args=[self.p.id, b.id])
        r = self.client.get(url)
        self.assertContains(r, "Realmente desea eliminar")
        self.assertContains(r, "quedará sin superusuario")
        self.assertTrue(Usuario_presbiterio.objects.filter(pk=b.pk).exists())   # el GET no borra
        clave = self._sesion(b.usuario, self.p)
        otra = self._sesion(b.usuario, self.sinodo)
        r = self.client.post(url)
        self.assertRedirects(r, reverse("organizacion", args=[self.p.id]) + "#usuarios", fetch_redirect_response=False)
        self.assertFalse(Usuario_presbiterio.objects.filter(pk=b.pk).exists())
        self.assertTrue(User.objects.filter(pk=b.usuario_id).exists())          # la cuenta se conserva
        from django.contrib.sessions.models import Session
        self.assertFalse(Session.objects.filter(session_key=clave).exists())     # su sesión en esa organización se cerró
        self.assertTrue(Session.objects.filter(session_key=otra).exists())       # la de otra organización no

    def test_superusuario_del_presbiterio_elimina_a_otro_pero_no_a_si_mismo(self):
        a, b, _ = self.ups
        a.superusuario = True; a.save()
        self.client.force_login(a.usuario)
        s = self.client.session; s["presbiterio_id"] = self.p.id; s.save()
        self.assertContains(self.client.get(reverse("usuarios_presbiterio")), reverse("usuarios_presbiterio_eliminar", args=[b.id]))
        self.client.post(reverse("usuarios_presbiterio_eliminar", args=[a.id]))
        self.assertTrue(Usuario_presbiterio.objects.filter(pk=a.pk).exists())
        self.client.post(reverse("usuarios_presbiterio_eliminar", args=[b.id]))
        self.assertFalse(Usuario_presbiterio.objects.filter(pk=b.pk).exists())
        ajeno = Usuario_presbiterio.objects.create(presbiterio=self.sinodo, usuario=User.objects.create_user("s3"))
        self.assertEqual(self.client.post(reverse("usuarios_presbiterio_eliminar", args=[ajeno.id])).status_code, 404)

    def test_usuario_sin_rol_no_puede_eliminar(self):
        a, b, _ = self.ups
        self.client.force_login(a.usuario)
        s = self.client.session; s["presbiterio_id"] = self.p.id; s.save()
        self.client.post(reverse("usuarios_presbiterio_eliminar", args=[b.id]))
        self.assertTrue(Usuario_presbiterio.objects.filter(pk=b.pk).exists())


#==================================
#  CONSISTORIOS
#==================================
from .models import AccesoCargo, Consistorio, MiembroConsistorio
from . import consistorios as reglas_consistorio


class _EscenarioConsistorios(AccesosReales, EscenarioMociones):
    def setUp(self):
        super().setUp()
        cat = Categoria_iglesia.objects.create(presbiterio=self.presb, descripcion="Iglesia")
        self.ig1 = Iglesia.objects.create(presbiterio=self.presb, nombre="Iglesia Central", categoria=cat)
        self.ig2 = Iglesia.objects.create(presbiterio=self.presb, nombre="Iglesia Norte", categoria=cat)
        self.pio = self._miembro("Pío", "Díaz", self.ministro)
        hoy = datetime.date.today()
        ModeracionIglesia.objects.create(iglesia=self.ig1, moderador=self.ana, fecha_inicio=hoy)
        ModeracionIglesia.objects.create(iglesia=self.ig2, moderador=self.pio, fecha_inicio=hoy)
        self.rosa = self._miembro("Rosa", "Mora", self.anciano)
        inactivo = Estado_miembro.objects.create(codigo="I", descripcion="Inactivo")
        self.ines = self._miembro("Inés", "Gil", self.anciano, estado=inactivo)
        self.client.force_login(self.ana.id_usuario)
        self.url1 = reverse("consistorio", args=[self.ig1.id])

    def _agregar(self, miembro, url=None, fecha=None):
        return self.client.post(url or self.url1, {"accion": "agregar", "miembro": miembro.id,
                                                   "fecha": fecha or datetime.date.today().isoformat()}, follow=True)


class ConsistoriosTests(_EscenarioConsistorios):

    def test_solo_el_moderador_vigente_gestiona(self):
        r = self.client.get(reverse("consistorios"))
        self.assertEqual([f["moderacion"].iglesia.nombre for f in r.context["filas"]], ["Iglesia Central"])
        self.assertEqual(self.client.get(reverse("consistorio", args=[self.ig2.id])).status_code, 403)
        self.client.force_login(self.luis.id_usuario)   # anciano, no moderador
        self.assertEqual(self.client.get(self.url1).status_code, 403)

    def test_una_iglesia_un_consistorio(self):
        self.client.get(self.url1)
        self.client.get(self.url1)
        self.assertEqual(Consistorio.objects.filter(iglesia=self.ig1).count(), 1)
        with self.assertRaises(_IntegrityError), _tx.atomic():
            Consistorio.objects.create(iglesia=self.ig1)

    def test_buscar_y_agregar_solo_ancianos_activos_disponibles(self):
        r = self.client.get(self.url1, {"q": "o"})
        self.assertEqual({m.nombre for m in r.context["disponibles"]}, {"Luis", "Rosa"})   # no ministros ni inactivos
        self.assertContains(self._agregar(self.luis), "ingresó al consistorio")
        self.assertContains(self._agregar(self.luis), "ya está activo en este consistorio")
        self.assertContains(self._agregar(self.ana), "no es anciano")
        self.assertContains(self._agregar(self.ines), "no está activo")
        r = self.client.get(self.url1, {"q": "o"})
        self.assertEqual({m.nombre for m in r.context["disponibles"]}, {"Rosa"})

    def test_un_miembro_activo_en_un_solo_consistorio_e_historial(self):
        self._agregar(self.luis, fecha="2026-01-10")
        self.client.force_login(self.pio.id_usuario)
        url2 = reverse("consistorio", args=[self.ig2.id])
        self.assertContains(self._agregar(self.luis, url2), "está activo en el consistorio de Iglesia Central")
        self.client.force_login(self.ana.id_usuario)
        integrante = MiembroConsistorio.objects.get(miembro=self.luis, fecha_fin__isnull=True)
        r = self.client.post(self.url1, {"accion": "retirar", "integrante": integrante.id, "fecha": "2026-01-01"}, follow=True)
        self.assertContains(r, "no puede ser anterior al ingreso")
        self.client.post(self.url1, {"accion": "retirar", "integrante": integrante.id, "fecha": "2026-06-30", "motivo": "Traslado"})
        self.client.force_login(self.pio.id_usuario)
        self._agregar(self.luis, url2)
        with self.assertRaises(_IntegrityError), _tx.atomic():   # la base de datos también lo impide
            MiembroConsistorio.objects.create(consistorio=Consistorio.objects.get(iglesia=self.ig1), miembro=self.luis,
                                              fecha_inicio=datetime.date.today())
        resumen = reglas_consistorio.resumen_miembro(self.luis)
        self.assertEqual(resumen["total"], 2)
        self.assertEqual(resumen["actual"].consistorio.iglesia, self.ig2)
        Usuario_presbiterio.objects.update_or_create(presbiterio=self.presb, usuario=self.user, defaults={"superusuario": True})
        self.client.force_login(self.user)
        sesion = self.client.session; sesion["presbiterio_id"] = self.presb.id; sesion.save()
        r = self.client.get(reverse("miembro_detail", args=[self.luis.id]))
        self.assertContains(r, "2 consistorios")
        self.assertContains(r, "Activo en Iglesia Norte")
        self.assertContains(r, "Traslado")
        self.client.force_login(self.ana.id_usuario)
        r = self.client.get(self.url1)
        self.assertEqual([i.miembro for i in r.context["anteriores"]], [self.luis])

    def test_crear_anciano_con_usuario_y_agregar(self):
        datos = {"accion": "crear", "nombre": "marta", "apellido": "ruiz", "identificacion": "cc900", "celular": "300 111 2233",
                 "correo": "marta@ejemplo.org", "usuario": "mruiz", "password1": "ClaveSegura.2026", "password2": "otra",
                 "fecha": datetime.date.today().isoformat()}
        r = self.client.post(self.url1, datos)
        self.assertContains(r, "no coinciden")
        self.assertFalse(User.objects.filter(username="mruiz").exists())
        datos["password2"] = "ClaveSegura.2026"
        r = self.client.post(self.url1, datos, follow=True)
        self.assertContains(r, "Se creó el anciano Marta Ruiz")
        m = Miembro.objects.get(identificacion="CC900")
        self.assertEqual((m.id_tipo, m.id_estado, m.organizacion), (self.anciano, self.m_activo, self.presb))
        self.assertEqual(m.id_usuario.email, "marta@ejemplo.org")
        self.assertTrue(m.id_usuario.check_password("ClaveSegura.2026"))
        self.assertTrue(Usuario_presbiterio.objects.filter(presbiterio=self.presb, usuario=m.id_usuario).exists())
        self.assertTrue(MiembroConsistorio.objects.filter(miembro=m, fecha_fin__isnull=True,
                                                          consistorio__iglesia=self.ig1).exists())


class ConsistoriosGestionGeneralTests(_EscenarioConsistorios):
    """Superusuario de la organización y secretario/moderador de evangelismo gestionan todos los consistorios."""

    def setUp(self):
        super().setUp()
        cat = Categoria_iglesia.objects.get(presbiterio=self.presb, descripcion="Iglesia")
        self.ig3 = Iglesia.objects.create(presbiterio=self.presb, nombre="Iglesia Sur", categoria=cat)       # sin moderador
        Iglesia.objects.create(presbiterio=self.presb, nombre="Iglesia Cerrada", categoria=cat, activa=False)
        self.url3 = reverse("consistorio", args=[self.ig3.id])
        tipo = Tipo_organo.objects.create(organizacion=self.presb, codigo="EV", descripcion="Comité")
        self.evang = Organo.objects.create(organizacion=self.presb, codigo="EV", descripcion="Comité de Evangelismo", id_tipo=tipo)
        self.secretario = Cargo_organo.objects.create(codigo="SE", descripcion="Secretario")
        self.vocal = Cargo_organo.objects.create(codigo="VO", descripcion="Vocal")
        # Configuración → Accesos por órgano y cargo: Consistorios para el secretario de evangelismo
        AccesoCargo.objects.create(presbiterio=self.presb, modulo="consistorios", organo=self.evang, cargo=self.secretario)

    def _iglesias(self):
        return [f["iglesia"].nombre for f in self.client.get(reverse("consistorios")).context["filas"]]

    def test_superusuario_de_la_organizacion(self):
        up = Usuario_presbiterio.objects.create(presbiterio=self.presb, usuario=self.luis.id_usuario, superusuario=True)
        self.client.force_login(self.luis.id_usuario)
        self.assertEqual(self._iglesias(), ["Iglesia Central", "Iglesia Norte", "Iglesia Sur"])   # no la inactiva
        r = self.client.get(self.url3)
        self.assertContains(r, "Superusuario de la organización")
        self.assertContains(r, "sin asignar")
        self.assertContains(self._agregar(self.rosa, self.url3), "ingresó al consistorio")
        up.superusuario = False; up.save()
        self.assertEqual(self.client.get(self.url3).status_code, 403)

    def test_secretario_o_moderador_de_evangelismo(self):
        mo = Miembro_organo.objects.create(id_miembro=self.luis, id_organo=self.evang, id_cargo=self.vocal,
                                           fecha_inicio=datetime.date(2025, 1, 1))
        Usuario_presbiterio.objects.get_or_create(presbiterio=self.presb, usuario=self.luis.id_usuario)
        self.client.force_login(self.luis.id_usuario)
        self.assertEqual(self._iglesias(), [])                       # vocal: no
        mo.id_cargo = self.secretario; mo.save()
        self.assertEqual(self._iglesias(), ["Iglesia Central", "Iglesia Norte", "Iglesia Sur"])
        self.assertContains(self.client.get(self.url3), "Secretario de Comité de Evangelismo")
        mo.fecha_fin = datetime.date(2025, 12, 31); mo.save()        # período terminado: ya no
        self.assertEqual(self.client.get(self.url3).status_code, 403)

    def test_cargo_en_otro_organo_no_da_acceso(self):
        otro = Organo.objects.create(organizacion=self.presb, codigo="JD", descripcion="Junta directiva",
                                     id_tipo=self.evang.id_tipo)
        Miembro_organo.objects.create(id_miembro=self.luis, id_organo=otro, id_cargo=self.secretario,
                                      fecha_inicio=datetime.date(2025, 1, 1))
        self.client.force_login(self.luis.id_usuario)
        self.assertEqual(self.client.get(self.url3).status_code, 403)


class MiembroVinculaUsuarioPresbiterioTests(_EscenarioMiembros):
    """Al crear un miembro, su usuario queda asociado al presbiterio (Usuario_presbiterio)."""

    def test_crear_miembro_lo_asocia_al_presbiterio(self):
        self.client.post(reverse("miembro_create"), self._datos())
        m = Miembro.objects.get(identificacion="1020304050")
        up = Usuario_presbiterio.objects.get(presbiterio=self.presb, usuario=m.id_usuario)
        self.assertTrue(up.activo)
        self.assertFalse(up.superusuario)

    def test_usuario_existente_tambien_se_asocia_sin_duplicar(self):
        existente = User.objects.create_user("jgomez", email="jg@ejemplo.org")
        self.client.post(reverse("miembro_create"), self._datos(password1="", password2="", correo="jg@ejemplo.org"))
        up = Usuario_presbiterio.objects.get(presbiterio=self.presb, usuario=existente)
        self.assertEqual(up.correo, "jg@ejemplo.org")
        m = Miembro.objects.get(identificacion="1020304050")
        self.client.post(reverse("miembro_update", args=[m.pk]), self._datos(password1="", password2="", nombre="Juan Pablo",
                                                                             correo="jg@ejemplo.org"))
        self.assertEqual(Usuario_presbiterio.objects.filter(presbiterio=self.presb, usuario=existente).count(), 1)

    def test_no_reactiva_un_vinculo_desactivado(self):
        u = User.objects.create_user("jgomez")
        Usuario_presbiterio.objects.create(presbiterio=self.presb, usuario=u, activo=False)
        self.client.post(reverse("miembro_create"), self._datos(password1="", password2=""))
        self.assertFalse(Usuario_presbiterio.objects.get(presbiterio=self.presb, usuario=u).activo)

    def test_comando_asocia_miembros_anteriores(self):
        m = self._crear()                                   # creado sin pasar por el formulario
        self.assertFalse(Usuario_presbiterio.objects.filter(usuario=m.id_usuario).exists())
        from django.core.management import call_command
        salida = _io.StringIO()
        call_command("vincular_miembros_usuarios", stdout=salida)
        self.assertFalse(Usuario_presbiterio.objects.filter(usuario=m.id_usuario).exists())
        call_command("vincular_miembros_usuarios", "--aplicar", stdout=salida)
        self.assertTrue(Usuario_presbiterio.objects.filter(presbiterio=self.presb, usuario=m.id_usuario).exists())
        call_command("vincular_miembros_usuarios", "--aplicar", stdout=salida)   # segunda vez: nada que hacer
        self.assertEqual(Usuario_presbiterio.objects.filter(usuario=m.id_usuario).count(), 1)


#==================================
#  REGISTRO PÚBLICO POR ENLACE: miembros e inscripción a asambleas
#==================================
from django.test import Client as _Client
from .models import InscripcionAsamblea


class RegistroMiembroPorEnlaceTests(EscenarioMociones):
    def setUp(self):
        super().setUp()
        self.anon = _Client()
        self.url = reverse("registro_miembro_token", args=[self.presb.token])

    def _datos(self, **extra):
        d = {"nombre": "carla", "apellido": "vega", "identificacion": "cc5555", "celular": "3105551234",
             "id_tipo": self.anciano.id, "correo": "carla@ejemplo.org", "usuario": "cvega",
             "password1": "ClaveSegura.2026", "password2": "ClaveSegura.2026"}
        d.update(extra)
        return d

    def test_registra_miembro_con_su_tipo_y_lo_asocia(self):
        r = self.anon.get(self.url)
        self.assertContains(r, "Tipo de miembro")
        r = self.anon.post(self.url, self._datos())
        self.assertRedirects(r, reverse("menu_principal_presbiterio"), fetch_redirect_response=False)
        m = Miembro.objects.get(identificacion="CC5555")
        self.assertEqual((m.id_tipo, m.id_estado, m.organizacion), (self.anciano, self.m_activo, self.presb))
        self.assertTrue(Usuario_presbiterio.objects.filter(presbiterio=self.presb, usuario=m.id_usuario, activo=True).exists())
        self.assertEqual(self.anon.session.get("presbiterio_id"), self.presb.id)   # queda con sesión en su presbiterio

    def test_no_permite_usar_un_usuario_existente(self):
        r = self.anon.post(self.url, self._datos(usuario=self.luis.id_usuario.username))
        self.assertContains(r, "Ese nombre de usuario ya existe")
        self.assertFalse(Miembro.objects.filter(identificacion="CC5555").exists())

    def test_identificacion_repetida_y_organizacion_inactiva(self):
        r = self.anon.post(self.url, self._datos(identificacion=self.luis.identificacion))
        self.assertContains(r, "Ya existe un miembro con esta identificación")
        Presbiterio.objects.filter(pk=self.presb.pk).update(activo=False)
        self.assertEqual(self.anon.get(self.url).status_code, 404)


class _EscenarioInscripcion(EscenarioMociones):
    def setUp(self):
        super().setUp()
        self.programada = Estado_asamblea.objects.create(codigo="PR", descripcion="Programada")
        self.asamblea = self._asamblea(estado=self.programada)
        Asamblea.objects.filter(pk=self.asamblea.pk).update(fecha_fin=datetime.date(2026, 12, 3))
        self.asamblea.refresh_from_db()
        self.anon = _Client()
        self.url = reverse("inscripcion_asamblea_token", args=[self.asamblea.token])

    def _identificar(self, ident):
        return self.anon.post(self.url, {"accion": "identificar", "identificacion": ident}, follow=True)

    def _inscribir(self, **datos):
        return self.anon.post(self.url, {"accion": "inscribir", **datos}, follow=True)


class InscripcionAsambleaPorEnlaceTests(_EscenarioInscripcion):

    def test_solo_en_estado_programada(self):
        Asamblea.objects.filter(pk=self.asamblea.pk).update(id_estado=self.abierta)
        self.assertContains(self.anon.get(self.url), "La inscripción no está disponible")
        self.assertContains(self._identificar(self.luis.identificacion), "La inscripción no está disponible")

    def test_miembro_existente_se_inscribe_con_dias_y_observaciones(self):
        r = self._identificar(self.luis.identificacion.lower())
        self.assertContains(r, "Hola, Luis R.")
        self.assertContains(r, "Martes 1 de diciembre de 2026")
        self.assertContains(r, "Jueves 3 de diciembre de 2026")
        self.assertContains(self._inscribir(), "Indique al menos un día")
        self.assertContains(self._inscribir(dias=["2026-12-09"]), "Elija solo días de la asamblea")
        r = self._inscribir(dias=["2026-12-01", "2026-12-03"], contraindicaciones="Llego tarde el martes",
                            recomendaciones="Más pausas")
        self.assertContains(r, "Inscripción registrada")
        a = Asistente.objects.get(id_asamblea=self.asamblea, id_miembro=self.luis)
        self.assertEqual(a.inscripcion.dias, ["2026-12-01", "2026-12-03"])
        self.assertEqual((a.inscripcion.contraindicaciones, a.inscripcion.recomendaciones, a.inscripcion.miembro_nuevo),
                         ("Llego tarde el martes", "Más pausas", False))
        r = self._identificar(self.luis.identificacion)
        self.assertContains(r, "ya está inscrito")
        self.assertEqual(Asistente.objects.filter(id_asamblea=self.asamblea, id_miembro=self.luis).count(), 1)

    def test_persona_nueva_se_registra_como_miembro_e_inscribe(self):
        r = self._identificar("nv-777")
        self.assertContains(r, "no está registrada como miembro")
        datos = {"nombre": "pablo", "apellido": "soto", "celular": "3201112233", "id_tipo": self.ministro.id,
                 "correo": "pablo@ejemplo.org", "usuario": "psoto", "password1": "ClaveSegura.2026",
                 "password2": "ClaveSegura.2026", "dias": ["2026-12-02"], "recomendaciones": "Transmisión en vivo",
                 "identificacion": "OTRA"}   # la identificación no se puede cambiar en este paso
        r = self._inscribir(**{**datos, "password2": "distinta"})
        self.assertContains(r, "no coinciden")
        self.assertFalse(User.objects.filter(username="psoto").exists())
        r = self._inscribir(**datos)
        self.assertContains(r, "y registrado(a) como miembro")
        m = Miembro.objects.get(identificacion="NV777")
        self.assertEqual((m.id_tipo, m.organizacion, m.nombre), (self.ministro, self.presb, "Pablo"))
        self.assertTrue(Usuario_presbiterio.objects.filter(presbiterio=self.presb, usuario=m.id_usuario).exists())
        i = InscripcionAsamblea.objects.get(asistente__id_miembro=m)
        self.assertEqual((i.dias, i.miembro_nuevo, i.asistente.id_asamblea), (["2026-12-02"], True, self.asamblea))

    def test_miembro_inactivo_no_se_inscribe(self):
        inactivo = Estado_miembro.objects.create(codigo="I", descripcion="Inactivo")
        Miembro.objects.filter(pk=self.luis.pk).update(id_estado=inactivo)
        self._identificar(self.luis.identificacion)
        r = self._inscribir(dias=["2026-12-01"])
        self.assertContains(r, "no está activa")
        self.assertFalse(Asistente.objects.filter(id_asamblea=self.asamblea, id_miembro=self.luis).exists())

    def test_pagina_de_inscripciones_para_la_secretaria(self):
        self._identificar(self.luis.identificacion)
        self._inscribir(dias=["2026-12-01", "2026-12-02"], contraindicaciones="Silla de ruedas")
        r = self.client.get(reverse("asamblea_inscripciones", args=[self.asamblea.id]))
        self.assertContains(r, "Luis Rojas")
        self.assertContains(r, "Silla de ruedas")
        self.assertContains(r, str(self.asamblea.token))
        self.assertEqual([n for _, n in r.context["por_dia"]], [1, 1, 0])
        self.assertContains(self.client.get(reverse("asamblea", args=[self.asamblea.id])), "Inscripción por enlace")


class InscripcionSoloMismoPresbiterioTests(_EscenarioInscripcion):
    """La identificación debe ser de alguien del presbiterio de la asamblea."""

    def setUp(self):
        super().setUp()
        self.otro = crear_presbiterio("Presbiterio Sur")
        self.foraneo = self._miembro("Eva", "Paz", self.anciano, presb=self.otro)
        Miembro.objects.filter(pk=self.foraneo.pk).update(identificacion="SUR900")
        self.foraneo.refresh_from_db()

    def test_miembro_de_otro_presbiterio_no_avanza(self):
        r = self._identificar(self.foraneo.identificacion)
        self.assertContains(r, "registrada en otro presbiterio")
        self.assertContains(r, "Número de identificación")          # sigue en el paso 1
        self.assertNotContains(r, "Regístrese como miembro")
        self.assertNotContains(r, "Eva")                             # no revela a quién pertenece
        self.assertIsNone(self.anon.session.get(f"inscripcion_{self.asamblea.id}"))

    def test_no_se_puede_registrar_de_nuevo_aqui(self):
        # Aunque se fuerce el paso 2 con esa identificación, no se crea el miembro ni la inscripción
        s = self.anon.session; s[f"inscripcion_{self.asamblea.id}"] = self.foraneo.identificacion; s.save()
        r = self._inscribir(nombre="Eva", apellido="Paz", celular="3001112233", id_tipo=self.anciano.id, usuario="epaz2",
                            password1="ClaveSegura.2026", password2="ClaveSegura.2026", dias=["2026-12-01"])
        self.assertContains(r, "registrada en otro presbiterio")
        self.assertEqual(Miembro.objects.filter(identificacion=self.foraneo.identificacion).count(), 1)
        self.assertFalse(User.objects.filter(username="epaz2").exists())

    def test_si_tambien_es_miembro_de_este_presbiterio_se_inscribe(self):
        Miembro.objects.create(id_usuario=User.objects.create_user("eva_central"), organizacion=self.presb,
                               identificacion=self.foraneo.identificacion, celular="3000000000", nombre="Eva",
                               apellido="Paz", id_estado=self.m_activo, id_tipo=self.anciano)
        self.assertContains(self._identificar(self.foraneo.identificacion), "Hola, Eva P.")


#==================================
#  MENÚ Y ACCESOS
#==================================
from .models import ModulosOrganizacion, PerfilUsuario
from . import accesos as reglas_accesos


class AccesosTests(AccesosReales, EscenarioMociones):
    def setUp(self):
        super().setUp()
        self.jefe = User.objects.create_user("jefe", password="x")
        self.up_jefe = Usuario_presbiterio.objects.create(presbiterio=self.presb, usuario=self.jefe, superusuario=True)
        self.u = self.luis.id_usuario
        self.up = Usuario_presbiterio.objects.create(presbiterio=self.presb, usuario=self.u)
        self.cargo = Cargo_organo.objects.create(codigo="SE", descripcion="Secretario")
        tipo = Tipo_organo.objects.create(organizacion=self.presb, codigo="CT", descripcion="Comité")
        self.organo = Organo.objects.create(organizacion=self.presb, codigo="FI", descripcion="Comité de Finanzas", id_tipo=tipo)

    def _como(self, user):
        self.client.force_login(user)
        s = self.client.session; s["presbiterio_id"] = self.presb.id; s.save()

    def _mods(self, user=None):
        return reglas_accesos.modulos_de(user or self.u, self.presb.id)

    def test_sin_perfil_no_tiene_modulos_y_el_superusuario_todos(self):
        self.assertEqual(self._mods(), set())
        self.assertEqual(self._mods(self.jefe), set(reglas_accesos.MODULOS))
        su = User.objects.create_superuser("root2", password="x")
        self.assertEqual(reglas_accesos.modulos_de(su, None), set(reglas_accesos.MODULOS))

    def test_perfil_extras_cargo_y_modulos_de_la_organizacion(self):
        perfil = PerfilUsuario.objects.create(presbiterio=self.presb, nombre="Secretaría", modulos=["asambleas", "asistentes"])
        self.up.perfil = perfil; self.up.modulos_extra = ["miembros"]; self.up.save()
        self.assertEqual(self._mods(), {"asambleas", "asistentes", "miembros"})
        Miembro_organo.objects.create(id_miembro=self.luis, id_organo=self.organo, id_cargo=self.cargo,
                                      fecha_inicio=datetime.date(2025, 1, 1))
        AccesoCargo.objects.create(presbiterio=self.presb, modulo="estadisticas", organo=self.organo, cargo=self.cargo)
        self.assertIn("estadisticas", self._mods())
        # El superusuario del sistema deshabilita módulos: nadie de la organización los ve
        ModulosOrganizacion.objects.create(presbiterio=self.presb, habilitados=["asambleas", "tablero"])
        self.assertEqual(self._mods(), {"asambleas"})
        self.assertEqual(self._mods(self.jefe), {"asambleas", "tablero"})
        self.up.activo = False; self.up.save()
        self.assertEqual(self._mods(), set())

    def test_middleware_bloquea_pagina_y_json(self):
        self._como(self.u)
        r = self.client.get(reverse("miembro_list"))
        self.assertEqual(r.status_code, 403)
        self.assertContains(r, "No tiene acceso al módulo «Miembros»", status_code=403)
        a = self._asamblea()
        r = self.client.post(reverse("mocion_crear", args=[a.id]), "{}", content_type="application/json")
        self.assertEqual((r.status_code, r.json()["status"]), (403, "error"))
        self.assertEqual(self.client.get(reverse("mi_votacion")).status_code, 403)   # Mi votación también se asigna
        self.assertEqual(self.client.post(reverse("mi_votacion_votar"), "{}", content_type="application/json").status_code, 403)
        self.up.modulos_extra = ["miembros", "mi_votacion"]; self.up.save()
        self.assertEqual(self.client.get(reverse("miembro_list")).status_code, 200)
        self.assertEqual(self.client.get(reverse("mi_votacion")).status_code, 200)

    def test_menu_muestra_solo_lo_permitido(self):
        self._como(self.u)
        r = self.client.get(reverse("cambiar_contrasena"))
        self.assertNotContains(r, reverse("miembro_list"))
        self.assertNotContains(r, reverse("mi_votacion"))          # sin el módulo no se muestra
        self.assertNotContains(r, "Módulo de asistente de votación")
        self.up.perfil = PerfilUsuario.objects.create(presbiterio=self.presb, nombre="Consulta", modulos=["miembros", "historial", "mi_votacion"])
        self.up.save()
        r = self.client.get(reverse("mi_votacion"))
        self.assertContains(r, reverse("miembro_list"))
        self.assertContains(r, reverse("reportes_historial"))
        self.assertNotContains(r, reverse("tablero_asamblea"))
        self.assertNotContains(r, reverse("usuarios_presbiterio"))   # administración: solo el superusuario
        self._como(self.jefe)
        self.assertContains(self.client.get(reverse("mi_votacion")), reverse("perfiles_usuario"))

    def test_superusuario_gestiona_perfiles_usuarios_y_cargos(self):
        self._como(self.jefe)
        r = self.client.post(reverse("perfiles_usuario"), {"nombre": "Mesa de votación", "descripcion": "",
                                                           "modulos": ["tablero", "asistentes", "noexiste"]})
        self.assertEqual(r.status_code, 200)   # «noexiste» no es una opción válida
        self.client.post(reverse("perfiles_usuario"), {"nombre": "Mesa de votación", "modulos": ["tablero", "asistentes"]})
        perfil = PerfilUsuario.objects.get(presbiterio=self.presb, nombre="Mesa de votación")
        self.assertEqual(perfil.modulos, ["tablero", "asistentes"])
        r = self.client.post(reverse("perfiles_usuario"), {"nombre": "mesa de votación", "modulos": []})
        self.assertContains(r, "Ya existe un perfil con ese nombre")
        self.client.post(reverse("usuario_accesos", args=[self.up.id]), {"perfil": perfil.id, "modulos_extra": ["iglesias"]})
        self.assertEqual(self._mods(), {"tablero", "asistentes", "iglesias"})
        self.assertContains(self.client.get(reverse("usuario_accesos", args=[self.up.id])), "perfil Mesa de votación")
        self.client.post(reverse("accesos_cargo"), {"modulo": "consistorios", "organo": self.organo.id, "cargo": self.cargo.id})
        r = self.client.post(reverse("accesos_cargo"), {"modulo": "consistorios", "organo": self.organo.id, "cargo": self.cargo.id})
        self.assertContains(r, "ya tienen acceso")
        acceso = AccesoCargo.objects.get(modulo="consistorios", organo=self.organo)
        self.client.post(reverse("accesos_cargo_quitar", args=[acceso.id]))
        self.assertFalse(AccesoCargo.objects.filter(pk=acceso.pk).exists())
        self.client.post(reverse("perfil_usuario_eliminar", args=[perfil.id]))
        self.up.refresh_from_db()
        self.assertIsNone(self.up.perfil)

    def test_paginas_de_accesos_solo_para_el_superusuario(self):
        self._como(self.u)
        for nombre in ("usuarios_presbiterio", "perfiles_usuario", "accesos_cargo"):
            self.assertRedirects(self.client.get(reverse(nombre)), reverse("configuracion_presbiterio")
                                 if nombre == "usuarios_presbiterio" else reverse("menu_principal_presbiterio"),
                                 fetch_redirect_response=False)

    def test_consistorios_por_cualquier_organo_y_cargo_configurado(self):
        cat = Categoria_iglesia.objects.create(presbiterio=self.presb, descripcion="Iglesia")
        Iglesia.objects.create(presbiterio=self.presb, nombre="Iglesia Este", categoria=cat)
        Miembro_organo.objects.create(id_miembro=self.luis, id_organo=self.organo, id_cargo=self.cargo,
                                      fecha_inicio=datetime.date(2025, 1, 1))
        self._como(self.u)
        self.assertEqual(self.client.get(reverse("consistorios")).context["filas"], [])
        AccesoCargo.objects.create(presbiterio=self.presb, modulo="consistorios", organo=self.organo, cargo=self.cargo)
        r = self.client.get(reverse("consistorios"))
        self.assertEqual([f["iglesia"].nombre for f in r.context["filas"]], ["Iglesia Este"])
        self.assertContains(r, "Secretario de Comité de Finanzas")

    def test_sistema_habilita_modulos_de_una_organizacion(self):
        su = User.objects.create_superuser("root3", password="x")
        self.client.force_login(su)
        self.client.post(reverse("organizacion_modulos", args=[self.presb.id]), {"habilitados": ["miembros", "iglesias"]})
        self.assertEqual(reglas_accesos.habilitados(self.presb.id), {"miembros", "iglesias"})
        self._como(self.jefe)
        r = self.client.post(reverse("perfiles_usuario"), {"nombre": "X", "modulos": ["tablero"]})
        self.assertEqual(r.status_code, 200)   # «tablero» ya no está disponible para los perfiles

    def test_comando_inicializa_consistorios_de_evangelismo(self):
        from django.core.management import call_command
        evang = Organo.objects.create(organizacion=self.presb, codigo="EV", descripcion="Comité de Evangelismo",
                                      id_tipo=self.organo.id_tipo)
        call_command("inicializar_accesos", "--aplicar", stdout=_io.StringIO())
        self.assertTrue(AccesoCargo.objects.filter(modulo="consistorios", organo=evang, cargo=self.cargo).exists())
        self.assertFalse(AccesoCargo.objects.filter(organo=self.organo).exists())


#==================================
#  SUPERUSUARIO DEL SISTEMA: trabajar en una organización
#==================================
class SuperusuarioSistemaEnOrganizacionTests(EscenarioMociones):
    def setUp(self):
        super().setUp()
        self.root = User.objects.create_superuser("root9", password="x")
        self.client.force_login(self.root)   # sesión nueva: sin presbiterio

    def test_sin_presbiterio_va_al_selector_en_lugar_de_fallar(self):
        for nombre in ("crear-asamblea", "iglesias_pres_list", "reportes_estadistica_presbiterio", "miembro_list"):
            r = self.client.get(reverse(nombre))
            self.assertRedirects(r, reverse("seleccionar_organizacion") + "?siguiente=" + reverse(nombre).replace("/", "%2F"),
                                 fetch_redirect_response=False, msg_prefix=nombre)
        r = self.client.post(reverse("mocion_crear", args=[1]), "{}", content_type="application/json", HTTP_SEC_FETCH_MODE="cors")
        self.assertEqual((r.status_code, r.json()["status"]), (400, "error"))
        self.assertContains(self.client.get(reverse("seleccionar_organizacion")), self.presb.nombre)

    def test_elige_organizacion_y_trabaja_en_ella(self):
        r = self.client.post(reverse("seleccionar_organizacion"), {"organizacion": self.presb.id,
                                                                    "siguiente": reverse("crear-asamblea")})
        self.assertRedirects(r, reverse("crear-asamblea"), fetch_redirect_response=False)
        self.assertEqual((self.client.session["presbiterio_id"], self.client.session["presbiterio_nombre"]),
                         (self.presb.id, self.presb.nombre))
        self.assertEqual(self.client.get(reverse("crear-asamblea")).status_code, 200)
        self.assertEqual(self.client.get(reverse("iglesias_pres_list")).status_code, 200)
        self.assertEqual(self.client.get(reverse("reportes_estadistica_presbiterio")).status_code, 200)
        r = self.client.get(reverse("mi_votacion"))
        self.assertContains(r, f"Trabajando en <b>{self.presb.nombre}</b>")
        self.client.post(reverse("seleccionar_organizacion"), {"accion": "salir"})
        self.assertNotIn("presbiterio_id", self.client.session)

    def test_no_redirige_a_otro_sitio_ni_entra_a_inactivas(self):
        r = self.client.post(reverse("seleccionar_organizacion"), {"organizacion": self.presb.id, "siguiente": "https://otro.com/x"})
        self.assertRedirects(r, reverse("menu_principal_presbiterio"), fetch_redirect_response=False)
        Presbiterio.objects.filter(pk=self.presb.pk).update(activo=False)
        self.assertEqual(self.client.post(reverse("seleccionar_organizacion"), {"organizacion": self.presb.id}).status_code, 404)

    def test_solo_el_superusuario_del_sistema_usa_el_selector(self):
        self.client.force_login(self.user)
        self.assertRedirects(self.client.get(reverse("seleccionar_organizacion")), reverse("menu_principal_presbiterio"),
                             fetch_redirect_response=False)

    def test_usuario_de_dos_organizaciones_ve_las_iglesias_de_la_sesion(self):
        # Antes fallaba (get_object_or_404 de Usuario_presbiterio con dos resultados)
        otro = crear_presbiterio("Presbiterio Sur")
        Usuario_presbiterio.objects.create(presbiterio=self.presb, usuario=self.user)
        Usuario_presbiterio.objects.create(presbiterio=otro, usuario=self.user)
        self.client.force_login(self.user)
        s = self.client.session; s["presbiterio_id"] = self.presb.id; s.save()
        self.assertEqual(self.client.get(reverse("iglesias_pres_list")).status_code, 200)


class CambiarContrasenaTests(TestCase):
    def setUp(self):
        self.u = User.objects.create_user("ana", password="ClaveVieja.2025")
        org = crear_presbiterio("Presbiterio de la clave")
        Usuario_presbiterio.objects.create(usuario=self.u, presbiterio=org, activo=True)
        self.client.force_login(self.u)
        s = self.client.session; s["presbiterio_id"] = org.id; s.save()
        self.org = org
        self.url = reverse("cambiar_contrasena")

    def _cambiar(self, actual, nueva, confirmar=None):
        return self.client.post(self.url, {"old_password": actual, "new_password1": nueva, "new_password2": confirmar or nueva}, follow=True)

    def test_cambia_y_conserva_la_sesion(self):
        r = self._cambiar("ClaveVieja.2025", "OtraClave.Segura26")
        self.assertContains(r, "Su contraseña fue cambiada")
        self.u.refresh_from_db()
        self.assertTrue(self.u.check_password("OtraClave.Segura26"))
        self.assertEqual(self.client.session.get("presbiterio_id"), self.org.id)   # sigue con su presbiterio
        self.assertEqual(self.client.get(self.url).status_code, 200)          # y con la sesión iniciada

    def test_validaciones(self):
        self.assertContains(self._cambiar("mal", "OtraClave.Segura26"), "La contraseña actual no es correcta")
        self.assertContains(self._cambiar("ClaveVieja.2025", "OtraClave.Segura26", "distinta"), "no coinciden")
        self.assertContains(self._cambiar("ClaveVieja.2025", "ClaveVieja.2025"), "debe ser distinta de la actual")
        self.u.refresh_from_db()
        self.assertTrue(self.u.check_password("ClaveVieja.2025"))

    def test_requiere_sesion_y_aparece_en_el_menu(self):
        self.assertContains(self.client.get(self.url), reverse("cambiar_contrasena"))
        self.client.logout()
        self.assertEqual(self.client.get(self.url).status_code, 302)


class IngresoTests(TestCase):
    def test_pagina_de_ingreso_y_error_en_espanol(self):
        u = User.objects.create_user("ana", password="Clave.Segura2026")
        Usuario_presbiterio.objects.create(usuario=u, presbiterio=crear_presbiterio("Ingreso"), activo=True)
        url = reverse("login_presbiterio")
        r = self.client.get(url + "?next=/presbiterio/miembros/")
        self.assertContains(r, "Bienvenido a La Grey")
        self.assertContains(r, 'name="next" value="/presbiterio/miembros/"')
        r = self.client.post(url, {"username": "ana", "password": "mala"})
        self.assertContains(r, "Usuario o contraseña incorrectos")
        r = self.client.post(url, {"username": "ana", "password": "Clave.Segura2026"})
        self.assertRedirects(r, reverse("menu_principal_presbiterio"), fetch_redirect_response=False)

    def test_vuelve_a_la_pagina_pedida_solo_si_es_del_sitio(self):
        u = User.objects.create_user("ana", password="Clave.Segura2026")
        Usuario_presbiterio.objects.create(usuario=u, presbiterio=crear_presbiterio("Ingreso"), activo=True)
        url = reverse("login_presbiterio")
        datos = {"username": "ana", "password": "Clave.Segura2026"}
        r = self.client.post(url + "?next=/presbiterio/cuenta/contrasena/", datos)
        self.assertRedirects(r, "/presbiterio/cuenta/contrasena/", fetch_redirect_response=False)
        self.client.logout()
        r = self.client.post(url + "?next=https://otro.com/", datos)
        self.assertRedirects(r, reverse("menu_principal_presbiterio"), fetch_redirect_response=False)



class PaginadorTests(TestCase):
    def test_paginas_con_saltos_y_filtros(self):
        from django.core.paginator import Paginator
        from django.template import Context, Template
        from django.test import RequestFactory
        req = RequestFactory().get("/x", {"q": "río", "page": "7"})
        pagina = Paginator(list(range(250)), 10).get_page(7)
        html = Template("{% include 'presbiterio/_paginador.html' with pagina=pagina %}").render(Context({"pagina": pagina, "request": req}))
        self.assertIn("61–70 de 250", html)
        self.assertIn('aria-current="page">7<', html)
        self.assertIn("…", html)                                   # 1 … 6 7 8 … 25
        self.assertIn("q=r%C3%ADo&amp;page=8", html)                # conserva la búsqueda
        un_pagina = Paginator([1, 2], 10).get_page(1)
        self.assertNotIn("pg-botones", Template("{% include 'presbiterio/_paginador.html' with pagina=p %}").render(Context({"p": un_pagina, "request": req})))


#==================================
#  TIPO DE ASAMBLEA (ordinaria / extraordinaria)
#==================================
from . import tipos_asamblea as reglas_tipo_asamblea
from .models import Tipo_asamblea


class TipoAsambleaTests(EscenarioMociones):
    def _datos(self, **extra):
        d = {"numero": 300, "titulo": "Asamblea de prueba", "descripcion": "", "fecha_inicio": "2027-03-05",
             "fecha_fin": "2027-03-06", "hora_inicio": "08:00", "hora_fin": "17:00", "id_estado": self.abierta.id,
             "id_modalidad": self.asamblea_base_modalidad().id}
        d.update(extra)
        return d

    def asamblea_base_modalidad(self):
        return Modalidad_asamblea.objects.first() or Modalidad_asamblea.objects.create(codigo="P", descripcion="Presencial")

    def test_crea_el_catalogo_y_propone_ordinaria(self):
        r = self.client.get(reverse("crear-asamblea"))
        self.assertEqual(set(Tipo_asamblea.objects.values_list("descripcion", flat=True)), {"Ordinaria", "Extraordinaria"})
        self.assertEqual(r.context["form"].initial["id_tipo"], reglas_tipo_asamblea.ordinaria().pk)
        self.assertContains(r, "Tipo de asamblea")

    def test_tipo_obligatorio_y_se_guarda(self):
        r = self.client.post(reverse("crear-asamblea"), self._datos())
        self.assertTrue(r.context["form"].errors.get("id_tipo"))
        extra = reglas_tipo_asamblea.extraordinaria()
        self.client.post(reverse("crear-asamblea"), self._datos(id_tipo=extra.id))
        a = Asamblea.objects.get(numero=300)
        self.assertEqual(a.id_tipo, extra)
        self.assertTrue(reglas_tipo_asamblea.es_extraordinaria(a))
        self.assertContains(self.client.get(reverse("asamblea", args=[a.id])), "Asamblea extraordinaria")

    def test_filtros_en_la_lista_y_en_el_reporte(self):
        o, e = reglas_tipo_asamblea.ordinaria(), reglas_tipo_asamblea.extraordinaria()
        a1 = self._asamblea(); Asamblea.objects.filter(pk=a1.pk).update(id_tipo=o, id_usuario=self.user)
        a2 = self._asamblea(); Asamblea.objects.filter(pk=a2.pk).update(id_tipo=e, id_usuario=self.user, titulo="La extra")
        r = self.client.get(reverse("asambleas"), {"tipo-buscar": e.id})
        self.assertEqual([x.id for x in r.context["asambleas"]], [a2.id])
        r = self.client.get(reverse("reporte_asambleas"), {"tipo": o.id})
        self.assertEqual([x.id for x in r.context["pagina"]], [a1.id])

    def test_desde_texto_y_comando(self):
        self.assertEqual(reglas_tipo_asamblea.desde_texto("Asamblea EXTRAORDINARIA – Acta No. 4").descripcion, "Extraordinaria")
        self.assertEqual(reglas_tipo_asamblea.desde_texto("Asamblea – Acta No. 5").descripcion, "Ordinaria")
        a = self._asamblea(); Asamblea.objects.filter(pk=a.pk).update(titulo="Sesión extraordinaria de enero", id_tipo=None)
        from django.core.management import call_command
        call_command("asignar_tipo_asambleas", "--aplicar", stdout=_io.StringIO())
        a.refresh_from_db()
        self.assertEqual(a.id_tipo.descripcion, "Extraordinaria")

    def test_importar_mociones_asigna_el_tipo_del_acta(self):
        with open(EJEMPLO_XLSX, "rb") as f:
            datos = reglas_importar.leer(SimpleUploadedFile("acta.xlsx", f.read()))
        self.assertEqual(datos["tipo"], "Ordinaria")
        asamblea, *_ = reglas_importar.registrar(self.presb, datos, self.user)
        self.assertEqual(asamblea.id_tipo.descripcion, "Ordinaria")


#==================================
#  BUSCADORES GENERALES
#==================================
from .models import DocumentoAsamblea, Estado_mocion, Tipo_presenta_mocion


@override_settings(MEDIA_ROOT=MEDIA_PRUEBAS)
class BuscadoresTests(EscenarioMociones):
    """Búsquedas (con todos los módulos permitidos; el acceso por perfil se prueba en BuscadoresAccesoTests)."""

    def setUp(self):
        super().setUp()
        self.ord, self.ext = tipos_asamblea_reglas().ordinaria(), tipos_asamblea_reglas().extraordinaria()
        Asamblea.objects.filter(pk=self.asamblea.pk).update(id_tipo=self.ord)
        self.extra = Asamblea.objects.create(
            id_usuario=self.user, organizacion=self.presb, numero=7, titulo="Reforma de estatutos",
            fecha_inicio=datetime.date(2027, 3, 1), fecha_fin=datetime.date(2027, 3, 1), hora_inicio=datetime.time(8),
            hora_fin=datetime.time(12), id_estado=self.abierta, id_modalidad=self.mod["Virtual"], id_tipo=self.ext)
        estado = Estado_mocion.objects.create(codigo="P", descripcion="Pendiente")
        presenta = Tipo_presenta_mocion.objects.create(codigo="O", descripcion="Órgano")
        base = {"id_estado": estado, "id_tipo": self.enmienda, "id_tipo_presenta": presenta, "id_organo_presenta": self.organo}
        self.m1 = Mocion.objects.create(id_asamblea=self.asamblea, titulo="Becas para seminaristas",
                                        mocion="Crear un fondo de becas", **base)
        self.m2 = Mocion.objects.create(id_asamblea=self.extra, titulo="Cambio del artículo 4",
                                        mocion="Reducir el período del moderador", **base)
        otra = crear_presbiterio("Ajena")
        a_ajena = self._asamblea(presb=otra)
        Mocion.objects.create(id_asamblea=a_ajena, titulo="Becas ajenas", **base)

    def test_usuario_ajeno_a_la_organizacion_no_entra(self):
        from django.test import Client
        c = Client(); c.force_login(self.luis.id_usuario)
        Usuario_presbiterio.objects.filter(usuario=self.luis.id_usuario).update(activo=False)   # ya no es de la organización
        s = c.session; s["presbiterio_id"] = self.presb.id; s.save()
        self.assertEqual(c.get(reverse("buscar_mociones")).status_code, 302)

    def test_mociones_por_texto_y_filtros_de_asamblea(self):
        url = reverse("buscar_mociones")
        ids = lambda **f: [m.id for m in self.client.get(url, f).context["pagina"]]
        self.assertEqual(set(ids()), {self.m1.id, self.m2.id})          # nunca las de otra organización
        self.assertEqual(ids(q="becas"), [self.m1.id])
        self.assertEqual(ids(q="período moderador"), [self.m2.id])      # todas las palabras, en el texto
        self.assertEqual(ids(numero=7), [self.m2.id])
        self.assertEqual(ids(tipo=self.ext.id), [self.m2.id])
        self.assertEqual(ids(modalidad=self.mod["Presencial"].id), [self.m1.id])
        self.assertEqual(ids(desde="2027-01-01"), [self.m2.id])
        self.assertEqual(ids(hasta="2026-12-01"), [self.m1.id])
        self.assertEqual(ids(desde="2026-12-02", hasta="2026-12-02"), [self.m1.id])   # cae dentro de la asamblea
        self.assertEqual(ids(numero="x"), ids())                         # filtros inválidos se ignoran

    def _informe(self, asamblea, organo=None, miembro=None, nombre="informe.pdf"):
        inf = InformeAsamblea.objects.create(asamblea=asamblea, organo=organo, miembro=miembro)
        ar = ArchivoInforme(informe=inf, nombre_original=nombre)
        ar.archivo.save(nombre, SimpleUploadedFile(nombre, b"%PDF informe"), save=True)
        return inf, ar

    def test_informes_por_organo_o_moderador_y_descarga(self):
        i_org, ar = self._informe(self.asamblea, organo=self.organo)
        i_mod, _ = self._informe(self.extra, miembro=self.ana, nombre="moderador.pdf")
        url = reverse("buscar_informes")
        ids = lambda **f: [i.id for i in self.client.get(url, f).context["pagina"]]
        self.assertEqual(ids(), [i_org.id])                               # por órgano es lo predeterminado
        self.assertEqual(ids(organo=self.organo.id), [i_org.id])
        self.assertEqual(ids(por="moderador"), [i_mod.id])
        self.assertEqual(ids(por="moderador", moderador="ana pérez"), [i_mod.id])
        self.assertEqual(ids(por="moderador", moderador="luis"), [])
        self.assertEqual(ids(por="moderador", tipo=self.ord.id), [])
        r = self.client.get(url)
        enlace = reverse("buscar_archivo_informe", args=[ar.id])
        self.assertContains(r, enlace)
        r = self.client.get(enlace)
        self.assertEqual(r.status_code, 200)
        self.assertIn("attachment", r["Content-Disposition"])
        self.assertIn("informe.pdf", r["Content-Disposition"])
        self.assertIn("inline", self.client.get(enlace + "?descargar=0")["Content-Disposition"])

    def test_actas_de_asamblea(self):
        doc = DocumentoAsamblea(asamblea=self.extra, tipo=DocumentoAsamblea.ACTA, nombre_original="acta7.pdf")
        doc.archivo.save("acta7.pdf", SimpleUploadedFile("acta7.pdf", b"%PDF"), save=True)
        url = reverse("buscar_actas_asamblea")
        ids = lambda **f: [a.id for a in self.client.get(url, f).context["pagina"]]
        self.assertEqual(ids(), [self.extra.id])                          # solo asambleas con documentos
        self.assertEqual(ids(q="estatutos"), [self.extra.id])
        self.assertEqual(ids(q="acta7"), [self.extra.id])                 # también por nombre del archivo
        self.assertEqual(ids(tipo=self.ord.id), [])
        self.assertEqual(self.client.get(reverse("buscar_archivo_asamblea", args=[doc.id])).status_code, 200)
        # Un documento de otra organización no se descarga aunque se conozca su número
        ajena = self._asamblea(presb=crear_presbiterio("Lejana"))
        otro = DocumentoAsamblea(asamblea=ajena, tipo=DocumentoAsamblea.ACTA, nombre_original="x.pdf")
        otro.archivo.save("x.pdf", SimpleUploadedFile("x.pdf", b"%PDF"), save=True)
        self.assertEqual(self.client.get(reverse("buscar_archivo_asamblea", args=[otro.id])).status_code, 404)

    def test_actas_de_organos_solo_confirmadas(self):
        a1 = Acta.objects.create(id_organo=self.organo, numero=1, fecha=datetime.date(2026, 2, 3), titulo="Plan de becas",
                                 asunto="Presupuesto del año", id_miembro=self.ana, confirmada=True)
        a2 = Acta.objects.create(id_organo=self.organo, numero=2, fecha=datetime.date(2026, 5, 9), titulo="Borrador",
                                 id_miembro=self.ana)
        ar = ArchivoActa(id_acta=a1, id_organo=self.organo, principal=True, nombre_original="acta1.pdf")
        ar.archivo.save("acta1.pdf", SimpleUploadedFile("acta1.pdf", b"%PDF"), save=True)
        ar2 = ArchivoActa(id_acta=a2, id_organo=self.organo, principal=True, nombre_original="acta2.pdf")
        ar2.archivo.save("acta2.pdf", SimpleUploadedFile("acta2.pdf", b"%PDF"), save=True)
        url = reverse("buscar_actas_organo")
        ids = lambda **f: [a.id for a in self.client.get(url, f).context["pagina"]]
        self.assertEqual(ids(), [a1.id])
        self.assertEqual(ids(organo=self.organo.id, q="presupuesto"), [a1.id])
        self.assertEqual(ids(numero=1), [a1.id])
        self.assertEqual(ids(desde="2026-03-01"), [])
        self.assertEqual(self.client.get(reverse("buscar_archivo_acta", args=[ar.id])).status_code, 200)
        self.assertEqual(self.client.get(reverse("buscar_archivo_acta", args=[ar2.id])).status_code, 404)


def tipos_asamblea_reglas():
    from . import tipos_asamblea
    return tipos_asamblea


class BuscadoresAccesoTests(AccesosReales, EscenarioAsistentes):
    """Cada buscador es un módulo: se asigna por separado en el perfil (o como extra) y la organización lo habilita."""
    RUTAS = {"buscador_mociones": "buscar_mociones", "buscador_informes": "buscar_informes",
             "buscador_actas_asamblea": "buscar_actas_asamblea", "buscador_actas_organo": "buscar_actas_organo"}

    def _perfil(self, *modulos):
        perfil = PerfilUsuario.objects.create(presbiterio=self.presb, nombre="Consulta", modulos=list(modulos))
        Usuario_presbiterio.objects.filter(usuario=self.user).update(perfil=perfil)

    def test_cuatro_modulos_en_la_seccion_buscar(self):
        from . import accesos
        self.assertEqual([c for c, _ in dict(accesos.por_seccion())["Buscar"]], list(accesos.BUSCADORES))

    def test_sin_perfil_no_entra_a_ninguno(self):
        for ruta in self.RUTAS.values():
            self.assertEqual(self.client.get(reverse(ruta)).status_code, 403, ruta)
        for ruta in ("buscar_archivo_informe", "buscar_archivo_asamblea", "buscar_archivo_acta"):
            self.assertEqual(self.client.get(reverse(ruta, args=[1])).status_code, 403, ruta)

    def test_solo_los_buscadores_del_perfil(self):
        self._perfil("buscador_mociones", "buscador_actas_organo")
        r = self.client.get(reverse("buscar_mociones"))
        self.assertEqual(r.status_code, 200)
        self.assertEqual([p[0] for p in r.context["buscadores"]], ["mociones", "actas_organo"])   # pestañas
        self.assertContains(r, reverse("buscar_actas_organo"))
        self.assertNotContains(r, reverse("buscar_informes"))
        self.assertNotContains(r, reverse("buscar_actas_asamblea"))
        self.assertEqual(self.client.get(reverse("buscar_informes")).status_code, 403)
        self.assertEqual(self.client.get(reverse("buscar_archivo_informe", args=[1])).status_code, 403)
        self.assertEqual(self.client.get(reverse("buscar_archivo_acta", args=[999])).status_code, 404)  # módulo sí, archivo no
        # Como módulo extra a un usuario
        Usuario_presbiterio.objects.filter(usuario=self.user).update(modulos_extra=["buscador_informes"])
        self.assertEqual(self.client.get(reverse("buscar_informes")).status_code, 200)

    def test_un_solo_buscador_no_muestra_pestanas(self):
        self._perfil("buscador_actas_asamblea")
        r = self.client.get(reverse("buscar_actas_asamblea"))
        self.assertNotContains(r, 'class="bus-nav"')

    def test_deshabilitado_en_la_organizacion(self):
        from . import accesos
        self._perfil(*accesos.BUSCADORES)
        accesos.guardar_habilitados(self.presb, ["buscador_informes"], self.user)
        self.assertEqual(self.client.get(reverse("buscar_informes")).status_code, 200)
        self.assertEqual(self.client.get(reverse("buscar_mociones")).status_code, 403)

    def test_inicializar_accesos_habilita_y_divide_la_clave_vieja(self):
        from django.core.management import call_command
        from . import accesos
        perfil = PerfilUsuario.objects.create(presbiterio=self.presb, nombre="Viejo", modulos=["miembros", "buscadores"])
        ModulosOrganizacion.objects.create(presbiterio=self.presb, habilitados=["miembros"])
        tipo = Tipo_organo.objects.create(organizacion=self.presb, codigo="CO", descripcion="Comisión")
        organo = Organo.objects.create(organizacion=self.presb, codigo="CE", descripcion="Comisión", id_tipo=tipo)
        cargo = Cargo_organo.objects.create(codigo="SE", descripcion="Secretario")
        AccesoCargo.objects.create(presbiterio=self.presb, modulo="buscadores", organo=organo, cargo=cargo)
        call_command("inicializar_accesos", stdout=_io.StringIO())
        perfil.refresh_from_db()
        self.assertEqual(perfil.modulos, ["miembros", "buscadores"])            # sin --aplicar no cambia nada
        call_command("inicializar_accesos", "--aplicar", stdout=_io.StringIO())
        perfil.refresh_from_db()
        self.assertEqual(perfil.modulos, ["miembros", *accesos.BUSCADORES, "mi_votacion", "notificaciones"])
        self.assertEqual(accesos.habilitados(self.presb.id), {"miembros", *accesos.MODULOS_NUEVOS})
        self.assertEqual(set(AccesoCargo.objects.values_list("modulo", flat=True)), set(accesos.BUSCADORES))


#==================================
#  HISTÓRICO DE MIS VOTACIONES
#==================================
from .models import VotoPostulacion


class MisVotacionesTests(EscenarioMociones):
    def setUp(self):
        super().setUp()
        self.mocion = Mocion.objects.create(id_asamblea=self.asamblea, titulo="Comprar sillas", mocion="Para el templo",
                                            id_estado=Estado_mocion.objects.get_or_create(codigo="P", descripcion="Pendiente")[0],
                                            id_tipo=self.enmienda,
                                            id_tipo_presenta=Tipo_presenta_mocion.objects.create(codigo="O", descripcion="Órgano"),
                                            id_organo_presenta=self.organo)
        ahora = timezone.now()
        mia, otro = self.asis[0], self.asis[1]
        self.votante = mia.id_miembro.id_usuario
        Usuario_presbiterio.objects.create(usuario=self.votante, presbiterio=self.presb, activo=True)
        # Intento 1 reiniciado (no contó) e intento 2 aprobado
        p1 = ProcesoVotacion.objects.create(mocion=self.mocion, modalidad="S", abierta=False, reiniciada=True,
                                            inicio=ahora - datetime.timedelta(hours=2))
        p2 = ProcesoVotacion.objects.create(mocion=self.mocion, modalidad="S", abierta=False, intento=2, aprobada=True,
                                            a_favor=2, en_contra=1, inicio=ahora - datetime.timedelta(hours=1))
        VotoAsistente.objects.create(proceso=p1, asistente=mia, en_contra=1)
        VotoAsistente.objects.create(proceso=p2, asistente=mia, a_favor=1)
        VotoAsistente.objects.create(proceso=p2, asistente=otro, en_contra=1)     # de otra persona: no se ve
        # Elección
        eleccion = EleccionPostulacion.objects.create(asamblea=self.asamblea, organo=self.organo, votada=True)
        cand = Candidato.objects.create(eleccion=eleccion, miembro=self.luis, elegido=True)
        pp = ProcesoVotacionPostulacion.objects.create(eleccion=eleccion, abierta=False, inicio=ahora)
        vp = VotoPostulacion.objects.create(proceso=pp, asistente=mia)
        vp.candidatos.add(cand)
        self.client.force_login(self.votante)
        s = self.client.session; s["presbiterio_id"] = self.presb.id; s.save()

    def test_solo_mis_votos_con_resumen(self):
        r = self.client.get(reverse("mis_votaciones"))
        self.assertEqual(r.status_code, 200)
        votos = list(r.context["pagina"])
        self.assertEqual([(v.clase, v.intento) for v in votos], [("postulacion", 1), ("mocion", 2), ("mocion", 1)])
        self.assertEqual(votos[1].opcion_display, "A favor")
        self.assertFalse(votos[2].conto)
        self.assertEqual(votos[0].candidatos, [(self.luis.nombre_completo, True)])
        res = r.context["resumen"]
        self.assertEqual((res["total"], res["a_favor"], res["en_contra"], res["elecciones"]), (3, 1, 0, 1))
        self.assertContains(r, "este voto no quedó en el resultado")
        self.assertContains(r, "Elegido")

    def test_filtros(self):
        url = reverse("mis_votaciones")
        clases = lambda **f: [v.clase for v in self.client.get(url, f).context["pagina"]]
        self.assertEqual(clases(clase="postulacion"), ["postulacion"])
        self.assertEqual(clases(clase="mocion"), ["mocion", "mocion"])
        self.assertEqual(clases(q="sillas"), ["mocion", "mocion"])
        self.assertEqual(clases(q="rojas"), ["postulacion"])                # por candidato
        self.assertEqual(clases(numero=999), [])
        self.assertEqual(clases(hasta="2000-01-01"), [])

    def test_otra_organizacion_no_muestra_mis_votos(self):
        otra = crear_presbiterio("Otra")
        Usuario_presbiterio.objects.create(usuario=self.votante, presbiterio=otra, activo=True)
        s = self.client.session; s["presbiterio_id"] = otra.id; s.save()
        self.assertEqual(self.client.get(reverse("mis_votaciones")).context["resumen"]["total"], 0)


class MisVotacionesAccesoTests(AccesosReales, EscenarioAsistentes):
    def test_es_un_modulo_del_perfil(self):
        from . import accesos
        self.assertIn("mis_votaciones", [c for c, _ in dict(accesos.por_seccion())["Asamblea"]])
        self.assertEqual(self.client.get(reverse("mis_votaciones")).status_code, 403)
        Usuario_presbiterio.objects.filter(usuario=self.user).update(modulos_extra=["mi_votacion"])
        self.assertNotContains(self.client.get(reverse("mi_votacion")), reverse("mis_votaciones"))
        perfil = PerfilUsuario.objects.create(presbiterio=self.presb, nombre="Votante", modulos=["mis_votaciones"])
        Usuario_presbiterio.objects.filter(usuario=self.user).update(perfil=perfil)
        r = self.client.get(reverse("mis_votaciones"))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "Todavía no ha votado")
        self.assertContains(self.client.get(reverse("mi_votacion")), reverse("mis_votaciones"))   # enlace desde Mi votación


class MiVotacionModuloTests(AccesosReales, EscenarioAsistentes):
    """Mi votación es un módulo del perfil; inicializar_accesos lo conserva a quienes ya lo usaban."""

    def test_comando_lo_da_a_perfiles_y_usuarios_sin_perfil_solo_la_primera_vez(self):
        from django.core.management import call_command
        perfil = PerfilUsuario.objects.create(presbiterio=self.presb, nombre="Mesa", modulos=["tablero"])
        con_perfil = Usuario_presbiterio.objects.create(usuario=self.luis.id_usuario, presbiterio=self.presb,
                                                        activo=True, perfil=perfil)
        sin_perfil = Usuario_presbiterio.objects.get(usuario=self.user, presbiterio=self.presb)
        self.assertEqual(self.client.get(reverse("mi_votacion")).status_code, 403)
        call_command("inicializar_accesos", stdout=_io.StringIO())
        perfil.refresh_from_db()
        self.assertEqual(perfil.modulos, ["tablero"])                         # sin --aplicar no cambia
        call_command("inicializar_accesos", "--aplicar", stdout=_io.StringIO())
        perfil.refresh_from_db(); sin_perfil.refresh_from_db(); con_perfil.refresh_from_db()
        self.assertEqual(perfil.modulos, ["tablero", "mi_votacion", "notificaciones"])
        self.assertIn("mi_votacion", sin_perfil.modulos_extra)
        self.assertNotIn("mi_votacion", con_perfil.modulos_extra or [])      # lo recibe por su perfil
        self.assertEqual(self.client.get(reverse("mi_votacion")).status_code, 200)
        # Si luego el superusuario se lo quita a un perfil, volver a correr el comando no se lo devuelve
        perfil.modulos = ["tablero"]; perfil.save()
        call_command("inicializar_accesos", "--aplicar", stdout=_io.StringIO())
        perfil.refresh_from_db()
        self.assertEqual(perfil.modulos, ["tablero"])

    def test_sin_el_modulo_no_se_redirige_ni_ve_el_boton(self):
        from . import accesos
        self.assertIn("mi_votacion", [c for c, _ in dict(accesos.por_seccion())["Asamblea"]])
        self.assertNotIn("mi_votacion", [r for _, r, _ in accesos.MODULOS_PROPIOS])
        r = self.client.get(reverse("cambiar_contrasena"))
        self.assertNotContains(r, reverse("mi_votacion"))


#==================================
#  EVENTOS
#==================================
from . import eventos as reglas_ev
from .models import (AsistenciaEvento, CondicionEvento, DiaEvento, Evento, EventoGeneral, InscripcionEvento,
                     TipoEvento)

_dias = lambda n: reglas_ev.hoy() + datetime.timedelta(days=n)


class EscenarioEventos(EscenarioMociones):
    def setUp(self):
        super().setUp()
        Usuario_presbiterio.objects.get_or_create(usuario=self.user, presbiterio=self.presb, defaults={"activo": True})
        s = self.client.session; s["presbiterio_id"] = self.presb.id; s.save()
        self.tipo = TipoEvento.objects.create(organizacion=self.presb, nombre="Retiro")
        self.general = EventoGeneral.objects.create(
            organizacion=self.presb, tipo=self.tipo, codigo="RET001", nombre="Retiro de ministros", organo=self.organo,
            capacidad=3, cantidad=2, publico=False, fecha_inicio=_dias(-400), fecha_fin=_dias(400))
        self.general.tipos_miembro.add(self.ministro)
        reglas_ev.sincronizar_condiciones("Llevar Biblia\nPuntualidad", general=self.general)

    def _evento(self, inicio=1, fin=2, general=None, **extra):
        e = Evento.objects.create(general=general or self.general, nombre=extra.pop("nombre", "Retiro 2027"),
                                  fecha_inicio=_dias(inicio), fecha_fin=_dias(fin), **extra)
        reglas_ev.sincronizar_dias(e, datetime.time(8), datetime.time(17))
        return e

    def _publico(self, **extra):
        g = EventoGeneral.objects.create(organizacion=self.presb, tipo=self.tipo, codigo="CON001", nombre="Congreso",
                                         organo=self.organo, publico=True, cantidad=5, fecha_inicio=_dias(-30), **extra)
        return g


class EventosConfigTests(EscenarioEventos):
    def _enviar(self, **extra):
        datos = {"nombre": "Taller", "tipo": self.tipo.id, "organo": self.organo.id, "cantidad": 2,
                 "capacidad": "", "fecha_inicio": "2027-01-01", "fecha_fin": "", "activo": "on",
                 "condiciones_texto": "Mayor de edad\n\n- Inscripción previa\nmayor de edad"}
        datos.update(extra)
        return self.client.post(reverse("evento_general_crear"), datos)

    def test_codigo_se_genera_solo_y_se_muestra(self):
        r = self._enviar(codigo="ZZZZZZ")                                                    # lo que se envíe se ignora
        g = EventoGeneral.objects.exclude(pk=self.general.pk).get()
        self.assertRegex(g.codigo, r"^[A-HJ-NP-Z2-9]{6}$")
        self.assertNotEqual(g.codigo, "ZZZZZZ")
        self.assertIsNone(g.capacidad)                                                       # sin límite
        self.assertEqual(list(g.condiciones.values_list("texto", flat=True)), ["Mayor de edad", "Inscripción previa"])
        self.assertNotIn("codigo", self.client.get(reverse("evento_general_crear")).context["form"].fields)
        self.assertContains(self.client.get(reverse("evento_general_editar", args=[g.id])), g.codigo)
        self.assertContains(self.client.get(reverse("eventos_config")), g.codigo)
        # Al editar no cambia
        codigo = g.codigo
        self.client.post(reverse("evento_general_editar", args=[g.id]), {
            "nombre": "Taller 2", "tipo": self.tipo.id, "organo": self.organo.id, "cantidad": 2,
            "fecha_inicio": "2027-01-01", "activo": "on"})
        g.refresh_from_db()
        self.assertEqual((g.nombre, g.codigo), ("Taller 2", codigo))

    def test_codigos_unicos(self):
        from .models import generar_codigo_evento
        import secrets
        letras = iter("AAAAAA" + "AAAAAA" + "BCDEFG")                                       # dos choques y luego uno libre
        with mock.patch.object(secrets, "choice", side_effect=lambda alfabeto: next(letras)):
            self.assertEqual(generar_codigo_evento(lambda c: c == "AAAAAA"), "BCDEFG")
        self.assertEqual(len({EventoGeneral(organizacion=self.presb, tipo=self.tipo, organo=self.organo,
                                            nombre=str(n), fecha_inicio=_dias(0)).save() or n for n in range(5)}), 5)
        self.assertEqual(EventoGeneral.objects.values("codigo").distinct().count(), EventoGeneral.objects.count())

    def test_recurrente_pide_frecuencia_y_publico_ignora_tipos(self):
        self.assertTrue(self._enviar(recurrente="on").context["form"].errors["frecuencia"])
        self._enviar(recurrente="on", frecuencia="M", publico="on", tipos_miembro=[self.ministro.id])
        g = EventoGeneral.objects.get(nombre="Taller")
        self.assertEqual((g.frecuencia, g.tipos_miembro.count()), ("M", 0))

    def test_editar_conserva_condiciones_marcadas(self):
        e = self._evento()
        biblia = self.general.condiciones.get(texto="Llevar Biblia")
        e.condiciones.add(biblia)
        reglas_ev.sincronizar_condiciones("Llevar Biblia\nTraer cobija", general=self.general)
        self.assertEqual(list(e.condiciones.all()), [biblia])
        self.assertEqual(list(self.general.condiciones.values_list("texto", flat=True)), ["Llevar Biblia", "Traer cobija"])

    def test_esperados_y_periodos(self):
        g = EventoGeneral(fecha_inicio=datetime.date(2026, 1, 10), cantidad=2, recurrente=True, frecuencia="M")
        self.assertEqual(reglas_ev.esperados(g, datetime.date(2026, 3, 1)), 6)              # ene, feb, mar
        self.assertEqual(reglas_ev.limites_periodo(g, 1), (datetime.date(2026, 2, 1), datetime.date(2026, 2, 28)))
        g.frecuencia = "Q"
        self.assertEqual(reglas_ev.periodo(g, datetime.date(2026, 1, 25)), 1)
        self.assertEqual(reglas_ev.esperados(EventoGeneral(cantidad=4, recurrente=False)), 4)

    def test_configuracion_muestra_avance(self):
        self._evento(-10, -9)
        r = self.client.get(reverse("eventos_config"))
        fila = r.context["filas"][0]
        self.assertEqual((fila["realizados"], fila["esperados"]), (1, 2))
        self.assertContains(r, "RET001")

    def test_tipos_de_evento(self):
        self.client.post(reverse("eventos_config"), {"accion": "tipo", "nombre": " Congreso  anual "})
        self.assertTrue(TipoEvento.objects.filter(nombre="Congreso anual").exists())
        r = self.client.post(reverse("eventos_config"), {"accion": "tipo", "nombre": "retiro"})
        self.assertContains(r, "Ya existe")
        self.client.post(reverse("eventos_config"), {"accion": "tipo_eliminar", "tipo": self.tipo.id})
        self.assertTrue(TipoEvento.objects.filter(pk=self.tipo.id).exists())                # tiene eventos generales


@override_settings(MEDIA_ROOT=MEDIA_PRUEBAS)
class EventosOrganoTests(EscenarioEventos):
    def _enviar(self, **extra):
        datos = {"general": self.general.id, "nombre": "", "fecha_inicio": _dias(5).isoformat(),
                 "fecha_fin": _dias(7).isoformat(), "hora_inicio": "08:00", "hora_fin": "12:00", "capacidad": "",
                 "condiciones": [self.general.condiciones.first().id], "condiciones_propias_texto": "Traer cobija",
                 "inscripcion_abierta": "on"}
        datos.update(extra)
        return self.client.post(reverse("evento_crear"), datos)

    def test_crea_evento_con_dias_horario_y_condiciones(self):
        r = self._enviar()
        e = Evento.objects.get()
        self.assertRedirects(r, reverse("evento_detalle", args=[e.id]))
        self.assertEqual(e.nombre, "Retiro de ministros")                                    # nombre del general
        self.assertRegex(e.codigo, r"^[A-HJ-NP-Z2-9]{6}$")                                   # código generado
        self.assertContains(self.client.get(reverse("eventos_lista"), {"q": e.codigo.lower()}), e.codigo)
        self.assertContains(self.client.get(reverse("evento_inscripcion_token", args=[e.token])), e.codigo)
        self.assertEqual(e.dias.count(), 3)
        self.assertEqual({d.hora_inicio for d in e.dias.all()}, {datetime.time(8)})
        self.assertEqual([c.texto for c in reglas_ev.condiciones_de(e)], ["Llevar Biblia", "Traer cobija"])
        self.assertEqual(e.capacidad_efectiva, 3)
        r = self.client.get(reverse("evento_detalle", args=[e.id]))
        self.assertContains(r, str(e.token))

    def test_validaciones_frente_al_general(self):
        self.assertTrue(self._enviar(capacidad=10).context["form"].errors["capacidad"])
        self.assertTrue(self._enviar(fecha_fin=_dias(500).isoformat()).context["form"].errors["fecha_inicio"])
        self.assertTrue(self._enviar(fecha_fin=_dias(3).isoformat()).context["form"].errors["fecha_fin"])
        self._evento(); self._evento(10, 10)
        r = self._enviar()
        self.assertIn("Ya se programaron los 2", str(r.context["form"].errors["general"]))

    def test_recurrente_cuenta_por_periodo(self):
        g = self._publico(recurrente=True, frecuencia="A")
        g.cantidad = 1; g.save()
        self._evento(1, 1, general=g)
        r = self._enviar(general=g.id, condiciones=[])
        self.assertIn("de este periodo", str(r.context["form"].errors))

    def test_imagen_se_reemplaza_y_borra_la_anterior(self):
        from PIL import Image
        import io
        def png(color):
            b = io.BytesIO(); Image.new("RGB", (4, 4), color).save(b, "PNG")
            return SimpleUploadedFile("foto.png", b.getvalue(), content_type="image/png")
        self._enviar(imagen=png("red"))
        e = Evento.objects.get()
        self.assertTrue(e.imagen.name.endswith(f"eventos/evento_{e.id}.png"))
        ruta = e.imagen.path
        datos = {"nombre": e.nombre, "fecha_inicio": e.fecha_inicio.isoformat(), "fecha_fin": e.fecha_fin.isoformat(),
                 "inscripcion_abierta": "on", "imagen": png("blue")}
        self.client.post(reverse("evento_editar", args=[e.id]), datos)
        e.refresh_from_db()
        self.assertTrue(_os.path.exists(e.imagen.path))
        datos.pop("imagen"); datos["quitar_imagen"] = "on"
        self.client.post(reverse("evento_editar", args=[e.id]), datos)
        e.refresh_from_db()
        self.assertFalse(e.imagen)
        self.assertFalse(_os.path.exists(ruta))

    def test_codigo_del_evento_no_cambia_y_comando_completa_los_viejos(self):
        from django.core.management import call_command
        e = self._evento()
        codigo = e.codigo
        e.nombre = "Otro"; e.save()
        self.assertEqual(Evento.objects.get(pk=e.pk).codigo, codigo)
        Evento.objects.filter(pk=e.pk).update(codigo=None)                                    # creado antes del campo
        call_command("asignar_codigos_eventos", stdout=_io.StringIO())
        self.assertIsNone(Evento.objects.get(pk=e.pk).codigo)                                 # sin --aplicar
        call_command("asignar_codigos_eventos", "--aplicar", stdout=_io.StringIO())
        self.assertRegex(Evento.objects.get(pk=e.pk).codigo, r"^[A-HJ-NP-Z2-9]{6}$")

    def test_no_quita_dias_con_asistencia(self):
        e = self._evento(0, 2)
        i = reglas_ev.inscribir(e, "ANA1", miembro=self.ana)
        reglas_ev.registrar_asistencia(i, e.dias.last())
        e.fecha_fin = _dias(1)
        with self.assertRaises(ValidationError):
            reglas_ev.sincronizar_dias(e)

    def test_cancelar_y_reactivar(self):
        e = self._evento()
        self.client.post(reverse("evento_detalle", args=[e.id]), {"accion": "cancelar"})
        e.refresh_from_db(); self.assertTrue(e.cancelado)
        self.assertEqual(reglas_ev.estado(e), reglas_ev.CANCELADO)
        self.client.post(reverse("evento_detalle", args=[e.id]), {"accion": "reactivar"})
        e.refresh_from_db(); self.assertFalse(e.cancelado)


class EventosInscripcionTests(EscenarioEventos):
    def _url(self, e):
        return reverse("evento_inscripcion_token", args=[e.token])

    def _identificar(self, e, ident):
        return self.client.post(self._url(e), {"accion": "identificar", "identificacion": ident}, follow=True)

    def test_privado_solo_miembros_del_tipo_y_acepta_condiciones(self):
        self.client.logout()
        e = self._evento()
        e.condiciones.set(self.general.condiciones.all())
        self.assertEqual(self._identificar(e, "X999").context["paso"], "no_elegible")      # particular
        r = self._identificar(e, "LUI1")                                                     # anciano
        self.assertEqual(r.context["paso"], "no_elegible")
        self.assertContains(r, "solo para: Ministro")
        r = self._identificar(e, " ana1 ")
        self.assertEqual((r.context["paso"], r.context["nombre"]), ("datos", "Ana"))
        r = self.client.post(self._url(e), {"accion": "inscribir"})
        self.assertContains(r, "Debe aceptar las condiciones")
        r = self.client.post(self._url(e), {"accion": "inscribir", "acepto": "1"}, follow=True)
        self.assertEqual(r.context["paso"], "listo")
        i = InscripcionEvento.objects.get()
        self.assertEqual((i.miembro, i.identificacion, i.acepto_condiciones), (self.ana, "ANA1", True))
        self.assertEqual(self._identificar(e, "ANA1").context["paso"], "ya_inscrito")

    def test_publico_admite_particulares_y_respeta_cupo(self):
        self.client.logout()
        g = self._publico(capacidad=1)
        e = self._evento(general=g)
        r = self._identificar(e, "CC123")
        self.assertEqual(r.context["paso"], "datos")
        r = self.client.post(self._url(e), {"accion": "inscribir", "nombre": "", "apellido": "Gómez"})
        self.assertTrue(r.context["form"].errors["nombre"])
        r = self.client.post(self._url(e), {"accion": "inscribir", "nombre": "Marta", "apellido": "Gómez",
                                            "correo": "m@x.co"}, follow=True)
        self.assertEqual(r.context["paso"], "listo")
        self.assertTrue(InscripcionEvento.objects.get().es_particular)
        r = self.client.get(self._url(e))
        self.assertEqual((r.context["paso"], r.context["motivo"]), ("cerrada", "No quedan cupos disponibles."))

    def test_cerrado_cancelado_o_terminado(self):
        e = self._evento(-5, -4)
        self.assertEqual(self.client.get(self._url(e)).context["motivo"], "El evento ya terminó.")
        e2 = self._evento(inscripcion_abierta=False)
        self.assertIn("cerraron", self.client.get(self._url(e2)).context["motivo"])

    def test_regla_de_cupo_en_inscribir(self):
        e = self._evento(capacidad=1)
        reglas_ev.inscribir(e, "ANA1", miembro=self.ana)
        with self.assertRaises(ValidationError):
            reglas_ev.inscribir(e, "OTRA", miembro=self.ana, validar_cierre=False)


class EventosCheckinTests(EscenarioEventos):
    def setUp(self):
        super().setUp()
        self.e = self._evento(0, 2)
        self.i = reglas_ev.inscribir(self.e, "ANA1", miembro=self.ana)
        self.hoy = self.e.dias.get(fecha=reglas_ev.hoy())

    def _json(self, nombre, datos):
        return self.client.post(reverse(nombre, args=[self.e.id]), _json.dumps(datos), content_type="application/json")

    def test_buscar_y_registrar_asistencia(self):
        r = self.client.get(reverse("evento_panel_buscar", args=[self.e.id]), {"q": "pér", "dia": self.hoy.id}).json()
        self.assertEqual([(x["nombre"], x["presente"]) for x in r["resultados"]], [("Ana Pérez", False)])
        r = self._json("evento_checkin", {"dia": self.hoy.id, "inscripcion": self.i.id}).json()
        self.assertEqual((r["status"], r["vivo"]["asistentes"]), ("ok", 1))
        r = self._json("evento_checkin", {"dia": self.hoy.id, "inscripcion": self.i.id}).json()
        self.assertIn("ya tenía", r["message"])
        self._json("evento_checkin", {"dia": self.hoy.id, "inscripcion": self.i.id, "quitar": True})
        self.assertFalse(AsistenciaEvento.objects.exists())

    def test_inscribir_en_el_momento(self):
        r = self._json("evento_inscribir_panel", {"identificacion": "X1", "dia": self.hoy.id, "checkin": True}).json()
        self.assertIn("privado", r["message"])                                               # particular en privado
        g = self._publico()
        e = self._evento(0, 0, general=g)
        dia = e.dias.get()
        url = reverse("evento_inscribir_panel", args=[e.id])
        r = self.client.post(url, _json.dumps({"identificacion": "X1", "dia": dia.id}), content_type="application/json").json()
        self.assertEqual(r["status"], "particular")
        r = self.client.post(url, _json.dumps({"identificacion": "X1", "dia": dia.id, "checkin": True, "nombre": "Pedro",
                                              "apellido": "Ruiz"}), content_type="application/json").json()
        self.assertEqual(r["status"], "ok")
        self.assertEqual(AsistenciaEvento.objects.get().inscripcion.nombre, "Pedro")

    def test_dashboard_pantalla_y_estado(self):
        reglas_ev.registrar_asistencia(self.i, self.hoy)
        r = self.client.get(reverse("evento_dashboard", args=[self.e.id]))
        self.assertEqual((r.context["r"]["inscritos"], r.context["r"]["asistieron"], r.context["r"]["num_dias"]), (1, 1, 3))
        self.assertEqual(list(r.context["pagina"])[0]["asistidos"], 1)
        self.assertContains(self.client.get(reverse("evento_pantalla", args=[self.e.id])), "Ana Pérez")
        v = self.client.get(reverse("evento_estado", args=[self.e.id]), {"dia": self.hoy.id}).json()
        self.assertEqual((v["asistentes"], v["inscritos"], v["porcentaje"]), (1, 1, 100))
        r = self.client.post(reverse("evento_dashboard", args=[self.e.id]), {"accion": "cancelar_inscripcion", "inscripcion": self.i.id})
        self.i.refresh_from_db(); self.assertFalse(self.i.cancelada)                        # ya asistió

    def test_reportes_y_mis_eventos(self):
        reglas_ev.registrar_asistencia(self.i, self.hoy)
        pasado = self._evento(-20, -19, nombre="Retiro pasado")
        reglas_ev.inscribir(pasado, "ANA1", miembro=self.ana, validar_cierre=False)
        r = self.client.get(reverse("reporte_eventos_realizados"))
        g = r.context["grupos"][0]
        self.assertEqual((g["tipo"], g["realizado"], g["en_curso"]), ("Retiro", 1, 1))
        r = self.client.get(reverse("reporte_evento_asistencia"), {"evento": self.e.id})
        self.assertEqual(list(r.context["pagina"])[0]["asistidos"], 1)
        r = self.client.get(reverse("reporte_evento_asistencia"), {"evento": self.e.id, "asistencia": "ninguna"})
        self.assertEqual(len(list(r.context["pagina"])), 0)
        r = self.client.get(reverse("reporte_asistencia_personas"), {"q": "ana"})
        p = list(r.context["pagina"])[0]
        self.assertEqual((p["asistio"], p["inscrito"], p["dias"]), (1, 2, 1))
        r = self.client.get(reverse("reporte_asistencia_personas"), {"persona": "ANA1"})
        self.assertEqual(len(r.context["detalle"]), 2)
        # Mis eventos de Ana (usuario del miembro)
        Usuario_presbiterio.objects.create(usuario=self.ana.id_usuario, presbiterio=self.presb, activo=True)
        self.client.force_login(self.ana.id_usuario)
        s = self.client.session; s["presbiterio_id"] = self.presb.id; s.save()
        r = self.client.get(reverse("mis_eventos"))
        self.assertEqual((r.context["total_asistidos"], r.context["pagina"].paginator.count), (1, 2))
        self.assertEqual(self.client.get(reverse("mis_eventos"), {"ver": "asistidos"}).context["pagina"].paginator.count, 1)


class EventosAccesoTests(AccesosReales, EscenarioEventos):
    """El secretario/moderador del órgano gestiona sus eventos sin módulo; la configuración y los reportes son módulos."""

    def setUp(self):
        super().setUp()
        hoy = reglas_ev.hoy()
        self.secretario = Cargo_organo.objects.create(codigo="SE", descripcion="Secretario")
        vocal = Cargo_organo.objects.create(codigo="VO", descripcion="Vocal")
        for m, cargo in ((self.ana, self.secretario), (self.luis, vocal)):
            Miembro_organo.objects.create(id_miembro=m, id_organo=self.organo, id_cargo=cargo,
                                          fecha_inicio=datetime.date(2024, 1, 1), fecha_fin=hoy + datetime.timedelta(days=300))
            Usuario_presbiterio.objects.create(usuario=m.id_usuario, presbiterio=self.presb, activo=True)
        self.e = self._evento()

    def _como(self, miembro):
        self.client.force_login(miembro.id_usuario)
        s = self.client.session; s["presbiterio_id"] = self.presb.id; s.save()

    def test_secretario_del_organo_gestiona_sin_modulo(self):
        self._como(self.ana)
        r = self.client.get(reverse("eventos_lista"))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "Eventos de mis órganos")                                     # menú
        for ruta in ("evento_detalle", "evento_dashboard", "evento_panel", "evento_pantalla"):
            self.assertEqual(self.client.get(reverse(ruta, args=[self.e.id])).status_code, 200, ruta)
        self.assertEqual(self.client.get(reverse("eventos_config")).status_code, 403)
        self.assertEqual(self.client.get(reverse("reporte_eventos_realizados")).status_code, 403)

    def test_otro_cargo_u_otro_organo_no_entra(self):
        self._como(self.luis)
        r = self.client.get(reverse("eventos_lista"))
        self.assertEqual(r.status_code, 403)
        self.assertContains(r, "secretario o el moderador", status_code=403)
        r = self.client.post(reverse("evento_checkin", args=[self.e.id]), "{}", content_type="application/json")
        self.assertEqual(r.status_code, 403)
        self._como(self.ana)
        otro = Organo.objects.create(organizacion=self.presb, codigo="OT", descripcion="Otro", id_tipo=self.organo.id_tipo)
        g = EventoGeneral.objects.create(organizacion=self.presb, tipo=self.tipo, codigo="OTR001", nombre="Ajeno",
                                         organo=otro, fecha_inicio=_dias(-5))
        ajeno = self._evento(general=g)
        self.assertEqual(self.client.get(reverse("evento_detalle", args=[ajeno.id])).status_code, 403)

    def test_modulos_en_el_perfil(self):
        from . import accesos
        self.assertEqual([c for c, _ in dict(accesos.por_seccion())["Eventos"]],
                         ["eventos_config", "eventos", "eventos_reportes", "mis_eventos"])
        perfil = PerfilUsuario.objects.create(presbiterio=self.presb, nombre="Eventos",
                                              modulos=["eventos_config", "eventos", "eventos_reportes", "mis_eventos"])
        Usuario_presbiterio.objects.filter(usuario=self.luis.id_usuario).update(perfil=perfil)
        self._como(self.luis)
        for ruta in ("eventos_config", "eventos_lista", "reporte_eventos_realizados", "mis_eventos"):
            self.assertEqual(self.client.get(reverse(ruta)).status_code, 200, ruta)
        self.assertEqual(self.client.get(reverse("evento_panel", args=[self.e.id])).status_code, 200)


#==================================
#  MENSAJES (correo y WhatsApp)
#==================================
from django.core import mail
from . import mensajes as reglas_msj
from .models import Mensaje, MensajeDestinatario as MD


class EscenarioMensajes(EscenarioEventos):
    def setUp(self):
        super().setUp()
        for m, correo in ((self.ana, "ana@correo.co"), (self.luis, "")):
            m.id_usuario.email = correo
            m.id_usuario.save()
        self.conf = ConfiPresbiterio.objects.update_or_create(
            presbiterio=self.presb, defaults={"remitente_nombre": "Secretaría", "correo_respuesta": "secre@presb.co",
                                              "fecha_reporte": datetime.date(2026, 12, 31)})[0]

    def _enviar(self, **extra):
        datos = {"canal": "C", "procedencia": "G", "seleccion": "todos", "cuando": "ahora",
                 "asunto": "Aviso para {nombre}", "cuerpo": "Hola {nombre_completo}, saludos de {organizacion}."}
        datos.update(extra)
        return self.client.post(reverse("mensaje_nuevo"), datos)


class MensajesEnvioTests(EscenarioMensajes):
    def test_general_por_correo_personalizado_y_sin_dato(self):
        r = self._enviar()
        m = Mensaje.objects.get()
        self.assertRedirects(r, reverse("mensaje_detalle", args=[m.id]))
        miembros = Miembro.objects.filter(organizacion=self.presb).count()
        self.assertEqual(m.destinatarios.count(), miembros)
        ana = m.destinatarios.get(miembro=self.ana)
        self.assertEqual(ana.estado_correo, MD.ENVIADO)
        self.assertEqual(m.destinatarios.get(miembro=self.luis).estado_correo, MD.SIN_DATO)
        correo = next(c for c in mail.outbox if c.to == ["ana@correo.co"])
        self.assertEqual(correo.subject, "Aviso para Ana")
        self.assertIn("Hola Ana Pérez, saludos de", correo.body)
        self.assertIn('"Secretaría"', correo.from_email)
        self.assertEqual(correo.reply_to, ["secre@presb.co"])
        self.assertEqual(m.estado, Mensaje.ENVIADO)

    def test_filtros_y_solo_algunos(self):
        r = self._enviar(seleccion="algunos")
        self.assertIn("Marque al menos una persona", r.context["errores"]["claves"])
        self._enviar(seleccion="algunos", claves=[f"m{self.ana.id}"], tipo=self.ministro.id)
        self.assertEqual([d.miembro for d in Mensaje.objects.get().destinatarios.all()], [self.ana])
        r = self.client.get(reverse("mensaje_destinatarios"), {"procedencia": "G", "tipo": self.anciano.id})
        esperados = set(Miembro.objects.filter(organizacion=self.presb, id_tipo=self.anciano).values_list("nombre", flat=True))
        self.assertEqual({c["nombre"].split()[0] for c in r.json()["candidatos"]}, esperados)
        self.assertIn(self.luis.nombre, esperados)

    def test_validaciones(self):
        r = self._enviar(asunto="", cuerpo="")
        self.assertEqual(set(r.context["errores"]), {"asunto", "cuerpo"})
        r = self._enviar(procedencia="A", asamblea="")
        self.assertIn("asamblea", r.context["errores"])
        r = self._enviar(cuando="programar", programado_para="2000-01-01T10:00")
        self.assertIn("futuras", r.context["errores"]["programado_para"])

    def test_asamblea_asistentes_o_sesion_activa(self):
        self.assertIn(self.asamblea, reglas_msj.asambleas_disponibles(self.presb))
        filas = reglas_msj.candidatos("A", self.presb, {"asamblea": self.asamblea.id, "alcance": "todos"})
        self.assertEqual(len(filas), len(self.asis))
        self.assertEqual(reglas_msj.candidatos("A", self.presb, {"asamblea": self.asamblea.id, "alcance": "sesion"}), [])
        with mock.patch("presbiterio.mensajes.sesion_activa", return_value=object()), \
                mock.patch("presbiterio.mensajes.asociados_sesion", return_value={self.asis[0].id: None}):
            filas = reglas_msj.candidatos("A", self.presb, {"asamblea": self.asamblea.id, "alcance": "sesion"})
        self.assertEqual([f["clave"] for f in filas], [f"a{self.asis[0].id}"])
        self._enviar(procedencia="A", asamblea=self.asamblea.id, alcance="todos", cuerpo="Asamblea {asamblea}")
        m = Mensaje.objects.get()
        self.assertEqual(m.asamblea, self.asamblea)
        self.assertIn(f"N.º {self.asamblea.numero}", mail.outbox[0].body)

    def test_evento_a_inscritos_incluye_particulares(self):
        e = self._evento()
        reglas_ev.inscribir(e, "ANA1", miembro=self.ana)
        g = self._publico()
        ep = self._evento(general=g, nombre="Congreso 2027")
        reglas_ev.inscribir(ep, "X1", datos={"nombre": "Pedro", "apellido": "Ruiz", "correo": "pedro@x.co"})
        self._enviar(procedencia="E", evento=ep.id, cuerpo="Hola {nombre}: {evento} ({codigo}) {enlace}")
        self.assertEqual(mail.outbox[0].to, ["pedro@x.co"])
        self.assertIn(f"Congreso 2027 ({ep.codigo})", mail.outbox[0].body)
        self.assertIn(str(ep.token), mail.outbox[0].body)
        # Atajo desde la ficha del evento
        r = self.client.get(reverse("mensaje_nuevo"), {"evento": e.id})
        self.assertEqual((r.context["v"]["procedencia"], r.context["v"]["evento"]), ("E", str(e.id)))

    def test_whatsapp_gratuito_con_enlaces(self):
        r = self._enviar(canal="W", asunto="", seleccion="algunos", claves=[f"m{self.ana.id}"])
        m = Mensaje.objects.get()
        self.assertRedirects(r, reverse("mensaje_whatsapp", args=[m.id]))
        self.assertEqual(len(mail.outbox), 0)
        r = self.client.get(reverse("mensaje_whatsapp", args=[m.id]))
        enlace = r.context["filas"][0]["enlace"]
        self.assertTrue(enlace.startswith(f"https://wa.me/57{self.ana.celular}?text="), enlace)
        self.assertIn("Ana%20P%C3%A9rez", enlace)
        d = m.destinatarios.get()
        url = reverse("mensaje_whatsapp_marcar", args=[m.id])
        marcar = lambda estado: self.client.post(url, _json.dumps({"destinatario": d.id, "estado": estado}),
                                                 content_type="application/json").json()
        self.assertEqual(marcar("abierto")["codigo"], MD.ABIERTO)
        self.assertEqual(marcar("enviado")["codigo"], MD.ENVIADO)
        self.assertEqual(marcar("abierto")["codigo"], MD.ENVIADO)                           # abrirlo no lo deshace
        self.assertEqual(marcar("pendiente")["codigo"], MD.PENDIENTE)

    def test_celular_para_whatsapp(self):
        self.assertEqual(reglas_msj.celular_whatsapp("300 123 4567", "57"), "573001234567")
        self.assertEqual(reglas_msj.celular_whatsapp("+1 (305) 555-0100", "57"), "13055550100")
        self.assertEqual(reglas_msj.celular_whatsapp("0057 3001234567", "57"), "573001234567")
        self.assertEqual(reglas_msj.celular_whatsapp("12ab", "57"), "")
        self.conf.indicativo_whatsapp = "58"; self.conf.save()
        self.assertEqual(reglas_msj.indicativo(self.presb), "58")

    def test_programado_comando_cancelar_y_enviar_ahora(self):
        from django.core.management import call_command
        futuro = (timezone.localtime() + datetime.timedelta(hours=2)).strftime("%Y-%m-%dT%H:%M")
        self._enviar(cuando="programar", programado_para=futuro)
        m = Mensaje.objects.get()
        self.assertEqual((m.estado, len(mail.outbox)), (Mensaje.PROGRAMADO, 0))
        call_command("enviar_mensajes_programados", stdout=_io.StringIO())
        self.assertEqual(len(mail.outbox), 0)                                               # todavía no es la hora
        reglas_msj.enviar_programados(timezone.now() + datetime.timedelta(hours=3))
        m.refresh_from_db()
        self.assertEqual((m.estado, len(mail.outbox)), (Mensaje.ENVIADO, 1))
        self._enviar(cuando="programar", programado_para=futuro)
        m2 = Mensaje.objects.latest("id")
        self.client.post(reverse("mensaje_detalle", args=[m2.id]), {"accion": "cancelar"})
        m2.refresh_from_db(); self.assertEqual(m2.estado, Mensaje.CANCELADO)
        reglas_msj.enviar_programados(timezone.now() + datetime.timedelta(hours=3))
        self.assertEqual(len(mail.outbox), 1)                                               # el cancelado no sale
        self.client.post(reverse("mensaje_detalle", args=[m2.id]), {"accion": "enviar_ahora"})
        self.assertEqual(len(mail.outbox), 2)

    def test_fallido_y_reenvio(self):
        with mock.patch("django.core.mail.EmailMessage.send", side_effect=OSError("buzón lleno")):
            r = self._enviar()
        m = Mensaje.objects.get()
        ana = m.destinatarios.get(miembro=self.ana)
        self.assertEqual((ana.estado_correo, ana.error_correo), (MD.FALLIDO, "buzón lleno"))
        self.assertContains(self.client.get(reverse("mensaje_detalle", args=[m.id])), "Reenviar correos fallidos")
        self.client.post(reverse("mensaje_detalle", args=[m.id]), {"accion": "reenviar"})
        ana.refresh_from_db()
        self.assertEqual(ana.estado_correo, MD.ENVIADO)
        self.assertEqual(len(mail.outbox), 1)

    def test_historial_filtros_reutilizar_y_eliminar(self):
        self._enviar()
        self._enviar(canal="W", asunto="", cuerpo="Recordatorio de la reunión")
        r = self.client.get(reverse("mensajes_historial"))
        self.assertEqual(r.context["pagina"].paginator.count, 2)
        self.assertEqual(self.client.get(reverse("mensajes_historial"), {"canal": "W"}).context["pagina"].paginator.count, 1)
        self.assertEqual(self.client.get(reverse("mensajes_historial"), {"q": "reunión"}).context["pagina"].paginator.count, 1)
        self.assertEqual(self.client.get(reverse("mensajes_historial"), {"q": "pérez"}).context["pagina"].paginator.count, 2)
        m = Mensaje.objects.get(canal="W")
        r = self.client.get(reverse("mensaje_nuevo"), {"reutilizar": m.id})
        self.assertEqual((r.context["v"]["canal"], r.context["v"]["cuerpo"]), ("W", "Recordatorio de la reunión"))
        self.client.post(reverse("mensaje_detalle", args=[m.id]), {"accion": "eliminar"})
        self.assertFalse(Mensaje.objects.filter(pk=m.id).exists())


class MensajesAccesoTests(AccesosReales, EscenarioMensajes):
    def setUp(self):
        super().setUp()
        hoy = reglas_ev.hoy()
        secretario = Cargo_organo.objects.create(codigo="SE", descripcion="Secretario")
        Miembro_organo.objects.create(id_miembro=self.ana, id_organo=self.organo, id_cargo=secretario,
                                      fecha_inicio=datetime.date(2024, 1, 1), fecha_fin=hoy + datetime.timedelta(days=300))
        for m in (self.ana, self.luis):
            Usuario_presbiterio.objects.get_or_create(usuario=m.id_usuario, presbiterio=self.presb, defaults={"activo": True})
        self.e = self._evento()
        reglas_ev.inscribir(self.e, "ANA1", miembro=self.ana)

    def _como(self, miembro):
        self.client.force_login(miembro.id_usuario)
        s = self.client.session; s["presbiterio_id"] = self.presb.id; s.save()

    def test_sin_modulo_ni_cargo_no_entra(self):
        self._como(self.luis)
        self.assertEqual(self.client.get(reverse("mensaje_nuevo")).status_code, 403)
        self.assertEqual(self.client.get(reverse("mensajes_historial")).status_code, 403)

    def test_secretario_solo_eventos_de_su_organo_e_historial_propio(self):
        self._como(self.ana)
        r = self.client.get(reverse("mensaje_nuevo"))
        self.assertEqual([c for c, _ in r.context["procedencias"]], ["E", "O"])          # sus eventos y su órgano
        self.assertContains(r, "Nuevo mensaje")                                             # menú
        self.assertEqual(list(r.context["eventos"]), [self.e])
        r = self._enviar(procedencia="G")
        self.assertIn("procedencia", r.context["errores"])
        self._enviar(procedencia="E", evento=self.e.id)
        self.assertEqual(Mensaje.objects.get().creado_por, self.ana.id_usuario)
        otro = Mensaje.objects.create(organizacion=self.presb, cuerpo="De otro", creado_por=self.user)
        self.assertEqual(self.client.get(reverse("mensajes_historial")).context["pagina"].paginator.count, 1)
        self.assertEqual(self.client.get(reverse("mensaje_detalle", args=[otro.id])).status_code, 403)

    def test_modulos_en_el_perfil(self):
        from . import accesos
        self.assertEqual([c for c, _ in dict(accesos.por_seccion())["Mensajes"]],
                         ["mensajes", "mensajes_historial", "notificaciones"])
        perfil = PerfilUsuario.objects.create(presbiterio=self.presb, nombre="Comunicaciones",
                                              modulos=["mensajes", "mensajes_historial"])
        Usuario_presbiterio.objects.filter(usuario=self.luis.id_usuario).update(perfil=perfil)
        Mensaje.objects.create(organizacion=self.presb, cuerpo="De otro", creado_por=self.user)
        self._como(self.luis)
        r = self.client.get(reverse("mensaje_nuevo"))
        self.assertEqual([c for c, _ in r.context["procedencias"]], ["A", "E", "O", "G"])
        self.assertEqual(list(r.context["eventos"]), [])                                    # sin órgano ni módulo eventos
        self.assertEqual(self.client.get(reverse("mensajes_historial")).context["pagina"].paginator.count, 1)



class MiembroCorreoTests(_EscenarioMiembros):
    """El correo del miembro se diligencia al crearlo y se guarda en su usuario de acceso."""

    def test_obligatorio_al_crear_y_se_guarda_en_el_usuario(self):
        r = self.client.post(reverse("miembro_create"), self._datos(correo=""))
        self.assertIn("correo", r.context["form"].errors)
        r = self.client.post(reverse("miembro_create"), self._datos(correo="no-es-correo"))
        self.assertIn("correo", r.context["form"].errors)
        self.client.post(reverse("miembro_create"), self._datos(correo=" Juan@Correo.CO "))
        m = Miembro.objects.get(identificacion="1020304050")
        self.assertEqual(m.id_usuario.email, "juan@correo.co")
        self.assertEqual(Usuario_presbiterio.objects.get(presbiterio=self.presb, usuario=m.id_usuario).correo, "juan@correo.co")
        self.assertContains(self.client.get(reverse("miembro_create")), "Correo electrónico")

    def test_al_editar_se_muestra_se_cambia_y_es_opcional(self):
        self.client.post(reverse("miembro_create"), self._datos())
        m = Miembro.objects.get(identificacion="1020304050")
        r = self.client.get(reverse("miembro_update", args=[m.pk]))
        self.assertEqual(r.context["form"]["correo"].value(), "juan@correo.co")
        self.client.post(reverse("miembro_update", args=[m.pk]), self._datos(password1="", password2="", correo="nuevo@correo.co"))
        m.refresh_from_db()
        self.assertEqual(m.id_usuario.email, "nuevo@correo.co")
        self.assertEqual(Usuario_presbiterio.objects.get(presbiterio=self.presb, usuario=m.id_usuario).correo, "nuevo@correo.co")
        # Un miembro antiguo sin correo se puede editar sin escribirlo (y no se le borra nada)
        r = self.client.post(reverse("miembro_update", args=[m.pk]), self._datos(password1="", password2="", correo=""))
        self.assertEqual(r.status_code, 302)
        m.refresh_from_db()
        self.assertEqual(m.id_usuario.email, "nuevo@correo.co")

    def test_usuario_existente_recibe_el_correo(self):
        existente = User.objects.create_user("existente")
        self.client.post(reverse("miembro_create"), self._datos(usuario="existente", password1="", password2=""))
        existente.refresh_from_db()
        self.assertEqual(existente.email, "juan@correo.co")


#==================================
#  AVISO AUTOMÁTICO AL INSCRIBIRSE
#==================================
class AvisoInscripcionEventoTests(EscenarioMensajes):
    def setUp(self):
        super().setUp()
        self.g = self._publico()
        self.e = self._evento(general=self.g, nombre="Congreso 2027", lugar="Templo central")
        self.anon = _Client()
        self.url = reverse("evento_inscripcion_token", args=[self.e.token])

    def _inscribir(self, ident, **datos):
        self.anon.post(self.url, {"accion": "identificar", "identificacion": ident})
        return self.anon.post(self.url, {"accion": "inscribir", **datos}, follow=True)

    def test_miembro_recibe_correo_y_queda_el_whatsapp_por_enviar(self):
        r = self._inscribir("ANA1")
        self.assertContains(r, "Le enviamos la confirmación a")
        self.assertEqual(len(mail.outbox), 1)
        correo = mail.outbox[0]
        self.assertEqual((correo.to, correo.subject), (["ana@correo.co"], "Inscripción confirmada: Congreso 2027"))
        self.assertIn(f"código {self.e.codigo}", correo.body)
        self.assertIn("Templo central", correo.body)
        self.assertIn("08:00–17:00", correo.body)                                             # horario de los días
        m = Mensaje.objects.get()
        self.assertTrue(m.automatico)
        self.assertIsNone(m.creado_por)
        self.assertEqual((m.canal, m.procedencia, m.evento), (Mensaje.AMBOS, Mensaje.EVENTO, self.e))
        d = m.destinatarios.get()
        self.assertEqual((d.estado_correo, d.estado_whatsapp, d.inscripcion.identificacion), (MD.ENVIADO, MD.PENDIENTE, "ANA1"))
        # Aparece en «WhatsApp por enviar»
        r = self.client.get(reverse("mensajes_whatsapp_pendientes"))
        self.assertEqual([x["d"] for x in r.context["filas"]], [d])
        self.assertIn("wa.me/57", r.context["filas"][0]["enlace"])
        self.assertEqual(len(self.client.get(reverse("mensajes_whatsapp_pendientes"), {"tipo": "manual"}).context["filas"]), 0)

    def test_particular_y_sin_correo(self):
        self._inscribir("X77", nombre="Pedro", apellido="Ruiz", correo="pedro@x.co", celular="3105556677")
        self.assertEqual(mail.outbox[0].to, ["pedro@x.co"])
        self._inscribir("X78", nombre="Rosa", apellido="Díaz")                                   # sin correo ni celular
        d = Mensaje.objects.latest("id").destinatarios.get()
        self.assertEqual((d.estado_correo, d.estado_whatsapp), (MD.SIN_DATO, MD.SIN_DATO))
        self.assertEqual(len(mail.outbox), 1)

    def test_configuracion_de_canales_y_texto(self):
        self.conf.aviso_inscripcion_whatsapp = False
        self.conf.aviso_evento_asunto = "¡Te esperamos en {evento}!"
        self.conf.aviso_evento_texto = "{nombre}: días {dias}."
        self.conf.save()
        self._inscribir("ANA1")
        m = Mensaje.objects.get()
        self.assertEqual(m.canal, Mensaje.CORREO)
        self.assertEqual(mail.outbox[0].subject, "¡Te esperamos en Congreso 2027!")
        self.assertTrue(mail.outbox[0].body.startswith("Ana: días "))
        self.conf.aviso_inscripcion_correo = False; self.conf.save()
        self._inscribir("X1", nombre="Pedro", apellido="Ruiz", correo="p@x.co")
        self.assertEqual(Mensaje.objects.count(), 1)                                            # ningún canal: no hay aviso
        self.assertTrue(InscripcionEvento.objects.filter(identificacion="X1").exists())

    def test_un_error_del_correo_no_impide_la_inscripcion(self):
        with mock.patch("presbiterio.mensajes.despachar", side_effect=RuntimeError("caído")):
            r = self._inscribir("ANA1")
        self.assertContains(r, "Inscripción registrada")
        with mock.patch("presbiterio.mensajes._crear_aviso", side_effect=RuntimeError("caído")):
            r = self._inscribir("X5", nombre="Lía", apellido="Mora")
        self.assertContains(r, "Inscripción registrada")

    def test_panel_no_envia_aviso(self):
        dia = self.e.dias.first()
        self.client.post(reverse("evento_inscribir_panel", args=[self.e.id]),
                         _json.dumps({"identificacion": "ANA1", "dia": dia.id}), content_type="application/json")
        self.assertTrue(InscripcionEvento.objects.filter(identificacion="ANA1").exists())
        self.assertEqual((Mensaje.objects.count(), len(mail.outbox)), (0, 0))


class AvisoInscripcionAsambleaTests(_EscenarioInscripcion):
    def test_inscripcion_envia_correo_con_los_dias(self):
        self.luis.id_usuario.email = "luis@correo.co"; self.luis.id_usuario.save()
        self.anon.post(self.url, {"accion": "identificar", "identificacion": self.luis.identificacion})
        r = self.anon.post(self.url, {"accion": "inscribir", "dias": ["2026-12-01", "2026-12-03"]}, follow=True)
        self.assertContains(r, "Le enviamos la confirmación a")
        self.assertEqual(mail.outbox[0].to, ["luis@correo.co"])
        self.assertIn(f"asamblea N.º {self.asamblea.numero}", mail.outbox[0].subject)
        self.assertIn("martes 1 de diciembre, jueves 3 de diciembre", mail.outbox[0].body)
        m = Mensaje.objects.get()
        self.assertEqual((m.automatico, m.procedencia, m.asamblea), (True, Mensaje.ASAMBLEA, self.asamblea))
        self.assertEqual(m.destinatarios.get().estado_whatsapp, MD.PENDIENTE)

    def test_miembro_sin_correo_igual_queda_inscrito(self):
        self.anon.post(self.url, {"accion": "identificar", "identificacion": self.luis.identificacion})
        r = self.anon.post(self.url, {"accion": "inscribir", "dias": ["2026-12-01"]}, follow=True)
        self.assertContains(r, "Inscripción registrada")
        self.assertNotContains(r, "Le enviamos la confirmación")
        self.assertEqual(Mensaje.objects.get().destinatarios.get().estado_correo, MD.SIN_DATO)


class AvisoInscripcionAccesoTests(AccesosReales, EscenarioMensajes):
    """Los avisos automáticos de un evento los ve el secretario del órgano; los de todos, quien tenga «mensajes»."""

    def test_quien_ve_los_avisos(self):
        hoy = reglas_ev.hoy()
        Miembro_organo.objects.create(id_miembro=self.ana, id_organo=self.organo,
                                      id_cargo=Cargo_organo.objects.create(codigo="SE", descripcion="Secretario"),
                                      fecha_inicio=datetime.date(2024, 1, 1), fecha_fin=hoy + datetime.timedelta(days=300))
        for m in (self.ana, self.luis):
            Usuario_presbiterio.objects.get_or_create(usuario=m.id_usuario, presbiterio=self.presb, defaults={"activo": True})
        e = self._evento(general=self._publico())
        i = reglas_ev.inscribir(e, "X9", datos={"nombre": "Pedro", "apellido": "Ruiz", "celular": "3105556677"})
        aviso = reglas_msj.aviso_inscripcion_evento(i)
        def como(miembro):
            self.client.force_login(miembro.id_usuario)
            s = self.client.session; s["presbiterio_id"] = self.presb.id; s.save()
        como(self.ana)
        self.assertEqual(len(self.client.get(reverse("mensajes_whatsapp_pendientes")).context["filas"]), 1)
        self.assertEqual(self.client.get(reverse("mensaje_detalle", args=[aviso.id])).status_code, 200)
        como(self.luis)
        self.assertEqual(self.client.get(reverse("mensajes_whatsapp_pendientes")).status_code, 403)
        perfil = PerfilUsuario.objects.create(presbiterio=self.presb, nombre="Com", modulos=["mensajes"])
        Usuario_presbiterio.objects.filter(usuario=self.luis.id_usuario).update(perfil=perfil)
        self.assertEqual(len(self.client.get(reverse("mensajes_whatsapp_pendientes")).context["filas"]), 1)


#==================================
#  ENCUESTAS
#==================================
from . import encuestas as reglas_enc
from .models import Encuesta, PreguntaEncuesta as PE, RespuestaEncuesta


class EscenarioEncuestas(EscenarioMensajes):
    PREGUNTAS = [
        {"texto": "¿Cómo califica la asamblea?", "tipo": "E", "escala_max": 5},
        {"texto": "¿Qué día prefiere?", "tipo": "U", "opciones": ["Sábado", "Domingo", "sábado"]},
        {"texto": "Temas de interés", "tipo": "M", "opciones": ["Misiones", "Jóvenes", "Familia"], "obligatoria": False},
        {"texto": "¿Volvería?", "tipo": "S"},
        {"texto": "Comentarios", "tipo": "TL", "obligatoria": False},
    ]

    def setUp(self):
        super().setUp()
        self.anon = _Client()
        self.organo_activo = Estado_organo.objects.get_or_create(codigo="AC", defaults={"descripcion": "Activo"})[0]
        Organo.objects.filter(pk=self.organo.pk).update(id_estado=self.organo_activo)
        self.organo.refresh_from_db()

    def _encuesta(self, **extra):
        datos = {"organizacion": self.presb, "titulo": "Evaluación", "estado": Encuesta.PUBLICADA,
                 "audiencia": Encuesta.PUBLICA, "creado_por": self.user}
        datos.update(extra)
        e = Encuesta.objects.create(**datos)
        reglas_enc.guardar_preguntas(e, self.PREGUNTAS)
        return e

    def _respuestas(self, e, **cambios):
        p = {x.texto: x for x in e.preguntas.all()}
        datos = {"accion": "responder", f"p{p['¿Cómo califica la asamblea?'].id}": "4",
                 f"p{p['¿Qué día prefiere?'].id}": "Domingo", f"p{p['Temas de interés'].id}": ["Misiones", "Familia"],
                 f"p{p['¿Volvería?'].id}": "Sí", f"p{p['Comentarios'].id}": "Muy bien"}
        datos.update(cambios)
        return datos

    def _url(self, e):
        return reverse("encuesta_responder", args=[e.token])


class EncuestasGestionTests(EscenarioEncuestas):
    def _crear(self, **extra):
        datos = {"titulo": "Satisfacción", "descripcion": "", "audiencia": "R", "ambito": "G", "abre": "", "cierra": "",
                 "preguntas_json": _json.dumps(self.PREGUNTAS)}
        datos.update(extra)
        return self.client.post(reverse("encuesta_crear"), datos)

    def test_crear_con_preguntas_codigo_y_publicar(self):
        r = self._crear(publicar="1")
        e = Encuesta.objects.get()
        self.assertRedirects(r, reverse("encuesta_detalle", args=[e.id]))
        self.assertRegex(e.codigo, r"^[A-HJ-NP-Z2-9]{6}$")
        self.assertEqual(e.estado, Encuesta.PUBLICADA)
        self.assertEqual(e.preguntas.count(), 5)
        self.assertEqual(e.preguntas.get(tipo="U").opciones, ["Sábado", "Domingo"])            # sin repetidas
        r = self.client.get(reverse("encuesta_detalle", args=[e.id]))
        self.assertContains(r, str(e.token))
        self.assertContains(r, "Enviar invitación")

    def test_validaciones(self):
        r = self._crear(preguntas_json="[]")
        self.assertIn("Agregue al menos una pregunta.", r.context["form"].non_field_errors())
        r = self._crear(preguntas_json=_json.dumps([{"texto": "Elija", "tipo": "U", "opciones": ["Solo una"]}]))
        self.assertTrue(any("al menos dos opciones" in m for m in r.context["form"].non_field_errors()))
        r = self._crear(ambito="A")
        self.assertIn("asamblea", r.context["form"].errors)
        r = self._crear(abre="2027-01-02T10:00", cierra="2027-01-01T10:00")
        self.assertIn("cierra", r.context["form"].errors)
        self.assertFalse(Encuesta.objects.exists())

    def test_preguntas_se_bloquean_con_respuestas_y_duplicar(self):
        e = self._encuesta()
        self.anon.post(self._url(e), self._respuestas(e))
        with self.assertRaises(ValidationError):
            reglas_enc.guardar_preguntas(e, [{"texto": "Otra", "tipo": "TC"}])
        r = self.client.get(reverse("encuesta_editar", args=[e.id]))
        self.assertTrue(r.context["bloqueada"])
        self.client.post(reverse("encuesta_detalle", args=[e.id]), {"accion": "duplicar"})
        copia = Encuesta.objects.exclude(pk=e.pk).get()
        self.assertEqual((copia.estado, copia.preguntas.count(), copia.respuestas.count()), (Encuesta.BORRADOR, 5, 0))
        self.assertNotEqual(copia.token, e.token)

    def test_estados(self):
        e = self._encuesta(estado=Encuesta.BORRADOR)
        self.assertEqual(self.anon.get(self._url(e)).context["paso"], "cerrada")
        Encuesta.objects.filter(pk=e.pk).update(estado=Encuesta.PUBLICADA, abre=timezone.now() + datetime.timedelta(days=1))
        self.assertIn("abre el", self.anon.get(self._url(e)).context["motivo"])
        Encuesta.objects.filter(pk=e.pk).update(abre=None, cierra=timezone.now() - datetime.timedelta(minutes=1))
        self.assertIn("terminó", self.anon.get(self._url(e)).context["motivo"])
        Encuesta.objects.filter(pk=e.pk).update(cierra=None)
        self.client.post(reverse("encuesta_detalle", args=[e.id]), {"accion": "cerrar"})
        self.assertEqual(self.anon.get(self._url(e)).context["motivo"], "La encuesta está cerrada.")


class EncuestasResponderTests(EscenarioEncuestas):
    def test_publica_una_vez_por_navegador_y_resultados(self):
        e = self._encuesta()
        r = self.anon.get(self._url(e))
        self.assertEqual(r.context["paso"], "responder")
        p = e.preguntas.get(tipo="U")
        r = self.anon.post(self._url(e), self._respuestas(e, **{f"p{p.id}": ""}))
        self.assertTrue(r.context["hay_errores"])
        r = self.anon.post(self._url(e), self._respuestas(e), follow=True)
        self.assertEqual(r.context["paso"], "listo")
        self.assertEqual(self.anon.get(self._url(e)).context["paso"], "ya_respondio")
        _Client().post(self._url(e), self._respuestas(e, **{f"p{e.preguntas.get(tipo='E').id}": "2",
                                                             f"p{p.id}": "Sábado"}))
        r = reglas_enc.resultados(e)
        self.assertEqual(r["total"], 2)
        escala = next(x for x in r["preguntas"] if x["pregunta"].tipo == "E")
        self.assertEqual(escala["promedio"], 3)
        unica = next(x for x in r["preguntas"] if x["pregunta"].tipo == "U")
        self.assertEqual([(b["etiqueta"], b["cantidad"], b["porcentaje"]) for b in unica["grafica"]],
                         [("Sábado", 1, 50), ("Domingo", 1, 50)])
        multiple = next(x for x in r["preguntas"] if x["pregunta"].tipo == "M")
        self.assertEqual(multiple["grafica"][0]["cantidad"], 2)
        r = self.client.get(reverse("encuesta_resultados", args=[e.id]))
        self.assertContains(r, "Muy bien")
        csv_ = self.client.get(reverse("encuesta_resultados", args=[e.id]), {"formato": "csv"})
        self.assertIn("attachment", csv_["Content-Disposition"])
        self.assertIn("¿Qué día prefiere?", csv_.content.decode("utf-8"))

    def test_resultados_para_participantes(self):
        e = self._encuesta()
        self.anon.post(self._url(e), self._respuestas(e))
        r = self.anon.get(self._url(e), {"ver": "resultados"})
        self.assertNotContains(r, "Resultados: Evaluación")                                  # no permitido
        Encuesta.objects.filter(pk=e.pk).update(resultados_participantes=True)
        r = self.anon.get(self._url(e), {"ver": "resultados"})
        self.assertContains(r, "Resultados: Evaluación")
        self.assertEqual(_Client().get(self._url(e), {"ver": "resultados"}).context["paso"], "responder")  # no respondió

    def test_privada_general_solo_miembros_y_anonima(self):
        e = self._encuesta(audiencia=Encuesta.PRIVADA, anonima=True)
        self.assertEqual(self.anon.get(self._url(e)).context["paso"], "identificar")
        r = self.anon.post(self._url(e), {"accion": "identificar", "identificacion": "NOEXISTE"}, follow=True)
        self.assertEqual(r.context["paso"], "no_elegible")
        r = self.anon.post(self._url(e), {"accion": "identificar", "identificacion": "ana1"}, follow=True)
        self.assertEqual((r.context["paso"], r.context["miembro"]), ("responder", self.ana))
        self.anon.post(self._url(e), self._respuestas(e))
        resp = RespuestaEncuesta.objects.get()
        self.assertEqual((resp.miembro, resp.nombre, resp.es_miembro), (None, "", True))       # anónima
        otro = _Client()
        r = otro.post(self._url(e), {"accion": "identificar", "identificacion": "ANA1"}, follow=True)
        self.assertEqual(r.context["paso"], "ya_respondio")                                    # la huella lo evita

    def test_privada_de_asamblea_evento_y_organo(self):
        e = self._encuesta(audiencia=Encuesta.PRIVADA, ambito=Encuesta.ASAMBLEA, asamblea=self.asamblea)
        asistentes = {a.id_miembro for a in self.asis}
        fuera = Miembro.objects.filter(organizacion=self.presb).exclude(pk__in=[m.pk for m in asistentes]).first()
        dentro = self.asis[0].id_miembro
        self.assertTrue(reglas_enc.es_del_grupo(e, dentro))
        if fuera:
            self.assertFalse(reglas_enc.es_del_grupo(e, fuera))
        ev = self._evento()
        reglas_ev.inscribir(ev, "ANA1", miembro=self.ana)
        e2 = self._encuesta(audiencia=Encuesta.PRIVADA, ambito=Encuesta.EVENTO, evento=ev)
        self.assertTrue(reglas_enc.es_del_grupo(e2, self.ana))
        self.assertFalse(reglas_enc.es_del_grupo(e2, self.luis))
        Miembro_organo.objects.create(id_miembro=self.luis, id_organo=self.organo,
                                      id_cargo=Cargo_organo.objects.create(codigo="VO", descripcion="Vocal"),
                                      fecha_inicio=datetime.date(2024, 1, 1), fecha_fin=reglas_ev.hoy() + datetime.timedelta(days=30))
        e3 = self._encuesta(audiencia=Encuesta.PRIVADA, ambito=Encuesta.ORGANO, organo=self.organo)
        self.assertTrue(reglas_enc.es_del_grupo(e3, self.luis))
        self.assertFalse(reglas_enc.es_del_grupo(e3, self.ana))
        r = self.anon.post(self._url(e3), {"accion": "identificar", "identificacion": "ANA1"}, follow=True)
        self.assertEqual(r.context["paso"], "no_elegible")

    def test_mixta_miembro_o_publico(self):
        e = self._encuesta(audiencia=Encuesta.MIXTA)
        r = self.anon.post(self._url(e), {"accion": "identificar", "identificacion": "", "como_publico": "1"}, follow=True)
        self.assertEqual((r.context["paso"], r.context["miembro"]), ("responder", None))
        self.anon.post(self._url(e), self._respuestas(e, nombre="Visitante"))
        c = _Client()
        c.post(self._url(e), {"accion": "identificar", "identificacion": "ANA1"})
        c.post(self._url(e), self._respuestas(e))
        r = reglas_enc.resultados(e)
        self.assertEqual((r["total"], r["miembros"], r["publico"]), (2, 1, 1))
        self.assertEqual(reglas_enc.resultados(e, "publico")["total"], 1)
        self.assertEqual(set(RespuestaEncuesta.objects.values_list("nombre", flat=True)), {"Visitante", "Ana Pérez"})

    def test_miembro_con_sesion_no_se_identifica_y_mis_encuestas(self):
        e = self._encuesta(audiencia=Encuesta.PRIVADA, resultados_participantes=True)
        Usuario_presbiterio.objects.get_or_create(usuario=self.ana.id_usuario, presbiterio=self.presb, defaults={"activo": True})
        self.client.force_login(self.ana.id_usuario)
        s = self.client.session; s["presbiterio_id"] = self.presb.id; s.save()
        r = self.client.get(reverse("mis_encuestas"))
        self.assertEqual([x["encuesta"] for x in r.context["pendientes"]], [e])
        r = self.client.get(self._url(e))
        self.assertEqual((r.context["paso"], r.context["miembro"]), ("responder", self.ana))
        self.client.post(self._url(e), self._respuestas(e))
        r = self.client.get(reverse("mis_encuestas"))
        self.assertEqual(([x["encuesta"] for x in r.context["respondidas"]], r.context["pendientes"]), ([e], []))
        self.assertTrue(r.context["respondidas"][0]["ver_resultados"])


class EncuestasInvitacionTests(EscenarioEncuestas):
    def test_invitar_a_un_organo_con_el_enlace_de_la_encuesta(self):
        Miembro_organo.objects.create(id_miembro=self.ana, id_organo=self.organo,
                                      id_cargo=Cargo_organo.objects.create(codigo="VO", descripcion="Vocal"),
                                      fecha_inicio=datetime.date(2024, 1, 1), fecha_fin=reglas_ev.hoy() + datetime.timedelta(days=30))
        e = self._encuesta(audiencia=Encuesta.PRIVADA, ambito=Encuesta.ORGANO, organo=self.organo)
        r = self.client.get(reverse("mensaje_nuevo"), {"encuesta": e.id})
        v = r.context["v"]
        self.assertEqual((v["procedencia"], v["organo"], v["canal"]), ("O", str(self.organo.id), "A"))
        self.assertIn("{enlace}", v["cuerpo"])
        r = self.client.get(reverse("mensaje_destinatarios"), {"procedencia": "O", "organo": self.organo.id})
        self.assertEqual([c["nombre"] for c in r.json()["candidatos"]], ["Ana Pérez"])
        self.client.post(reverse("mensaje_nuevo"), {"canal": "C", "procedencia": "O", "organo": self.organo.id,
                                                    "encuesta": e.id, "seleccion": "todos", "cuando": "ahora",
                                                    "asunto": "Encuesta: {encuesta}", "cuerpo": "Hola {nombre}: {enlace}"})
        m = Mensaje.objects.get()
        self.assertEqual((m.encuesta, m.organo, m.procedencia), (e, self.organo, "O"))
        self.assertEqual(mail.outbox[0].subject, "Encuesta: Evaluación")
        self.assertIn(f"/encuestas/r/{e.token}/", mail.outbox[0].body)
        self.assertContains(self.client.get(reverse("encuesta_detalle", args=[e.id])), "Invitaciones enviadas")

    def test_invitar_a_asamblea_ya_pasada(self):
        Asamblea.objects.filter(pk=self.asamblea.pk).update(finalizada=True)
        e = self._encuesta(audiencia=Encuesta.PRIVADA, ambito=Encuesta.ASAMBLEA, asamblea=self.asamblea)
        r = self.client.get(reverse("mensaje_nuevo"), {"encuesta": e.id})
        self.assertIn(self.asamblea, r.context["asambleas"])
        r = self.client.get(reverse("mensaje_destinatarios"), {"procedencia": "A", "asamblea": self.asamblea.id,
                                                               "alcance": "todos", "encuesta": e.id})
        self.assertEqual(len(r.json()["candidatos"]), len(self.asis))


class EncuestasAccesoTests(AccesosReales, EscenarioEncuestas):
    def setUp(self):
        super().setUp()
        Miembro_organo.objects.create(id_miembro=self.ana, id_organo=self.organo,
                                      id_cargo=Cargo_organo.objects.create(codigo="SE", descripcion="Secretario"),
                                      fecha_inicio=datetime.date(2024, 1, 1), fecha_fin=reglas_ev.hoy() + datetime.timedelta(days=300))
        for m in (self.ana, self.luis):
            Usuario_presbiterio.objects.get_or_create(usuario=m.id_usuario, presbiterio=self.presb, defaults={"activo": True})

    def _como(self, miembro):
        self.client.force_login(miembro.id_usuario)
        s = self.client.session; s["presbiterio_id"] = self.presb.id; s.save()

    def test_secretario_programa_las_de_su_organo(self):
        general = self._encuesta(titulo="General del admin")
        self._como(self.ana)
        r = self.client.get(reverse("encuesta_crear"))
        self.assertEqual([c for c, _ in r.context["form"].fields["ambito"].choices], ["E", "O"])
        self.assertContains(self.client.get(reverse("cambiar_contrasena")), reverse("encuestas_lista"))  # menú
        self.client.post(reverse("encuesta_crear"), {"titulo": "Del órgano", "audiencia": "R", "ambito": "O",
                                                     "organo": self.organo.id, "preguntas_json": _json.dumps(self.PREGUNTAS)})
        propia = Encuesta.objects.get(titulo="Del órgano")
        self.assertEqual(self.client.get(reverse("encuesta_resultados", args=[propia.id])).status_code, 200)
        self.assertEqual(self.client.get(reverse("encuesta_detalle", args=[general.id])).status_code, 403)
        r = self.client.post(reverse("encuesta_crear"), {"titulo": "X", "audiencia": "R", "ambito": "G",
                                                         "preguntas_json": _json.dumps(self.PREGUNTAS)})
        self.assertIn("ambito", r.context["form"].errors)
        self.assertEqual([e.titulo for e in self.client.get(reverse("encuestas_lista")).context["pagina"]], ["Del órgano"])

    def test_sin_permiso_y_resultados_de_asamblea(self):
        e = self._encuesta(ambito=Encuesta.ASAMBLEA, asamblea=self.asamblea)
        self._como(self.luis)
        self.assertEqual(self.client.get(reverse("encuesta_crear")).status_code, 403)
        self.assertEqual(self.client.get(reverse("encuesta_resultados", args=[e.id])).status_code, 403)
        perfil = PerfilUsuario.objects.create(presbiterio=self.presb, nombre="Mesa", modulos=["asambleas"])
        Usuario_presbiterio.objects.filter(usuario=self.luis.id_usuario).update(perfil=perfil)
        self.assertEqual(self.client.get(reverse("encuesta_resultados", args=[e.id])).status_code, 200)
        self.assertEqual(self.client.get(reverse("encuesta_detalle", args=[e.id])).status_code, 403)  # ve, no gestiona

    def test_modulos(self):
        from . import accesos
        self.assertEqual([c for c, _ in dict(accesos.por_seccion())["Encuestas"]], ["encuestas", "mis_encuestas"])
        perfil = PerfilUsuario.objects.create(presbiterio=self.presb, nombre="Adm", modulos=["encuestas"])
        Usuario_presbiterio.objects.filter(usuario=self.luis.id_usuario).update(perfil=perfil)
        self._encuesta()
        self._como(self.luis)
        self.assertEqual(self.client.get(reverse("encuestas_lista")).context["pagina"].paginator.count, 1)
        self.assertEqual(len(self.client.get(reverse("encuesta_crear")).context["form"].fields["ambito"].choices), 4)



class EncuestasListasActivasTests(EscenarioEncuestas):
    """El formulario lista órganos activos, asambleas programadas o abiertas y eventos activos."""

    def _campos(self, url=None):
        f = self.client.get(url or reverse("encuesta_crear")).context["form"].fields
        return list(f["organo"].queryset), list(f["asamblea"].queryset), list(f["evento"].queryset)

    def test_solo_organos_activos(self):
        inactivo = Organo.objects.create(organizacion=self.presb, codigo="IN", descripcion="Órgano inactivo",
                                         id_tipo=self.organo.id_tipo,
                                         id_estado=Estado_organo.objects.create(codigo="IN", descripcion="Inactivo"))
        organos, _, _ = self._campos()
        self.assertIn(self.organo, organos)
        self.assertNotIn(inactivo, organos)

    def test_solo_asambleas_programadas_o_abiertas(self):
        cerrada = self._asamblea()
        Asamblea.objects.filter(pk=cerrada.pk).update(finalizada=True)
        otra = self._asamblea()
        Asamblea.objects.filter(pk=otra.pk).update(id_estado=Estado_asamblea.objects.create(codigo="CL", descripcion="Clausurada"))
        _, asambleas, _ = self._campos()
        self.assertIn(self.asamblea, asambleas)                                               # abierta
        self.assertNotIn(cerrada, asambleas)
        self.assertNotIn(otra, asambleas)
        # Al editar una encuesta de una asamblea que ya pasó, se conserva la elegida
        e = self._encuesta(ambito=Encuesta.ASAMBLEA, asamblea=cerrada)
        _, asambleas, _ = self._campos(reverse("encuesta_editar", args=[e.id]))
        self.assertIn(cerrada, asambleas)

    def test_solo_eventos_activos(self):
        activo = self._evento(nombre="Activo")
        inactivo = self._evento(10, 11, nombre="Inactivo", activo=False)
        pasado = self._evento(-20, -19, nombre="Pasado")
        cancelado = self._evento(20, 21, nombre="Cancelado", cancelado=True)
        _, _, eventos = self._campos()
        self.assertEqual(eventos, [activo])
        self.assertEqual(list(reglas_msj.eventos_disponibles(_peticion(self.user, self.presb), self.presb)), [activo])
        r = self.anon.get(reverse("evento_inscripcion_token", args=[inactivo.token]))
        self.assertEqual(r.context["motivo"], "El evento no está activo.")
        self.client.post(reverse("evento_detalle", args=[activo.id]), {"accion": "desactivar"})
        activo.refresh_from_db()
        self.assertFalse(activo.activo)
        self.assertEqual(self._campos()[2], [])


def _peticion(usuario, presbiterio):
    from django.test import RequestFactory
    r = RequestFactory().get("/")
    r.user, r.session = usuario, {"presbiterio_id": presbiterio.id}
    return r


#==================================
#  USUARIO DESACTIVADO Y RECUPERAR LA CONTRASEÑA
#==================================
class UsuarioDesactivadoTests(EscenarioEventos):
    def setUp(self):
        super().setUp()
        self.ana.id_usuario.set_password("Clave-Segura-2026"); self.ana.id_usuario.save()
        self.up = Usuario_presbiterio.objects.create(usuario=self.ana.id_usuario, presbiterio=self.presb, activo=True)
        self.anon = _Client()

    def _ingresar(self, clave="Clave-Segura-2026"):
        return self.anon.post(reverse("login_presbiterio"), {"username": self.ana.id_usuario.username, "password": clave})

    def test_no_ingresa_si_esta_inactivo(self):
        Usuario_presbiterio.objects.filter(pk=self.up.pk).update(activo=False)
        r = self._ingresar()
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "Su usuario está inactivo en la organización")
        self.assertNotIn("_auth_user_id", self.anon.session)
        # Con otra organización activa, sí ingresa
        otra = crear_presbiterio("Otra")
        Usuario_presbiterio.objects.create(usuario=self.ana.id_usuario, presbiterio=otra, activo=True)
        self.assertEqual(self._ingresar().status_code, 302)
        self.assertEqual(self.anon.session["presbiterio_id"], otra.id)

    def test_no_ingresa_si_la_organizacion_esta_inactiva(self):
        Presbiterio.objects.filter(pk=self.presb.pk).update(activo=False)
        self.assertContains(self._ingresar(), "Su usuario está inactivo")

    def test_al_desactivarlo_se_cierra_su_sesion(self):
        self.assertEqual(self._ingresar().status_code, 302)
        self.assertEqual(self.anon.get(reverse("cambiar_contrasena")).status_code, 200)
        Usuario_presbiterio.objects.filter(pk=self.up.pk).update(activo=False)
        r = self.anon.get(reverse("cambiar_contrasena"))
        self.assertRedirects(r, reverse("login_presbiterio") + "?motivo=inactivo", fetch_redirect_response=False)
        self.assertNotIn("_auth_user_id", self.anon.session)
        self.assertContains(self.anon.get(reverse("login_presbiterio") + "?motivo=inactivo"), "fue desactivado")

    def test_llamadas_fetch_reciben_401_y_las_paginas_publicas_siguen(self):
        self._ingresar()
        Usuario_presbiterio.objects.filter(pk=self.up.pk).update(activo=False)
        r = self.anon.post(reverse("evento_checkin", args=[1]), "{}", content_type="application/json")
        self.assertEqual(r.status_code, 401)
        self._ingresar()   # ya no puede (inactivo); la página pública funciona igual
        e = self._evento()
        self.assertEqual(self.anon.get(reverse("evento_inscripcion_token", args=[e.token])).status_code, 200)

    def test_el_superusuario_del_sistema_no_se_afecta(self):
        root = User.objects.create_superuser("root2", password="Clave-Segura-2026")
        c = _Client()
        c.post(reverse("login_presbiterio"), {"username": "root2", "password": "Clave-Segura-2026"})
        self.assertEqual(c.get(reverse("cambiar_contrasena")).status_code, 200)


class RecuperarContrasenaTests(EscenarioEventos):
    def setUp(self):
        super().setUp()
        u = self.ana.id_usuario
        u.email = "ana@correo.co"; u.set_password("Vieja-Clave-2026"); u.save()
        Usuario_presbiterio.objects.create(usuario=u, presbiterio=self.presb, activo=True)
        self.anon = _Client()

    def _pedir(self, valor):
        return self.anon.post(reverse("recuperar_contrasena"), {"email": valor})

    def test_enlace_en_el_login(self):
        self.assertContains(self.anon.get(reverse("login_presbiterio")), reverse("recuperar_contrasena"))

    def test_por_usuario_o_correo_y_cambiar(self):
        from django.core import mail
        r = self._pedir(self.ana.id_usuario.username.upper())
        self.assertRedirects(r, reverse("recuperar_contrasena_enviado"))
        self.assertEqual(len(mail.outbox), 1)
        correo = mail.outbox[0]
        self.assertEqual((correo.to, correo.subject), (["ana@correo.co"], "Recupere su contraseña de La Grey"))
        self.assertIn(f"«{self.ana.id_usuario.username}»", correo.body)
        self._pedir("ANA@correo.co")
        self.assertEqual(len(mail.outbox), 2)
        import re
        enlace = re.search(r"https?://[^/]+(/\S+)", correo.body).group(1)
        r = self.anon.get(enlace, follow=True)
        self.assertTrue(r.context["validlink"])
        url = r.redirect_chain[-1][0] if r.redirect_chain else enlace
        r = self.anon.post(url, {"new_password1": "Nueva-Clave-2027", "new_password2": "otra"})
        self.assertContains(r, "Las contraseñas no coinciden")
        r = self.anon.post(url, {"new_password1": "Nueva-Clave-2027", "new_password2": "Nueva-Clave-2027"})
        self.assertRedirects(r, reverse("recuperar_contrasena_listo"))
        self.ana.id_usuario.refresh_from_db()
        self.assertTrue(self.ana.id_usuario.check_password("Nueva-Clave-2027"))
        self.assertFalse(self.anon.get(enlace, follow=True).context["validlink"])                 # un solo uso

    def test_no_revela_si_la_cuenta_existe(self):
        from django.core import mail
        for valor in ("noexiste", "nadie@correo.co", self.luis.id_usuario.username):            # luis no tiene correo
            r = self._pedir(valor)
            self.assertRedirects(r, reverse("recuperar_contrasena_enviado"))
        self.assertEqual(len(mail.outbox), 0)
        self.assertContains(self.anon.get(reverse("recuperar_contrasena_enviado")), "Si los datos corresponden")


# =========================================================
#  /media/: solo imágenes públicas
# =========================================================
import os as _os_media
import tempfile as _tempfile_media
from django.test import override_settings as _override_media
from .views_archivos import es_ruta_publica


class MediaPublicaTests(TestCase):
    def setUp(self):
        self.tmp = _tempfile_media.mkdtemp()
        self.ajuste = _override_media(MEDIA_ROOT=self.tmp)
        self.ajuste.enable()
        for rel in ("presbiterios/AB12C/img/logos/logo.png", "actas/presbiterio_1/org-1/acta_1/acta.pdf",
                    "informes/presbiterio_1/asamblea_1/x/informe.pdf", "presbiterios/AB12C/privado.txt"):
            ruta = _os_media.path.join(self.tmp, rel)
            _os_media.makedirs(_os_media.path.dirname(ruta), exist_ok=True)
            with open(ruta, "wb") as f:
                f.write(b"x")

    def tearDown(self):
        self.ajuste.disable()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_imagen_publica_se_sirve_sin_sesion(self):
        r = self.client_class().get("/media/presbiterios/AB12C/img/logos/logo.png")
        self.assertEqual(r.status_code, 200)

    def test_documentos_privados_no_se_sirven(self):
        for ruta in ("actas/presbiterio_1/org-1/acta_1/acta.pdf", "informes/presbiterio_1/asamblea_1/x/informe.pdf",
                     "presbiterios/AB12C/privado.txt"):
            self.assertEqual(self.client_class().get("/media/" + ruta).status_code, 404, ruta)

    def test_documento_privado_tampoco_con_sesion(self):
        u = User.objects.create_superuser("root_media", "r@x.co", "x")
        c = self.client; c.force_login(u)
        self.assertEqual(c.get("/media/actas/presbiterio_1/org-1/acta_1/acta.pdf").status_code, 404)

    def test_rutas_tramposas(self):
        for ruta in ("presbiterios/AB12C/img/../../../actas/presbiterio_1/org-1/acta_1/acta.pdf",
                     "presbiterios/AB12C/img/", "/etc/passwd", "presbiterios/AB12C/img\\..\\x", "presbiterios/../actas/a.pdf"):
            self.assertFalse(es_ruta_publica(ruta), ruta)
        self.assertTrue(es_ruta_publica("presbiterios/AB12C/img/eventos/evento_3.jpg"))


# =========================================================
#  CALENDARIO DE ACTIVIDADES
# =========================================================
from . import calendario as reglas_cal
from .models import ActividadCalendario, PerfilUsuario

ACT = ActividadCalendario


class EscenarioCalendario(EscenarioEventos):
    def setUp(self):
        super().setUp()
        self.hoy = reglas_cal.hoy()
        self.mes = self.hoy.strftime("%Y-%m")
        tipo = Tipo_organo.objects.create(organizacion=self.presb, codigo="CO", descripcion="Comité")
        activo = Estado_organo.objects.get_or_create(codigo="AC", defaults={"descripcion": "Activo"})[0]
        self.organo2 = Organo.objects.create(organizacion=self.presb, codigo="MI", descripcion="Comité de Misiones", id_tipo=tipo,
                                             id_estado=activo)
        self.secretario = Cargo_organo.objects.get_or_create(codigo="SE", defaults={"descripcion": "Secretario"})[0]
        self.vocal_c = Cargo_organo.objects.get_or_create(codigo="VC", defaults={"descripcion": "Vocal"})[0]
        vigente = {"fecha_inicio": datetime.date(2024, 1, 1), "fecha_fin": self.hoy + datetime.timedelta(days=300)}
        Miembro_organo.objects.create(id_miembro=self.ana, id_organo=self.organo, id_cargo=self.secretario, **vigente)
        Miembro_organo.objects.create(id_miembro=self.luis, id_organo=self.organo2, id_cargo=self.vocal_c, **vigente)
        self.rut = self._miembro("Rut", "Gómez", self.anciano)   # sin órganos

    def _act(self, titulo, organo=None, visibilidad=ACT.PUBLICA, invitados=(), **extra):
        a = ACT.objects.create(organizacion=self.presb, organo=organo, titulo=titulo, visibilidad=visibilidad,
                               fecha=extra.pop("fecha", self.hoy), creado_por=self.user, **extra)
        a.organos_invitados.set(invitados)
        return a

    def _como(self, miembro_o_user, modulos=("calendario",), superusuario=False):
        user = getattr(miembro_o_user, "id_usuario", miembro_o_user)
        perfil = PerfilUsuario.objects.update_or_create(presbiterio=self.presb, nombre=f"P{user.id}",
                                                        defaults={"modulos": list(modulos)})[0]
        Usuario_presbiterio.objects.update_or_create(usuario=user, presbiterio=self.presb,
                                                     defaults={"activo": True, "perfil": perfil, "superusuario": superusuario})
        c = _Client()
        c.force_login(user)
        s = c.session; s["presbiterio_id"] = self.presb.id; s.save()
        return c

    def _titulos(self, cliente, **params):
        r = cliente.get(reverse("calendario"), {"mes": self.mes, "vista": "lista", "asambleas": "0", **params})
        self.assertEqual(r.status_code, 200)
        return {e["titulo"] for e in r.context["lista"]}


class CalendarioVisibilidadTests(AccesosReales, EscenarioCalendario):
    def setUp(self):
        super().setUp()
        self._act("General pública")
        self._act("General para Misiones", visibilidad=ACT.ORGANOS, invitados=[self.organo2])
        self._act("General interna", visibilidad=ACT.INTERNA)
        self._act("Educación pública", organo=self.organo)
        self._act("Educación interna", organo=self.organo, visibilidad=ACT.INTERNA)
        self._act("Educación con Misiones", organo=self.organo, visibilidad=ACT.ORGANOS, invitados=[self.organo2])

    def test_miembro_sin_organos_ve_solo_publicas(self):
        self.assertEqual(self._titulos(self._como(self.rut)), {"General pública", "Educación pública"})

    def test_miembro_de_un_organo_invitado(self):
        self.assertEqual(self._titulos(self._como(self.luis)),
                         {"General pública", "General para Misiones", "Educación pública", "Educación con Misiones"})

    def test_organo_dueno_ve_sus_internas(self):
        self.assertEqual(self._titulos(self._como(self.ana)),
                         {"General pública", "Educación pública", "Educación interna", "Educación con Misiones"})

    def test_quien_gestiona_el_general_ve_sus_internas(self):
        c = self._como(self.rut, modulos=("calendario", "calendario_general"))
        self.assertIn("General interna", self._titulos(c))
        self.assertNotIn("Educación interna", self._titulos(c))

    def test_superusuario_de_la_organizacion_ve_todo(self):
        self.assertEqual(len(self._titulos(self._como(self.user, modulos=(), superusuario=True))), 6)

    def test_filtro_por_calendario(self):
        c = self._como(self.luis)
        self.assertEqual(self._titulos(c, calendario="general"), {"General pública", "General para Misiones"})
        self.assertEqual(self._titulos(c, calendario=str(self.organo.id)), {"Educación pública", "Educación con Misiones"})

    def test_detalle_de_actividad_no_publicada_para_el_usuario(self):
        interna = ACT.objects.get(titulo="General interna")
        c = self._como(self.rut)
        self.assertEqual(c.get(reverse("calendario_actividad", args=[interna.id])).status_code, 403)
        self.assertEqual(c.get(reverse("calendario_actividad_ics", args=[interna.id])).status_code, 403)
        publica = ACT.objects.get(titulo="General pública")
        self.assertEqual(c.get(reverse("calendario_actividad", args=[publica.id])).status_code, 200)

    def test_sin_modulo_no_ve_el_calendario(self):
        c = self._como(self.rut, modulos=("mis_eventos",))
        self.assertEqual(c.get(reverse("calendario")).status_code, 403)

    def test_otra_organizacion_da_404(self):
        otra = ACT.objects.create(organizacion=self.ajeno.organizacion, titulo="Ajena", fecha=self.hoy)
        c = self._como(self.user, modulos=(), superusuario=True)
        self.assertEqual(c.get(reverse("calendario_actividad", args=[otra.id])).status_code, 404)


class CalendarioGestionTests(AccesosReales, EscenarioCalendario):
    def _datos(self, **extra):
        datos = {"calendario": str(self.organo.id), "titulo": "Reunión mensual", "categoria": "R", "descripcion": "",
                 "fecha": self.hoy.isoformat(), "fecha_fin": "", "hora_inicio": "18:00", "hora_fin": "20:00",
                 "lugar": "Salón 2", "enlace": "", "visibilidad": "P", "repetir": "", "repetir_hasta": ""}
        datos.update(extra)
        return datos

    def test_secretario_publica_en_su_organo_sin_modulo(self):
        c = self._como(self.ana, modulos=())
        self.assertEqual(c.get(reverse("calendario_gestion")).status_code, 200)
        r = c.post(reverse("calendario_crear"), self._datos())
        a = ACT.objects.get()
        self.assertRedirects(r, reverse("calendario_actividad", args=[a.id]))
        self.assertEqual((a.organo, a.creado_por, a.organizacion), (self.organo, self.ana.id_usuario, self.presb))

    def test_secretario_no_publica_en_el_general_ni_en_otro_organo(self):
        c = self._como(self.ana, modulos=())
        for cal in ("general", str(self.organo2.id)):
            r = c.post(reverse("calendario_crear"), self._datos(calendario=cal))
            self.assertIn("calendario", r.context["form"].errors)
        self.assertFalse(ACT.objects.exists())

    def test_sin_calendarios_no_gestiona(self):
        c = self._como(self.rut)
        self.assertEqual(c.get(reverse("calendario_gestion")).status_code, 403)
        self.assertEqual(c.get(reverse("calendario_crear")).status_code, 403)

    def test_no_edita_ni_elimina_actividades_ajenas(self):
        general = self._act("General")
        c = self._como(self.ana, modulos=("calendario",))
        self.assertEqual(c.get(reverse("calendario_editar", args=[general.id])).status_code, 403)
        self.assertEqual(c.post(reverse("calendario_eliminar", args=[general.id])).status_code, 403)
        self.assertTrue(ACT.objects.filter(pk=general.pk).exists())

    def test_administrador_publica_en_el_general_para_ciertos_organos(self):
        c = self._como(self.rut, modulos=("calendario", "calendario_general"))
        r = c.post(reverse("calendario_crear"), self._datos(calendario="general", visibilidad="O"))
        self.assertIn("organos_invitados", r.context["form"].errors)
        c.post(reverse("calendario_crear"), self._datos(calendario="general", visibilidad="O",
                                                         organos_invitados=[self.organo2.id]))
        a = ACT.objects.get()
        self.assertIsNone(a.organo)
        self.assertEqual(list(a.organos_invitados.all()), [self.organo2])
        self.assertIn("Reunión mensual", self._titulos(self._como(self.luis)))
        otro = self._miembro("Ivo", "Mora", self.anciano)   # sin órganos: no la ve (Rut sí, porque la publicó)
        self.assertNotIn("Reunión mensual", self._titulos(self._como(otro)))

    def test_calendario_de_todos_los_organos(self):
        c = self._como(self.rut, modulos=("calendario_organos",))
        c.post(reverse("calendario_crear"), self._datos(calendario=str(self.organo2.id)))
        self.assertEqual(ACT.objects.get().organo, self.organo2)

    def test_repetir_cada_semana_y_eliminar_las_siguientes(self):
        c = self._como(self.ana, modulos=("calendario",))
        hasta = self.hoy + datetime.timedelta(days=21)
        c.post(reverse("calendario_crear"), self._datos(repetir="S", repetir_hasta=hasta.isoformat()))
        serie = list(ACT.objects.order_by("fecha"))
        self.assertEqual(len(serie), 4)
        self.assertEqual(len({a.serie for a in serie}), 1)
        self.assertEqual([a.fecha for a in serie], [self.hoy + datetime.timedelta(days=7 * i) for i in range(4)])
        # Editar la segunda y aplicar a las siguientes (no cambia las fechas ni las anteriores)
        datos = self._datos(titulo="Reunión renovada", aplicar_siguientes="on", fecha=serie[1].fecha.isoformat())
        datos.pop("calendario")
        c.post(reverse("calendario_editar", args=[serie[1].id]), datos)
        self.assertEqual([a.titulo for a in ACT.objects.order_by("fecha")],
                         ["Reunión mensual", "Reunión renovada", "Reunión renovada", "Reunión renovada"])
        r = c.post(reverse("calendario_eliminar", args=[serie[1].id]), {"alcance": "siguientes"})
        self.assertEqual(list(ACT.objects.values_list("id", flat=True)), [serie[0].id])
        self.assertRedirects(r, reverse("calendario") + f"?mes={serie[1].fecha:%Y-%m}", fetch_redirect_response=False)

    def test_validaciones_de_fechas_y_horas(self):
        c = self._como(self.ana, modulos=())
        r = c.post(reverse("calendario_crear"), self._datos(fecha_fin=(self.hoy - datetime.timedelta(days=1)).isoformat()))
        self.assertIn("fecha_fin", r.context["form"].errors)
        r = c.post(reverse("calendario_crear"), self._datos(hora_inicio="20:00", hora_fin="18:00"))
        self.assertIn("hora_fin", r.context["form"].errors)
        r = c.post(reverse("calendario_crear"), self._datos(repetir="M"))
        self.assertIn("repetir_hasta", r.context["form"].errors)
        self.assertFalse(ACT.objects.exists())

    def test_aviso_por_mensaje_a_los_miembros_del_organo(self):
        a = self._act("Ensayo", organo=self.organo, lugar="Templo")
        c = self._como(self.ana, modulos=())
        url = c.get(reverse("calendario_actividad", args=[a.id])).context["url_mensaje"]
        self.assertIn("procedencia=O", url)
        self.assertIn(f"organo={self.organo.id}", url)

    def test_menu_del_secretario(self):
        c = self._como(self.ana, modulos=())
        html = c.get(reverse("calendario_gestion")).content.decode()
        self.assertIn("Publicar actividades", html)


class CalendarioReglasTests(EscenarioCalendario):
    def test_cuadricula_de_mes_desde_el_lunes_y_actividad_de_varios_dias(self):
        primero = datetime.date(2026, 12, 1)    # martes
        desde, hasta = reglas_cal.rango_mes(primero)
        self.assertEqual((desde, hasta), (datetime.date(2026, 11, 30), datetime.date(2027, 1, 3)))
        a = self._act("Retiro", fecha=datetime.date(2026, 12, 30), fecha_fin=datetime.date(2027, 1, 2))
        semanas = reglas_cal.cuadricula(primero, [reglas_cal.elemento_actividad(a)])
        dias_con = [d["fecha"] for s in semanas for d in s if d["elementos"]]
        self.assertEqual(dias_con, [datetime.date(2026, 12, 30) + datetime.timedelta(days=i) for i in range(4)])

    def test_repeticion_mensual_al_final_del_mes(self):
        fechas = reglas_cal.fechas_repeticion(datetime.date(2027, 1, 31), "M", datetime.date(2027, 4, 30))
        self.assertEqual(fechas, [datetime.date(2027, 1, 31), datetime.date(2027, 2, 28), datetime.date(2027, 3, 31),
                                  datetime.date(2027, 4, 30)])
        with self.assertRaises(ValidationError):
            reglas_cal.fechas_repeticion(datetime.date(2027, 1, 1), "S", datetime.date(2029, 1, 1))

    def test_ics_valido(self):
        a = self._act("Culto, cena y oración; todos", lugar="Templo central", descripcion="Línea 1\nLínea 2 " + "x" * 120,
                      fecha=datetime.date(2027, 1, 10))
        r = self.client.get(reverse("calendario_actividad_ics", args=[a.id]))
        self.assertEqual(r["Content-Type"], "text/calendar; charset=utf-8")
        texto = r.content.decode()
        self.assertIn("SUMMARY:Culto\\, cena y oración\\; todos", texto)
        self.assertIn("DTSTART;VALUE=DATE:20270110", texto)
        self.assertIn("DTEND;VALUE=DATE:20270111", texto)
        self.assertTrue(all(len(l.encode()) <= 75 for l in texto.split("\r\n")))
        con_hora = self._act("Junta", fecha=datetime.date(2027, 1, 10), hora_inicio=datetime.time(19), hora_fin=datetime.time(21))
        texto = reglas_cal.ics([con_hora])
        self.assertIn("DTSTART:20270111T000000Z", texto)   # 19:00 en Bogotá (UTC-5)
        self.assertIn("DTEND:20270111T020000Z", texto)

    def test_mes_ics_y_asambleas_y_eventos_en_el_calendario(self):
        self._act("Ensayo del coro")
        evento = self._evento(inicio=0, fin=0, activo=True)
        r = self.client.get(reverse("calendario"), {"mes": self.mes, "vista": "lista"})
        tipos = {(e["tipo"], e["titulo"]) for e in r.context["lista"]}
        self.assertIn(("evento", evento.nombre), tipos)
        self.assertIn(("actividad", "Ensayo del coro"), tipos)
        r = self.client.get(reverse("calendario"), {"mes": self.mes, "vista": "mes"})
        self.assertContains(r, "Ensayo del coro")
        r = self.client.get(reverse("calendario_ics_mes"), {"mes": self.mes})
        self.assertIn("SUMMARY:Ensayo del coro", r.content.decode())

    def test_proximas_actividades_para_la_pagina_de_inicio(self):
        self._act("Mañana", fecha=self.hoy + datetime.timedelta(days=1))
        self._act("Cancelada", fecha=self.hoy + datetime.timedelta(days=1), cancelada=True)
        self._act("Lejana", fecha=self.hoy + datetime.timedelta(days=90))
        from django.template import Context, Template
        request = self.client.get(reverse("calendario")).wsgi_request
        html = Template("{% load calendario_tags %}{% proximas_actividades %}").render(Context({"request": request}))
        self.assertIn("Mañana", html)
        self.assertNotIn("Cancelada", html)
        self.assertNotIn("Lejana", html)


# =========================================================
#  NOTIFICACIONES
# =========================================================
from unittest import mock as _mock_notif
from . import mensajes as reglas_msj_n
from . import notificaciones as reglas_notif
from .models import ConfiPresbiterio, Mensaje, MensajeDestinatario, Notificacion

NOT = Notificacion


class EscenarioNotificaciones(EscenarioCalendario):
    def setUp(self):
        super().setUp()
        for m in (self.ana, self.luis, self.rut):     # como en producción: cada miembro vinculado a su organización
            Usuario_presbiterio.objects.get_or_create(usuario=m.id_usuario, presbiterio=self.presb, defaults={"activo": True})

    def _config(self, dias):
        ConfiPresbiterio.objects.update_or_create(presbiterio=self.presb, defaults={
            "dias_recordatorio": dias, "fecha_reporte": datetime.date(self.hoy.year, 12, 31)})

    def _mensaje(self, canal=Mensaje.CORREO, miembros=None):
        miembros = miembros or [self.luis, self.rut]
        filas = [{"miembro": m, "inscripcion": None, "nombre": m.nombre, "apellido": m.apellido,
                  "correo": m.id_usuario.email or "x@x.co", "celular": "3001234567"} for m in miembros]
        return reglas_msj_n.crear(self.presb, self.user, {"canal": canal, "procedencia": Mensaje.GENERAL,
                                                         "asunto": "Hola {nombre}", "cuerpo": "Querido {nombre_completo}: reunión."},
                                  filas)

    def _request(self, cliente):
        """Una petición del usuario que no dibuja la campana (la campana ya generaría los recordatorios)."""
        return cliente.get(reverse("notificaciones_leer_todas")).wsgi_request


class NotificacionesMensajesTests(EscenarioNotificaciones):
    def test_el_correo_enviado_queda_en_la_bandeja_personalizado(self):
        m = self._mensaje()
        reglas_msj_n.despachar(m)
        n = NOT.objects.get(usuario=self.luis.id_usuario)
        self.assertEqual((n.tipo, n.titulo, n.mensaje), (NOT.CORREO, "Hola Luis", m))
        self.assertIn(f"Querido {self.luis.nombre} {self.luis.apellido}", n.texto)
        self.assertEqual(NOT.objects.filter(mensaje=m).count(), 2)
        reglas_notif.desde_mensaje(m)                 # no duplica
        self.assertEqual(NOT.objects.filter(mensaje=m).count(), 2)

    def test_el_whatsapp_tambien_queda_en_la_bandeja(self):
        m = self._mensaje(canal=Mensaje.WHATSAPP, miembros=[self.luis])
        reglas_msj_n.despachar(m)
        self.assertEqual(NOT.objects.get(usuario=self.luis.id_usuario).tipo, NOT.WHATSAPP)

    def test_un_error_en_las_notificaciones_no_impide_el_envio(self):
        m = self._mensaje(miembros=[self.luis])
        with _mock_notif.patch("presbiterio.notificaciones.desde_mensaje", side_effect=RuntimeError("falla")):
            reglas_msj_n.despachar(m)
        m.refresh_from_db()
        self.assertEqual(m.estado, Mensaje.ENVIADO)

    def test_el_mensaje_programado_no_notifica_antes_de_enviarse(self):
        self._mensaje(miembros=[self.luis])           # creado, sin despachar
        self.assertFalse(NOT.objects.exists())


class NotificacionesInternasTests(EscenarioNotificaciones):
    def test_escribir_leer_y_responder(self):
        ana = self._como(self.ana, modulos=())
        r = ana.post(reverse("notificacion_nueva"), {"para": [self.luis.id_usuario_id, self.rut.id_usuario_id],
                                                      "titulo": "Ensayo", "texto": "Nos vemos el sábado."})
        self.assertRedirects(r, reverse("notificaciones_enviadas"))
        n = NOT.objects.get(usuario=self.luis.id_usuario)
        self.assertEqual((n.tipo, n.remitente, n.leida), (NOT.INTERNO, self.ana.id_usuario, False))
        luis = self._como(self.luis, modulos=())
        self.assertContains(luis.get(reverse("notificacion_detalle", args=[n.id])), "Nos vemos el sábado.")
        n.refresh_from_db()
        self.assertTrue(n.leida)
        luis.post(reverse("notificacion_responder", args=[n.id]),
                  {"para": self.ana.id_usuario_id, "titulo": "Re: Ensayo", "texto": "Allí estaré."})
        respuesta = NOT.objects.get(usuario=self.ana.id_usuario)
        self.assertEqual((respuesta.respuesta_a, respuesta.remitente), (n, self.luis.id_usuario))
        enviados = ana.get(reverse("notificaciones_enviadas"))
        self.assertContains(enviados, "Leído por 1 de 2")

    def test_copia_por_correo(self):
        from django.core import mail
        self.luis.id_usuario.email = "luis@ejemplo.co"; self.luis.id_usuario.save()
        reglas_notif.enviar_interno(self.presb, self.ana.id_usuario, [self.luis.id_usuario_id], "Aviso", "Texto", copia_correo=True)
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, ["luis@ejemplo.co"])

    def test_no_se_ve_la_notificacion_de_otro(self):
        n = NOT.objects.create(organizacion=self.presb, usuario=self.luis.id_usuario, tipo=NOT.INTERNO, titulo="Privada")
        rut = self._como(self.rut, modulos=())
        self.assertEqual(rut.get(reverse("notificacion_detalle", args=[n.id])).status_code, 404)
        self.assertEqual(rut.post(reverse("notificacion_eliminar", args=[n.id])).status_code, 404)

    def test_no_se_escribe_a_usuarios_de_otra_organizacion_ni_a_uno_mismo(self):
        creadas, _ = reglas_notif.enviar_interno(self.presb, self.ana.id_usuario,
                                                 [self.ajeno.id_usuario_id, self.ana.id_usuario_id], "X", "Y")
        self.assertEqual(creadas, [])

    def test_marcar_todas_como_leidas(self):
        for i in range(3):
            NOT.objects.create(organizacion=self.presb, usuario=self.user, tipo=NOT.SISTEMA, titulo=f"N{i}")
        self.client.post(reverse("notificaciones_leer_todas"))
        self.assertFalse(NOT.objects.filter(usuario=self.user, leida=False).exists())


class NotificacionesRecordatoriosTests(AccesosReales, EscenarioNotificaciones):
    def setUp(self):
        super().setUp()
        self._config("3,1")

    def _generar(self, cliente, hoy):
        return reglas_notif.generar_recordatorios(self._request(cliente), self.presb, hoy=hoy)

    def test_dias_configurables_y_sin_duplicados(self):
        a = self._act("Retiro", fecha=self.hoy + datetime.timedelta(days=5))
        c = self._como(self.luis, modulos=("calendario", "notificaciones"))
        self.assertEqual(self._generar(c, self.hoy), 0)                                   # faltan 5: aún no
        self.assertEqual(self._generar(c, a.fecha - datetime.timedelta(days=2)), 1)       # faltan 2: el de 3 días
        self.assertEqual(self._generar(c, a.fecha - datetime.timedelta(days=2)), 0)       # no se repite
        self.assertEqual(self._generar(c, a.fecha - datetime.timedelta(days=1)), 1)       # el de 1 día
        n = NOT.objects.filter(usuario=self.luis.id_usuario).order_by("-id").first()
        self.assertEqual((n.tipo, n.titulo), (NOT.RECORDATORIO, "Retiro: mañana"))
        self.assertEqual(n.url, reverse("calendario_actividad", args=[a.id]))

    def test_la_actividad_define_sus_dias_o_no_recordar(self):
        self._act("Plazo", fecha=self.hoy + datetime.timedelta(days=7), dias_recordatorio="7")
        self._act("Sin aviso", fecha=self.hoy + datetime.timedelta(days=1), dias_recordatorio="no")
        self._act("Cancelada", fecha=self.hoy + datetime.timedelta(days=1), cancelada=True)
        c = self._como(self.luis, modulos=("calendario", "notificaciones"))
        self._generar(c, self.hoy)
        self.assertEqual([n.titulo for n in NOT.objects.filter(usuario=self.luis.id_usuario)], ["Plazo: en 7 días (" +
                         (self.hoy + datetime.timedelta(days=7)).strftime("%d/%m/%Y") + ")"])

    def test_solo_actividades_que_el_usuario_puede_ver(self):
        self._act("Interna de Educación", organo=self.organo, visibilidad=ACT.INTERNA, fecha=self.hoy)
        rut = self._como(self.rut, modulos=("calendario", "notificaciones"))
        self.assertEqual(self._generar(rut, self.hoy), 0)
        ana = self._como(self.ana, modulos=("calendario", "notificaciones"))
        self.assertEqual(self._generar(ana, self.hoy), 1)

    def test_eventos_inscritos(self):
        evento = self._evento(inicio=1, fin=1, activo=True)
        InscripcionEvento.objects.create(evento=evento, miembro=self.luis, identificacion=self.luis.identificacion,
                                         nombre=self.luis.nombre, apellido=self.luis.apellido)
        c = self._como(self.luis, modulos=("notificaciones",))
        self.assertEqual(self._generar(c, self.hoy), 1)
        self.assertTrue(NOT.objects.get(usuario=self.luis.id_usuario).titulo.startswith(f"Evento {evento.nombre}"))

    def test_sin_dias_configurados_no_hay_recordatorios(self):
        ConfiPresbiterio.objects.filter(presbiterio=self.presb).update(dias_recordatorio="")
        self._act("Mañana", fecha=self.hoy + datetime.timedelta(days=1))
        c = self._como(self.luis, modulos=("calendario", "notificaciones"))
        self.assertEqual(self._generar(c, self.hoy), 0)

    def test_validar_dias(self):
        self.assertEqual(reglas_notif.validar_dias("1, 7,7"), "7,1")
        self.assertEqual(reglas_notif.validar_dias(""), "")
        for malo in ("x", "90", "-1"):
            with self.assertRaises(ValidationError):
                reglas_notif.validar_dias(malo)
        self.assertEqual(reglas_notif.umbral(self.hoy, [3, 1], self.hoy), 1)
        self.assertIsNone(reglas_notif.umbral(self.hoy - datetime.timedelta(days=1), [3, 1], self.hoy))


class NotificacionesCampanaTests(AccesosReales, EscenarioNotificaciones):
    def test_campana_con_contador_y_sin_modulo_no_aparece(self):
        NOT.objects.create(organizacion=self.presb, usuario=self.luis.id_usuario, tipo=NOT.INTERNO, titulo="Hola")
        c = self._como(self.luis, modulos=("notificaciones", "calendario"))
        html = c.get(reverse("calendario")).content.decode()
        self.assertIn('class="contador">1<', html)
        c = self._como(self.luis, modulos=("calendario",))
        html = c.get(reverse("calendario")).content.decode()
        self.assertNotIn("dropdown campana", html)
        self.assertEqual(c.get(reverse("notificaciones")).status_code, 403)

    def test_la_campana_genera_los_recordatorios_una_vez_al_dia(self):
        self._act("Hoy", fecha=self.hoy)
        self._config("0")
        c = self._como(self.luis, modulos=("notificaciones", "calendario"))
        c.get(reverse("calendario"))
        self.assertEqual(NOT.objects.filter(usuario=self.luis.id_usuario, tipo=NOT.RECORDATORIO).count(), 1)
        with _mock_notif.patch("presbiterio.notificaciones.generar_recordatorios") as generar:
            c.get(reverse("calendario"))
            generar.assert_not_called()
