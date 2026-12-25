"""
Menú y accesos por organización.

Tres niveles:
1. El superusuario del SISTEMA decide qué módulos tiene habilitados cada organización (ModulosOrganizacion;
   sin registro, todos). Nadie de la organización ve ni entra a un módulo no habilitado.
2. El superusuario de la ORGANIZACIÓN ve todos los módulos habilitados y reparte el acceso a los demás:
   - perfiles (categorías de usuario) con sus módulos, y un perfil por usuario;
   - módulos extra para un usuario en particular;
   - accesos por órgano y cargo: quien tenga vigente ese cargo en ese órgano usa el módulo
     (p. ej. Consistorios → Comité de Evangelismo · Secretario).
   Un usuario sin perfil, sin extras y sin cargo con acceso no ve ningún módulo.
3. Algunas opciones no se reparten porque las decide su propia regla (MODULOS_PROPIOS): Actas de órganos (secretario o moderador del órgano), Seguimiento del moderador y el consistorio de las
   iglesias que uno modera, y publicar en el calendario de su órgano (secretario o moderador).

El middleware AccesoModulosMiddleware bloquea las direcciones de los módulos sin acceso, y la etiqueta {% menu_usuario %}
arma el menú solo con lo permitido.
"""
from django.db.models import Q

from . import organos as reglas_organo

# clave: (nombre, sección, [(texto del menú, nombre de la ruta)], [rutas que protege])
MODULOS = {
    "tablero": ("Tablero de la asamblea", "Asamblea", [("Tablero", "tablero_asamblea")], [
        "tablero_asamblea", "cerrar_asamblea", "cambiar_sesion", "cambiar_estado_votacion", "cambiar_estado_asamblea",
        "votacion_modalidad", "votacion_estado", "votacion_registrar", "votacion_reiniciar", "accion_sesion", "quorum_sesion",
        "votacion_postulacion_estado", "votacion_postulacion_modalidad", "votacion_postulacion_reiniciar",
        "votacion_postulacion_registrar"]),
    "asambleas": ("Asambleas y sesiones", "Asamblea", [("Asambleas", "asambleas")], [
        "asambleas", "asamblea", "crear-asamblea", "editar-asamblea", "eliminar-asamblea", "documentos_asamblea",
        "documento_asamblea", "sesiones", "asistentes_sesion", "crear-sesion", "editar-sesion", "eliminar-sesion",
        "asamblea_inscripciones"]),
    "asistentes": ("Asistentes", "Asamblea", [("Asistentes", "asistentes_inicio")], [
        "asistentes_inicio", "asistentes", "asistentes_agregar", "asistentes_actualizar", "asistentes_quitar",
        "crear-asistente", "editar-asistente", "eliminar-asistente"]),
    "mociones": ("Mociones", "Asamblea", [], [
        "mociones", "mocion_crear", "mocion_accion", "crear-mocion", "editar-mocion", "eliminar-mocion"]),
    "informes": ("Informes a la asamblea", "Asamblea", [], ["informes_asamblea", "informe_accion", "informe_archivo"]),
    "postulaciones": ("Postulaciones", "Asamblea",
                      [("Configurar postulaciones", "postulacion_inicio_configurar"),
                       ("Hacer postulaciones", "postulacion_inicio_hacer")], [
        "postulacion_inicio_configurar", "postulacion_inicio_hacer", "postulacion_configurar", "postulacion_hacer",
        "postulacion_accion", "postulacion_all_organs", "member_search", "cargo_for_member", "postulado_create",
        "postulado_delete", "postulado_list_json", "organo_habilitar_postulacion_list", "toggle_postulacion",
        "postulado_elegir", "grafica_votos"]),
    # Votar desde el sistema: además del módulo, el votante debe estar asociado al quórum de la sesión activa
    "mi_votacion": ("Mi votación (votar en la asamblea)", "Asamblea", [("Mi votación", "mi_votacion")],
                    ["mi_votacion", "mi_votacion_estado", "mi_votacion_votar"]),
    # Eventos: el secretario o moderador del órgano organizador gestiona sus eventos sin módulo (regla propia);
    # «eventos» da la gestión de los eventos de todos los órganos.
    "eventos_config": ("Configuración de eventos (tipos y eventos generales)", "Eventos",
                       [("Configuración de eventos", "eventos_config")],
                       ["eventos_config", "evento_general_crear", "evento_general_editar", "evento_general_eliminar"]),
    "eventos": ("Eventos de todos los órganos", "Eventos", [("Eventos de los órganos", "eventos_lista")], []),
    "eventos_reportes": ("Reportes de eventos", "Eventos",
                         [("Eventos realizados por tipo y órgano", "reporte_eventos_realizados"),
                          ("Inscritos y asistentes de un evento", "reporte_evento_asistencia"),
                          ("Asistencia por persona", "reporte_asistencia_personas")],
                         ["reporte_eventos_realizados", "reporte_evento_asistencia", "reporte_asistencia_personas"]),
    "mis_eventos": ("Mis eventos (a los que he asistido)", "Eventos", [("Mis eventos", "mis_eventos")], ["mis_eventos"]),
    # Calendario: «calendario» lo ve; el secretario o moderador de un órgano publica en el de su órgano sin módulo
    # (regla propia en calendario.py); «calendario_general» publica en el general y «calendario_organos» en todos.
    "calendario": ("Calendario de actividades (ver)", "Calendario", [("Calendario", "calendario")],
                   ["calendario", "calendario_ics_mes"]),
    "calendario_general": ("Calendario general (publicar actividades de la organización)", "Calendario",
                           [("Publicar actividades", "calendario_gestion")], []),
    "calendario_organos": ("Calendarios de todos los órganos (publicar)", "Calendario",
                           [("Publicar actividades", "calendario_gestion")], []),
    # Mensajes: el secretario o moderador de un órgano con eventos puede escribir a los inscritos de sus eventos sin
    # el módulo (regla propia en mensajes.py); «mensajes» da asamblea, eventos y general.
    "mensajes": ("Enviar mensajes (asamblea, eventos y general)", "Mensajes",
                 [("Nuevo mensaje", "mensaje_nuevo"), ("WhatsApp por enviar", "mensajes_whatsapp_pendientes"),
                  ("Historial de mensajes", "mensajes_historial")], []),
    "mensajes_historial": ("Historial de mensajes de toda la organización", "Mensajes", [], []),
    # Encuestas: el secretario o moderador de un órgano programa las de su órgano y sus eventos sin el módulo;
    # «encuestas» (administrador) las de toda la organización.
    "notificaciones": ("Notificaciones (bandeja, mensajes internos y recordatorios)", "Mensajes",
                       [("Mis notificaciones", "notificaciones"), ("Escribir a un usuario", "notificacion_nueva"),
                        ("Mensajes internos enviados", "notificaciones_enviadas")],
                       ["notificaciones", "notificaciones_leer_todas", "notificacion_nueva", "notificaciones_enviadas",
                        "notificacion_detalle", "notificacion_marcar", "notificacion_eliminar", "notificacion_responder"]),
    "encuestas": ("Encuestas (administrar todas)", "Encuestas", [("Encuestas", "encuestas_lista")], []),
    "mis_encuestas": ("Mis encuestas (responder y ver resultados)", "Encuestas", [("Mis encuestas", "mis_encuestas")],
                      ["mis_encuestas"]),
    "mis_votaciones": ("Histórico de mis votaciones", "Asamblea", [("Mis votaciones", "mis_votaciones")],
                       ["mis_votaciones"]),
    "miembros": ("Miembros", "Organización", [("Miembros", "miembro_list")], [
        "miembro_list", "miembro_create", "miembro_detail", "miembro_update", "miembro_delete"]),
    "organos": ("Órganos y sus miembros", "Organización",
                [("Órganos", "gestion_organo_list"), ("Miembros de órganos", "miembros_organo_inicio")], [
        "gestion_organo_list", "gestion_organo_create", "gestion_organo_update", "gestion_organo_delete",
        "miembros_organo_inicio", "miembros_organo", "miembro_organo_guardar", "miembro_organo_finalizar",
        "miembro_organo_eliminar"]),
    "iglesias": ("Iglesias", "Iglesias", [("Iglesias", "iglesias_pres_list")], [
        "iglesias_pres_list", "iglesia_create", "iglesia_edit", "iglesia_delete"]),
    "moderadores": ("Asignación de moderadores", "Iglesias", [("Moderadores", "moderadores_asignacion")], [
        "moderadores_asignacion", "moderadores_historial"]),
    "consistorios": ("Consistorios (todas las iglesias)", "Iglesias", [("Consistorios", "consistorios")], []),
    "estadisticas": ("Estadística anual de iglesias", "Reportes",
                     [("Reportes anuales", "reportes_estadistica_presbiterio"),
                      ("Resumen anual", "resumen_estadistica_anual_presbiterio"),
                      ("Gráfica año a año", "grafica_presbiterio_anio_anio")], [
        "reportes_estadistica_presbiterio", "ver_reporte_estadistica_iglesia", "crear_reporte_estadistica_presbiterio",
        "resumen_estadistica_anual_presbiterio", "resumen_estadistica_anual_excel", "resumen_estadistica_anual_pdf",
        "grafica_presbiterio_anio_anio", "enviar_recordatorio_iglesia"]),
    "historial": ("Reportes de historial", "Reportes", [("Reportes de historial", "reportes_historial")], [
        "reportes_historial", "reporte_asambleas", "reporte_asamblea_asistentes", "reporte_asistentes", "reporte_mociones",
        "reporte_organos", "reporte_postulaciones", "reporte_acta_archivo", "reporte_organo_list", "reporte_postulados_organo"]),
    # Buscadores: cada uno es un módulo; la descarga de archivos va con el buscador que los muestra
    "buscador_mociones": ("Buscador de mociones", "Buscar", [("Mociones", "buscar_mociones")], ["buscar_mociones"]),
    "buscador_informes": ("Buscador de informes a la asamblea", "Buscar", [("Informes a la asamblea", "buscar_informes")],
                          ["buscar_informes", "buscar_archivo_informe"]),
    "buscador_actas_asamblea": ("Buscador de actas de asamblea", "Buscar", [("Actas de asamblea", "buscar_actas_asamblea")],
                                ["buscar_actas_asamblea", "buscar_archivo_asamblea"]),
    "buscador_actas_organo": ("Buscador de actas de órganos", "Buscar", [("Actas de órganos", "buscar_actas_organo")],
                              ["buscar_actas_organo", "buscar_archivo_acta"]),
    "configuracion": ("Configuración del presbiterio", "Administración", [("Configuración", "configuracion_presbiterio")], [
        "configuracion_presbiterio", "desbloquear_votacion", "importar_mociones"]),
}
BUSCADORES = ("buscador_mociones", "buscador_informes", "buscador_actas_asamblea", "buscador_actas_organo")
# Módulos agregados después de que las organizaciones guardaron su lista de habilitados: inicializar_accesos los
# habilita en esas organizaciones (luego el superusuario de cada una los reparte por perfil).
MODULOS_NUEVOS = BUSCADORES + ("mis_votaciones", "mi_votacion", "eventos_config", "eventos", "eventos_reportes",
                                "mis_eventos", "mensajes", "mensajes_historial", "encuestas", "mis_encuestas",
                                "calendario", "calendario_general", "calendario_organos", "notificaciones")
# Módulos que antes tenía todo usuario sin asignárselo: inicializar_accesos los agrega a los perfiles y, como extra,
# a los usuarios sin perfil de cada organización donde todavía nadie los tiene asignados (para que nadie los pierda).
# «notificaciones» es la bandeja personal: la primera vez se da a todos (luego el superusuario la quita a quien quiera)
MODULOS_ANTES_LIBRES = ("mi_votacion", "notificaciones")
# Claves que se dividieron: inicializar_accesos las cambia por las nuevas en perfiles, extras, cargos y organizaciones
MODULOS_REEMPLAZADOS = {"buscadores": BUSCADORES}
SECCIONES = ("Asamblea", "Organización", "Iglesias", "Eventos", "Calendario", "Mensajes", "Encuestas", "Buscar", "Reportes", "Administración")

# Opciones que decide su propia regla (no se reparten): (texto, ruta, sección)
MODULOS_PROPIOS = [
    ("Actas de órganos", "organo_acta_list", "Organización"),
    ("Seguimiento del moderador", "mis_iglesias_moderadas", "Iglesias"),
    ("Eventos de mis órganos", "eventos_lista", "Eventos"),
    ("Mensajes a los inscritos de mis eventos", "mensaje_nuevo", "Mensajes"),
    ("Encuestas de mis órganos", "encuestas_lista", "Encuestas"),
    ("Calendario de mis órganos (publicar)", "calendario_gestion", "Calendario"),
]
# Calendario: la gestión y el detalle los deciden calendario.puede_gestionar / puede_ver
RUTAS_CALENDARIO = {"calendario_actividad", "calendario_actividad_ics", "calendario_gestion", "calendario_crear",
                    "calendario_editar", "calendario_eliminar"}
# Gestión de eventos: la decide eventos.puede_gestionar (cargo en el órgano o módulo «eventos»), no el middleware
RUTAS_EVENTOS = {"eventos_lista", "evento_crear", "evento_editar", "evento_detalle", "evento_eliminar", "evento_dashboard",
                 "evento_panel", "evento_panel_buscar", "evento_checkin", "evento_inscribir_panel", "evento_pantalla",
                 "evento_estado"}
# Mensajes: los decide mensajes.procedencias_permitidas / puede_ver
RUTAS_ENCUESTAS = {"encuestas_lista", "encuesta_crear", "encuesta_editar", "encuesta_detalle", "encuesta_resultados"}
RUTAS_MENSAJES = {"mensaje_nuevo", "mensaje_destinatarios", "mensajes_whatsapp_pendientes", "mensajes_historial", "mensaje_detalle", "mensaje_whatsapp",
                  "mensaje_whatsapp_marcar"}
# Rutas que solo usa el superusuario de la organización (además del sistema)
RUTAS_SUPERUSUARIO_ORG = {"datos_presbiterio", "usuarios_presbiterio", "usuarios_presbiterio_eliminar",
                          "usuario_accesos", "perfiles_usuario", "perfil_usuario", "perfil_usuario_eliminar",
                          "accesos_cargo", "accesos_cargo_quitar"}

RUTA_A_MODULO = {ruta: clave for clave, (_, _, _, rutas) in MODULOS.items() for ruta in rutas}
# Rutas que necesitan un presbiterio en la sesión: el superusuario del sistema sin presbiterio va al selector
RUTAS_CON_PRESBITERIO = (set(RUTA_A_MODULO) | RUTAS_SUPERUSUARIO_ORG | RUTAS_EVENTOS | RUTAS_MENSAJES | RUTAS_ENCUESTAS
                         | RUTAS_CALENDARIO)


def nombre(clave):
    return MODULOS[clave][0] if clave in MODULOS else clave


def por_seccion(claves=None):
    """[(sección, [(clave, nombre), ...])] en el orden del catálogo, opcionalmente solo con 'claves'."""
    claves = set(MODULOS) if claves is None else set(claves)
    return [(s, [(c, m[0]) for c, m in MODULOS.items() if m[1] == s and c in claves]) for s in SECCIONES
            if any(m[1] == s and c in claves for c, m in MODULOS.items())]


def limpiar(claves):
    """Solo claves válidas del catálogo, sin repetir y en su orden."""
    pedidas = set(claves or [])
    return [c for c in MODULOS if c in pedidas]


# ---------- Nivel 1: organización ----------
def habilitados(presbiterio_id):
    from .models import ModulosOrganizacion
    registro = ModulosOrganizacion.objects.filter(presbiterio_id=presbiterio_id).first()
    return set(MODULOS) if registro is None else set(limpiar(registro.habilitados))


def guardar_habilitados(presbiterio, claves, usuario):
    from .models import ModulosOrganizacion
    registro, _ = ModulosOrganizacion.objects.get_or_create(presbiterio=presbiterio)
    registro.habilitados, registro.actualizado_por = limpiar(claves), usuario
    registro.save()
    return registro


# ---------- Nivel 2: usuario dentro de la organización ----------
def modulos_por_cargo(usuario, presbiterio_id):
    """Módulos que el usuario obtiene por tener vigente un cargo con acceso (AccesoCargo)."""
    from .models import AccesoCargo, Miembro_organo
    cargos = set(Miembro_organo.objects.filter(reglas_organo.filtro_vigentes(), id_miembro__id_usuario=usuario,
                                               id_organo__organizacion_id=presbiterio_id, id_cargo__isnull=False)
                 .values_list("id_organo_id", "id_cargo_id"))
    if not cargos:
        return set()
    return {a.modulo for a in AccesoCargo.objects.filter(presbiterio_id=presbiterio_id)
            if (a.organo_id, a.cargo_id) in cargos}


def modulos_de(usuario, presbiterio_id):
    """Módulos que el usuario puede usar en la organización (conjunto de claves)."""
    from .models import Usuario_presbiterio
    if not usuario.is_authenticated:
        return set()
    if usuario.is_superuser:
        return set(MODULOS)
    if not presbiterio_id:
        return set()
    en_org = habilitados(presbiterio_id)
    up = (Usuario_presbiterio.objects.filter(usuario=usuario, presbiterio_id=presbiterio_id, activo=True)
          .select_related("perfil").first())
    if not up:
        return set()
    if up.superusuario:
        return en_org
    propios = set(up.perfil.modulos if up.perfil else []) | set(up.modulos_extra or [])
    return (propios | modulos_por_cargo(usuario, presbiterio_id)) & en_org


def tiene_acceso_activo(usuario, presbiterio_id=None):
    """El usuario puede usar el sistema: superusuario del sistema, o vínculo activo con una organización activa
    (con presbiterio_id: con esa organización)."""
    from .models import Usuario_presbiterio
    if not usuario.is_authenticated or not usuario.is_active:
        return False
    if usuario.is_superuser:
        return True
    qs = Usuario_presbiterio.objects.filter(usuario=usuario, activo=True, presbiterio__activo=True)
    if presbiterio_id:
        qs = qs.filter(presbiterio_id=presbiterio_id)
    return qs.exists()


def es_superusuario_org(usuario, presbiterio_id):
    from .models import Usuario_presbiterio
    return usuario.is_authenticated and (usuario.is_superuser or Usuario_presbiterio.objects.filter(
        usuario=usuario, presbiterio_id=presbiterio_id, superusuario=True, activo=True).exists())


def puede(request, clave):
    """¿El usuario en sesión puede usar el módulo? (se calcula una vez por petición)."""
    if not hasattr(request, "_modulos_permitidos"):
        request._modulos_permitidos = modulos_de(request.user, request.session.get("presbiterio_id"))
    return clave in request._modulos_permitidos


def origen(usuario, presbiterio_id, clave):
    """Por qué tiene el usuario ese módulo (para mostrarlo en la ficha de accesos)."""
    from .models import Usuario_presbiterio
    up = Usuario_presbiterio.objects.filter(usuario=usuario, presbiterio_id=presbiterio_id).select_related("perfil").first()
    motivos = []
    if up and up.perfil and clave in up.perfil.modulos:
        motivos.append(f"perfil {up.perfil.nombre}")
    if up and clave in (up.modulos_extra or []):
        motivos.append("módulo extra")
    if clave in modulos_por_cargo(usuario, presbiterio_id):
        motivos.append("cargo en un órgano")
    return motivos


def accesos_cargo(presbiterio_id):
    from .models import AccesoCargo
    return AccesoCargo.objects.filter(presbiterio_id=presbiterio_id).select_related("organo", "cargo")
