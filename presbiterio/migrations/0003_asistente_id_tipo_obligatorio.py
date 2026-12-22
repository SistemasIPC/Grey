import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("presbiterio", "0002_tipo_asistente"),
    ]

    operations = [
        migrations.AlterField(
            model_name="asistente",
            name="id_tipo",
            field=models.ForeignKey(blank=True, on_delete=django.db.models.deletion.CASCADE,
                                    to="presbiterio.tipo_asistente"),
        ),
    ]
