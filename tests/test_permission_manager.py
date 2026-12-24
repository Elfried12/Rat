import pytest

from server.services.permission_manager import PermissionManager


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
