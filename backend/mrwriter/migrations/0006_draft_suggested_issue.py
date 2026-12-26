from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("mrwriter", "0005_draft_tokens_used"),
    ]

    operations = [
        migrations.AddField(
            model_name="mrdraft",
            name="suggested_issue",
            field=models.JSONField(blank=True, null=True),
        ),
    ]
