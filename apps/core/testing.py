"""Fixtures for tests of permissions after successful two-step authentication."""
from types import SimpleNamespace
from apps.finance.admin_auth import mark_admin_verified


def force_verified_login(client, user):
    client.force_login(user)
    if user.is_active and user.is_staff:
        session = client.session
        mark_admin_verified(SimpleNamespace(session=session), user)
        session.save()
