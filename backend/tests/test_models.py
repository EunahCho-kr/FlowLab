import pytest
from django.db import IntegrityError
from django.utils import timezone

from items.models import Event, Item, ItemRecipient
from members.models import Project
from notifier.models import SentNotification


@pytest.fixture
def project(db):
    return Project.objects.create(id=1234, path="t/p", web_url="https://x/t/p")


def make_item(project, actor, key="change:1234:1:a1b2c3d"):
    now = timezone.now()
    return Item.objects.create(
        item_key=key,
        project=project,
        kind="change",
        subtype="api_breaking",
        status="waiting",
        title="t",
        actor_member=actor,
        changed_at=now,
        due_at=now,
    )


@pytest.mark.django_db
def test_table_names_follow_erd():
    from django.db import connection

    tables = set(connection.introspection.table_names())
    assert {
        "members",
        "roles",
        "member_roles",
        "projects",
        "rules",
        "rule_roles",
        "detection_settings",
        "notification_settings",
        "events",
        "items",
        "item_recipients",
        "item_commits",
        "item_actions",
        "sent_notifications",
    } <= tables


@pytest.mark.django_db
def test_seeded_roles():
    from members.models import Role

    assert sorted(Role.objects.values_list("code", flat=True)) == ["backend", "data", "frontend"]


@pytest.mark.django_db
def test_item_key_unique(project, eunah):
    make_item(project, eunah)
    with pytest.raises(IntegrityError):
        make_item(project, eunah)


@pytest.mark.django_db
def test_recipient_unique_per_item(project, eunah, sunghyun):
    item = make_item(project, eunah)
    ItemRecipient.objects.create(item=item, member=sunghyun, reason="rule")
    with pytest.raises(IntegrityError):
        ItemRecipient.objects.create(item=item, member=sunghyun, reason="recent_worker")


@pytest.mark.django_db
def test_event_dedup_key_unique(project):
    import uuid

    now = timezone.now()
    kw = dict(
        dedup_key="gitlab:commit:a1b2c3d",
        schema_version=1,
        source="gitlab",
        event_type="commit",
        project=project,
        data={},
        occurred_at=now,
        received_at=now,
    )
    Event.objects.create(event_id=uuid.uuid4(), **kw)
    with pytest.raises(IntegrityError):
        Event.objects.create(event_id=uuid.uuid4(), **kw)


@pytest.mark.django_db
def test_sent_notification_fits_long_message_id_without_item_id():
    key = "change:1515083:1:" + "a" * 40
    n = SentNotification.objects.create(
        message_id=f"gap_opened:{key}", item_key=key, type="gap_opened", status="held"
    )
    assert n.item is None
