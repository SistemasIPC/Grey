from django import forms
from .models import Votacion_mocion
from .models import Acta, ArchivoActa
from .models import ReporteAnualIglesia, ConfiPresbiterio

from datetime import date

from base.models import User, Iglesia, Categoria_iglesia

from django.contrib.auth.forms import PasswordResetForm, SetPasswordForm, UserCreationForm



class RegistroUsuarioForm(UserCreationForm):
    first_name = forms.CharField(label="Nombre", max_length=30, required=True)
    last_name = forms.CharField(label="Apellido", max_length=30, required=True)
    email = forms.EmailField(label="Correo electrónico", required=True)

    class Meta:
        model = User
        fields = ['username', 'first_name', 'last_name', 'email', 'password1', 'password2']

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["username"].label = "Usuario"
        self.fields["username"].help_text = "Con este usuario iniciará sesión. Letras, números y @ . + - _"
        self.fields["password1"].label = "Contraseña"
        self.fields["password1"].help_text = "Mínimo 8 caracteres; no use solo números ni una contraseña común."
        self.fields["password2"].label = "Confirmar contraseña"
        self.fields["password2"].help_text = ""
        ayudas = {"first_name": "given-name", "last_name": "family-name", "email": "email",
                  "username": "username", "password1": "new-password", "password2": "new-password"}
        for campo, auto in ayudas.items():
            self.fields[campo].widget.attrs["autocomplete"] = auto

    def clean_email(self):
        return self.cleaned_data["email"].strip().lower()


class VotacionMocionForm(forms.ModelForm):
    class Meta:
        model = Votacion_mocion
        fields = ['id_opcion']
        widgets = {
            'id_opcion': forms.RadioSelect()
        }


#-----------------------------------------------------------------
#                       Acta
#----------------------------------------------------------------

class ActaForm(forms.ModelForm):
    """Datos de la reunión. El número del acta lo asigna el sistema (consecutivo por órgano)."""
    class Meta:
        model = Acta
        fields = ['fecha', 'tipo_reunion', 'modalidad', 'hora_inicio', 'hora_fin', 'lugar', 'asistentes',
                  'titulo', 'asunto', 'conclusiones']
        labels = {
            "fecha": "Fecha de la reunión", "tipo_reunion": "Tipo de reunión", "hora_inicio": "Hora de inicio",
            "hora_fin": "Hora de finalización", "asistentes": "Cantidad de asistentes", "titulo": "Título",
            "asunto": "Descripción (temas tratados)", "conclusiones": "Decisiones y conclusiones",
        }
        widgets = {
            "fecha": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
            "hora_inicio": forms.TimeInput(attrs={"type": "time"}, format="%H:%M"),
            "hora_fin": forms.TimeInput(attrs={"type": "time"}, format="%H:%M"),
            "asunto": forms.Textarea(attrs={"rows": 4}),
            "conclusiones": forms.Textarea(attrs={"rows": 4}),
        }

    def clean(self):
        cleaned = super().clean()
        ini, fin = cleaned.get("hora_inicio"), cleaned.get("hora_fin")
        if ini and fin and fin <= ini:
            self.add_error("hora_fin", "La hora de finalización debe ser posterior a la de inicio.")
        return cleaned

class ArchivoActaForm(forms.ModelForm):
    class Meta:
        model = ArchivoActa
        fields = ['archivo', 'principal']


#==================================
#                        REPORTE ESTADISTICAS
#==================================

class ReporteAnualForm(forms.ModelForm):

    class Meta:
        model = ReporteAnualIglesia
        fields = "__all__"

    def __init__(self, *args, **kwargs):
        self.iglesia = kwargs.pop("iglesia", None)
        super().__init__(*args, **kwargs)

    def clean(self):
        cleaned = super().clean()
        anio = cleaned.get("anio")

        if not self.iglesia:
            raise forms.ValidationError("Iglesia no definida")

        # validar duplicado
        existe = ReporteAnualIglesia.objects.filter(
            iglesia=self.iglesia,
            anio=anio
        ).exclude(pk=self.instance.pk).exists()

        if existe:
            raise forms.ValidationError("Ya existe reporte para este año")

        # validar fecha límite
        config = ConfiPresbiterio.objects.filter(
            presbiterio=self.iglesia.presbiterio,
            anio=anio
        ).first()

        if config and date.today() > config.fecha_reporte:
            raise forms.ValidationError("La fecha de reporte ya venció")

        return cleaned


#==================================
#                        REPORTE ESTADISTICAS
#==================================


class ReporteAnualForm(forms.ModelForm):

    class Meta:
        model = ReporteAnualIglesia
        fields = [
            'anio',
            'miembros_inicio',
            'miembros_ganados',
            'miembros_perdidos',
            'miembros_final',
            'miembros_activos',
            'promedio_escuela',
            'diezmos_ofrendas',
            'aportes_presbiterio',
            'otros_gastos'
        ]
        widgets = {
            "anio": forms.Select(attrs={"class": "form-control"}),
        }

    def __init__(self, *args, **kwargs):
        self.iglesia = kwargs.pop("iglesia", None)
        super().__init__(*args, **kwargs)

        if not self.iglesia:
            return

        config = ConfiPresbiterio.objects.filter(
            presbiterio=self.iglesia.presbiterio
        ).first()

        if not config:
            return

        anio_actual = date.today().year

        # 🔹 años base
        anios = [
            anio_actual - i
            for i in range(config.cantidad_anios)
        ]

        # 🔹 años ya reportados
        anios_reportados = list(
            ReporteAnualIglesia.objects.filter(
                iglesia=self.iglesia
            ).values_list("anio", flat=True)
        )

        # 🔹 si es edición → permitir su propio año
        if self.instance and self.instance.pk:
            if self.instance.anio in anios_reportados:
                anios_reportados.remove(self.instance.anio)

        # 🔹 filtrar disponibles
        anios_disponibles = [
            a for a in anios if a not in anios_reportados
        ]


        # 🔹 asignar al select
        self.fields["anio"].choices = [(a, a) for a in anios_disponibles]



    def clean(self):
        cleaned_data = super().clean()

        anio = cleaned_data.get("anio")

        if anio and self.iglesia:

            existe = ReporteAnualIglesia.objects.filter(
                iglesia=self.iglesia,
                anio=anio
            )

            if self.instance.pk:
                existe = existe.exclude(pk=self.instance.pk)

            if existe.exists():
                raise forms.ValidationError(
                    "Ya existe un reporte para esta iglesia en ese año."
                )

        return cleaned_data



class IglesiaForm(forms.ModelForm):
    correo = forms.EmailField(
        required=True,
        error_messages={
            'invalid': 'Ingrese un correo válido.'
        }
    )

    class Meta:
        model = Iglesia
        fields = ["nombre", "categoria", "iglesia_padre", "activa","direccion","telefono","correo"]

    def __init__(self, *args, **kwargs):
        presbiterio = kwargs.pop("presbiterio", None)
        super().__init__(*args, **kwargs)

        if presbiterio:
            self.fields["categoria"].queryset = Categoria_iglesia.objects.filter(
                presbiterio=presbiterio
            )

            self.fields["iglesia_padre"].queryset = Iglesia.objects.filter(
                presbiterio=presbiterio
            ).exclude(id=self.instance.id if self.instance else None).order_by("nombre")

    def clean_iglesia_padre(self):
        padre = self.cleaned_data.get("iglesia_padre")

        if padre and self.instance and padre == self.instance:
            raise forms.ValidationError("No puede asignarse a sí misma.")

        return padre

    def clean_categoria(self):
        categoria = self.cleaned_data.get("categoria")
        if not categoria:
            raise forms.ValidationError("Debe seleccionar una categoría.")
        return categoria

#==================================
#                        SESIONES DE ASAMBLEA
#==================================
from .models import Sesion


class SesionForm(forms.ModelForm):
    class Meta:
        model = Sesion
        fields = ["nombre", "descripcion", "fecha_programada",
                  "hora_programada_inicio", "hora_programada_fin"]
        labels = {
            "descripcion": "Descripción / actividades previstas",
            "fecha_programada": "Fecha programada",
            "hora_programada_inicio": "Hora prevista de inicio",
            "hora_programada_fin": "Hora prevista de fin",
        }
        widgets = {
            "descripcion": forms.Textarea(attrs={"rows": 3}),
            "fecha_programada": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
            "hora_programada_inicio": forms.TimeInput(attrs={"type": "time"}, format="%H:%M"),
            "hora_programada_fin": forms.TimeInput(attrs={"type": "time"}, format="%H:%M"),
        }

    def __init__(self, *args, **kwargs):
        self.asamblea = kwargs.pop("asamblea")
        super().__init__(*args, **kwargs)

    def clean(self):
        cleaned = super().clean()
        fecha = cleaned.get("fecha_programada")
        h_ini = cleaned.get("hora_programada_inicio")
        h_fin = cleaned.get("hora_programada_fin")

        if fecha and not (self.asamblea.fecha_inicio <= fecha <= self.asamblea.fecha_fin):
            self.add_error(
                "fecha_programada",
                f"Debe estar entre {self.asamblea.fecha_inicio:%d/%m/%Y} y "
                f"{self.asamblea.fecha_fin:%d/%m/%Y} (fechas de la asamblea).",
            )
        if h_ini and h_fin and h_fin <= h_ini:
            self.add_error("hora_programada_fin", "Debe ser posterior a la hora de inicio.")
        return cleaned


#==================================
#                        MIEMBROS
#==================================
from django.contrib.auth.models import User as AuthUser
from django.contrib.auth.password_validation import validate_password
from .models import Miembro, Presbiterio


class MiembroForm(forms.ModelForm):
    """
    Crea/edita un miembro y su cuenta de acceso (Miembro.id_usuario):
      - si el usuario escrito ya existe, se vincula;
      - si no existe, se crea con la contraseña indicada.
    """
    usuario = forms.CharField(
        label="Usuario de acceso", max_length=150,
        help_text="Nombre de usuario con el que el miembro inicia sesión y vota. "
                  "Si no existe, se creará con la contraseña indicada abajo.",
    )
    # Se acepta con espacios al escribir ("300 123 4567"); se guarda solo con dígitos
    celular = forms.CharField(label="Celular", max_length=15)
    # Se guarda en el usuario de acceso del miembro (Miembro no tiene correo propio). Obligatorio al crear.
    correo = forms.EmailField(label="Correo electrónico", max_length=100,
                              help_text="Se usa para enviarle mensajes y recuperar su contraseña.")
    password1 = forms.CharField(
        label="Contraseña", required=False, strip=False,
        widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}),
        help_text="Solo para usuarios nuevos.",
    )
    password2 = forms.CharField(
        label="Confirmar contraseña", required=False, strip=False,
        widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}),
    )

    class Meta:
        model = Miembro
        fields = ["identificacion", "nombre", "apellido", "celular", "id_tipo", "id_estado", "presenta_informe", "observacion"]
        help_texts = {"presenta_informe": "Los ministros siempre presentan informe; marque esta opción para otros miembros."}
        labels = {
            "presenta_informe": "Presenta informe a la asamblea",
            "identificacion": "Identificación",
            "id_tipo": "Tipo de miembro",
            "id_estado": "Estado",
            "observacion": "Observación",
        }
        widgets = {"observacion": forms.Textarea(attrs={"rows": 3})}

    def __init__(self, *args, organizacion=None, **kwargs):
        self.organizacion = organizacion
        self._usuario = None
        super().__init__(*args, **kwargs)

        # En el modelo son blank=True pero null=False: en el formulario deben ser obligatorios
        for campo in ("id_tipo", "id_estado"):
            self.fields[campo].required = True
            self.fields[campo].empty_label = "Seleccione..."

        # Superusuario sin presbiterio en sesión: debe elegir la organización
        if organizacion is None:
            self.fields["organizacion"] = forms.ModelChoiceField(
                label="Organización",
                queryset=Presbiterio.objects.filter(activo=True),
                initial=self.instance.organizacion_id if self.instance.pk else None,
            )

        if self.instance.pk and self.instance.id_usuario_id:
            self.fields["usuario"].initial = self.instance.id_usuario.username
            self.fields["password1"].help_text = "Solo si cambia a un usuario que aún no existe."
            self.fields["correo"].initial = self.instance.id_usuario.email
        # Al editar no se exige (hay miembros anteriores sin correo); al crear, sí
        self.fields["correo"].required = not self.instance.pk

    def clean_correo(self):
        return (self.cleaned_data.get("correo") or "").strip().lower()

    def clean_identificacion(self):
        valor = self.cleaned_data["identificacion"].strip().upper()
        if not valor.isalnum():
            raise forms.ValidationError("Use solo letras y números, sin puntos ni espacios.")
        return valor

    def clean_celular(self):
        valor = self.cleaned_data["celular"].strip().replace(" ", "")
        if not valor.isdigit() or not 7 <= len(valor) <= 10:
            raise forms.ValidationError("Ingrese entre 7 y 10 dígitos.")
        return valor

    def clean_nombre(self):
        return self.cleaned_data["nombre"].strip().title()

    def clean_apellido(self):
        return self.cleaned_data["apellido"].strip().title()

    def clean(self):
        cleaned = super().clean()
        organizacion = self.organizacion or cleaned.get("organizacion")
        identificacion = cleaned.get("identificacion")
        username = (cleaned.get("usuario") or "").strip()
        p1, p2 = cleaned.get("password1"), cleaned.get("password2")

        # Identificación única dentro de la organización
        if organizacion and identificacion:
            dup = Miembro.objects.filter(organizacion=organizacion, identificacion=identificacion)
            if self.instance.pk:
                dup = dup.exclude(pk=self.instance.pk)
            if dup.exists():
                self.add_error("identificacion", "Ya existe un miembro con esta identificación.")

        if not username:
            return cleaned

        usuario = AuthUser.objects.filter(username=username).first()
        if usuario:
            if p1 or p2:
                self.add_error("password1", "El usuario ya existe: deje la contraseña en blanco.")
            if organizacion:
                otro = Miembro.objects.filter(organizacion=organizacion, id_usuario=usuario)
                if self.instance.pk:
                    otro = otro.exclude(pk=self.instance.pk)
                if otro.exists():
                    self.add_error("usuario", f"Este usuario ya está vinculado al miembro {otro.first()}.")
            self._usuario = usuario
        else:
            if not p1:
                self.add_error("password1", "El usuario no existe: indique una contraseña para crearlo.")
            elif p1 != p2:
                self.add_error("password2", "Las contraseñas no coinciden.")
            else:
                try:
                    validate_password(p1, AuthUser(username=username,
                                                   first_name=cleaned.get("nombre", ""),
                                                   last_name=cleaned.get("apellido", "")))
                except forms.ValidationError as e:
                    self.add_error("password1", e)
        return cleaned

    def save(self, commit=True):
        miembro = super().save(commit=False)
        correo = self.cleaned_data.get("correo") or ""
        if self._usuario is None:  # usuario nuevo
            self._usuario = AuthUser.objects.create_user(
                username=self.cleaned_data["usuario"].strip(),
                password=self.cleaned_data["password1"],
                first_name=miembro.nombre[:150],
                last_name=miembro.apellido[:150],
                email=correo,
            )
        elif correo and self._usuario.email != correo:   # usuario existente: se actualiza su correo
            self._usuario.email = correo
            self._usuario.save(update_fields=["email"])
        miembro.id_usuario = self._usuario
        miembro.organizacion = self.organizacion or self.cleaned_data["organizacion"]
        if commit:
            miembro.save()
            self.vincular(miembro)
        return miembro

    def vincular(self, miembro):
        """El usuario del miembro queda asociado a la organización (Usuario_presbiterio), con el correo al día."""
        from .organizaciones import vincular_miembro
        correo = self.cleaned_data.get("correo")
        self.usuario_presbiterio, self.vinculado = vincular_miembro(miembro, correo)
        up = self.usuario_presbiterio
        if up and correo and up.correo != correo:
            up.correo = correo
            up.save(update_fields=["correo"])


#==================================
#                        ÓRGANOS
#==================================
from .models import Organo, Tipo_organo, Estado_organo, Miembro_organo, Cargo_organo, Estado_miembro_organo, OrganoCargo


class OrganoForm(forms.ModelForm):
    class Meta:
        model = Organo
        fields = ["codigo", "descripcion", "id_tipo", "id_estado", "funcion",
                  "cantidad_miembros", "cantidad_ministro", "cantidad_ancianos",
                  "elegible_asamblea", "eleccion_por_cargo", "presenta_mocion"]
        labels = {
            "codigo": "Código",
            "descripcion": "Nombre del órgano",
            "id_tipo": "Tipo de órgano",
            "id_estado": "Estado",
            "funcion": "Función",
            "cantidad_miembros": "Cantidad de miembros",
            "cantidad_ministro": "Cantidad de ministros",
            "cantidad_ancianos": "Cantidad de ancianos",
            "presenta_mocion": "Puede presentar mociones",
            "elegible_asamblea": "Es de postulación (sus miembros se postulan y eligen en asamblea)",
            "eleccion_por_cargo": "La elección es por cargo (cada miembro se elige para un cargo específico)",
        }
        widgets = {"funcion": forms.Textarea(attrs={"rows": 3})}

    def __init__(self, *args, organizacion=None, **kwargs):
        self.organizacion = organizacion
        super().__init__(*args, **kwargs)
        org = organizacion or (self.instance.organizacion if self.instance.pk else None)

        # Tipo de órgano: catálogo propio de cada presbiterio
        self.fields["id_tipo"].queryset = Tipo_organo.objects.filter(organizacion=org) if org else Tipo_organo.objects.none()
        self.fields["id_tipo"].required = True
        self.fields["id_tipo"].empty_label = "Seleccione..."
        self.fields["id_estado"].empty_label = "Seleccione..."
        for campo in ("cantidad_miembros", "cantidad_ministro", "cantidad_ancianos"):
            self.fields[campo].required = False
            self.fields[campo].help_text = "Opcional."
        for campo in ("cantidad_ministro", "cantidad_ancianos"):
            self.fields[campo].help_text = "Opcional. Con 0 en ministros o en ancianos, el órgano es sin distingo del tipo de miembro."

        if organizacion is None and not self.instance.pk:
            # Superusuario sin presbiterio en sesión
            self.fields["organizacion"] = forms.ModelChoiceField(
                label="Organización", queryset=Presbiterio.objects.filter(activo=True))
            self.fields["id_tipo"].queryset = Tipo_organo.objects.all()

    def clean_codigo(self):
        return self.cleaned_data["codigo"].strip().upper()

    def clean(self):
        cleaned = super().clean()
        org = self.organizacion or cleaned.get("organizacion") or (self.instance.organizacion if self.instance.pk else None)
        codigo = cleaned.get("codigo")
        total = cleaned.get("cantidad_miembros")
        ministros = cleaned.get("cantidad_ministro")
        ancianos = cleaned.get("cantidad_ancianos")
        tipo = cleaned.get("id_tipo")

        if org and codigo:
            dup = Organo.objects.filter(organizacion=org, codigo=codigo)
            if self.instance.pk:
                dup = dup.exclude(pk=self.instance.pk)
            if dup.exists():
                self.add_error("codigo", "Ya existe un órgano con este código.")
        if org and tipo and tipo.organizacion_id != org.id:
            self.add_error("id_tipo", "El tipo de órgano no pertenece a esta organización.")
        if total is not None and ministros is not None and ministros > total:
            self.add_error("cantidad_ministro", "No puede ser mayor que la cantidad de miembros.")
        if total is not None and ancianos is not None and ancianos > total:
            self.add_error("cantidad_ancianos", "No puede ser mayor que la cantidad de miembros.")
        sin_distingo = ministros == 0 or ancianos == 0   # 0 en cualquiera: sin distingo del tipo de miembro
        if not sin_distingo and total is not None and ministros is not None and ancianos is not None and ministros + ancianos > total:
            self.add_error("cantidad_ancianos", f"Ministros ({ministros}) más ancianos ({ancianos}) superan "
                                                f"la cantidad de miembros ({total}).")
        if self.instance.pk:
            # No reducir por debajo de lo que ya está ocupado por miembros vigentes
            from .organos import resumen
            r = resumen(self.instance)
            for campo, actual, nombre in (("cantidad_miembros", r["vigentes"], "miembros vigentes"),
                                          ("cantidad_ministro", r["ministros"], "ministros vigentes"),
                                          ("cantidad_ancianos", r["ancianos"], "ancianos vigentes")):
                valor = cleaned.get(campo)
                if sin_distingo and campo != "cantidad_miembros":
                    continue
                if valor is not None and valor < actual:
                    self.add_error(campo, f"El órgano tiene {actual} {nombre}; finalice algunos antes de reducir la cantidad.")
        return cleaned

    def save(self, commit=True):
        organo = super().save(commit=False)
        if not organo.organizacion_id:
            organo.organizacion = self.organizacion or self.cleaned_data["organizacion"]
        if commit:
            organo.save()
        return organo


class BaseOrganoCargoFormSet(forms.BaseInlineFormSet):
    """Cargos requeridos del órgano: sin repetir cargo, sin superar la cantidad de miembros."""
    total_miembros = None   # lo asigna la vista con la cantidad de miembros del formulario del órgano

    def clean(self):
        super().clean()
        if any(self.errors):
            return
        vistos, suma = set(), 0
        for form in self.forms:
            datos = getattr(form, "cleaned_data", {})
            if not datos or datos.get("DELETE") or not datos.get("cargo"):
                continue
            cargo, cantidad = datos["cargo"], datos.get("cantidad") or 0
            if cargo.id in vistos:
                raise forms.ValidationError(f"El cargo {cargo} está repetido.")
            vistos.add(cargo.id)
            if cantidad < 1:
                form.add_error("cantidad", "Debe ser al menos 1.")
            suma += cantidad
            if self.instance.pk:
                from .organos import vigentes
                ocupados = vigentes(self.instance).filter(id_cargo=cargo).count()
                if cantidad < ocupados:
                    form.add_error("cantidad", f"Hay {ocupados} miembros vigentes con este cargo.")
        if self.total_miembros is not None and suma > self.total_miembros:
            raise forms.ValidationError(f"La suma de los cargos requeridos ({suma}) supera la cantidad de miembros "
                                        f"del órgano ({self.total_miembros}).")


OrganoCargoFormSet = forms.inlineformset_factory(
    Organo, OrganoCargo, formset=BaseOrganoCargoFormSet, fields=["cargo", "cantidad"],
    labels={"cargo": "Cargo", "cantidad": "Cantidad de miembros con este cargo"},
    extra=2, can_delete=True,
)


class MiembroOrganoForm(forms.ModelForm):
    class Meta:
        model = Miembro_organo
        fields = ["id_miembro", "id_cargo", "id_estado", "fecha_inicio", "fecha_fin", "observacion"]
        labels = {
            "id_miembro": "Miembro",
            "id_cargo": "Cargo",
            "id_estado": "Estado",
            "fecha_inicio": "Inicio del período de servicio",
            "fecha_fin": "Fin del período de servicio",
            "observacion": "Observación",
        }

    def __init__(self, *args, organo=None, **kwargs):
        self.organo = organo
        super().__init__(*args, **kwargs)
        miembros = Miembro.objects.filter(organizacion_id=organo.organizacion_id)
        activos = miembros.filter(id_estado__codigo="A")
        if self.instance.pk and self.instance.id_miembro_id:
            activos = activos | miembros.filter(pk=self.instance.id_miembro_id)   # conservar al actual
        # No se ofrecen los miembros ya asociados al órgano (con período vigente), salvo el registro que se edita
        from .organos import filtro_vigentes
        asociados = Miembro_organo.objects.filter(id_organo=organo).filter(filtro_vigentes())
        if self.instance.pk:
            asociados = asociados.exclude(pk=self.instance.pk)
        self.fields["id_miembro"].queryset = activos.exclude(
            id__in=asociados.values_list("id_miembro_id", flat=True)).distinct()
        self.fields["id_miembro"].error_messages["invalid_choice"] = (
            "Este miembro ya está asociado al órgano o no está disponible.")
        self.fields["id_miembro"].required = True
        self.fields["id_cargo"].required = True

    def clean(self):
        from .organos import es_vigente, filtro_vigentes, hoy
        cleaned = super().clean()
        miembro = cleaned.get("id_miembro")
        inicio, fin = cleaned.get("fecha_inicio"), cleaned.get("fecha_fin")

        if inicio and fin and fin < inicio:
            self.add_error("fecha_fin", "Debe ser igual o posterior al inicio del período.")
        if not (miembro and inicio):
            return cleaned

        sera_vigente = fin is None or fin > hoy()
        otros = Miembro_organo.objects.filter(id_organo=self.organo)
        if self.instance.pk:
            otros = otros.exclude(pk=self.instance.pk)

        if sera_vigente and otros.filter(id_miembro=miembro).filter(filtro_vigentes()).exists():
            self.add_error("id_miembro", "Este miembro ya tiene un período vigente en el órgano.")

        # Cupos: solo cuentan los registros vigentes (este se compara contra los demás vigentes)
        if sera_vigente:
            from .organos import cupos_por_cargo, es_anciano, es_ministro
            demas = list(otros.filter(filtro_vigentes()).select_related("id_miembro__id_tipo"))
            o = self.organo
            if o.cantidad_miembros is not None and len(demas) >= o.cantidad_miembros:
                self.add_error(None, f"El órgano ya tiene sus {o.cantidad_miembros} miembros vigentes. "
                                     "Finalice el período de alguno o aumente la cantidad del órgano.")
            distingue = not o.sin_distingo_tipo
            if distingue and o.cantidad_ministro is not None and es_ministro(miembro) \
                    and sum(es_ministro(x.id_miembro) for x in demas) >= o.cantidad_ministro:
                self.add_error("id_miembro", f"El órgano ya tiene sus {o.cantidad_ministro} ministros.")
            if distingue and o.cantidad_ancianos is not None and es_anciano(miembro) \
                    and sum(es_anciano(x.id_miembro) for x in demas) >= o.cantidad_ancianos:
                self.add_error("id_miembro", f"El órgano ya tiene sus {o.cantidad_ancianos} ancianos.")
            cargo = cleaned.get("id_cargo")
            cupo = cupos_por_cargo(o).get(cargo.id) if cargo else None
            if cupo is not None and sum(x.id_cargo_id == cargo.id for x in demas) >= cupo:
                self.add_error("id_cargo", f"El cargo {cargo} ya tiene sus {cupo} miembro{'s' if cupo != 1 else ''}.")
        return cleaned

    def save(self, commit=True):
        mo = super().save(commit=False)
        mo.id_organo = self.organo
        if commit:
            mo.save()
        return mo


#==================================
#                CONFIGURACIÓN DEL PRESBITERIO
#==================================

class ConfiPresbiterioForm(forms.ModelForm):
    class Meta:
        model = ConfiPresbiterio
        fields = ["fecha_reporte", "cantidad_anios", "periodo_miembros_organo",
                  "tipo_votacion_postulacion", "voto_limitado", "imagen_banner_presbiterio", "altura_banner", "logo_presbiterio",
                  "registros_por_pagina", "remitente_nombre", "correo_respuesta", "indicativo_whatsapp",
                  "aviso_inscripcion_correo", "aviso_inscripcion_whatsapp", "aviso_evento_asunto", "aviso_evento_texto",
                  "aviso_asamblea_asunto", "aviso_asamblea_texto", "dias_recordatorio"]
        labels = {
            "fecha_reporte": "Fecha límite del reporte estadístico anual",
            "cantidad_anios": "Años que se muestran en las estadísticas",
            "periodo_miembros_organo": "Período de los miembros de un órgano (años)",
            "tipo_votacion_postulacion": "Tipo de votación para las postulaciones",
            "voto_limitado": "Cantidad de votos en voto limitado",
            "imagen_banner_presbiterio": "Imagen del banner",
            "altura_banner": "Altura del banner",
            "logo_presbiterio": "Logo de la organización",
            "registros_por_pagina": "Registros por página en los listados",
            "remitente_nombre": "Nombre del remitente de los correos",
            "correo_respuesta": "Correo para respuestas",
            "indicativo_whatsapp": "Indicativo del país para WhatsApp",
            "aviso_inscripcion_correo": "Enviar la confirmación por correo",
            "aviso_inscripcion_whatsapp": "Dejar la confirmación por WhatsApp en «WhatsApp por enviar»",
            "aviso_evento_asunto": "Asunto (eventos)",
            "aviso_evento_texto": "Texto (eventos)",
            "aviso_asamblea_asunto": "Asunto (asambleas)",
            "aviso_asamblea_texto": "Texto (asambleas)",
            "dias_recordatorio": "Recordar con estos días de anticipación",
        }
        help_texts = {
            "remitente_nombre": "Así aparece quien envía. Vacío: el nombre de la organización.",
            "correo_respuesta": "Si alguien responde un correo, la respuesta llega aquí.",
            "indicativo_whatsapp": "Se antepone a los celulares locales (p. ej. 57 para Colombia), sin el signo +.",
            "periodo_miembros_organo": "Duración de un período de servicio. Se usa para sugerir la fecha de fin "
                                       "al registrar un miembro en un órgano.",
            "voto_limitado": "Cuántos candidatos puede elegir cada votante. Solo aplica al voto limitado.",
            "dias_recordatorio": "Días antes, separados por coma (p. ej. 7,1; 0 es el mismo día). Se usan para las "
                                 "actividades del calendario, los eventos en que la persona está inscrita y las "
                                 "asambleas en que es asistente. Vacío: no se envían recordatorios.",
            "imagen_banner_presbiterio": "Se muestra en la página de registro de usuarios del presbiterio. "
                                         "JPG, PNG o WebP, máximo 3 MB.",
        }
        widgets = {
            "fecha_reporte": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
            "tipo_votacion_postulacion": forms.RadioSelect,
            "imagen_banner_presbiterio": forms.ClearableFileInput(attrs={"accept": ".jpg,.jpeg,.png,.webp"}),
            "logo_presbiterio": forms.ClearableFileInput(attrs={"accept": ".jpg,.jpeg,.png,.webp"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["altura_banner"].required = False
        self.fields["registros_por_pagina"].required = False
        self.fields["indicativo_whatsapp"].required = False
        from . import mensajes as reglas_mensajes
        ejemplos = {"aviso_evento_asunto": reglas_mensajes.AVISO_EVENTO_ASUNTO, "aviso_evento_texto": reglas_mensajes.AVISO_EVENTO_TEXTO,
                    "aviso_asamblea_asunto": reglas_mensajes.AVISO_ASAMBLEA_ASUNTO,
                    "aviso_asamblea_texto": reglas_mensajes.AVISO_ASAMBLEA_TEXTO}
        for campo, ejemplo in ejemplos.items():
            self.fields[campo].widget.attrs["placeholder"] = ejemplo
            self.fields[campo].widget.attrs["style"] = "width:100%"
            if campo.endswith("texto"):
                self.fields[campo].widget.attrs["rows"] = 6
        self.fields["aviso_evento_texto"].help_text = ("Vacío: el texto predeterminado (el que se ve en gris). Variables: {nombre}, "
                                                      "{evento}, {codigo}, {fecha}, {horario}, {lugar}, {enlace}, {organizacion}.")
        self.fields["aviso_asamblea_texto"].help_text = ("Vacío: el texto predeterminado. Variables: {nombre}, {asamblea}, "
                                                        "{dias}, {fecha}, {organizacion}.")

    def clean_dias_recordatorio(self):
        from . import notificaciones
        return notificaciones.validar_dias(self.cleaned_data.get("dias_recordatorio"))

    def clean_indicativo_whatsapp(self):
        valor = (self.cleaned_data.get("indicativo_whatsapp") or "").strip().lstrip("+")
        if not valor:
            return "57"
        if not valor.isdigit():
            raise forms.ValidationError("Solo números, p. ej. 57.")
        return valor

    def clean_registros_por_pagina(self):
        n = self.cleaned_data.get("registros_por_pagina")
        return ConfiPresbiterio.REGISTROS_POR_PAGINA_PREDETERMINADO if n in (None, "") else n

    def clean_altura_banner(self):
        altura = self.cleaned_data.get("altura_banner")
        return ConfiPresbiterio.ALTURA_BANNER_PREDETERMINADA if altura in (None, "") else altura

    LOGO_MAXIMO_MB = 1
    LOGO_EXTENSIONES = (".jpg", ".jpeg", ".png", ".webp")

    def clean_logo_presbiterio(self):
        logo = self.cleaned_data.get("logo_presbiterio")
        if logo and hasattr(logo, "content_type"):
            if not logo.name.lower().endswith(self.LOGO_EXTENSIONES):
                raise forms.ValidationError("Use una imagen JPG, PNG o WebP.")
            if logo.size > self.LOGO_MAXIMO_MB * 1024 * 1024:
                raise forms.ValidationError(f"El logo supera {self.LOGO_MAXIMO_MB} MB.")
        return logo

    BANNER_MAXIMO_MB = 3
    BANNER_EXTENSIONES = (".jpg", ".jpeg", ".png", ".webp")

    def clean_imagen_banner_presbiterio(self):
        imagen = self.cleaned_data.get("imagen_banner_presbiterio")
        # Solo se valida un archivo recién subido (no el que ya estaba guardado)
        if imagen and hasattr(imagen, "content_type"):
            if not imagen.name.lower().endswith(self.BANNER_EXTENSIONES):
                raise forms.ValidationError("Use una imagen JPG, PNG o WebP.")
            if imagen.size > self.BANNER_MAXIMO_MB * 1024 * 1024:
                raise forms.ValidationError(f"La imagen supera {self.BANNER_MAXIMO_MB} MB.")
        return imagen

    def clean(self):
        cleaned = super().clean()
        for campo, nombre in (("cantidad_anios", "La cantidad de años"), ("periodo_miembros_organo", "El período")):
            valor = cleaned.get(campo)
            if valor is not None and valor < 1:
                self.add_error(campo, f"{nombre} debe ser al menos 1.")
        if cleaned.get("tipo_votacion_postulacion") == ConfiPresbiterio.VOTO_LIMITADO:
            votos = cleaned.get("voto_limitado")
            if votos is None or votos < 2:
                self.add_error("voto_limitado", "En el voto limitado cada votante elige varios candidatos: indique al menos 2.")
        return cleaned


#==================================
#                ASAMBLEA
#==================================
from .models import Asamblea


class AsambleaForm(forms.ModelForm):
    class Meta:
        model = Asamblea
        fields = ['numero', 'id_tipo', 'titulo', 'descripcion', 'fecha_inicio', 'fecha_fin',
                  'hora_inicio', 'hora_fin', 'finalizada', 'id_estado', 'id_modalidad']
        labels = {
            "numero": "Número", "titulo": "Título", "descripcion": "Descripción",
            "fecha_inicio": "Fecha de inicio", "fecha_fin": "Fecha de finalización",
            "hora_inicio": "Hora de inicio", "hora_fin": "Hora de finalización",
            "finalizada": "Finalizada", "id_estado": "Estado", "id_modalidad": "Modalidad",
            "id_tipo": "Tipo de asamblea",
        }
        widgets = {
            "descripcion": forms.Textarea(attrs={"rows": 3}),
            "fecha_inicio": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
            "fecha_fin": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
            "hora_inicio": forms.TimeInput(attrs={"type": "time"}, format="%H:%M"),
            "hora_fin": forms.TimeInput(attrs={"type": "time"}, format="%H:%M"),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        from . import tipos_asamblea
        self.fields["id_tipo"].queryset = tipos_asamblea.asegurar()
        self.fields["id_tipo"].required = True
        self.fields["id_tipo"].empty_label = None
        if not self.instance.pk and not self.initial.get("id_tipo"):
            self.initial["id_tipo"] = tipos_asamblea.ordinaria().pk

    def clean(self):
        cleaned = super().clean()
        ini, fin = cleaned.get("fecha_inicio"), cleaned.get("fecha_fin")
        if ini and fin and fin < ini:
            self.add_error("fecha_fin", "La fecha de finalización no puede ser anterior a la de inicio.")
        hi, hf = cleaned.get("hora_inicio"), cleaned.get("hora_fin")
        if ini and fin and ini == fin and hi and hf and hf <= hi:
            self.add_error("hora_fin", "La hora de finalización debe ser posterior a la de inicio.")
        return cleaned


#-----------------------------------------------------------------
#                 ORGANIZACIONES (General / Sínodo / Presbiterio)
#----------------------------------------------------------------
from .models import Presbiterio


class PresbiterioForm(forms.ModelForm):
    """Alta y edición de una organización. El código y el token los genera el sistema."""

    class Meta:
        model = Presbiterio
        fields = ["tipo", "organizacion_padre", "nombre", "descripcion", "direccion", "telefono", "correo", "activo"]
        labels = {"organizacion_padre": "Organización padre", "nombre": "Nombre", "descripcion": "Descripción",
                  "direccion": "Dirección", "telefono": "Teléfono", "correo": "Correo electrónico", "activo": "Activa"}
        widgets = {"descripcion": forms.Textarea(attrs={"rows": 3}), "direccion": forms.Textarea(attrs={"rows": 2}),
                   "correo": forms.EmailInput()}
        help_texts = {"organizacion_padre": "Un Sínodo depende de una organización General; un Presbiterio, de un Sínodo."}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        qs = Presbiterio.objects.filter(tipo__in=["G", "S"]).order_by("tipo", "nombre")
        if self.instance.pk:
            qs = qs.exclude(pk=self.instance.pk)
        self.fields["organizacion_padre"].queryset = qs
        self.fields["organizacion_padre"].label_from_instance = lambda o: f"{o.get_tipo_display()} · {o.nombre}"
        self.fields["organizacion_padre"].required = False
        self.fields["correo"] = forms.EmailField(label="Correo electrónico", required=False, max_length=100)
        if self.instance.pk:
            self.fields["correo"].initial = self.instance.correo

    def clean_nombre(self):
        nombre = " ".join(self.cleaned_data["nombre"].split())
        qs = Presbiterio.objects.filter(nombre__iexact=nombre, tipo=self.cleaned_data.get("tipo"))
        if self.instance.pk:
            qs = qs.exclude(pk=self.instance.pk)
        if qs.exists():
            raise forms.ValidationError("Ya existe una organización de ese tipo con ese nombre.")
        return nombre

    def clean(self):
        datos = super().clean()
        tipo = datos.get("tipo")
        if self.instance.pk and tipo and tipo != self.instance.tipo and self.instance.dependencias.exists():
            self.add_error("tipo", "No se puede cambiar el tipo: la organización tiene organizaciones dependientes.")
        if tipo == "G":
            datos["organizacion_padre"] = None   # una General nunca tiene padre
            self.instance.organizacion_padre = None
        return datos


class DatosPresbiterioForm(forms.ModelForm):
    """Datos de contacto que puede editar el superusuario del propio presbiterio."""

    class Meta:
        model = Presbiterio
        fields = ["descripcion", "direccion", "telefono", "correo"]
        labels = {"descripcion": "Descripción", "direccion": "Dirección", "telefono": "Teléfono", "correo": "Correo electrónico"}
        widgets = {"descripcion": forms.Textarea(attrs={"rows": 3}), "direccion": forms.Textarea(attrs={"rows": 2})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["correo"] = forms.EmailField(label="Correo electrónico", required=False, max_length=100,
                                                 initial=self.instance.correo)


#==================================
#                        CONSISTORIOS
#==================================
from .models import Estado_miembro


class MiembroConsistorioForm(MiembroForm):
    """
    Crea un anciano para ingresarlo al consistorio: el tipo (anciano) y el estado (activo) los pone el sistema.
    Igual que en Miembros, si el usuario de acceso no existe se crea con la contraseña indicada.
    """
    correo = forms.EmailField(label="Correo electrónico", required=False, max_length=100)

    def __init__(self, *args, organizacion=None, tipo=None, **kwargs):
        super().__init__(*args, organizacion=organizacion, **kwargs)
        for campo in ("id_tipo", "id_estado", "presenta_informe"):
            self.fields.pop(campo, None)
        self.instance.id_tipo = tipo
        self.instance.id_estado = Estado_miembro.objects.filter(codigo="A").first()
        self.fields["usuario"].help_text = ("Con este usuario el anciano inicia sesión en el presbiterio. "
                                            "Si no existe, se creará con la contraseña indicada.")

    def clean(self):
        cleaned = super().clean()
        if self.instance.id_tipo_id is None:
            raise forms.ValidationError("No existe el tipo de miembro «Anciano» en el catálogo.")
        if self.instance.id_estado_id is None:
            raise forms.ValidationError("No existe el estado de miembro «Activo» (código A) en el catálogo.")
        return cleaned

    def save(self, commit=True):
        miembro = super().save(commit=False)
        if commit:
            miembro.save()
            self.vincular(miembro)
        return miembro


#==================================
#                REGISTRO PÚBLICO POR ENLACE (miembros e inscripción a asambleas)
#==================================
DIAS_SEMANA = ("lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo")
MESES_ES = ("enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre",
            "noviembre", "diciembre")


def fecha_larga(f):
    return f"{DIAS_SEMANA[f.weekday()].capitalize()} {f.day} de {MESES_ES[f.month - 1]} de {f.year}"


class MiembroRegistroForm(MiembroForm):
    """
    Registro público de un miembro: la persona indica su tipo (ministro, anciano...); queda activa y su usuario
    asociado a la organización. A diferencia del módulo de Miembros, NO permite usar un usuario que ya existe
    (en una página pública eso permitiría tomar la cuenta de otra persona).
    """
    def __init__(self, *args, organizacion=None, identificacion=None, **kwargs):
        super().__init__(*args, organizacion=organizacion, **kwargs)
        self.fields["correo"].required = False   # páginas públicas: no se bloquea a quien no tenga correo
        self.fields["correo"].help_text = ""
        for campo in ("id_estado", "presenta_informe", "observacion"):
            self.fields.pop(campo, None)
        self.instance.id_estado = Estado_miembro.objects.filter(codigo="A").first()
        self.fields["usuario"].help_text = "Con este usuario iniciará sesión en el sistema."
        self.fields["password1"].required = self.fields["password2"].required = True
        self.fields["password1"].help_text = ""
        if identificacion:   # inscripción a asamblea: la identificación ya se digitó en el paso anterior
            self.fields["identificacion"].initial = identificacion
            self.fields["identificacion"].disabled = True

    def clean(self):
        cleaned = super().clean()
        # Se lee lo digitado: si la clase base ya marcó un error en «usuario», ese campo sale de cleaned_data
        username = (self.data.get(self.add_prefix("usuario")) or "").strip()
        if username and AuthUser.objects.filter(username__iexact=username).exists():
            for campo in ("usuario", "password1"):   # los avisos de la clase base no aplican a un registro público
                self._errors.pop(campo, None)
            cleaned.pop("usuario", None)
            self.add_error("usuario", "Ese nombre de usuario ya existe: elija otro.")
        if self.instance.id_estado_id is None:
            raise forms.ValidationError("No existe el estado de miembro «Activo» (código A) en el catálogo.")
        return cleaned

    def save(self, commit=True):
        miembro = super().save(commit=False)
        correo = self.cleaned_data.get("correo")
        if correo and not miembro.id_usuario.email:
            miembro.id_usuario.email = correo
            miembro.id_usuario.save(update_fields=["email"])
        if commit:
            miembro.save()
            self.vincular(miembro)
        return miembro


class InscripcionAsambleaForm(forms.Form):
    dias = forms.TypedMultipleChoiceField(label="¿Qué días asistirá?", widget=forms.CheckboxSelectMultiple,
                                          coerce=date.fromisoformat,
                                          error_messages={"required": "Indique al menos un día al que asistirá.",
                                                          "invalid_choice": "Elija solo días de la asamblea."})
    contraindicaciones = forms.CharField(
        label="Contraindicaciones de asistencia", required=False, max_length=1000,
        widget=forms.Textarea(attrs={"rows": 3, "placeholder": "Ej.: llegaré tarde el primer día, condición de salud, movilidad reducida…"}))
    recomendaciones = forms.CharField(
        label="Recomendaciones", required=False, max_length=1000,
        widget=forms.Textarea(attrs={"rows": 3, "placeholder": "Sugerencias para la organización de la asamblea"}))

    def __init__(self, *args, fechas=(), **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["dias"].choices = [(f.isoformat(), fecha_larga(f)) for f in fechas]
        if len(fechas) == 1:
            self.fields["dias"].initial = [fechas[0].isoformat()]


#==================================
#                MENÚ Y ACCESOS
#==================================
from . import accesos as reglas_accesos
from .models import AccesoCargo, Cargo_organo, PerfilUsuario


def _choices_modulos(claves):
    return [(sec, [(c, n) for c, n in mods]) for sec, mods in reglas_accesos.por_seccion(claves)]


class ModulosField(forms.MultipleChoiceField):
    widget = forms.CheckboxSelectMultiple


class ModulosOrganizacionForm(forms.Form):
    habilitados = ModulosField(label="Módulos habilitados", required=False)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["habilitados"].choices = _choices_modulos(None)


class PerfilUsuarioForm(forms.ModelForm):
    modulos = ModulosField(label="Módulos del perfil", required=False)

    class Meta:
        model = PerfilUsuario
        fields = ["nombre", "descripcion", "modulos"]
        labels = {"nombre": "Nombre del perfil", "descripcion": "Descripción"}

    def __init__(self, *args, presbiterio=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.presbiterio = presbiterio
        self.fields["modulos"].choices = _choices_modulos(reglas_accesos.habilitados(presbiterio.id))
        self.fields["nombre"].widget.attrs["placeholder"] = "Ej.: Secretaría, Mesa de votación, Consulta"

    def clean_nombre(self):
        nombre = " ".join(self.cleaned_data["nombre"].split())
        qs = PerfilUsuario.objects.filter(presbiterio=self.presbiterio, nombre__iexact=nombre)
        if self.instance.pk:
            qs = qs.exclude(pk=self.instance.pk)
        if qs.exists():
            raise forms.ValidationError("Ya existe un perfil con ese nombre.")
        return nombre

    def save(self, commit=True):
        perfil = super().save(commit=False)
        perfil.presbiterio = self.presbiterio
        perfil.modulos = reglas_accesos.limpiar(self.cleaned_data["modulos"])
        if commit:
            perfil.save()
        return perfil


class UsuarioAccesosForm(forms.Form):
    perfil = forms.ModelChoiceField(label="Perfil", queryset=PerfilUsuario.objects.none(), required=False,
                                    empty_label="Sin perfil (sin acceso por perfil)")
    modulos_extra = ModulosField(label="Módulos extra para este usuario", required=False)

    def __init__(self, *args, presbiterio=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["perfil"].queryset = PerfilUsuario.objects.filter(presbiterio=presbiterio)
        self.fields["modulos_extra"].choices = _choices_modulos(reglas_accesos.habilitados(presbiterio.id))


class AccesoCargoForm(forms.Form):
    modulo = forms.ChoiceField(label="Módulo")
    organo = forms.ModelChoiceField(label="Órgano", queryset=Organo.objects.none())
    cargo = forms.ModelChoiceField(label="Cargo", queryset=Cargo_organo.objects.all().order_by("descripcion"))

    def __init__(self, *args, presbiterio=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.presbiterio = presbiterio
        self.fields["modulo"].choices = [("", "Seleccione…")] + _choices_modulos(reglas_accesos.habilitados(presbiterio.id))
        self.fields["organo"].queryset = Organo.objects.filter(organizacion=presbiterio).order_by("descripcion")

    def clean(self):
        d = super().clean()
        if d.get("modulo") and d.get("organo") and d.get("cargo") and AccesoCargo.objects.filter(
                modulo=d["modulo"], organo=d["organo"], cargo=d["cargo"]).exists():
            raise forms.ValidationError("Ese órgano y cargo ya tienen acceso a ese módulo.")
        return d


#==================================
#                CAMBIAR CONTRASEÑA
#==================================
from django.contrib.auth.forms import PasswordChangeForm


class CambiarContrasenaForm(PasswordChangeForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        textos = {"old_password": ("Contraseña actual", "", "current-password"),
                  "new_password1": ("Nueva contraseña", "Mínimo 8 caracteres; no use solo números, su usuario ni una contraseña común.",
                                    "new-password"),
                  "new_password2": ("Confirmar nueva contraseña", "", "new-password")}
        for campo, (etiqueta, ayuda, auto) in textos.items():
            self.fields[campo].label, self.fields[campo].help_text = etiqueta, ayuda
            self.fields[campo].widget.attrs.update({"autocomplete": auto})
        self.fields["old_password"].widget.attrs["autofocus"] = True
        self.error_messages = {**self.error_messages,
                               "password_incorrect": "La contraseña actual no es correcta.",
                               "password_mismatch": "Las dos contraseñas nuevas no coinciden."}

    def clean_new_password1(self):
        nueva = self.cleaned_data.get("new_password1")
        if nueva and self.user.check_password(nueva):
            raise forms.ValidationError("La nueva contraseña debe ser distinta de la actual.")
        return nueva


#==================================
#                INGRESO (login)
#==================================
from django.contrib.auth.forms import AuthenticationForm


class IngresoForm(AuthenticationForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["username"].label = "Usuario"
        self.fields["password"].label = "Contraseña"
        self.fields["username"].widget.attrs.update({"autocomplete": "username", "autofocus": True, "placeholder": "Su usuario"})
        self.fields["password"].widget.attrs.update({"autocomplete": "current-password", "placeholder": "Su contraseña"})
        self.error_messages = {**self.error_messages,
                               "invalid_login": "Usuario o contraseña incorrectos. Revise mayúsculas y minúsculas.",
                               "inactive": "Esta cuenta está deshabilitada."}

    def confirm_login_allowed(self, user):
        """Además de la cuenta activa, el usuario debe estar activo en al menos una organización activa."""
        super().confirm_login_allowed(user)
        from .accesos import tiene_acceso_activo
        if not tiene_acceso_activo(user):
            raise forms.ValidationError(
                "Su usuario está inactivo en la organización. Comuníquese con el superusuario de su organización.",
                code="sin_organizacion")


class RecuperarContrasenaForm(PasswordResetForm):
    """Se acepta el usuario o el correo; el enlace llega al correo registrado en el usuario."""
    email = forms.CharField(label="Usuario o correo electrónico", max_length=254,
                            widget=forms.TextInput(attrs={"autocomplete": "username", "autofocus": True,
                                                          "placeholder": "Su usuario o su correo"}))

    def get_users(self, valor):
        from django.db.models import Q
        valor = (valor or "").strip()
        if not valor:
            return []
        activos = AuthUser._default_manager.filter(is_active=True).exclude(email="")
        candidatos = list(activos.filter(Q(username__iexact=valor) | Q(email__iexact=valor)))
        if not candidatos:   # SQLite no compara sin distinguir mayúsculas las letras con tilde («É» y «é»)
            clave = valor.casefold()
            candidatos = [u for u in activos.only("id", "username", "email", "password", "is_active")
                          if u.username.casefold() == clave or u.email.casefold() == clave]
        return [u for u in candidatos if u.has_usable_password()]


class NuevaContrasenaForm(SetPasswordForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["new_password1"].label = "Nueva contraseña"
        self.fields["new_password2"].label = "Confirmar la nueva contraseña"
        self.fields["new_password1"].help_text = "Al menos 8 caracteres; no use solo números ni datos personales."
        for campo in ("new_password1", "new_password2"):
            self.fields[campo].widget.attrs["autocomplete"] = "new-password"
        self.error_messages = {**self.error_messages, "password_mismatch": "Las contraseñas no coinciden."}


#==================================
#           EVENTOS
#==================================
from django.db.models import Q
from .models import TipoEvento, EventoGeneral, Evento, Tipo_miembro, Organo as _Organo

_FECHA = lambda: forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d")
_HORA = lambda: forms.TimeInput(attrs={"type": "time"}, format="%H:%M")


class TipoEventoForm(forms.ModelForm):
    class Meta:
        model = TipoEvento
        fields = ["nombre"]
        labels = {"nombre": "Nuevo tipo de evento"}
        widgets = {"nombre": forms.TextInput(attrs={"placeholder": "Ej.: Retiro, Congreso, Taller"})}

    def __init__(self, *args, organizacion=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.organizacion = organizacion

    def clean_nombre(self):
        nombre = " ".join(self.cleaned_data["nombre"].split())
        if TipoEvento.objects.filter(organizacion=self.organizacion, nombre__iexact=nombre).exclude(pk=self.instance.pk).exists():
            raise forms.ValidationError("Ya existe un tipo de evento con ese nombre.")
        return nombre


class EventoGeneralForm(forms.ModelForm):
    condiciones_texto = forms.CharField(
        label="Condiciones del evento", required=False, widget=forms.Textarea(attrs={"rows": 5}),
        help_text="Una condición por línea. Cada evento del órgano marcará cuáles cumplirá.")

    class Meta:
        model = EventoGeneral
        fields = ["nombre", "tipo", "organo", "descripcion", "capacidad", "cantidad", "publico",
                  "tipos_miembro", "fecha_inicio", "fecha_fin", "recurrente", "frecuencia", "activo"]
        widgets = {"descripcion": forms.Textarea(attrs={"rows": 3}), "fecha_inicio": _FECHA(), "fecha_fin": _FECHA(),
                   "tipos_miembro": forms.CheckboxSelectMultiple}

    def __init__(self, *args, organizacion=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.organizacion = organizacion
        self.fields["tipo"].queryset = TipoEvento.objects.filter(organizacion=organizacion).filter(
            Q(activo=True) | Q(pk=self.instance.tipo_id)) if self.instance.pk else \
            TipoEvento.objects.filter(organizacion=organizacion, activo=True)
        self.fields["organo"].queryset = _Organo.objects.filter(organizacion=organizacion).order_by("descripcion")
        self.fields["tipos_miembro"].queryset = Tipo_miembro.objects.order_by("descripcion")
        self.fields["frecuencia"].choices = [("", "—")] + list(EventoGeneral.FRECUENCIAS)
        self.fields["cantidad"].min_value = 1
        if self.instance.pk:
            self.initial["condiciones_texto"] = "\n".join(self.instance.condiciones.values_list("texto", flat=True))

    def clean(self):
        d = super().clean()
        if d.get("cantidad") is not None and d["cantidad"] < 1:
            self.add_error("cantidad", "Debe ser al menos 1.")
        if d.get("capacidad") is not None and d["capacidad"] < 1:
            self.add_error("capacidad", "Déjela vacía para no tener límite, o indique al menos 1.")
        if d.get("fecha_inicio") and d.get("fecha_fin") and d["fecha_fin"] < d["fecha_inicio"]:
            self.add_error("fecha_fin", "No puede ser anterior a la fecha de inicio.")
        if d.get("recurrente") and not d.get("frecuencia"):
            self.add_error("frecuencia", "Indique cada cuánto se repite.")
        if not d.get("recurrente"):
            d["frecuencia"] = ""
        if d.get("publico"):
            d["tipos_miembro"] = Tipo_miembro.objects.none()
        if self.instance.pk and d.get("fecha_inicio"):
            fuera = self.instance.eventos.filter(cancelado=False).filter(
                Q(fecha_inicio__lt=d["fecha_inicio"]) | (Q(fecha_fin__gt=d["fecha_fin"]) if d.get("fecha_fin") else Q(pk=None)))
            if fuera.exists():
                self.add_error("fecha_inicio", f"Hay {fuera.count()} evento(s) del órgano fuera de esta vigencia.")
        if self.instance.pk and d.get("capacidad") is not None:
            mayor = self.instance.eventos.filter(cancelado=False, capacidad__gt=d["capacidad"])
            if mayor.exists():
                self.add_error("capacidad", f"Hay {mayor.count()} evento(s) con capacidad mayor; ajústelos primero.")
        return d


class EventoForm(forms.ModelForm):
    hora_inicio = forms.TimeField(label="Hora de inicio (todos los días)", required=False, widget=_HORA())
    hora_fin = forms.TimeField(label="Hora de fin (todos los días)", required=False, widget=_HORA())
    condiciones_propias_texto = forms.CharField(
        label="Condiciones propias de este evento", required=False, widget=forms.Textarea(attrs={"rows": 3}),
        help_text="Una por línea (además de las del evento general que marque).")
    quitar_imagen = forms.BooleanField(label="Quitar la imagen", required=False)

    IMAGEN_MAXIMO_MB = 3
    IMAGEN_EXTENSIONES = (".jpg", ".jpeg", ".png", ".webp")

    class Meta:
        model = Evento
        fields = ["general", "nombre", "descripcion", "lugar", "fecha_inicio", "fecha_fin", "capacidad", "imagen",
                  "condiciones", "inscripcion_abierta", "activo"]
        widgets = {"descripcion": forms.Textarea(attrs={"rows": 3}), "fecha_inicio": _FECHA(), "fecha_fin": _FECHA(),
                   "condiciones": forms.CheckboxSelectMultiple, "imagen": forms.ClearableFileInput(attrs={"accept": "image/*"})}

    def __init__(self, *args, generales=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["general"].queryset = generales
        self.fields["general"].empty_label = "Seleccione…"
        self.fields["nombre"].required = False
        self.fields["nombre"].help_text = "Vacío: el nombre del evento general."
        self.fields["imagen"].widget = forms.FileInput(attrs={"accept": "image/*"})
        if self.instance.pk:
            self.fields["general"].disabled = True
            general = self.instance.general
            dias = list(self.instance.dias.all())
            if dias:
                self.initial.setdefault("hora_inicio", dias[0].hora_inicio)
                self.initial.setdefault("hora_fin", dias[0].hora_fin)
            self.initial["condiciones_propias_texto"] = "\n".join(
                self.instance.condiciones_propias.values_list("texto", flat=True))
        else:
            general = generales.filter(pk=self.data.get("general") or self.initial.get("general")).first() \
                if generales is not None else None
        self.general_elegido = general
        from .models import CondicionEvento
        self.fields["condiciones"].queryset = CondicionEvento.objects.filter(general=general) if general \
            else CondicionEvento.objects.none()
        self.fields["condiciones"].label = "Condiciones del evento general que se cumplirán"

    def clean_imagen(self):
        imagen = self.cleaned_data.get("imagen")
        if imagen and hasattr(imagen, "content_type"):
            if not imagen.name.lower().endswith(self.IMAGEN_EXTENSIONES):
                raise forms.ValidationError("Use una imagen JPG, PNG o WebP.")
            if imagen.size > self.IMAGEN_MAXIMO_MB * 1024 * 1024:
                raise forms.ValidationError(f"La imagen supera {self.IMAGEN_MAXIMO_MB} MB.")
        return imagen

    def clean(self):
        from . import eventos as reglas_eventos
        d = super().clean()
        general = d.get("general") or self.instance.general if self.instance.pk else d.get("general")
        if general:
            d["condiciones"] = [c for c in (d.get("condiciones") or []) if c.general_id == general.id]
            if not d.get("nombre"):
                d["nombre"] = general.nombre
            if d.get("capacidad") is not None and d["capacidad"] < 1:
                self.add_error("capacidad", "Déjela vacía para usar la del evento general, o indique al menos 1.")
            if not self.errors:
                propuesto = Evento(pk=self.instance.pk, general=general, fecha_inicio=d.get("fecha_inicio"),
                                   fecha_fin=d.get("fecha_fin"), capacidad=d.get("capacidad"),
                                   cancelado=self.instance.cancelado)
                try:
                    reglas_eventos.validar_evento(propuesto, general)
                except forms.ValidationError as e:
                    for campo, mensajes in e.message_dict.items():
                        self.add_error(campo if campo in self.fields else None, mensajes)
        if d.get("hora_inicio") and d.get("hora_fin") and d["hora_fin"] <= d["hora_inicio"]:
            self.add_error("hora_fin", "Debe ser posterior a la hora de inicio.")
        return d


class IdentificacionEventoForm(forms.Form):
    identificacion = forms.CharField(label="Número de identificación", max_length=20)


class ParticularEventoForm(forms.Form):
    nombre = forms.CharField(label="Nombre", max_length=100)
    apellido = forms.CharField(label="Apellido", max_length=100)
    celular = forms.CharField(label="Celular", max_length=20, required=False)
    correo = forms.EmailField(label="Correo", required=False)


#==================================
#           ENCUESTAS
#==================================
from .models import Encuesta, Asamblea as _Asamblea


class EncuestaForm(forms.ModelForm):
    preguntas_json = forms.CharField(widget=forms.HiddenInput, required=False)

    class Meta:
        model = Encuesta
        fields = ["titulo", "descripcion", "audiencia", "ambito", "asamblea", "evento", "organo", "anonima",
                  "resultados_participantes", "abre", "cierra"]
        widgets = {"descripcion": forms.Textarea(attrs={"rows": 3}),
                   "abre": forms.DateTimeInput(attrs={"type": "datetime-local"}, format="%Y-%m-%dT%H:%M"),
                   "cierra": forms.DateTimeInput(attrs={"type": "datetime-local"}, format="%Y-%m-%dT%H:%M"),
                   "audiencia": forms.RadioSelect, "ambito": forms.RadioSelect}
        help_texts = {"abre": "Vacío: desde que se publique.", "cierra": "Vacío: hasta que se cierre a mano."}

    def __init__(self, *args, ambitos=None, asambleas=None, eventos=None, organos=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["ambito"].choices = [(c, t) for c, t in Encuesta.AMBITOS if c in (ambitos or [])]
        self.fields["asamblea"].queryset = asambleas if asambleas is not None else _Asamblea.objects.none()
        self.fields["evento"].queryset = eventos if eventos is not None else Evento.objects.none()
        self.fields["organo"].queryset = organos if organos is not None else _Organo.objects.none()
        for campo, vacio in (("asamblea", "Seleccione la asamblea…"), ("evento", "Seleccione el evento…"),
                             ("organo", "Seleccione el órgano…")):
            self.fields[campo].empty_label = vacio
        self.fields["evento"].label_from_instance = lambda e: f"{e.codigo} · {e.nombre} ({e.general.organo.descripcion})"
        self.fields["asamblea"].label_from_instance = lambda a: f"N.º {a.numero} · {a.titulo}"
        for campo in ("abre", "cierra"):
            self.fields[campo].input_formats = ["%Y-%m-%dT%H:%M"]
        if not self.is_bound and (ambitos or []) and self.initial.get("ambito") not in ambitos and not self.instance.pk:
            self.initial["ambito"] = ambitos[0]

    def clean(self):
        d = super().clean()
        ambito = d.get("ambito")
        requerido = {Encuesta.ASAMBLEA: "asamblea", Encuesta.EVENTO: "evento", Encuesta.ORGANO: "organo"}.get(ambito)
        for campo in ("asamblea", "evento", "organo"):
            if campo != requerido:
                d[campo] = None
        if requerido and not d.get(requerido):
            self.add_error(requerido, "Elija a quién va dirigida la encuesta.")
        if ambito == Encuesta.GENERAL and d.get("audiencia") == Encuesta.PUBLICA:
            pass
        if d.get("abre") and d.get("cierra") and d["cierra"] <= d["abre"]:
            self.add_error("cierra", "Debe ser posterior a la apertura.")
        try:
            d["preguntas"] = __import__("json").loads(d.get("preguntas_json") or "[]")
            if not isinstance(d["preguntas"], list):
                raise ValueError
        except ValueError:
            self.add_error(None, "No se pudieron leer las preguntas. Vuelva a intentarlo.")
            d["preguntas"] = []
        return d


# =========================================================
#  CALENDARIO
# =========================================================
from .models import ActividadCalendario


class ActividadCalendarioForm(forms.ModelForm):
    """Actividad de un calendario. 'calendario' es «general» o el id de un órgano que el usuario gestiona."""
    calendario = forms.ChoiceField(label="Calendario")
    repetir = forms.ChoiceField(label="Repetir", required=False)
    repetir_hasta = forms.DateField(label="Repetir hasta", required=False, widget=_FECHA())
    aplicar_siguientes = forms.BooleanField(
        label="Aplicar también a las siguientes actividades de esta serie", required=False,
        help_text="Copia título, descripción, categoría, lugar, enlace, horas, visibilidad y estado (no las fechas).")

    class Meta:
        model = ActividadCalendario
        fields = ["titulo", "categoria", "descripcion", "fecha", "fecha_fin", "hora_inicio", "hora_fin", "lugar", "enlace",
                  "visibilidad", "organos_invitados", "dias_recordatorio", "cancelada"]
        widgets = {"descripcion": forms.Textarea(attrs={"rows": 3}), "fecha": _FECHA(), "fecha_fin": _FECHA(),
                   "hora_inicio": _HORA(), "hora_fin": _HORA(), "organos_invitados": forms.CheckboxSelectMultiple,
                   "visibilidad": forms.RadioSelect}
        labels = {"cancelada": "Actividad cancelada (se sigue mostrando, tachada)"}
        help_texts = {"dias_recordatorio": "Días antes en que se avisa en las notificaciones (p. ej. 7,1). "
                                           "Vacío: los de la organización; escriba «no» para no recordarla."}

    def __init__(self, *args, calendarios=(), organos=None, **kwargs):
        super().__init__(*args, **kwargs)
        from . import calendario as reglas
        self.fields["calendario"].choices = list(calendarios)
        self.fields["repetir"].choices = reglas.FRECUENCIAS
        self.fields["organos_invitados"].queryset = organos if organos is not None else Organo.objects.none()
        self.fields["organos_invitados"].required = False
        self.fields["hora_inicio"].help_text = "Vacía: actividad de todo el día."
        self.fields["titulo"].widget.attrs.update({"placeholder": "Ej.: Reunión ordinaria del comité", "autofocus": True})
        self.fields["lugar"].widget.attrs["placeholder"] = "Templo central, salón 2…"
        self.fields["enlace"].widget.attrs["placeholder"] = "https://…"
        if self.instance.pk:
            self.fields["calendario"].disabled = True
            self.initial["calendario"] = reglas.GENERAL if self.instance.organo_id is None else str(self.instance.organo_id)
            del self.fields["repetir"], self.fields["repetir_hasta"]
            if not self.instance.serie:
                del self.fields["aplicar_siguientes"]
        else:
            del self.fields["aplicar_siguientes"], self.fields["cancelada"]
            if len(calendarios) == 1:
                self.initial["calendario"] = calendarios[0][0]

    def clean_dias_recordatorio(self):
        valor = (self.cleaned_data.get("dias_recordatorio") or "").strip()
        if valor.lower() == "no":
            return "no"
        from . import notificaciones
        return notificaciones.validar_dias(valor)

    def clean(self):
        datos = super().clean()
        if datos.get("repetir") and not datos.get("repetir_hasta"):
            self.add_error("repetir_hasta", "Indique hasta qué fecha se repite.")
        if datos.get("repetir") and datos.get("fecha_fin") and datos.get("fecha") and datos["fecha_fin"] != datos["fecha"]:
            self.add_error("repetir", "Una actividad de varios días no se puede repetir.")
        return datos


# =========================================================
#  NOTIFICACIONES: mensaje interno
# =========================================================
class MensajeInternoForm(forms.Form):
    para = forms.MultipleChoiceField(label="Para", widget=forms.SelectMultiple(attrs={"size": 8}),
                                     error_messages={"required": "Elija al menos un destinatario."})
    titulo = forms.CharField(label="Asunto", max_length=200)
    texto = forms.CharField(label="Mensaje", widget=forms.Textarea(attrs={"rows": 6}), max_length=5000)
    copia_correo = forms.BooleanField(label="Enviar también una copia a su correo", required=False,
                                      help_text="Si responden el correo, la respuesta le llega a su dirección.")

    def __init__(self, *args, opciones=(), **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["para"].choices = [(str(i), n) for i, n in opciones]
