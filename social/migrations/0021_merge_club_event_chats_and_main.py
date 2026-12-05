# Merge migration: joins the club/event group chat branch (0016_club_and_event_group_chats)
# with main's 0016-0020 chain (custom pins, cooldowns, meetup pins). It changes nothing itself.

from django.db import migrations


class Migration(migrations.Migration):

    dependencies = [
        ("social", "0016_club_and_event_group_chats"),
        ("social", "0020_message_meetup_pin"),
    ]

    operations = []
