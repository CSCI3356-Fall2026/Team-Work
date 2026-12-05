# Adds club and event group chats, and creates chats for clubs and events that already exist.

import django.db.models.deletion
from django.db import migrations, models


def create_existing_group_chats(apps, schema_editor):
    Club = apps.get_model("social", "Club")
    Event = apps.get_model("social", "Event")
    Conversation = apps.get_model("social", "Conversation")
    ConversationMember = apps.get_model("social", "ConversationMember")

    for club in Club.objects.all():
        conversation, _ = Conversation.objects.get_or_create(club=club)
        for user_id in club.memberships.values_list("user_id", flat=True):
            ConversationMember.objects.get_or_create(conversation=conversation, user_id=user_id)

    for event in Event.objects.all():
        conversation, _ = Conversation.objects.get_or_create(event=event)
        user_ids = set(
            event.rsvps.filter(status__in=["going", "interested"]).values_list("user_id", flat=True)
        )
        user_ids.add(event.organizer_id)
        for user_id in user_ids:
            ConversationMember.objects.get_or_create(conversation=conversation, user_id=user_id)


class Migration(migrations.Migration):

    dependencies = [
        ("social", "0015_merge_0014_clubs_0014_conversation_is_marketplace"),
    ]

    operations = [
        migrations.AddField(
            model_name="conversation",
            name="club",
            field=models.OneToOneField(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.CASCADE,
                related_name="conversation",
                to="social.club",
            ),
        ),
        migrations.AddField(
            model_name="conversation",
            name="event",
            field=models.OneToOneField(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.CASCADE,
                related_name="conversation",
                to="social.event",
            ),
        ),
        migrations.RunPython(create_existing_group_chats, migrations.RunPython.noop),
    ]
