from django.db import models

# Create your models here.
from django.db import models
from django.contrib.auth.models import User
from django.urls import reverse
from django.core.exceptions import ValidationError
import datetime
import random
import string

import os
import shutil
from django.conf import settings
from django.db import transaction
from django.utils import timezone

# Create your models here.


import uuid

def generar_codigo(modelo):
    """
    Genera un código alfanumérico único de 5 caracteres.
    """


    longitud = (
        modelo._meta
        .get_field("codigo")
        .max_length
    )

    while True:
        codigo = ''.join(random.choices(string.ascii_uppercase + string.digits, k=longitud))
        if not modelo.objects.filter(codigo=codigo).exists():
            return codigo

CARPETAS_PRESBITERIO = ["img", "css"]
SUBCARPETAS_PRESBITERIO = ["reportes", "logos", "banner", "eventos"]


def generar_carpetas_presbiterios(codigo):
    carpetas = CARPETAS_PRESBITERIO
    subcarpetas = SUBCARPETAS_PRESBITERIO

    ruta = os.path.join(settings.MEDIA_ROOT, "presbiterios", codigo )
    os.makedirs(ruta, exist_ok=True )

    for carpeta in carpetas:

        # Crear carpeta padre (img, css)
        ruta_carpeta = os.path.join(ruta, carpeta)
        os.makedirs(ruta_carpeta, exist_ok=True)

        # Crear subcarpetas dentro de cada carpeta
        for subcarpeta in subcarpetas:
            os.makedirs(
                os.path.join(ruta_carpeta, subcarpeta),
                exist_ok=True
            )

    # ==========================================
    # CREAR PLANTILLA DE LA IGLESIA
    # ==========================================

    ruta_templates = os.path.join(settings.BASE_DIR,"base","templates", "plantillas" )

    plantilla_general = os.path.join(ruta_templates, "plantilla_general"  )

    nueva_plantilla = os.path.join( ruta_templates, f"presbiterio_{codigo}" )

    # Solo copiar si no existe

    if not os.path.exists( nueva_plantilla ):
        shutil.copytree(plantilla_general,nueva_plantilla)


class Presbiterio(models.Model):
    TIPO = (
        ("G", "General"),
        ("S", "Sínodo"),
        ("P", "Presbiterio"),
    )

    tipo = models.CharField(
        max_length=1,
        choices=TIPO,
        default="P",
        db_index=True
    )

    organizacion_padre = models.ForeignKey(
        "self",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="dependencias"
    )

    codigo = models.CharField(
        max_length=5,
        unique=True,
        editable=False
    )

    token = models.UUIDField(
        default=uuid.uuid4,
        editable=False,
        unique=True
    )

    nombre = models.CharField(max_length=200)
    descripcion = models.TextField(null=True,
                                   blank=True)
    direccion = models.TextField(null=True, blank=True)
    telefono = models.CharField(max_length=50, null=True, blank=True)
    correo = models.CharField(max_length=100, null=True, blank=True)
    activo = models.BooleanField(default=True)
    creado = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['nombre']
        verbose_name = "Organización"
        verbose_name_plural = "Organizaciones"



    def clean(self):

        if self.tipo == "G" and self.organizacion_padre:
            raise ValidationError(
                "Una organización General no puede tener organización padre."
            )

        if self.tipo == "S":
            if not self.organizacion_padre:
                raise ValidationError(
                    "Un Sínodo debe pertenecer a una organización General."
                )

            if self.organizacion_padre.tipo != "G":
                raise ValidationError(
                    "Un Sínodo solo puede depender de una organización General."
                )

        if self.tipo == "P":
            if not self.organizacion_padre:
                raise ValidationError(
                    "Un Presbiterio debe pertenecer a un Sínodo."
                )

            if self.organizacion_padre.tipo != "S":
                raise ValidationError(
                    "Un Presbiterio solo puede depender de un Sínodo."
                )

    def save(self, *args, **kwargs):
        nuevo = not self.codigo
        if nuevo:
            self.codigo = generar_codigo(Presbiterio)

        self.full_clean()
        super().save(*args, **kwargs)
        # Las carpetas se crean después de guardar: si la validación falla no quedan carpetas huérfanas
        if nuevo:
            generar_carpetas_presbiterios(self.codigo)

    def __str__(self):
        return f"{self.get_tipo_display()} - {self.codigo} - {self.nombre}"
        #return f"{self.codigo} - {self.nombre}"



class Estado_asamblea(models.Model):
    codigo = models.CharField(max_length=2)
    descripcion = models.CharField(max_length=50)

    def __str__(self):
        return self.descripcion
    class Meta:
        ordering = ['codigo']


class Modalidad_asamblea(models.Model):
    codigo = models.CharField(max_length=2)
    descripcion = models.CharField(max_length=50)

    def __str__(self):
        return self.descripcion

class Tipo_asamblea(models.Model):
    """Ordinaria / Extraordinaria (los crea presbiterio.tipos_asamblea si no existen)."""
    codigo = models.CharField(max_length=2)
    descripcion = models.CharField(max_length=50)

    def __str__(self):
        return self.descripcion

    class Meta:
        ordering = ['codigo']
        verbose_name = "Tipo de asamblea"
        verbose_name_plural = "Tipos de asamblea"


class Sesion_asamblea(models.Model):
    codigo = models.CharField(max_length=2)
    descripcion = models.CharField(max_length=50)

    def __str__(self):
        return self.descripcion
    class Meta:
        ordering = ['codigo']

class Asamblea(models.Model):
    id_usuario = models.ForeignKey(User, on_delete=models.CASCADE,
                                 null=False,
                                 blank=True)
    organizacion = models.ForeignKey(
        Presbiterio,
        on_delete=models.CASCADE,
        related_name="asambleas"
    )

    token = models.UUIDField(
        default=uuid.uuid4,
        editable=False,
        unique=True
    )
    numero = models.PositiveIntegerField()
    titulo = models.CharField(max_length=200)
    descripcion = models.TextField(null=True,
                                   blank=True)
    fecha_inicio = models.DateField()
    fecha_fin = models.DateField()
    hora_inicio = models.TimeField()
    hora_fin = models.TimeField()
    habilita_votacion = models.BooleanField(default=False)
    finalizada = models.BooleanField(default=False)


    id_estado = models.ForeignKey(Estado_asamblea, on_delete=models.CASCADE,
                                 null=False,
                                 blank=True)
    id_sesion = models.ForeignKey(Sesion_asamblea, on_delete=models.CASCADE,
                                 null=True,
                                 blank=True)
    id_modalidad = models.ForeignKey(Modalidad_asamblea, on_delete=models.CASCADE,
                                 null=False,
                                 blank=True)
    # Ordinaria / Extraordinaria. Nulo solo en asambleas anteriores a este campo
    id_tipo = models.ForeignKey(Tipo_asamblea, on_delete=models.PROTECT, null=True, blank=True,
                                related_name="asambleas")

    creado = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return self.titulo

    class Meta:
        ordering = ['fecha_inicio']


class Estado_miembro(models.Model):
    codigo = models.CharField(max_length=2)
    descripcion = models.CharField(max_length=50)

    def __str__(self):
        return self.descripcion


class Tipo_miembro(models.Model):
    codigo = models.CharField(max_length=2)
    descripcion = models.CharField(max_length=50)

    def __str__(self):
        return self.descripcion


class Miembro(models.Model):
    id_usuario = models.ForeignKey(User, on_delete=models.CASCADE,
                                 null=False,
                                 blank=True)
    organizacion = models.ForeignKey(
        Presbiterio,
        on_delete=models.CASCADE,
        related_name="miembros"
    )
    identificacion = models.CharField(max_length=10)
    celular = models.CharField(max_length=10)
    nombre = models.CharField(max_length=100)
    apellido = models.CharField(max_length=100)
    observacion = models.TextField(null=True,
                                   blank=True)
    id_estado = models.ForeignKey(Estado_miembro, on_delete=models.CASCADE,
                                 null=False,
                                 blank=True)
    id_tipo = models.ForeignKey(Tipo_miembro, on_delete=models.CASCADE,
                                 null=False,
                                 blank=True)
    presenta_informe = models.BooleanField(default=False)   # presenta informe a la asamblea (además de los ministros)
    creado = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return self.nombre_completo

    @property
    def nombre_completo(self):
        return f"{self.nombre} {self.apellido}".strip()

    class Meta:
        ordering = ['id_tipo']


class Estado_asistente(models.Model):
    codigo = models.CharField(max_length=2)
    descripcion = models.CharField(max_length=50)

    def __str__(self):
        return self.descripcion



class Tipo_asistente(models.Model):
    codigo = models.CharField(max_length=2)
    descripcion = models.CharField(max_length=50)

    def __str__(self):
        return self.descripcion



class Asistente(models.Model):
    id_miembro = models.ForeignKey(Miembro, on_delete=models.CASCADE,
                                 null=True,
                                 blank=True)
    observacion = models.TextField(null=True,
                                   blank=True)
    id_asamblea = models.ForeignKey(Asamblea, on_delete=models.CASCADE,
                                 null=True,
                                 blank=True)
    id_estado = models.ForeignKey(Estado_asistente, on_delete=models.CASCADE,
                                 null=False,
                                 blank=True)
    id_tipo = models.ForeignKey(Tipo_asistente, on_delete=models.CASCADE,
                                 null=False,
                                 blank=True)
    def __str__(self):
        return str(self.id_miembro) if self.id_miembro else "Sin Miembro"






class Tipo_organo(models.Model):
    organizacion = models.ForeignKey(
        Presbiterio,
        on_delete=models.CASCADE,
        related_name="tipos_organo"
    )
    codigo = models.CharField(max_length=2)
    descripcion = models.CharField(max_length=50)
    def __str__(self):
        return self.descripcion


class Tipo_presenta_mocion(models.Model):
    codigo = models.CharField(max_length=2)
    descripcion = models.CharField(max_length=50)

    def __str__(self):
        return self.descripcion


class Estado_mocion(models.Model):
    codigo = models.CharField(max_length=2)
    descripcion = models.CharField(max_length=50)

    def __str__(self):
        return self.descripcion
    class Meta:
        ordering = ['codigo']

class Clase_mocion(models.Model):
    """Principal, Auxiliares, Privilegiadas, Contingentes, Para reconsiderar asuntos."""
    codigo = models.CharField(max_length=2)
    descripcion = models.CharField(max_length=50)
    proposito = models.TextField(blank=True, default="")
    orden = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["orden", "descripcion"]
        verbose_name = "Clase de moción"
        verbose_name_plural = "Clases de moción"

    def __str__(self):
        return self.descripcion


class Tipo_mocion(models.Model):
    # Valores para debatible / enmendable / reconsiderable
    SI, NO, CONDICIONAL = "S", "N", "C"
    OPCIONES = (
        (SI, "Sí"),
        (NO, "No"),
        (CONDICIONAL, "Con condiciones"),   # el detalle está en 'caracteristicas'
    )
    # Regla de votación
    MAYORIA_SENCILLA = "MS"
    MAYORIA_PRESENTES = "MP"
    DOS_TERCIOS = "DT"
    DOS_TERCIOS_PRESENTES = "DP"
    DECIDE_MODERADOR = "MO"
    SIN_VOTACION = "NV"
    VOTACIONES = (
        (MAYORIA_SENCILLA, "Mayoría sencilla"),
        (MAYORIA_PRESENTES, "Mayoría de los presentes"),
        (DOS_TERCIOS, "Dos terceras partes"),
        (DOS_TERCIOS_PRESENTES, "Dos terceras partes de los presentes"),
        (DECIDE_MODERADOR, "Decide el moderador"),
        (SIN_VOTACION, "No se vota"),
    )
    UMBRALES = {MAYORIA_SENCILLA: 50, MAYORIA_PRESENTES: 50,
                DOS_TERCIOS: 200 / 3, DOS_TERCIOS_PRESENTES: 200 / 3}

    codigo = models.CharField(max_length=2)
    descripcion = models.CharField(max_length=50)
    umbral_aprobacion = models.FloatField(null=True)   # se calcula a partir de 'votacion'

    clase = models.ForeignKey(Clase_mocion, on_delete=models.PROTECT, null=True, blank=True, related_name="tipos")
    referencia = models.CharField(max_length=20, blank=True, default="")   # p. ej. "8.31"
    requiere_secundar = models.BooleanField(default=True)
    votacion = models.CharField(max_length=2, choices=VOTACIONES, default=MAYORIA_SENCILLA)
    detalle_votacion = models.CharField(max_length=200, blank=True, default="")
    debatible = models.CharField(max_length=1, choices=OPCIONES, blank=True, default="")
    enmendable = models.CharField(max_length=1, choices=OPCIONES, blank=True, default="")
    reconsiderable = models.CharField(max_length=1, choices=OPCIONES, blank=True, default="")
    caracteristicas = models.TextField(blank=True, default="")   # "Otras características" del cuadro
    orden = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["clase__orden", "orden", "descripcion"]

    def __str__(self):
        return self.descripcion

    @property
    def se_vota(self):
        return self.votacion not in (self.DECIDE_MODERADOR, self.SIN_VOTACION)

    @property
    def sobre_presentes(self):
        """La mayoría se cuenta sobre los presentes y no sobre los votos emitidos."""
        return self.votacion in (self.MAYORIA_PRESENTES, self.DOS_TERCIOS_PRESENTES)

    def save(self, *args, **kwargs):
        # El umbral de aprobación queda coherente con la regla de votación
        self.umbral_aprobacion = self.UMBRALES.get(self.votacion)
        super().save(*args, **kwargs)


class Cargo_organo(models.Model):
    codigo = models.CharField(max_length=2)
    descripcion = models.CharField(max_length=50)


    def __str__(self):
        return self.descripcion


class Estado_organo(models.Model):
    codigo = models.CharField(max_length=2)
    descripcion = models.CharField(max_length=50)

    def __str__(self):
        return self.descripcion
    class Meta:
        ordering = ['codigo']

class Organo(models.Model):
    organizacion = models.ForeignKey(
        Presbiterio,
        on_delete=models.CASCADE,
        related_name="organos"
    )
    codigo = models.CharField(max_length=2)
    descripcion = models.CharField(max_length=50)
    funcion = models.TextField(null=True,
                                   blank=True)
    id_tipo = models.ForeignKey(Tipo_organo, on_delete=models.CASCADE,
                                 null=False,
                                 blank=True)
    id_estado = models.ForeignKey(Estado_organo, on_delete=models.CASCADE,
                                null=True,
                                blank=True)
    presenta_mocion = models.BooleanField(default=False)
    elegible_asamblea = models.BooleanField(default=False)     # es de postulación (lo usa el flujo de postulaciones)
    eleccion_por_cargo = models.BooleanField(default=False)    # los miembros se eligen para un cargo específico
    cantidad_miembros = models.PositiveIntegerField(null=True)
    cantidad_ministro= models.PositiveIntegerField(null=True)
    cantidad_ancianos = models.PositiveIntegerField(null=True, blank=True)
    estado_postulacion= models.PositiveIntegerField(null=True, default=0)
    creado = models.DateTimeField(auto_now_add=True,null=True)

    def __str__(self):
        return self.descripcion

    @property
    def es_de_postulacion(self):
        return self.elegible_asamblea

    @property
    def sin_distingo_tipo(self):
        """Cantidad de ministros = 0 o cantidad de ancianos = 0: los miembros se registran sin distinguir
        su tipo (no hay cupos ni requisitos de ministros o ancianos)."""
        return self.cantidad_ministro == 0 or self.cantidad_ancianos == 0



class OrganoCargo(models.Model):
    """Cuántos miembros del órgano deben tener un cargo (p. ej. 1 Presidente, 1 Secretario, 3 Vocales)."""
    organo = models.ForeignKey(Organo, on_delete=models.CASCADE, related_name="cargos_requeridos")
    cargo = models.ForeignKey(Cargo_organo, on_delete=models.PROTECT, related_name="+")
    cantidad = models.PositiveIntegerField()

    class Meta:
        ordering = ["organo", "cargo__descripcion"]
        verbose_name = "Cargo requerido en el órgano"
        verbose_name_plural = "Cargos requeridos en el órgano"
        constraints = [models.UniqueConstraint(fields=["organo", "cargo"], name="cargo_unico_por_organo")]

    def __str__(self):
        return f"{self.organo}: {self.cantidad} {self.cargo}"


class Estado_miembro_organo(models.Model):
    codigo = models.CharField(max_length=2)
    descripcion = models.CharField(max_length=50)

    def __str__(self):
        return self.descripcion
    class Meta:
        ordering = ['codigo']



class Miembro_organo(models.Model):
    id_miembro = models.ForeignKey(Miembro, on_delete=models.CASCADE,
                                 null=True,
                                 blank=True)
    id_organo = models.ForeignKey(Organo, on_delete=models.CASCADE,
                                 null=False,
                                 blank=True)
    observacion = models.TextField(null=True,
                                   blank=True)
    id_cargo = models.ForeignKey(Cargo_organo, on_delete=models.CASCADE,
                                 null=True,
                                 blank=True)
    id_estado = models.ForeignKey(Estado_miembro_organo, on_delete=models.CASCADE,
                                 null=True,
                                 blank=True)
    fecha_inicio = models.DateField()  # Inicio del período
    fecha_fin = models.DateField(null=True, blank=True)
    creado = models.DateTimeField(auto_now_add=True)
    def __str__(self):
        return self.id_miembro.nombre if self.id_miembro else "Sin Miembro"






class Mocion(models.Model):
    id_asamblea = models.ForeignKey(Asamblea, on_delete=models.CASCADE,
                                 null=False,
                                 blank=True)
    titulo = models.CharField(max_length=200)
    mocion = models.TextField(null=True,
                                   blank=True)
    encurso = models.BooleanField(default=False)
    resultado = models.TextField(null=True,
                                   blank=True)
    observacion = models.TextField(null=True,
                                   blank=True)
    id_organo_presenta = models.ForeignKey(Organo, on_delete=models.CASCADE,
                                 null=True)
    id_asistente_presenta = models.ForeignKey(Asistente, on_delete=models.CASCADE,
                                 null=True, blank=True)
    id_tipo_presenta = models.ForeignKey(Tipo_presenta_mocion, on_delete=models.CASCADE,
                                 null=False)
    id_estado = models.ForeignKey(Estado_mocion, on_delete=models.CASCADE,
                                 null=False)
    id_tipo = models.ForeignKey(Tipo_mocion, on_delete=models.CASCADE,
                                 null=False)
    afavor = models.PositiveIntegerField(null=True)
    encontra = models.PositiveIntegerField(null=True)
    enblanco = models.PositiveIntegerField(null=True)
    creado = models.DateTimeField(auto_now_add=True)

    # ---- Tratamiento de mociones (tablero de mociones) ----
    # 'activa' es la moción en tratamiento. Se mantiene sincronizada con 'encurso',
    # que es el campo que usa la votación de mociones.
    activa = models.BooleanField(default=False)
    votada = models.BooleanField(default=False)
    mocion_padre = models.ForeignKey("self", on_delete=models.CASCADE, null=True, blank=True,
                                     related_name="derivadas")
    id_asistente_secunda = models.ForeignKey(Asistente, on_delete=models.SET_NULL, null=True, blank=True,
                                             related_name="mociones_secundadas")
    sesion = models.ForeignKey("Sesion", on_delete=models.SET_NULL, null=True, blank=True,
                               related_name="mociones")
    registrada_por = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")

    def __str__(self):
        return self.titulo

    @property
    def es_principal(self):
        return self.mocion_padre_id is None

    class Meta:
        ordering = ['id']
        constraints = [
            # Solo una moción activa (principal o derivada) por asamblea
            models.UniqueConstraint(fields=["id_asamblea"], condition=models.Q(activa=True),
                                    name="una_mocion_activa_por_asamblea"),
        ]


class Opcion_votacion_mocion(models.Model):
    codigo = models.CharField(max_length=2)
    descripcion = models.CharField(max_length=50)
    def __str__(self):
        return self.descripcion

class Votacion_mocion(models.Model):
    id_asamblea = models.ForeignKey(Asamblea, on_delete=models.CASCADE,
                                 null=False,
                                 blank=True)
    id_mocion = models.ForeignKey(Mocion, on_delete=models.CASCADE,
                                 null=True, blank=True)
    id_asistente = models.ForeignKey(Asistente, on_delete=models.CASCADE,
                                 null=False, blank=True)
    id_opcion = models.ForeignKey(Opcion_votacion_mocion, on_delete=models.CASCADE,
                                 null=False)
    creado = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.id_mocion.titulo} - {self.id_opcion.descripcion} - {self.id_asistente.id_miembro.nombre}"

    class Meta:
        ordering = ['id']

#-----------------------------------------------------------------
#                       Actas
#----------------------------------------------------------------

class Acta(models.Model):
    """Acta de una reunión de un órgano. El número es consecutivo por órgano y lo asigna el sistema."""
    ORDINARIA, EXTRAORDINARIA = "O", "E"
    TIPOS_REUNION = ((ORDINARIA, "Ordinaria"), (EXTRAORDINARIA, "Extraordinaria"))
    PRESENCIAL, VIRTUAL, MIXTA = "P", "V", "M"
    MODALIDADES = ((PRESENCIAL, "Presencial"), (VIRTUAL, "Virtual"), (MIXTA, "Mixta"))

    numero = models.PositiveIntegerField()
    fecha = models.DateField()
    titulo = models.CharField(max_length=200)
    asunto = models.TextField(null=True, blank=True)          # descripción / temas tratados
    conclusiones = models.TextField(null=True, blank=True)    # decisiones y conclusiones
    confirmada = models.BooleanField(default=False)
    tipo_reunion = models.CharField(max_length=1, choices=TIPOS_REUNION, default=ORDINARIA)
    modalidad = models.CharField(max_length=1, choices=MODALIDADES, default=PRESENCIAL)
    hora_inicio = models.TimeField(null=True, blank=True)
    hora_fin = models.TimeField(null=True, blank=True)
    lugar = models.CharField(max_length=200, blank=True, default="")
    asistentes = models.PositiveSmallIntegerField(null=True, blank=True)   # cantidad de asistentes
    id_organo = models.ForeignKey('Organo', on_delete=models.CASCADE)
    id_miembro = models.ForeignKey('Miembro', on_delete=models.CASCADE)    # quien registró el acta
    creado = models.DateTimeField(auto_now_add=True, null=True)
    actualizado = models.DateTimeField(auto_now=True, null=True)

    class Meta:
        ordering = ["-numero"]
        constraints = [models.UniqueConstraint(fields=["id_organo", "numero"], name="numero_acta_unico_por_organo")]

    def __str__(self):
        return f"Acta {self.numero}: {self.titulo}"

    def get_absolute_url(self):
        return reverse('acta_detail', kwargs={'pk': self.pk})


def acta_upload_path(instance, filename):
    """
    actas/presbiterio_<id>/<organo>/acta_<numero>/acta_<numero>_<fecha>_<nombre>.<ext>
    actas/presbiterio_<id>/<organo>/acta_<numero>/soportes/<nombre>.<ext>
    """
    import os
    from django.utils.text import slugify
    acta = instance.id_acta
    o = acta.id_organo
    base, ext = os.path.splitext(filename)
    nombre = slugify(base)[:60] or "archivo"
    carpeta = f"actas/presbiterio_{o.organizacion_id}/{slugify(o.codigo or '') or 'organo'}-{o.id}/acta_{acta.numero}"
    if instance.principal:
        return f"{carpeta}/acta_{acta.numero}_{acta.fecha:%Y-%m-%d}_{nombre}{ext.lower()}"
    return f"{carpeta}/soportes/{nombre}{ext.lower()}"


class ArchivoActa(models.Model):
    """Archivo del acta (principal, uno por acta) o archivo de soporte (varios)."""
    id_organo = models.ForeignKey(Organo, null=True, on_delete=models.CASCADE)
    id_acta = models.ForeignKey(Acta, on_delete=models.CASCADE, related_name='archivos')
    archivo = models.FileField(upload_to=acta_upload_path, max_length=255)
    principal = models.BooleanField(default=False)  # Indica si es el archivo del acta
    nombre_original = models.CharField(max_length=255, blank=True, default="")
    descripcion = models.CharField(max_length=200, blank=True, default="")
    tamano = models.PositiveIntegerField(default=0)
    subido_por = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    creado = models.DateTimeField(auto_now_add=True, null=True)

    class Meta:
        ordering = ["-principal", "creado", "id"]
        constraints = [models.UniqueConstraint(fields=["id_acta"], condition=models.Q(principal=True), name="un_archivo_principal_por_acta")]

    def __str__(self):
        return f"Archivo de Acta {self.id_acta.numero} ({'Principal' if self.principal else 'Soporte'})"


#==================================
#                           Postulaciones
#==================================

class Postulado(models.Model):
    id_asamblea = models.ForeignKey(Asamblea, on_delete=models.CASCADE)
    id_organo = models.ForeignKey(Organo, on_delete=models.CASCADE, related_name='postulados')
    id_miembro = models.ForeignKey(Miembro, on_delete=models.CASCADE)
    id_cargo = models.ForeignKey(Cargo_organo, on_delete=models.CASCADE)
    total_votos = models.PositiveIntegerField(null=True,default=0)
    elegido = models.BooleanField(null=True,default=False)  # Indica si es el archivo principal
    creado = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.id_miembro.nombre} - {self.id_cargo.descripcion}"



@property
def elegible(self):
    current_year = datetime.date.today().year
    # Si la fecha_fin existe y su año es el actual, o si el estado tiene código "Retiro"
    if self.fecha_fin and self.fecha_fin.year == current_year:
        return True
    if self.id_estado and self.id_estado.codigo == "Retiro":
        return True
    return False

#==================================
#                           Registrar viotación de postulacion
#==================================

class VotacionPostulado(models.Model):
    id_asamblea = models.ForeignKey(Asamblea, null=True,on_delete=models.CASCADE)
    id_postulado = models.ForeignKey('Postulado', on_delete=models.CASCADE)
    id_usuario = models.ForeignKey(User, on_delete=models.CASCADE)
    fecha_voto = models.DateTimeField(auto_now_add=True)
    # Campo opcional para almacenar la cantidad final de votos de ese postulado
    conteo_final = models.PositiveIntegerField(null=True, blank=True)
    def __str__(self):
        return f"Voto: {self.id_postulado} - {self.id_usuario}"


#==================================
#                        REPORTE ESTADISTICAS
#==================================


def ruta_imagen_banner_presbiterio(instance, filename):

    extension = filename.split(".")[-1]


    return (
        f"presbiterios/"
        f"{instance.presbiterio.codigo}/"
        f"img/banner/"
        f"general_imagen_banner.{extension}"
    )


def ruta_logo_presbiterio(instance, filename):
    """presbiterios/<codigo>/img/logos/logo.<ext> (carpeta que se crea con la organización)."""
    extension = filename.rsplit(".", 1)[-1].lower()
    return f"presbiterios/{instance.presbiterio.codigo}/img/logos/logo.{extension}"


class ConfiPresbiterio(models.Model):
    """Configuración del presbiterio: un único registro por presbiterio."""
    VOTO_UNICO, VOTO_APROBACION, VOTO_LIMITADO = "U", "A", "L"
    TIPOS_VOTACION_POSTULACION = (
        (VOTO_UNICO, "Voto único"),
        (VOTO_APROBACION, "Voto por aprobación"),
        (VOTO_LIMITADO, "Voto limitado"),
    )
    DESCRIPCION_TIPOS_VOTACION = {
        VOTO_UNICO: "El elector dispone de un solo voto para elegir entre las opciones disponibles.",
        VOTO_APROBACION: "El votante puede marcar a todos los candidatos que considere aceptables, sin límite "
                         "de cantidad, y gana quien tenga mayor aprobación general.",
        VOTO_LIMITADO: "El votante puede elegir a varios candidatos, pero el número de votos que tiene es "
                       "menor al total de puestos que se van a elegir.",
    }

    presbiterio = models.ForeignKey("Presbiterio", on_delete=models.CASCADE)
    fecha_reporte = models.DateField()  # fecha límite
    cantidad_anios = models.IntegerField(default=3)  # 👈 este campo
    periodo_miembros_organo = models.PositiveSmallIntegerField(default=3)   # años de un período en un órgano
    tipo_votacion_postulacion = models.CharField(max_length=1, choices=TIPOS_VOTACION_POSTULACION, default=VOTO_UNICO)
    voto_limitado = models.PositiveSmallIntegerField(default=2)             # votos por elector en voto limitado


    imagen_banner_presbiterio = models.ImageField(
        upload_to=ruta_imagen_banner_presbiterio,
        null=True,
        blank=True
    )

    # Altura del banner en el encabezado (px en pantallas grandes; en celular se reduce)
    ALTURAS_BANNER = ((0, "Oculto"), (80, "Muy bajo (80 px)"), (125, "Mediano (125 px)"), (180, "Alto (180 px)"),
                      (250, "Completo (250 px)"))
    ALTURA_BANNER_PREDETERMINADA = 125
    altura_banner = models.PositiveSmallIntegerField(choices=ALTURAS_BANNER, default=ALTURA_BANNER_PREDETERMINADA)
    # Cantidad de registros por página en los listados de la organización
    REGISTROS_POR_PAGINA = ((10, "10"), (20, "20"), (25, "25"), (50, "50"), (100, "100"))
    REGISTROS_POR_PAGINA_PREDETERMINADO = 25
    registros_por_pagina = models.PositiveSmallIntegerField(choices=REGISTROS_POR_PAGINA,
                                                            default=REGISTROS_POR_PAGINA_PREDETERMINADO)
    # Mensajes: nombre con el que llegan los correos, correo al que se responde e indicativo para WhatsApp
    remitente_nombre = models.CharField(max_length=100, blank=True, default="")
    correo_respuesta = models.EmailField(blank=True, default="")
    indicativo_whatsapp = models.CharField(max_length=4, default="57")
    # Aviso automático al inscribirse a un evento o a una asamblea (textos vacíos: los predeterminados de mensajes.py)
    aviso_inscripcion_correo = models.BooleanField(default=True)
    aviso_inscripcion_whatsapp = models.BooleanField(default=True)
    aviso_evento_asunto = models.CharField(max_length=200, blank=True, default="")
    aviso_evento_texto = models.TextField(blank=True, default="")
    aviso_asamblea_asunto = models.CharField(max_length=200, blank=True, default="")
    aviso_asamblea_texto = models.TextField(blank=True, default="")
    # Notificaciones: días antes en que se recuerda una actividad del calendario, un evento o una asamblea
    dias_recordatorio = models.CharField("Días de anticipación para los recordatorios", max_length=40, blank=True,
                                         default="3,1")
    # Logo de la organización junto a su nombre en la barra del menú (sin logo: solo el nombre)
    logo_presbiterio = models.ImageField(upload_to=ruta_logo_presbiterio, null=True, blank=True)




    class Meta:
        ordering = ["presbiterio"]
        verbose_name = "Configuración del presbiterio"
        verbose_name_plural = "Configuraciones de presbiterio"
        constraints = [
            models.UniqueConstraint(fields=["presbiterio"], name="una_configuracion_por_presbiterio"),
        ]

    def __str__(self):
        return f"Configuración de {self.presbiterio}"


class ReporteAnualIglesia(models.Model):

    iglesia = models.ForeignKey("base.Iglesia", on_delete=models.CASCADE)
    anio = models.IntegerField()

    miembros_inicio = models.IntegerField(default=0)
    miembros_ganados = models.IntegerField(default=0)
    miembros_perdidos = models.IntegerField(default=0)
    miembros_final = models.IntegerField(default=0)
    miembros_activos = models.IntegerField(default=0)

    promedio_escuela = models.IntegerField(default=0)

    diezmos_ofrendas = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    aportes_presbiterio = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    otros_gastos = models.DecimalField(max_digits=12, decimal_places=2, default=0)

    creado = models.DateTimeField(auto_now_add=True)
    actualizado = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"{self.iglesia} - {self.anio}"
    class Meta:
        unique_together = ("iglesia", "anio")


class Usuario_presbiterio(models.Model):
    presbiterio = models.ForeignKey(Presbiterio, on_delete=models.CASCADE,
                                 null=False,
                                 blank=True)
    usuario = models.ForeignKey(User, on_delete=models.CASCADE,
                                 null=False,
                                 blank=True)
    correo = models.CharField(null=True, max_length=100)
    superusuario = models.BooleanField(default=False)
    creado = models.DateTimeField(auto_now_add=True)
    activo = models.BooleanField(default=True)
    # Accesos (presbiterio/accesos.py): módulos del perfil + módulos extra de este usuario
    perfil = models.ForeignKey("PerfilUsuario", on_delete=models.SET_NULL, null=True, blank=True, related_name="usuarios")
    modulos_extra = models.JSONField(default=list, blank=True)
    class Meta:
        unique_together = ('usuario', 'presbiterio')  # Evita duplicados

    def save(self, *args, **kwargs):
        """
        Una organización tiene como máximo UN superusuario (y debe estar activo).
        - Un usuario inactivo no puede ser superusuario: al desactivarlo pierde el rol.
        - Al nombrar un superusuario, los demás de la organización dejan de serlo, en la misma transacción
          y con las filas bloqueadas (dos asignaciones simultáneas no pueden dejar dos superusuarios).
        - La restricción 'un_superusuario_por_organizacion' de la base de datos lo garantiza aun si alguien
          usa .update() o escribe directamente en la tabla.
        """
        if not self.activo:
            self.superusuario = False
        with transaction.atomic():
            if self.superusuario:
                otros = Usuario_presbiterio.objects.select_for_update().filter(
                    presbiterio_id=self.presbiterio_id, superusuario=True)
                if self.pk:
                    otros = otros.exclude(pk=self.pk)
                ids = list(otros.values_list("pk", flat=True))   # bloquea las filas
                if ids:
                    Usuario_presbiterio.objects.filter(pk__in=ids).update(superusuario=False)
            super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.presbiterio.nombre} - {self.usuario.username}" if self.usuario else "Sin Usuario"

    class Meta:
        ordering = ['presbiterio']
        constraints = [
            # En ningún momento puede haber más de un superusuario por organización
            models.UniqueConstraint(fields=["presbiterio"], condition=models.Q(superusuario=True),
                                    name="un_superusuario_por_organizacion"),
        ]

    @property
    def tiempo_inactividad(self):

        ultimo_login = self.usuario.last_login

        if not ultimo_login:
            return "Nunca ha ingresado"

        diferencia = timezone.now() - ultimo_login

        dias = diferencia.days

        if dias >= 730:

            anos = dias // 365

            return f"{anos} año(s)"

        elif dias >= 30:

            meses = dias // 30

            return f"{meses} mes(es)"

        else:

            return f"{dias} día(s)"


    @property
    def puede_eliminar(self):

        ultimo_login = self.usuario.last_login

        if not ultimo_login:
            return True

        diferencia = timezone.now() - ultimo_login

        return diferencia.days >= 730



#==================================
#           SESIONES DE ASAMBLEA (configuración y ejecución)
#==================================
# Nota: el catálogo "Sesion_asamblea" (campo Asamblea.id_sesion) se mantiene
# y representa la ACTIVIDAD en curso dentro de una sesión (moción, votación...).
# El modelo "Sesion" representa cada sesión configurada para una asamblea.

from django.db import transaction
from django.db.models import Q
from django.utils import timezone


class Sesion(models.Model):
    PROGRAMADA = "PR"
    EN_CURSO = "EC"
    PAUSADA = "PA"
    CERRADA = "CE"
    ESTADOS = (
        (PROGRAMADA, "Programada"),
        (EN_CURSO, "En curso"),
        (PAUSADA, "Pausada"),
        (CERRADA, "Cerrada"),
    )
    ESTADOS_ACTIVOS = (EN_CURSO, PAUSADA)

    asamblea = models.ForeignKey(Asamblea, on_delete=models.CASCADE, related_name="sesiones")

    # ---- Configuración (primer momento) ----
    numero = models.PositiveIntegerField(editable=False)  # se asigna automáticamente (1, 2, 3...)
    nombre = models.CharField(max_length=200)
    descripcion = models.TextField(null=True, blank=True)
    fecha_programada = models.DateField(null=True, blank=True)
    hora_programada_inicio = models.TimeField(null=True, blank=True)
    hora_programada_fin = models.TimeField(null=True, blank=True)

    # ---- Ejecución (segundo momento, desde el tablero) ----
    estado = models.CharField(max_length=2, choices=ESTADOS, default=PROGRAMADA, db_index=True)
    hora_inicio = models.DateTimeField(null=True, blank=True)
    hora_cierre = models.DateTimeField(null=True, blank=True)
    iniciada_por = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    cerrada_por = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")

    creado = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["asamblea", "numero"]
        verbose_name = "Sesión"
        verbose_name_plural = "Sesiones"
        constraints = [
            models.UniqueConstraint(fields=["asamblea", "numero"], name="sesion_numero_unico_por_asamblea"),
            # Solo puede haber una sesión en curso o pausada por asamblea
            models.UniqueConstraint(
                fields=["asamblea"],
                condition=Q(estado__in=["EC", "PA"]),
                name="una_sesion_activa_por_asamblea",
            ),
        ]

    def __str__(self):
        return f"Sesión {self.numero}: {self.nombre}"

    # ---------- Numeración automática por asamblea ----------
    def save(self, *args, **kwargs):
        if self._state.adding and not self.numero:
            with transaction.atomic():
                # Bloquea la asamblea para que dos altas simultáneas no tomen el mismo número
                Asamblea.objects.select_for_update().filter(pk=self.asamblea_id).first()
                ultimo = Sesion.objects.filter(asamblea_id=self.asamblea_id).aggregate(
                    m=models.Max("numero"))["m"] or 0
                self.numero = ultimo + 1
                return super().save(*args, **kwargs)
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        """Al eliminar, las sesiones siguientes corren su número para no dejar huecos."""
        with transaction.atomic():
            asamblea_id, numero = self.asamblea_id, self.numero
            resultado = super().delete(*args, **kwargs)
            # Una por una y en orden ascendente para no chocar con el UniqueConstraint
            for s in Sesion.objects.filter(asamblea_id=asamblea_id, numero__gt=numero).order_by("numero"):
                Sesion.objects.filter(pk=s.pk).update(numero=s.numero - 1)
            return resultado

    # ---------- Consultas de tiempo ----------
    @property
    def es_activa(self):
        return self.estado in self.ESTADOS_ACTIVOS

    @property
    def pausa_abierta(self):
        return self.pausas.filter(fin__isnull=True).first()

    def tiempo_pausado(self, hasta=None):
        """Total de tiempo en pausa (incluye la pausa abierta hasta 'hasta')."""
        hasta = hasta or self.hora_cierre or timezone.now()
        total = datetime.timedelta()
        for p in self.pausas.all():
            total += (p.fin or hasta) - p.inicio
        return total

    def duracion_total(self):
        if not self.hora_inicio:
            return datetime.timedelta()
        return (self.hora_cierre or timezone.now()) - self.hora_inicio

    def duracion_efectiva(self):
        return self.duracion_total() - self.tiempo_pausado()

    # ---------- Transiciones de estado ----------
    def _validar_estado(self, permitidos, accion):
        if self.estado not in permitidos:
            raise ValidationError(
                f"No se puede {accion} una sesión que está '{self.get_estado_display()}'."
            )

    def iniciar(self, usuario):
        self._validar_estado([self.PROGRAMADA], "iniciar")
        if self.asamblea.finalizada:
            raise ValidationError("La asamblea está finalizada.")
        otra = Sesion.objects.filter(
            asamblea=self.asamblea, estado__in=self.ESTADOS_ACTIVOS
        ).exclude(pk=self.pk).first()
        if otra:
            raise ValidationError(f"Ya hay una sesión activa: {otra}. Ciérrela antes de iniciar otra.")
        self.estado = self.EN_CURSO
        self.hora_inicio = timezone.now()
        self.iniciada_por = usuario
        self.save()

    def pausar(self, usuario, motivo=""):
        self._validar_estado([self.EN_CURSO], "pausar")
        PausaSesion.objects.create(
            sesion=self, inicio=timezone.now(), motivo=motivo or "", registrada_por=usuario
        )
        self.estado = self.PAUSADA
        self.save()
        self._deshabilitar_votacion()

    def reanudar(self, usuario):
        self._validar_estado([self.PAUSADA], "reanudar")
        pausa = self.pausa_abierta
        if pausa:
            pausa.fin = timezone.now()
            pausa.reanudada_por = usuario
            pausa.save()
        self.estado = self.EN_CURSO
        self.save()

    def cerrar(self, usuario):
        self._validar_estado(self.ESTADOS_ACTIVOS, "cerrar")
        ahora = timezone.now()
        pausa = self.pausa_abierta
        if pausa:  # cerrar estando en pausa: la pausa termina con el cierre
            pausa.fin = ahora
            pausa.reanudada_por = usuario
            pausa.save()
        self.actividades.filter(fin__isnull=True).update(fin=ahora)  # termina la actividad en curso
        self.estado = self.CERRADA
        self.hora_cierre = ahora
        self.cerrada_por = usuario
        self.save()
        # La próxima sesión empieza sin actividad seleccionada y sin votación
        self._deshabilitar_votacion()
        Asamblea.objects.filter(pk=self.asamblea_id).update(id_sesion=None)

    def _deshabilitar_votacion(self):
        # Al pausar o cerrar, nadie debe poder seguir votando: se cancela la votación abierta
        Asamblea.objects.filter(pk=self.asamblea_id).update(habilita_votacion=False)
        ProcesoVotacion.de_asamblea(self.asamblea_id).filter(abierta=True).update(
            abierta=False, cancelada=True, cierre=timezone.now())

    # ---------- Actividades realizadas en la sesión ----------
    @property
    def actividad_en_curso(self):
        return self.actividades.filter(fin__isnull=True).select_related("actividad").first()

    # ---------- Quórum ----------
    @property
    def ultima_verificacion_quorum(self):
        return self.verificaciones_quorum.order_by("-fecha", "-id").first()

    @property
    def quorum_aprobado(self):
        v = self.ultima_verificacion_quorum
        return bool(v and v.aprobado)

    def registrar_actividad(self, actividad, usuario):
        """Termina la actividad en curso (si hay) y registra la nueva en esta sesión."""
        self._validar_estado([self.EN_CURSO], "cambiar la actividad de")
        if not self.quorum_aprobado:
            raise ValidationError("Primero verifique el quórum de la sesión: las demás actividades "
                                  "solo se habilitan cuando el quórum se cumple.")
        if (ProcesoVotacion.de_asamblea(self.asamblea_id).filter(abierta=True).exists()
                or ProcesoVotacionPostulacion.objects.filter(eleccion__asamblea_id=self.asamblea_id, abierta=True).exists()):
            raise ValidationError("Hay una votación en curso: regístrela o deshabilítela antes de cambiar de actividad.")
        actual = self.actividad_en_curso
        if actual and actual.actividad_id == actividad.id:
            raise ValidationError(f"'{actividad}' ya es la actividad en curso.")
        ahora = timezone.now()
        if actual:
            actual.fin = ahora
            actual.save(update_fields=["fin"])
        registro = ActividadSesion.objects.create(
            sesion=self, actividad=actividad, inicio=ahora, registrada_por=usuario
        )
        Asamblea.objects.filter(pk=self.asamblea_id).update(id_sesion=actividad)
        return registro


class PausaSesion(models.Model):
    sesion = models.ForeignKey(Sesion, on_delete=models.CASCADE, related_name="pausas")
    inicio = models.DateTimeField()
    fin = models.DateTimeField(null=True, blank=True)
    motivo = models.CharField(max_length=200, blank=True)
    registrada_por = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    reanudada_por = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")

    class Meta:
        ordering = ["inicio"]
        verbose_name = "Pausa de sesión"
        verbose_name_plural = "Pausas de sesión"
        constraints = [
            models.UniqueConstraint(
                fields=["sesion"], condition=Q(fin__isnull=True), name="una_pausa_abierta_por_sesion"
            ),
        ]

    @property
    def duracion(self):
        return (self.fin or timezone.now()) - self.inicio

    def __str__(self):
        return f"Pausa {self.sesion} desde {self.inicio:%H:%M}"


class ActividadSesion(models.Model):
    """Actividades (catálogo Sesion_asamblea) realizadas durante una sesión."""
    sesion = models.ForeignKey(Sesion, on_delete=models.CASCADE, related_name="actividades")
    actividad = models.ForeignKey(Sesion_asamblea, on_delete=models.PROTECT, related_name="registros")
    inicio = models.DateTimeField()
    fin = models.DateTimeField(null=True, blank=True)
    registrada_por = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")

    class Meta:
        ordering = ["inicio"]
        verbose_name = "Actividad de sesión"
        verbose_name_plural = "Actividades de sesión"
        constraints = [
            models.UniqueConstraint(
                fields=["sesion"], condition=Q(fin__isnull=True), name="una_actividad_abierta_por_sesion"
            ),
        ]

    @property
    def duracion(self):
        return (self.fin or timezone.now()) - self.inicio

    def __str__(self):
        return f"{self.sesion} - {self.actividad} ({self.inicio:%H:%M})"


class VerificacionQuorum(models.Model):
    """Cada verificación de quórum de una sesión. La más reciente es la vigente."""
    sesion = models.ForeignKey(Sesion, on_delete=models.CASCADE, related_name="verificaciones_quorum")
    fecha = models.DateTimeField()
    asistentes = models.ManyToManyField(Asistente, related_name="verificaciones_quorum", blank=True)
    presentes = models.PositiveIntegerField()
    total_activos = models.PositiveIntegerField()   # asistentes activos de la asamblea en ese momento
    requeridos = models.PositiveIntegerField()      # mínimo de presentes para tener quórum
    aprobado = models.BooleanField()
    registrada_por = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")

    class Meta:
        ordering = ["fecha", "id"]
        verbose_name = "Verificación de quórum"
        verbose_name_plural = "Verificaciones de quórum"

    def __str__(self):
        return f"{self.sesion} - {self.presentes}/{self.total_activos} ({'aprobado' if self.aprobado else 'no aprobado'})"


#==================================
#           VOTACIÓN DE MOCIONES
#==================================

class ProcesoVotacion(models.Model):
    """
    Cada vez que se habilita la votación de una moción o de un informe (uno de los dos).
    Solo uno abierto por moción o por informe.
    """
    MANUAL, SISTEMA = "M", "S"
    MODALIDADES = (
        (MANUAL, "Registro manual"),
        (SISTEMA, "Registro mediante sistema de votación"),
    )
    mocion = models.ForeignKey(Mocion, on_delete=models.CASCADE, null=True, blank=True, related_name="procesos_votacion")
    informe = models.ForeignKey("InformeAsamblea", on_delete=models.CASCADE, null=True, blank=True,
                                related_name="procesos_votacion")
    sesion = models.ForeignKey(Sesion, on_delete=models.SET_NULL, null=True, blank=True, related_name="procesos_votacion")
    modalidad = models.CharField(max_length=1, choices=MODALIDADES, default=MANUAL)
    abierta = models.BooleanField(default=True)
    cancelada = models.BooleanField(default=False)
    reiniciada = models.BooleanField(default=False)          # se descartó y se abrió un nuevo intento
    intento = models.PositiveSmallIntegerField(default=1)    # 1, 2, 3... por moción
    inicio = models.DateTimeField()
    cierre = models.DateTimeField(null=True, blank=True)
    a_favor = models.PositiveIntegerField(default=0)
    en_contra = models.PositiveIntegerField(default=0)
    en_blanco = models.PositiveIntegerField(default=0)
    aprobada = models.BooleanField(null=True, blank=True)
    unanimidad = models.BooleanField(default=False)   # aprobada por unanimidad (registro manual, sin conteo)
    nota = models.TextField(blank=True, default="")
    abierta_por = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    cerrada_por = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")

    class Meta:
        ordering = ["-inicio", "-id"]
        verbose_name = "Proceso de votación"
        verbose_name_plural = "Procesos de votación"
        constraints = [
            models.UniqueConstraint(fields=["mocion"], condition=Q(abierta=True), name="un_proceso_abierto_por_mocion"),
            models.UniqueConstraint(fields=["informe"], condition=Q(abierta=True), name="un_proceso_abierto_por_informe"),
        ]

    @classmethod
    def de_asamblea(cls, asamblea_id):
        """Procesos de mociones y de informes de una asamblea."""
        return cls.objects.filter(Q(mocion__id_asamblea_id=asamblea_id) | Q(informe__asamblea_id=asamblea_id))

    @property
    def asunto(self):
        return self.mocion or self.informe

    @property
    def asamblea_id(self):
        return self.mocion.id_asamblea_id if self.mocion_id else self.informe.asamblea_id

    def __str__(self):
        return f"Votación de {self.asunto} · intento {self.intento} ({self.get_modalidad_display()})"

    @property
    def estado_display(self):
        if self.abierta:
            return "Abierta"
        if self.reiniciada:
            return "Reiniciada"
        if self.cancelada:
            return "Cancelada"
        if self.unanimidad:
            return "Aprobada por unanimidad"
        return "Aprobada" if self.aprobada else "No aprobada"


class VotoAsistente(models.Model):
    """Votos que registra un asistente desde el módulo de asistente de votación."""
    proceso = models.ForeignKey(ProcesoVotacion, on_delete=models.CASCADE, related_name="votos")
    asistente = models.ForeignKey(Asistente, on_delete=models.CASCADE, related_name="votos_mocion")
    a_favor = models.PositiveIntegerField(default=0)
    en_contra = models.PositiveIntegerField(default=0)
    en_blanco = models.PositiveIntegerField(default=0)
    creado = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["creado", "id"]
        verbose_name = "Voto de asistente"
        verbose_name_plural = "Votos de asistentes"
        constraints = [
            models.UniqueConstraint(fields=["proceso", "asistente"], name="un_voto_por_asistente_y_proceso"),
        ]


#==================================
#           POSTULACIONES (ELECCIÓN DE MIEMBROS DE ÓRGANOS)
#==================================

class VacantePostulacion(models.Model):
    """
    'Configurar postulaciones': miembro vigente de un órgano de postulación cuyo puesto se elige en la asamblea
    (por defecto, quienes cumplen período este año). La cantidad de vacantes es la cantidad de puestos a elegir.
    """
    asamblea = models.ForeignKey(Asamblea, on_delete=models.CASCADE, related_name="vacantes_postulacion")
    miembro_organo = models.ForeignKey(Miembro_organo, on_delete=models.CASCADE, related_name="vacantes_postulacion")
    registrada_por = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    creado = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Vacante de postulación"
        verbose_name_plural = "Vacantes de postulación"
        constraints = [models.UniqueConstraint(fields=["asamblea", "miembro_organo"], name="vacante_unica_por_asamblea")]

    def __str__(self):
        return f"{self.miembro_organo.id_organo}: {self.miembro_organo}"


class EleccionPostulacion(models.Model):
    """Lo que se vota: un órgano, o un cargo de un órgano que se elige por cargo."""
    asamblea = models.ForeignKey(Asamblea, on_delete=models.CASCADE, related_name="elecciones_postulacion")
    organo = models.ForeignKey(Organo, on_delete=models.CASCADE, related_name="elecciones_postulacion")
    cargo = models.ForeignKey(Cargo_organo, on_delete=models.CASCADE, null=True, blank=True, related_name="+")
    activa = models.BooleanField(default=False)
    votada = models.BooleanField(default=False)
    creado = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["organo__descripcion", "cargo__descripcion", "id"]
        verbose_name = "Elección de postulación"
        verbose_name_plural = "Elecciones de postulación"
        constraints = [
            models.UniqueConstraint(fields=["asamblea", "organo", "cargo"], name="eleccion_unica_por_cargo"),
            models.UniqueConstraint(fields=["asamblea", "organo"], condition=Q(cargo__isnull=True),
                                    name="eleccion_unica_por_organo"),
            # Solo una postulación activa por asamblea
            models.UniqueConstraint(fields=["asamblea"], condition=Q(activa=True), name="una_postulacion_activa_por_asamblea"),
        ]

    @property
    def nombre(self):
        return f"{self.organo} · {self.cargo}" if self.cargo_id else str(self.organo)

    def __str__(self):
        return self.nombre


class Candidato(models.Model):
    """Miembro postulado a una elección. 'votos' y 'elegido' se fijan al cerrar la votación."""
    eleccion = models.ForeignKey(EleccionPostulacion, on_delete=models.CASCADE, related_name="candidatos")
    miembro = models.ForeignKey(Miembro, on_delete=models.CASCADE, related_name="candidaturas")
    votos = models.PositiveIntegerField(default=0)
    elegido = models.BooleanField(default=False)
    registrado_por = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    creado = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["creado", "id"]
        constraints = [models.UniqueConstraint(fields=["eleccion", "miembro"], name="candidato_unico_por_eleccion")]

    def __str__(self):
        return f"{self.miembro.nombre_completo} ({self.eleccion})"


class ProcesoVotacionPostulacion(models.Model):
    """Cada vez que se habilita la votación de una elección. Solo uno abierto por elección."""
    eleccion = models.ForeignKey(EleccionPostulacion, on_delete=models.CASCADE, related_name="procesos")
    sesion = models.ForeignKey(Sesion, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    modalidad = models.CharField(max_length=1, choices=ProcesoVotacion.MODALIDADES, default=ProcesoVotacion.MANUAL)
    # Regla vigente al abrir la votación (configuración del presbiterio)
    tipo_votacion = models.CharField(max_length=1, choices=ConfiPresbiterio.TIPOS_VOTACION_POSTULACION,
                                     default=ConfiPresbiterio.VOTO_UNICO)
    max_votos = models.PositiveSmallIntegerField(default=1)   # 0 = sin límite (voto por aprobación)
    puestos = models.PositiveSmallIntegerField(default=1)
    abierta = models.BooleanField(default=True)
    cancelada = models.BooleanField(default=False)
    reiniciada = models.BooleanField(default=False)
    intento = models.PositiveSmallIntegerField(default=1)
    inicio = models.DateTimeField()
    cierre = models.DateTimeField(null=True, blank=True)
    en_blanco = models.PositiveIntegerField(default=0)         # resultado final (cerrada)
    nota = models.TextField(blank=True, default="")
    abierta_por = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    cerrada_por = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")

    class Meta:
        ordering = ["-inicio", "-id"]
        verbose_name = "Proceso de votación de postulación"
        verbose_name_plural = "Procesos de votación de postulación"
        constraints = [models.UniqueConstraint(fields=["eleccion"], condition=Q(abierta=True),
                                               name="un_proceso_postulacion_abierto_por_eleccion")]

    @property
    def estado_display(self):
        if self.abierta:
            return "Abierta"
        return "Reiniciada" if self.reiniciada else "Cancelada" if self.cancelada else "Cerrada"

    def __str__(self):
        return f"Votación de {self.eleccion} · intento {self.intento}"


class ResultadoCandidato(models.Model):
    """Votos de cada candidato en un proceso: los digita la mesa (manual) o se copian del sistema al cerrar."""
    proceso = models.ForeignKey(ProcesoVotacionPostulacion, on_delete=models.CASCADE, related_name="resultados")
    candidato = models.ForeignKey(Candidato, on_delete=models.CASCADE, related_name="resultados")
    votos = models.PositiveIntegerField(default=0)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["proceso", "candidato"], name="resultado_unico_por_candidato")]


class VotoPostulacion(models.Model):
    """Voto de un asistente desde el módulo de asistente de votación (uno por proceso)."""
    proceso = models.ForeignKey(ProcesoVotacionPostulacion, on_delete=models.CASCADE, related_name="votos")
    asistente = models.ForeignKey(Asistente, on_delete=models.CASCADE, related_name="votos_postulacion")
    candidatos = models.ManyToManyField(Candidato, blank=True, related_name="votos_recibidos")
    en_blanco = models.BooleanField(default=False)
    creado = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["creado", "id"]
        constraints = [models.UniqueConstraint(fields=["proceso", "asistente"], name="un_voto_postulacion_por_asistente")]



#==================================
#           INFORMES A LA ASAMBLEA (órganos y miembros)
#==================================

def ruta_archivo_informe(instance, filename):
    """
    informes/presbiterio_<id>/asamblea_<id>/<organos|miembros>/<presentador>/informe<id>_<n>_<nombre>.<ext>
    """
    import os
    from django.utils.text import slugify
    inf = instance.informe
    base, ext = os.path.splitext(filename)
    carpeta = "organos" if inf.organo_id else "miembros"
    presentador = slugify(str(inf.presentador))[:60] or "sin-nombre"
    n = inf.archivos.count() + 1
    return (f"informes/presbiterio_{inf.asamblea.organizacion_id}/asamblea_{inf.asamblea_id}/{carpeta}/"
            f"{presentador}/informe{inf.id}_{n}_{slugify(base)[:60] or 'archivo'}{ext.lower()}")


class InformeAsamblea(models.Model):
    """Informe que presenta un órgano o un miembro en una asamblea (uno o más archivos). Se vota."""
    asamblea = models.ForeignKey(Asamblea, on_delete=models.CASCADE, related_name="informes")
    organo = models.ForeignKey(Organo, on_delete=models.CASCADE, null=True, blank=True, related_name="informes_asamblea")
    miembro = models.ForeignKey(Miembro, on_delete=models.CASCADE, null=True, blank=True, related_name="informes_asamblea")
    titulo = models.CharField(max_length=200, blank=True, default="")
    activa = models.BooleanField(default=False)      # se está recibiendo (es el que se vota)
    votada = models.BooleanField(default=False)
    aprobada = models.BooleanField(null=True, blank=True)
    resultado = models.TextField(blank=True, default="")
    registrado_por = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    creado = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["creado", "id"]
        verbose_name = "Informe a la asamblea"
        verbose_name_plural = "Informes a la asamblea"
        constraints = [
            models.UniqueConstraint(fields=["asamblea"], condition=Q(activa=True), name="un_informe_activo_por_asamblea"),
        ]

    @property
    def presentador(self):
        return self.organo if self.organo_id else self.miembro

    @property
    def nombre(self):
        return f"Informe de {self.presentador}" + (f": {self.titulo}" if self.titulo else "")

    def __str__(self):
        return self.nombre


class ArchivoInforme(models.Model):
    informe = models.ForeignKey(InformeAsamblea, on_delete=models.CASCADE, related_name="archivos")
    archivo = models.FileField(upload_to=ruta_archivo_informe, max_length=255)
    nombre_original = models.CharField(max_length=255)
    tamano = models.PositiveIntegerField(default=0)
    subido_por = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    creado = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["creado", "id"]

    def __str__(self):
        return self.nombre_original


#==================================
#           DOCUMENTOS DE LA ASAMBLEA (acta y soportes)
#==================================

def ruta_documento_asamblea(instance, filename):
    """
    asambleas/presbiterio_<id>/asamblea_<id>/acta/acta_asamblea<numero>_<nombre>.<ext>
    asambleas/presbiterio_<id>/asamblea_<id>/soportes/soporte_<nombre>.<ext>
    """
    import os
    from django.utils.text import slugify
    a = instance.asamblea
    base, ext = os.path.splitext(filename)
    nombre = slugify(base)[:60] or "archivo"
    carpeta = f"asambleas/presbiterio_{a.organizacion_id}/asamblea_{a.id}"
    if instance.tipo == DocumentoAsamblea.ACTA:
        return f"{carpeta}/acta/acta_asamblea{a.numero}_{nombre}{ext.lower()}"
    return f"{carpeta}/soportes/soporte_{nombre}{ext.lower()}"


class DocumentoAsamblea(models.Model):
    """Acta de la asamblea (una sola) y archivos de soporte (varios)."""
    ACTA, SOPORTE = "A", "S"
    TIPOS = ((ACTA, "Acta"), (SOPORTE, "Soporte"))

    asamblea = models.ForeignKey(Asamblea, on_delete=models.CASCADE, related_name="documentos")
    tipo = models.CharField(max_length=1, choices=TIPOS)
    archivo = models.FileField(upload_to=ruta_documento_asamblea, max_length=255)
    nombre_original = models.CharField(max_length=255)
    descripcion = models.CharField(max_length=200, blank=True, default="")
    tamano = models.PositiveIntegerField(default=0)
    subido_por = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    creado = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["tipo", "creado", "id"]
        verbose_name = "Documento de asamblea"
        verbose_name_plural = "Documentos de asamblea"
        constraints = [models.UniqueConstraint(fields=["asamblea"], condition=Q(tipo="A"), name="un_acta_por_asamblea")]

    def __str__(self):
        return f"{self.get_tipo_display()}: {self.nombre_original}"


#==================================
#           MODERADORES DE IGLESIAS (comité de evangelismo)
#==================================

class ModeracionIglesia(models.Model):
    """
    Asignación de un ministro como moderador de una iglesia. La vigente es la que no tiene fecha_fin.
    Al cambiar o quitar al moderador, la asignación se cierra (no se borra): así queda el historial.
    """
    iglesia = models.ForeignKey("base.Iglesia", on_delete=models.CASCADE, related_name="moderaciones")
    moderador = models.ForeignKey(Miembro, on_delete=models.CASCADE, related_name="moderaciones")
    fecha_inicio = models.DateField()
    fecha_fin = models.DateField(null=True, blank=True)
    motivo_fin = models.CharField(max_length=200, blank=True, default="")
    asignado_por = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    finalizado_por = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    creado = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-fecha_inicio", "-id"]
        verbose_name = "Moderación de iglesia"
        verbose_name_plural = "Moderaciones de iglesias"
        constraints = [models.UniqueConstraint(fields=["iglesia"], condition=Q(fecha_fin__isnull=True),
                                               name="un_moderador_vigente_por_iglesia")]

    @property
    def vigente(self):
        return self.fecha_fin is None

    def __str__(self):
        return f"{self.moderador} · {self.iglesia}"


class ReporteModeracion(models.Model):
    """Reporte de seguimiento que registra el moderador de una iglesia."""
    moderacion = models.ForeignKey(ModeracionIglesia, on_delete=models.CASCADE, related_name="reportes")
    fecha = models.DateField()
    descripcion = models.TextField()
    registrado_por = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    creado = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-fecha", "-id"]
        verbose_name = "Reporte de moderación"
        verbose_name_plural = "Reportes de moderación"

    def __str__(self):
        return f"Reporte {self.fecha:%d/%m/%Y} · {self.moderacion.iglesia}"


def ruta_archivo_moderacion(instance, filename):
    """
    iglesias/<codigo>/moderacion/reporte_<id>_<fecha>/(informe_|soportes/)<nombre>.<ext>
    Va dentro de la carpeta de la iglesia (media/iglesias/<codigo>), que se borra al eliminar la iglesia.
    """
    import os
    from django.utils.text import slugify
    r = instance.reporte
    ig = r.moderacion.iglesia
    base, ext = os.path.splitext(filename)
    nombre = slugify(base)[:60] or "archivo"
    carpeta = f"iglesias/{ig.codigo}/moderacion/reporte_{r.id}_{r.fecha:%Y-%m-%d}"
    if instance.principal:
        return f"{carpeta}/informe_{nombre}{ext.lower()}"
    return f"{carpeta}/soportes/{nombre}{ext.lower()}"


class ArchivoReporteModeracion(models.Model):
    """Archivo del informe (principal, uno por reporte) o de soporte (varios)."""
    reporte = models.ForeignKey(ReporteModeracion, on_delete=models.CASCADE, related_name="archivos")
    archivo = models.FileField(upload_to=ruta_archivo_moderacion, max_length=255)
    principal = models.BooleanField(default=False)
    nombre_original = models.CharField(max_length=255)
    tamano = models.PositiveIntegerField(default=0)
    subido_por = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    creado = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-principal", "creado", "id"]
        constraints = [models.UniqueConstraint(fields=["reporte"], condition=Q(principal=True),
                                               name="un_informe_por_reporte_moderacion")]

    def __str__(self):
        return self.nombre_original


#==================================
#           CONSISTORIOS DE LAS IGLESIAS
#==================================

class Consistorio(models.Model):
    """Consistorio de una iglesia (uno por iglesia). Lo gestiona el moderador vigente de la iglesia."""
    iglesia = models.OneToOneField("base.Iglesia", on_delete=models.CASCADE, related_name="consistorio")
    creado_por = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    creado = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["iglesia__nombre"]
        verbose_name = "Consistorio"
        verbose_name_plural = "Consistorios"

    def __str__(self):
        return f"Consistorio de {self.iglesia}"


class MiembroConsistorio(models.Model):
    """
    Paso de un miembro por un consistorio. El vigente es el que no tiene fecha_fin; al retirarlo no se borra
    (queda el historial). Un miembro solo puede estar activo en un consistorio a la vez.
    """
    consistorio = models.ForeignKey(Consistorio, on_delete=models.CASCADE, related_name="integrantes")
    miembro = models.ForeignKey(Miembro, on_delete=models.CASCADE, related_name="consistorios")
    fecha_inicio = models.DateField()
    fecha_fin = models.DateField(null=True, blank=True)
    motivo_fin = models.CharField(max_length=200, blank=True, default="")
    agregado_por = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    finalizado_por = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    creado = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-fecha_inicio", "-id"]
        verbose_name = "Integrante de consistorio"
        verbose_name_plural = "Integrantes de consistorios"
        constraints = [
            models.UniqueConstraint(fields=["miembro"], condition=Q(fecha_fin__isnull=True),
                                    name="miembro_activo_en_un_solo_consistorio"),
        ]

    @property
    def vigente(self):
        return self.fecha_fin is None

    def __str__(self):
        return f"{self.miembro} · {self.consistorio}"


#==================================
#           INSCRIPCIÓN A ASAMBLEAS POR ENLACE (token de la asamblea)
#==================================

class InscripcionAsamblea(models.Model):
    """Datos que deja quien se inscribe a una asamblea por su enlace: días a los que asistirá y observaciones."""
    asistente = models.OneToOneField(Asistente, on_delete=models.CASCADE, related_name="inscripcion")
    dias = models.JSONField(default=list)                            # fechas (AAAA-MM-DD) de la asamblea a las que asistirá
    contraindicaciones = models.TextField(blank=True, default="")    # contraindicaciones de asistencia
    recomendaciones = models.TextField(blank=True, default="")
    miembro_nuevo = models.BooleanField(default=False)               # el miembro se registró en la misma inscripción
    creado = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["creado", "id"]
        verbose_name = "Inscripción a asamblea"
        verbose_name_plural = "Inscripciones a asambleas"

    @property
    def fechas(self):
        return [datetime.date.fromisoformat(d) for d in self.dias]

    def __str__(self):
        return f"Inscripción de {self.asistente}"



#==================================
#           ACCESOS: módulos por organización, perfiles de usuario y accesos por cargo
#==================================

class ModulosOrganizacion(models.Model):
    """Módulos que el superusuario del sistema habilitó a una organización. Sin registro: todos habilitados."""
    presbiterio = models.OneToOneField(Presbiterio, on_delete=models.CASCADE, related_name="modulos")
    habilitados = models.JSONField(default=list, blank=True)
    actualizado = models.DateTimeField(auto_now=True)
    actualizado_por = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")

    class Meta:
        verbose_name = "Módulos de la organización"
        verbose_name_plural = "Módulos de las organizaciones"

    def __str__(self):
        return f"Módulos de {self.presbiterio}"


class PerfilUsuario(models.Model):
    """Categoría de usuarios de una organización (p. ej. Secretaría, Mesa de votación) con los módulos que puede usar."""
    presbiterio = models.ForeignKey(Presbiterio, on_delete=models.CASCADE, related_name="perfiles")
    nombre = models.CharField(max_length=80)
    descripcion = models.CharField(max_length=200, blank=True, default="")
    modulos = models.JSONField(default=list, blank=True)
    creado = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["nombre"]
        verbose_name = "Perfil de usuario"
        verbose_name_plural = "Perfiles de usuario"
        constraints = [models.UniqueConstraint(fields=["presbiterio", "nombre"], name="perfil_unico_por_organizacion")]

    def __str__(self):
        return self.nombre


class AccesoCargo(models.Model):
    """Quien tenga (vigente) este cargo en este órgano puede usar el módulo. P. ej. Consistorios: Evangelismo · Secretario."""
    presbiterio = models.ForeignKey(Presbiterio, on_delete=models.CASCADE, related_name="accesos_cargo")
    modulo = models.CharField(max_length=40)
    organo = models.ForeignKey(Organo, on_delete=models.CASCADE, related_name="accesos_cargo")
    cargo = models.ForeignKey(Cargo_organo, on_delete=models.CASCADE, related_name="+")
    creado_por = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    creado = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["modulo", "organo__descripcion", "cargo__descripcion"]
        verbose_name = "Acceso por cargo"
        verbose_name_plural = "Accesos por cargo"
        constraints = [models.UniqueConstraint(fields=["modulo", "organo", "cargo"], name="acceso_cargo_unico")]

    def __str__(self):
        return f"{self.modulo}: {self.organo} · {self.cargo}"


#==================================
#           EVENTOS DE LA ORGANIZACIÓN
#==================================
# Nivel general (administrador): TipoEvento y EventoGeneral, con sus condiciones.
# Nivel del órgano: Evento (una realización del evento general), con sus días, condiciones, inscripciones y asistencias.
# Reglas en presbiterio/eventos.py.

# Códigos de 6 caracteres que genera el sistema. Sin 0/O ni 1/I para que no se confundan al dictarlos.
ALFABETO_CODIGO_EVENTO = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
LARGO_CODIGO_EVENTO = 6


def generar_codigo_evento(existe):
    """Código aleatorio que no cumpla existe(codigo)."""
    import secrets
    while True:
        codigo = "".join(secrets.choice(ALFABETO_CODIGO_EVENTO) for _ in range(LARGO_CODIGO_EVENTO))
        if not existe(codigo):
            return codigo


class TipoEvento(models.Model):
    """Catálogo de tipos de evento de la organización (retiro, congreso, taller…)."""
    organizacion = models.ForeignKey(Presbiterio, on_delete=models.CASCADE, related_name="tipos_evento")
    nombre = models.CharField("Nombre", max_length=80)
    activo = models.BooleanField("Activo", default=True)

    class Meta:
        ordering = ["nombre"]
        verbose_name = "Tipo de evento"
        verbose_name_plural = "Tipos de evento"
        constraints = [models.UniqueConstraint(fields=["organizacion", "nombre"], name="tipo_evento_unico")]

    def __str__(self):
        return self.nombre


class EventoGeneral(models.Model):
    """Evento configurado por el administrador; los órganos lo realizan creando eventos (Evento)."""
    FRECUENCIAS = (("S", "Semanal"), ("Q", "Quincenal"), ("M", "Mensual"), ("T", "Trimestral"), ("E", "Semestral"),
                   ("A", "Anual"))
    organizacion = models.ForeignKey(Presbiterio, on_delete=models.CASCADE, related_name="eventos_generales")
    tipo = models.ForeignKey(TipoEvento, on_delete=models.PROTECT, related_name="eventos_generales",
                             verbose_name="Tipo de evento")
    codigo = models.CharField("Código", max_length=6, editable=False, help_text="Lo genera el sistema.")
    nombre = models.CharField("Nombre", max_length=150)
    descripcion = models.TextField("Descripción", blank=True, default="")
    organo = models.ForeignKey(Organo, on_delete=models.PROTECT, related_name="eventos_generales",
                               verbose_name="Órgano que organiza")
    capacidad = models.PositiveIntegerField("Capacidad por evento", null=True, blank=True,
                                            help_text="Vacío: sin límite.")
    cantidad = models.PositiveIntegerField("Cantidad de eventos a realizar", default=1,
                                           help_text="Si es recurrente, cantidad por cada periodo.")
    publico = models.BooleanField("Evento público", default=False,
                                  help_text="Público: miembros y particulares. Privado: solo miembros de la organización.")
    tipos_miembro = models.ManyToManyField(Tipo_miembro, blank=True, related_name="eventos_generales",
                                           verbose_name="Tipos de miembro (privado)",
                                           help_text="Si es privado, qué tipos de miembro pueden inscribirse (ninguno marcado: todos).")
    fecha_inicio = models.DateField("Vigente desde")
    fecha_fin = models.DateField("Vigente hasta", null=True, blank=True)
    recurrente = models.BooleanField("Recurrente", default=False)
    frecuencia = models.CharField("Frecuencia", max_length=1, choices=FRECUENCIAS, blank=True, default="")
    activo = models.BooleanField("Activo", default=True)
    creado = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["codigo"]
        verbose_name = "Evento general"
        verbose_name_plural = "Eventos generales"
        constraints = [models.UniqueConstraint(fields=["organizacion", "codigo"], name="evento_general_codigo_unico")]

    def __str__(self):
        return f"{self.codigo} · {self.nombre}"

    def save(self, *args, **kwargs):
        if not self.codigo:
            self.codigo = generar_codigo_evento(lambda c: EventoGeneral.objects.filter(
                organizacion_id=self.organizacion_id, codigo=c).exists())
        super().save(*args, **kwargs)


def ruta_imagen_evento(instance, filename):
    """presbiterios/<codigo>/img/eventos/evento_<id>.<ext> (un archivo por evento; se reemplaza al cambiarla)."""
    extension = filename.rsplit(".", 1)[-1].lower()
    return f"presbiterios/{instance.general.organizacion.codigo}/img/eventos/evento_{instance.pk or 'nuevo'}.{extension}"


class Evento(models.Model):
    """Realización de un evento general por su órgano."""
    general = models.ForeignKey(EventoGeneral, on_delete=models.PROTECT, related_name="eventos",
                                verbose_name="Evento general")
    # Único en todo el sistema; null solo para eventos creados antes de existir el campo (asignar_codigos_eventos)
    codigo = models.CharField("Código", max_length=6, unique=True, null=True, editable=False,
                              help_text="Lo genera el sistema.")
    nombre = models.CharField("Nombre", max_length=150)
    descripcion = models.TextField("Descripción", blank=True, default="")
    lugar = models.CharField("Lugar", max_length=200, blank=True, default="")
    fecha_inicio = models.DateField("Fecha de inicio")
    fecha_fin = models.DateField("Fecha de fin")
    capacidad = models.PositiveIntegerField("Capacidad", null=True, blank=True,
                                            help_text="Vacío: la del evento general.")
    imagen = models.ImageField("Imagen del evento", upload_to=ruta_imagen_evento, null=True, blank=True)
    token = models.UUIDField(default=uuid.uuid4, editable=False, unique=True)
    inscripcion_abierta = models.BooleanField("Inscripción por enlace abierta", default=True)
    activo = models.BooleanField("Activo", default=True,
                                 help_text="Inactivo: no recibe inscripciones ni aparece para mensajes ni encuestas.")
    cancelado = models.BooleanField("Cancelado", default=False)
    condiciones = models.ManyToManyField("CondicionEvento", blank=True, related_name="eventos_que_cumplen",
                                         verbose_name="Condiciones del evento general que se cumplirán")
    creado_por = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="eventos_creados")
    creado = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-fecha_inicio", "-id"]
        verbose_name = "Evento"
        verbose_name_plural = "Eventos"

    def __str__(self):
        return self.nombre

    def save(self, *args, **kwargs):
        if not self.codigo:
            self.codigo = generar_codigo_evento(lambda c: Evento.objects.filter(codigo=c).exists())
        super().save(*args, **kwargs)

    @property
    def organo(self):
        return self.general.organo

    @property
    def capacidad_efectiva(self):
        return self.capacidad if self.capacidad is not None else self.general.capacidad


class CondicionEvento(models.Model):
    """Condición a cumplir: del evento general (general) o propia de un evento (evento)."""
    general = models.ForeignKey(EventoGeneral, on_delete=models.CASCADE, null=True, blank=True, related_name="condiciones")
    evento = models.ForeignKey(Evento, on_delete=models.CASCADE, null=True, blank=True, related_name="condiciones_propias")
    texto = models.CharField("Condición", max_length=300)
    orden = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["orden", "id"]
        verbose_name = "Condición de evento"
        verbose_name_plural = "Condiciones de evento"   # una de las dos: general o evento (lo asegura eventos.py)

    def __str__(self):
        return self.texto


class DiaEvento(models.Model):
    """Día programado del evento, con su horario."""
    evento = models.ForeignKey(Evento, on_delete=models.CASCADE, related_name="dias")
    fecha = models.DateField("Fecha")
    hora_inicio = models.TimeField("Hora de inicio", null=True, blank=True)
    hora_fin = models.TimeField("Hora de fin", null=True, blank=True)

    class Meta:
        ordering = ["fecha"]
        verbose_name = "Día del evento"
        verbose_name_plural = "Días del evento"
        constraints = [models.UniqueConstraint(fields=["evento", "fecha"], name="dia_evento_unico")]

    def __str__(self):
        return self.fecha.strftime("%d/%m/%Y")


class InscripcionEvento(models.Model):
    """Inscrito al evento: un miembro de la organización o un particular (evento público)."""
    ENLACE, PANEL, ORGANIZADOR = "E", "P", "O"
    ORIGENES = ((ENLACE, "Enlace público"), (PANEL, "Panel de check-in"), (ORGANIZADOR, "Organizador"))
    evento = models.ForeignKey(Evento, on_delete=models.CASCADE, related_name="inscripciones")
    miembro = models.ForeignKey(Miembro, on_delete=models.SET_NULL, null=True, blank=True, related_name="inscripciones_evento")
    identificacion = models.CharField("Identificación", max_length=20)
    nombre = models.CharField("Nombre", max_length=100)
    apellido = models.CharField("Apellido", max_length=100)
    celular = models.CharField("Celular", max_length=20, blank=True, default="")
    correo = models.EmailField("Correo", blank=True, default="")
    origen = models.CharField(max_length=1, choices=ORIGENES, default=ENLACE)
    acepto_condiciones = models.BooleanField(default=False)
    cancelada = models.BooleanField("Cancelada", default=False)
    creado = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["apellido", "nombre"]
        verbose_name = "Inscripción a evento"
        verbose_name_plural = "Inscripciones a eventos"
        constraints = [models.UniqueConstraint(fields=["evento", "identificacion"], name="inscripcion_evento_unica")]

    def __str__(self):
        return self.nombre_completo

    @property
    def nombre_completo(self):
        return f"{self.nombre} {self.apellido}".strip()

    @property
    def es_particular(self):
        return self.miembro_id is None


class AsistenciaEvento(models.Model):
    """Check-in de un inscrito en un día del evento."""
    inscripcion = models.ForeignKey(InscripcionEvento, on_delete=models.CASCADE, related_name="asistencias")
    dia = models.ForeignKey(DiaEvento, on_delete=models.CASCADE, related_name="asistencias")
    hora = models.DateTimeField(auto_now_add=True)
    registrado_por = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="checkins_evento")

    class Meta:
        ordering = ["-hora"]
        verbose_name = "Asistencia a evento"
        verbose_name_plural = "Asistencias a eventos"
        constraints = [models.UniqueConstraint(fields=["inscripcion", "dia"], name="asistencia_evento_unica")]



#==================================
#           MENSAJES (correo y WhatsApp)
#==================================
# Reglas en presbiterio/mensajes.py. El correo sale por el servidor de settings.py (EMAIL_*); WhatsApp es la opción
# gratuita: un enlace wa.me por destinatario que quien envía abre y manda desde su propio WhatsApp.

class Mensaje(models.Model):
    CORREO, WHATSAPP, AMBOS = "C", "W", "A"
    CANALES = ((CORREO, "Correo"), (WHATSAPP, "WhatsApp"), (AMBOS, "Correo y WhatsApp"))
    ASAMBLEA, EVENTO, ORGANO, GENERAL = "A", "E", "O", "G"
    PROCEDENCIAS = ((ASAMBLEA, "Asamblea"), (EVENTO, "Evento"), (ORGANO, "Órgano"), (GENERAL, "General (interno)"))
    PROGRAMADO, ENVIADO, CANCELADO = "P", "E", "C"
    ESTADOS = ((PROGRAMADO, "Programado"), (ENVIADO, "Enviado"), (CANCELADO, "Cancelado"))

    organizacion = models.ForeignKey(Presbiterio, on_delete=models.CASCADE, related_name="mensajes")
    canal = models.CharField("Enviar por", max_length=1, choices=CANALES, default=CORREO)
    procedencia = models.CharField("Procedencia", max_length=1, choices=PROCEDENCIAS, default=GENERAL)
    asamblea = models.ForeignKey(Asamblea, on_delete=models.SET_NULL, null=True, blank=True, related_name="mensajes")
    evento = models.ForeignKey(Evento, on_delete=models.SET_NULL, null=True, blank=True, related_name="mensajes")
    organo = models.ForeignKey(Organo, on_delete=models.SET_NULL, null=True, blank=True, related_name="mensajes")
    encuesta = models.ForeignKey("Encuesta", on_delete=models.SET_NULL, null=True, blank=True, related_name="mensajes")
    destinatarios_descripcion = models.CharField(max_length=300, blank=True, default="")
    asunto = models.CharField("Asunto", max_length=200, blank=True, default="")
    cuerpo = models.TextField("Mensaje")
    programado_para = models.DateTimeField("Enviar el", null=True, blank=True)
    estado = models.CharField(max_length=1, choices=ESTADOS, default=ENVIADO)
    automatico = models.BooleanField(default=False)   # aviso de inscripción que envía el sistema
    creado_por = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="mensajes_creados")
    creado = models.DateTimeField(auto_now_add=True)
    enviado_en = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-creado", "-id"]
        verbose_name = "Mensaje"
        verbose_name_plural = "Mensajes"

    def __str__(self):
        return self.asunto or self.cuerpo[:60]

    @property
    def usa_correo(self):
        return self.canal in (self.CORREO, self.AMBOS)

    @property
    def usa_whatsapp(self):
        return self.canal in (self.WHATSAPP, self.AMBOS)


class MensajeDestinatario(models.Model):
    """Persona a la que va el mensaje, con sus datos al momento del envío y el resultado por canal."""
    NO_APLICA, PENDIENTE, ENVIADO, FALLIDO, SIN_DATO, ABIERTO = "N", "P", "E", "F", "S", "A"
    ESTADOS_CORREO = ((NO_APLICA, "No aplica"), (PENDIENTE, "Pendiente"), (ENVIADO, "Enviado"), (FALLIDO, "Falló"),
                      (SIN_DATO, "Sin correo"))
    ESTADOS_WHATSAPP = ((NO_APLICA, "No aplica"), (PENDIENTE, "Pendiente"), (ABIERTO, "Abierto"),
                        (ENVIADO, "Enviado"), (SIN_DATO, "Sin celular"))

    mensaje = models.ForeignKey(Mensaje, on_delete=models.CASCADE, related_name="destinatarios")
    miembro = models.ForeignKey(Miembro, on_delete=models.SET_NULL, null=True, blank=True, related_name="mensajes_recibidos")
    inscripcion = models.ForeignKey(InscripcionEvento, on_delete=models.SET_NULL, null=True, blank=True,
                                    related_name="mensajes_recibidos")
    nombre = models.CharField(max_length=100)
    apellido = models.CharField(max_length=100, blank=True, default="")
    correo = models.EmailField(blank=True, default="")
    celular = models.CharField(max_length=20, blank=True, default="")
    estado_correo = models.CharField(max_length=1, choices=ESTADOS_CORREO, default=NO_APLICA)
    error_correo = models.CharField(max_length=300, blank=True, default="")
    correo_enviado_en = models.DateTimeField(null=True, blank=True)
    estado_whatsapp = models.CharField(max_length=1, choices=ESTADOS_WHATSAPP, default=NO_APLICA)
    whatsapp_en = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["apellido", "nombre", "id"]
        verbose_name = "Destinatario de mensaje"
        verbose_name_plural = "Destinatarios de mensajes"

    def __str__(self):
        return self.nombre_completo

    @property
    def nombre_completo(self):
        return f"{self.nombre} {self.apellido}".strip()



#==================================
#           ENCUESTAS
#==================================
# Reglas en presbiterio/encuestas.py.

class Encuesta(models.Model):
    PUBLICA, PRIVADA, MIXTA = "P", "R", "M"
    AUDIENCIAS = ((PUBLICA, "Pública (cualquier persona)"), (PRIVADA, "Privada (solo miembros)"),
                  (MIXTA, "Mixta (miembros y público)"))
    GENERAL, ASAMBLEA, EVENTO, ORGANO = "G", "A", "E", "O"
    AMBITOS = ((GENERAL, "General"), (ASAMBLEA, "Asamblea"), (EVENTO, "Evento"), (ORGANO, "Órgano"))
    BORRADOR, PUBLICADA, CERRADA = "B", "P", "C"
    ESTADOS = ((BORRADOR, "Borrador"), (PUBLICADA, "Publicada"), (CERRADA, "Cerrada"))

    organizacion = models.ForeignKey(Presbiterio, on_delete=models.CASCADE, related_name="encuestas")
    codigo = models.CharField("Código", max_length=6, unique=True, editable=False)
    titulo = models.CharField("Título", max_length=200)
    descripcion = models.TextField("Descripción", blank=True, default="")
    audiencia = models.CharField("¿Quiénes responden?", max_length=1, choices=AUDIENCIAS, default=PRIVADA)
    ambito = models.CharField("Programada para", max_length=1, choices=AMBITOS, default=GENERAL)
    asamblea = models.ForeignKey(Asamblea, on_delete=models.SET_NULL, null=True, blank=True, related_name="encuestas")
    evento = models.ForeignKey(Evento, on_delete=models.SET_NULL, null=True, blank=True, related_name="encuestas")
    organo = models.ForeignKey(Organo, on_delete=models.SET_NULL, null=True, blank=True, related_name="encuestas")
    anonima = models.BooleanField("Anónima", default=False,
                                  help_text="No se guarda quién respondió (sí se evita que un miembro responda dos veces).")
    resultados_participantes = models.BooleanField("Los participantes ven los resultados", default=False)
    abre = models.DateTimeField("Abre", null=True, blank=True)
    cierra = models.DateTimeField("Cierra", null=True, blank=True)
    estado = models.CharField(max_length=1, choices=ESTADOS, default=BORRADOR)
    token = models.UUIDField(default=uuid.uuid4, editable=False, unique=True)
    creado_por = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="encuestas_creadas")
    creado = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-creado", "-id"]
        verbose_name = "Encuesta"
        verbose_name_plural = "Encuestas"

    def __str__(self):
        return self.titulo

    def save(self, *args, **kwargs):
        if not self.codigo:
            self.codigo = generar_codigo_evento(lambda c: Encuesta.objects.filter(codigo=c).exists())
        super().save(*args, **kwargs)


class PreguntaEncuesta(models.Model):
    TEXTO_CORTO, TEXTO_LARGO, UNICA, MULTIPLE, ESCALA, SI_NO, NUMERO, FECHA = "TC", "TL", "U", "M", "E", "S", "N", "F"
    TIPOS = ((TEXTO_CORTO, "Texto corto"), (TEXTO_LARGO, "Párrafo"), (UNICA, "Opción única"),
             (MULTIPLE, "Varias opciones"), (ESCALA, "Escala"), (SI_NO, "Sí / No"), (NUMERO, "Número"), (FECHA, "Fecha"))
    encuesta = models.ForeignKey(Encuesta, on_delete=models.CASCADE, related_name="preguntas")
    orden = models.PositiveSmallIntegerField(default=0)
    texto = models.CharField("Pregunta", max_length=300)
    ayuda = models.CharField("Aclaración", max_length=300, blank=True, default="")
    tipo = models.CharField(max_length=2, choices=TIPOS, default=UNICA)
    obligatoria = models.BooleanField(default=True)
    opciones = models.JSONField(default=list, blank=True)        # opción única / varias
    escala_max = models.PositiveSmallIntegerField(default=5)      # escala 1..escala_max

    class Meta:
        ordering = ["orden", "id"]
        verbose_name = "Pregunta de encuesta"
        verbose_name_plural = "Preguntas de encuesta"

    def __str__(self):
        return self.texto


class RespuestaEncuesta(models.Model):
    """Una persona que respondió. Si la encuesta es anónima, miembro y nombre quedan vacíos."""
    encuesta = models.ForeignKey(Encuesta, on_delete=models.CASCADE, related_name="respuestas")
    miembro = models.ForeignKey(Miembro, on_delete=models.SET_NULL, null=True, blank=True, related_name="respuestas_encuesta")
    es_miembro = models.BooleanField(default=False)
    nombre = models.CharField(max_length=200, blank=True, default="")
    huella = models.CharField(max_length=64, blank=True, default="", db_index=True)   # evita responder dos veces
    creado = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-creado", "-id"]
        verbose_name = "Respuesta de encuesta"
        verbose_name_plural = "Respuestas de encuesta"


class RespuestaPregunta(models.Model):
    respuesta = models.ForeignKey(RespuestaEncuesta, on_delete=models.CASCADE, related_name="detalles")
    pregunta = models.ForeignKey(PreguntaEncuesta, on_delete=models.CASCADE, related_name="respuestas")
    texto = models.TextField(blank=True, default="")
    numero = models.DecimalField(max_digits=14, decimal_places=2, null=True, blank=True)
    valores = models.JSONField(default=list, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["respuesta", "pregunta"], name="respuesta_pregunta_unica")]


# =========================================================
#  CALENDARIO DE ACTIVIDADES (general y por órgano)
# =========================================================
class ActividadCalendario(models.Model):
    """Actividad de un calendario: el general de la organización (organo vacío) o el de un órgano.

    Visibilidad:
      - Pública: la ven todos los usuarios de la organización con el módulo «Calendario».
      - Órganos: la ven los miembros vigentes de los órganos elegidos (organos_invitados) y los del calendario dueño.
      - Interna: solo el calendario dueño (los miembros vigentes del órgano; en el general, quienes lo gestionan).
    Las actividades repetidas comparten «serie» (UUID): cada ocurrencia es una fila propia.
    """
    PUBLICA, ORGANOS, INTERNA = "P", "O", "I"
    VISIBILIDADES = (
        (PUBLICA, "Pública: todos los miembros"),
        (ORGANOS, "Órganos que elija"),
        (INTERNA, "Interna: solo este calendario"),
    )
    REUNION, CULTO, FORMACION, ACTIVIDAD, PLAZO, OTRA = "R", "C", "F", "A", "D", "O"
    CATEGORIAS = (
        (REUNION, "Reunión"),
        (CULTO, "Culto o celebración"),
        (FORMACION, "Formación o capacitación"),
        (ACTIVIDAD, "Actividad o campaña"),
        (PLAZO, "Fecha límite o plazo"),
        (OTRA, "Otra"),
    )

    organizacion = models.ForeignKey(Presbiterio, on_delete=models.CASCADE, related_name="actividades_calendario")
    organo = models.ForeignKey(Organo, on_delete=models.CASCADE, null=True, blank=True, related_name="actividades_calendario",
                               verbose_name="Calendario")
    titulo = models.CharField("Título", max_length=150)
    descripcion = models.TextField("Descripción", blank=True, default="")
    categoria = models.CharField("Categoría", max_length=1, choices=CATEGORIAS, default=REUNION)
    lugar = models.CharField("Lugar", max_length=200, blank=True, default="")
    enlace = models.URLField("Enlace (reunión virtual o más información)", blank=True, default="")
    fecha = models.DateField("Fecha")
    fecha_fin = models.DateField("Hasta (si dura varios días)", null=True, blank=True)
    hora_inicio = models.TimeField("Hora de inicio", null=True, blank=True)
    hora_fin = models.TimeField("Hora de fin", null=True, blank=True)
    dias_recordatorio = models.CharField("Recordar (días antes)", max_length=40, blank=True, default="")
    visibilidad = models.CharField("Quién la ve", max_length=1, choices=VISIBILIDADES, default=PUBLICA)
    organos_invitados = models.ManyToManyField(Organo, blank=True, related_name="actividades_compartidas",
                                               verbose_name="Órganos que la ven")
    cancelada = models.BooleanField(default=False)
    serie = models.UUIDField(null=True, blank=True, db_index=True, editable=False)
    creado_por = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    creado = models.DateTimeField(auto_now_add=True)
    actualizado = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["fecha", "hora_inicio", "id"]
        indexes = [models.Index(fields=["organizacion", "fecha"], name="actividad_org_fecha")]
        verbose_name = "Actividad del calendario"
        verbose_name_plural = "Actividades del calendario"

    def __str__(self):
        return self.titulo

    @property
    def ultimo_dia(self):
        return self.fecha_fin or self.fecha

    @property
    def todo_el_dia(self):
        return self.hora_inicio is None

    @property
    def es_general(self):
        return self.organo_id is None

    @property
    def calendario_nombre(self):
        return "Calendario general" if self.organo_id is None else self.organo.descripcion

    def clean(self):
        errores = {}
        if self.fecha_fin and self.fecha and self.fecha_fin < self.fecha:
            errores["fecha_fin"] = "La fecha final no puede ser anterior a la fecha de inicio."
        if self.hora_fin and not self.hora_inicio:
            errores["hora_inicio"] = "Indique la hora de inicio."
        if (self.hora_inicio and self.hora_fin and self.hora_fin <= self.hora_inicio
                and (not self.fecha_fin or self.fecha_fin == self.fecha)):
            errores["hora_fin"] = "La hora de fin debe ser posterior a la de inicio."
        if errores:
            raise ValidationError(errores)



# =========================================================
#  NOTIFICACIONES (bandeja de cada usuario)
# =========================================================
class Notificacion(models.Model):
    """Aviso en la bandeja de un usuario.

    Tipos: copia de un mensaje que le enviaron por correo o por WhatsApp (módulo Mensajes), mensaje interno de otro
    usuario, recordatorio de una actividad del calendario, de un evento o de una asamblea, y avisos del sistema.
    'clave' evita duplicados: un mensaje o un recordatorio (actividad + días) genera una sola notificación por usuario.
    """
    CORREO, WHATSAPP, INTERNO, RECORDATORIO, SISTEMA = "C", "W", "I", "R", "S"
    TIPOS = ((CORREO, "Correo"), (WHATSAPP, "WhatsApp"), (INTERNO, "Mensaje interno"), (RECORDATORIO, "Recordatorio"),
             (SISTEMA, "Sistema"))

    organizacion = models.ForeignKey(Presbiterio, on_delete=models.CASCADE, related_name="notificaciones")
    usuario = models.ForeignKey(User, on_delete=models.CASCADE, related_name="notificaciones")
    tipo = models.CharField(max_length=1, choices=TIPOS)
    titulo = models.CharField(max_length=200)
    texto = models.TextField(blank=True, default="")
    url = models.CharField(max_length=300, blank=True, default="")
    remitente = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="notificaciones_enviadas")
    mensaje = models.ForeignKey(Mensaje, on_delete=models.SET_NULL, null=True, blank=True, related_name="notificaciones")
    respuesta_a = models.ForeignKey("self", on_delete=models.SET_NULL, null=True, blank=True, related_name="respuestas")
    fecha_aviso = models.DateField(null=True, blank=True)        # recordatorios: fecha de lo que se recuerda
    clave = models.CharField(max_length=120, null=True, blank=True)
    leida = models.BooleanField(default=False)
    leida_en = models.DateTimeField(null=True, blank=True)
    creada = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-creada", "-id"]
        indexes = [models.Index(fields=["usuario", "organizacion", "leida"], name="notificacion_bandeja")]
        constraints = [models.UniqueConstraint(fields=["usuario", "clave"], condition=models.Q(clave__isnull=False),
                                               name="notificacion_unica_por_clave")]
        verbose_name = "Notificación"
        verbose_name_plural = "Notificaciones"

    def __str__(self):
        return self.titulo
