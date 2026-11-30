# Merge migration: reconciles two parallel 0014 migrations from separate branches.

from django.db import migrations


class Migration(migrations.Migration):

    dependencies = [
        ('social', '0014_clubs'),
        ('social', '0014_conversation_is_marketplace'),
    ]

    operations = [
    ]
