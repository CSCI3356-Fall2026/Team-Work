"""Group chats that belong to a club or an event.

Club chats hold every member of the club; only officers can post in them.
Event chats hold the host plus everyone whose RSVP is "going" or "interested".
Membership is kept in sync whenever someone joins/leaves a club or changes an RSVP.
"""

from .models import ClubMembership, Conversation, ConversationMember, EventRSVP

EVENT_CHAT_STATUSES = (EventRSVP.Status.GOING, EventRSVP.Status.INTERESTED)


def club_conversation(club):
    conversation, _ = Conversation.objects.get_or_create(club=club)
    return conversation


def event_conversation(event):
    conversation, created = Conversation.objects.get_or_create(event=event)
    if created:
        add_chat_member(conversation, event.organizer)
    return conversation


def add_chat_member(conversation, user):
    """Add someone to a group chat. Returns True if they were newly added.

    Messages sent before they joined start out read, so joining a busy chat
    doesn't flood their inbox with unread badges.
    """
    latest_id = (
        conversation.messages.order_by("-pk").values_list("pk", flat=True).first() or 0
    )
    _, created = ConversationMember.objects.get_or_create(
        conversation=conversation,
        user=user,
        defaults={"last_read_message_id": latest_id},
    )
    return created


def remove_chat_member(conversation, user):
    conversation.memberships.filter(user=user).delete()


def sync_club_chat_member(club, user):
    """Match the user's club chat membership to their club membership."""
    conversation = club_conversation(club)
    if ClubMembership.objects.filter(club=club, user=user).exists():
        return add_chat_member(conversation, user)
    remove_chat_member(conversation, user)
    return False


def sync_event_chat_member(event, user):
    """Match the user's event chat membership to their RSVP. The host always stays in."""
    conversation = event_conversation(event)
    in_chat = user.pk == event.organizer_id or EventRSVP.objects.filter(
        event=event, user=user, status__in=EVENT_CHAT_STATUSES
    ).exists()
    if in_chat:
        return add_chat_member(conversation, user)
    remove_chat_member(conversation, user)
    return False
