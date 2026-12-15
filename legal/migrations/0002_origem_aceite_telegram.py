from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("legal", "0001_initial"),
    ]

    operations = [
        migrations.AlterField(
            model_name="aceitelegal",
            name="origem",
            field=models.CharField(
                choices=[
                    ("cadastro", "Cadastro"),
                    ("visitante", "Entrada como visitante"),
                    ("reaceite", "Re-aceite de nova versão"),
                    ("upload_anonimo", "Uso anônimo"),
                    ("telegram", "Cadastro pelo Telegram"),
                ],
                max_length=20,
                verbose_name="origem",
            ),
        ),
    ]
