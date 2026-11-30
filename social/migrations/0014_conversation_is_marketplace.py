from django.db import migrations, models


def mark_listing_conversations(apps, schema_editor):
    Conversation = apps.get_model("social", "Conversation")
    Conversation.objects.filter(listing__isnull=False).update(is_marketplace=True)


class Migration(migrations.Migration):

    dependencies = [
        ("social", "0013_event_category_post_event_post_tags"),
    ]

    operations = [
        migrations.AddField(
            model_name="conversation",
            name="is_marketplace",
            field=models.BooleanField(default=False),
        ),
        migrations.RunPython(mark_listing_conversations, migrations.RunPython.noop),
    ]
