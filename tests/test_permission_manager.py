import time
from unittest.mock import patch

import pytest

from server.services.permission_manager import (
    SINGLE_USE_PERMISSIONS,
    PermissionManager,
)


@pytest.fixture
def clock():
    return [1000.0]


@pytest.fixture
def manager(clock):
    return PermissionManager(clock=lambda: clock[0])


def grant_permission(manager, **kwargs):
    defaults = {
        "agent_id": "AGENT_001",
        "session_id": "SESSION_001",
        "permission": "system.read",
        "operator_confirmed": True,
        "client_confirmed": True,
    }
    defaults.update(kwargs)
    return manager.grant(**defaults)


def test_permission_denied_by_default(manager):
    assert (
        manager.check(
            "AGENT_001",
            "SESSION_001",
            "system.read",
        )
        is False
    )


def test_grant_requires_operator_confirmation(manager):
    with pytest.raises(PermissionError):
        manager.grant(
            "AGENT_001",
            "SESSION_001",
            "system.read",
            client_confirmed=True,
        )


def test_grant_requires_client_confirmation(manager):
    with pytest.raises(PermissionError):
        manager.grant(
            "AGENT_001",
            "SESSION_001",
            "system.read",
            operator_confirmed=True,
        )


def test_valid_permission_grant(manager):
    grant_permission(manager)

    assert (
        manager.check(
            "AGENT_001",
            "SESSION_001",
            "system.read",
        )
        is True
    )


def test_permission_is_bound_to_agent(manager):
    grant_permission(manager)

    assert (
        manager.check(
            "AGENT_002",
            "SESSION_001",
            "system.read",
        )
        is False
    )


def test_permission_is_bound_to_session(manager):
    grant_permission(manager)

    assert (
        manager.check(
            "AGENT_001",
            "SESSION_002",
            "system.read",
        )
        is False
    )


def test_permission_expiration(manager, clock):
    grant_permission(manager, duration_seconds=10)

    clock[0] += 11

    assert (
        manager.check(
            "AGENT_001",
            "SESSION_001",
            "system.read",
        )
        is False
    )


def test_cleanup_expired_permissions(manager, clock):
    grant_permission(manager, duration_seconds=10)

    clock[0] += 11

    assert manager.cleanup_expired() == 1
    assert manager.cleanup_expired() == 0


def test_revoke_permission(manager):
    grant_permission(manager)

    assert (
        manager.revoke(
            "AGENT_001",
            "SESSION_001",
            "system.read",
        )
        is True
    )

    assert (
        manager.check(
            "AGENT_001",
            "SESSION_001",
            "system.read",
        )
        is False
    )


def test_revoke_unknown_permission_grant(manager):
    assert (
        manager.revoke(
            "AGENT_001",
            "SESSION_001",
            "system.read",
        )
        is False
    )


def test_unknown_permission_is_rejected(manager):
    with pytest.raises(PermissionError):
        manager.grant(
            "AGENT_001",
            "SESSION_001",
            "arbitrary.command",
            operator_confirmed=True,
            client_confirmed=True,
        )


def test_invalid_duration_is_rejected(manager):
    with pytest.raises(ValueError):
        manager.grant(
            "AGENT_001",
            "SESSION_001",
            "system.read",
            duration_seconds=0,
            operator_confirmed=True,
            client_confirmed=True,
        )


def test_invalid_identity_is_rejected(manager):
    with pytest.raises(ValueError):
        manager.grant(
            "",
            "SESSION_001",
            "system.read",
            operator_confirmed=True,
            client_confirmed=True,
        )


def test_revoke_session_removes_all_session_permissions(manager):
    grant_permission(manager, permission="system.read")
    grant_permission(manager, permission="network.read")
    grant_permission(manager, permission="diagnostics.ping")

    assert manager.revoke_session("AGENT_001", "SESSION_001") == 3

    assert manager.check("AGENT_001", "SESSION_001", "system.read") is False
    assert manager.check("AGENT_001", "SESSION_001", "network.read") is False
    assert manager.check("AGENT_001", "SESSION_001", "diagnostics.ping") is False


def test_revoke_session_preserves_other_agent_permissions(manager):
    grant_permission(manager, permission="system.read")
    grant_permission(
        manager,
        agent_id="AGENT_002",
        permission="system.read",
    )

    assert manager.revoke_session("AGENT_001", "SESSION_001") == 1

    assert manager.check("AGENT_002", "SESSION_001", "system.read") is True


def test_revoke_session_preserves_other_sessions(manager):
    grant_permission(manager, permission="system.read")
    grant_permission(
        manager,
        session_id="SESSION_002",
        permission="system.read",
    )

    assert manager.revoke_session("AGENT_001", "SESSION_001") == 1

    assert manager.check("AGENT_001", "SESSION_002", "system.read") is True


def test_revoke_session_without_permissions(manager):
    assert manager.revoke_session("AGENT_001", "SESSION_001") == 0


def test_duration_ignores_system_clock_changes():
    """Reculer l'horloge système ne doit pas prolonger un octroi."""

    assert PermissionManager()._clock is time.monotonic


def test_each_grant_has_a_unique_id(manager):
    first = grant_permission(manager, permission="system.read")
    second = grant_permission(manager, permission="network.read")

    assert first.grant_id
    assert first.grant_id != second.grant_id


def test_renewed_grant_replaces_previous_one(manager):
    """Révoquer l'octroi visible ne doit pas en laisser un ancien actif."""

    old = grant_permission(manager)
    new = grant_permission(manager)

    assert manager.list_active() == [new]
    assert manager.revoke_grant(old.grant_id) is None
    assert manager.revoke_grant(new.grant_id) is new
    assert manager.authorize("AGENT_001", "SESSION_001", "system.read") is False


def test_reusable_permission_stays_valid_until_expiration(manager, clock):
    grant_permission(manager, duration_seconds=10)

    assert manager.authorize("AGENT_001", "SESSION_001", "system.read") is True
    assert manager.authorize("AGENT_001", "SESSION_001", "system.read") is True

    clock[0] += 10

    assert manager.authorize("AGENT_001", "SESSION_001", "system.read") is False


@pytest.mark.parametrize("permission", sorted(SINGLE_USE_PERMISSIONS))
def test_sensitive_permission_is_consumed_by_first_use(manager, permission):
    grant_permission(manager, permission=permission, operation_id="OP_1")
    operation = ("AGENT_001", "SESSION_001", permission, "OP_1")

    # Consulter l'état ne consomme rien.
    assert manager.check(*operation) is True

    assert manager.authorize(*operation) is True
    assert manager.authorize(*operation) is False
    assert manager.list_active() == []


def test_sensitive_permission_requires_an_operation(manager):
    with pytest.raises(ValueError):
        grant_permission(manager, permission="screen.capture")

    assert manager.list_active() == []


@pytest.mark.parametrize("operation_id", [None, "OP_2"])
def test_grant_is_bound_to_its_operation(manager, operation_id):
    grant_permission(manager, permission="screen.capture", operation_id="OP_1")

    assert (
        manager.authorize("AGENT_001", "SESSION_001", "screen.capture", operation_id)
        is False
    )
    assert (
        manager.authorize("AGENT_001", "SESSION_001", "screen.capture", "OP_1") is True
    )


@pytest.mark.parametrize("operation_id", ["", 42, "a" * 65, "OP\x1b[2K"])
def test_invalid_operation_id_is_rejected(manager, operation_id):
    with pytest.raises(ValueError):
        grant_permission(
            manager, permission="screen.capture", operation_id=operation_id
        )


def test_unknown_permission_is_denied_and_logged(manager):
    with patch("server.services.permission_manager.logger") as logger:
        assert (
            manager.authorize("AGENT_001", "SESSION_001", "shell\x1b.execute") is False
        )

    logger.warning.assert_called_once()
    assert all(argument.isprintable() for argument in logger.warning.call_args.args[1:])


@pytest.mark.parametrize(
    "refused",
    [
        {"operator_confirmed": False},
        {"client_confirmed": False},
        {"permission": "arbitrary.command"},
    ],
)
def test_refused_grant_is_logged(manager, refused):
    with patch("server.services.permission_manager.logger") as logger:
        with pytest.raises(PermissionError):
            grant_permission(manager, **refused)

    logger.warning.assert_called_once()


def test_list_active_excludes_expired_grants(manager, clock):
    grant_permission(manager, permission="system.read", duration_seconds=10)
    kept = grant_permission(manager, permission="network.read", duration_seconds=60)

    clock[0] += 15

    assert manager.list_active() == [kept]
    assert manager.remaining_seconds(kept) == 45


@pytest.mark.parametrize("grant_id", ["inconnu", None, 42])
def test_revoke_unknown_grant_id(manager, grant_id):
    assert manager.revoke_grant(grant_id) is None
