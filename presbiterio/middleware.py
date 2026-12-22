"""
Bloquea las direcciones de los módulos a los que el usuario no tiene acceso (presbiterio/accesos.py).
Se agrega en settings.MIDDLEWARE después de AuthenticationMiddleware y MessageMiddleware:
    "presbiterio.middleware.AccesoModulosMiddleware",
"""
from urllib.parse import urlencode

from django.contrib.auth import logout
from django.http import JsonResponse
from django.shortcuts import redirect, render
from django.urls import reverse

from . import accesos

# Páginas que no exigen una sesión con acceso activo (públicas o para salir/recuperar la contraseña)
RUTAS_SIN_CONTROL = {"logout_presbiterio", "login_presbiterio", "recuperar_contrasena", "recuperar_contrasena_enviado",
                     "recuperar_contrasena_confirmar", "recuperar_contrasena_listo", "evento_inscripcion_token",
                     "inscripcion_asamblea_token", "encuesta_responder", "registro_miembro_token"}


def _es_navegacion(request):
    modo = request.headers.get("Sec-Fetch-Mode")
    return modo == "navigate" if modo else request.content_type != "application/json"


class AccesoModulosMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        return self.get_response(request)

    def process_view(self, request, view_func, view_args, view_kwargs):
        match = request.resolver_match
        if not match or not request.user.is_authenticated:
            return None   # sin sesión: la vista se encarga (redirige al inicio de sesión)
        if not getattr(view_func, "__module__", "").startswith("presbiterio."):
            return None
        # Usuario desactivado (en la organización de la sesión, o sin ninguna organización activa): se cierra su sesión
        if match.url_name not in RUTAS_SIN_CONTROL and \
                not accesos.tiene_acceso_activo(request.user, request.session.get("presbiterio_id")):
            logout(request)
            if not _es_navegacion(request):
                return JsonResponse({"status": "error", "message": "Su acceso fue desactivado: vuelva a iniciar sesión."},
                                    status=401)
            return redirect(reverse("login_presbiterio") + "?motivo=inactivo")
        # El superusuario del sistema no pertenece a ninguna organización: antes de usar un módulo elige en cuál trabajar
        if request.user.is_superuser and not request.session.get("presbiterio_id") \
                and match.url_name in accesos.RUTAS_CON_PRESBITERIO:
            if request.method == "GET" and request.headers.get("Sec-Fetch-Mode", "navigate") == "navigate":
                return redirect(reverse("seleccionar_organizacion") + "?" + urlencode({"siguiente": request.get_full_path()}))
            return JsonResponse({"status": "error", "message": "Elija primero la organización en la que va a trabajar."}, status=400)
        clave = accesos.RUTA_A_MODULO.get(match.url_name)
        if not clave or accesos.puede(request, clave):
            return None
        mensaje = f"No tiene acceso al módulo «{accesos.nombre(clave)}». Solicítelo al superusuario de su organización."
        # Navegación normal (enlace o formulario) → página; llamada desde JavaScript (fetch) → JSON
        modo = request.headers.get("Sec-Fetch-Mode")
        navegacion = modo == "navigate" if modo else request.content_type != "application/json"
        if not navegacion:
            return JsonResponse({"status": "error", "message": mensaje}, status=403)
        return render(request, "presbiterio/accesos/sin_acceso.html",
                      {"modulo": accesos.nombre(clave), "mensaje": mensaje}, status=403)
