# Crea el catálogo Tipo_asistente, agrega Asistente.id_tipo (temporalmente opcional)
# y asigna un tipo a los asistentes que ya existen según la modalidad de su asamblea.
import unicodedata

import django.db.models.deletion
from django.db import migrations, models


def _norm(texto):
    texto = unicodedata.normalize("NFKD", texto or "")
    return "".join(c for c in texto if not unicodedata.combining(c)).strip().lower()


def cargar_tipos_y_asignar(apps, schema_editor):
    Tipo_asistente = apps.get_model("presbiterio", "Tipo_asistente")
    Asistente = apps.get_model("presbiterio", "Asistente")

    def obtener(descripcion, codigo):
        for t in Tipo_asistente.objects.all():
            if _norm(t.descripcion) == _norm(descripcion):
                return t
        return Tipo_asistente.objects.create(codigo=codigo, descripcion=descripcion)

    presencial = obtener("Presencial", "PR")
    virtual = obtener("Virtual", "VI")

    for a in Asistente.objects.filter(id_tipo__isnull=True).select_related("id_asamblea__id_modalidad"):
        modalidad = _norm(a.id_asamblea.id_modalidad.descripcion) if a.id_asamblea_id else ""
        a.id_tipo = virtual if "virtual" in modalidad else presencial
        a.save(update_fields=["id_tipo"])


class Migration(migrations.Migration):

    dependencies = [
        ("presbiterio", "0001_initial"),  # <-- AJUSTAR a tu última migración
    ]

    operations = [
        migrations.CreateModel(
            name="Tipo_asistente",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("codigo", models.CharField(max_length=2)),
                ("descripcion", models.CharField(max_length=50)),
            ],
        ),
        migrations.AddField(
            model_name="asistente",
            name="id_tipo",
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.CASCADE,
                                    to="presbiterio.tipo_asistente"),
        ),
        migrations.RunPython(cargar_tipos_y_asignar, migrations.RunPython.noop),
    ]
