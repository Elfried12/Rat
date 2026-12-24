import asyncio
import hashlib
import threading
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from server.core.connection_manager import ConnectionManager
from server.interface.command_handler import CommandHandler
from server.services.permission_manager import PermissionManager
from server.services.transfer_authorization import TransferAuthorization

AGENT_ID = "AGENT_001"
SESSION_ID = "SESSION_001"


@pytest.fixture
def server():
    sessions = ConnectionManager()
    sessions.add_session(AGENT_ID, SimpleNamespace(session_id=SESSION_ID))

    return SimpleNamespace(
        sessions=sessions,
        transfer_authorization=TransferAuthorization(),
        permission_manager=PermissionManager(),
        schedule_transfer_decision=MagicMock(return_value=True),
    )


@pytest.fixture
def request_(server):
    content = b"PRAS"

    return server.transfer_authorization.create_request(
        agent_id=AGENT_ID,
        session_id=SESSION_ID,
        filename="rapport.txt",
        expected_size=len(content),
        expected_sha256=hashlib.sha256(content).hexdigest(),
    )


async def test_requests_displays_pending_request(server, request_, capsys):
    await CommandHandler(server).execute("requests")

    output = capsys.readouterr().out

    assert request_.request_id in output
    assert "rapport.txt" in output


@pytest.mark.parametrize(
    ("action", "status", "approved"),
    [("approve", "Approved", True), ("deny", "Denied", False)],
)
async def test_confirmed_decision_is_sent(server, request_, action, status, approved):
    with patch("builtins.input", return_value="oui"):
        await CommandHandler(server).execute(f"{action} {request_.request_id}")

    assert request_.status == status
    server.schedule_transfer_decision.assert_called_once_with(
        request_, approved=approved
    )


@pytest.mark.parametrize("action", ["approve", "deny"])
async def test_unconfirmed_decision_changes_nothing(server, request_, action):
    with patch("builtins.input", return_value="non"):
        await CommandHandler(server).execute(f"{action} {request_.request_id}")

    assert request_.status == "Pending"
    server.schedule_transfer_decision.assert_not_called()


async def test_processed_request_cannot_be_decided_again(server, request_):
    handler = CommandHandler(server)

    with patch("builtins.input", return_value="oui"):
        await handler.execute(f"approve {request_.request_id}")
        await handler.execute(f"deny {request_.request_id}")

    assert request_.status == "Approved"
    server.schedule_transfer_decision.assert_called_once()


@pytest.mark.parametrize("action", ["approve", "deny"])
async def test_confirmation_does_not_block_event_loop(server, request_, action):
    """La saisie ne doit pas geler les heartbeats des agents."""

    prompt_open = threading.Event()
    loop_is_alive = threading.Event()
    observed = []

    def slow_operator(_prompt):
        prompt_open.set()
        observed.append(loop_is_alive.wait(timeout=2))
        return "oui"

    async def other_agent_activity():
        while not prompt_open.is_set():
            await asyncio.sleep(0.01)
        loop_is_alive.set()

    with patch("builtins.input", slow_operator):
        await asyncio.gather(
            other_agent_activity(),
            CommandHandler(server).execute(f"{action} {request_.request_id}"),
        )

    assert observed == [True]


@pytest.mark.parametrize("replacement", [None, "SESSION_002"])
async def test_approval_refused_if_session_ends_during_prompt(
    server, request_, replacement
):
    """L'agent peut se déconnecter pendant que l'opérateur réfléchit."""

    def disconnect_then_confirm(_prompt):
        server.sessions.remove_session(AGENT_ID)
        if replacement:
            server.sessions.add_session(
                AGENT_ID, SimpleNamespace(session_id=replacement)
            )
        return "oui"

    with patch("builtins.input", disconnect_then_confirm):
        await CommandHandler(server).execute(f"approve {request_.request_id}")

    assert request_.status == "Pending"
    server.schedule_transfer_decision.assert_not_called()


async def test_request_cancelled_during_prompt_is_not_approved(server, request_):
    def cancel_then_confirm(_prompt):
        server.transfer_authorization.cancel(request_.request_id, AGENT_ID, SESSION_ID)
        return "oui"

    with patch("builtins.input", cancel_then_confirm):
        await CommandHandler(server).execute(f"approve {request_.request_id}")

    assert request_.status == "Cancelled"
    server.schedule_transfer_decision.assert_not_called()


@pytest.fixture
def grant(server):
    return server.permission_manager.grant(
        AGENT_ID,
        SESSION_ID,
        "network.read",
        operator_confirmed=True,
        client_confirmed=True,
    )


async def test_permissions_lists_active_grants(server, grant, capsys):
    await CommandHandler(server).execute("permissions")

    output = capsys.readouterr().out

    assert grant.grant_id in output
    assert AGENT_ID in output
    assert "network.read" in output


async def test_permissions_without_active_grant(server, capsys):
    await CommandHandler(server).execute("permissions")

    assert "Aucune permission active" in capsys.readouterr().out


async def test_revoke_removes_grant(server, grant):
    await CommandHandler(server).execute(f"revoke {grant.grant_id}")

    assert server.permission_manager.list_active() == []


@pytest.mark.parametrize(
    ("command", "expected"),
    [("revoke", "Usage"), ("revoke inconnu", "inconnue ou expirée")],
)
async def test_invalid_revoke_keeps_grants(server, grant, capsys, command, expected):
    await CommandHandler(server).execute(command)

    assert expected in capsys.readouterr().out
    assert server.permission_manager.list_active() == [grant]


async def test_network_requires_a_selected_agent(server, capsys):
    server.remote_operations = MagicMock()

    await CommandHandler(server).execute("network")

    assert "Select an agent first" in capsys.readouterr().out
    server.remote_operations.start_network_read.assert_not_called()


async def test_network_passes_the_reason(server):
    server.remote_operations = MagicMock()
    handler = CommandHandler(server)

    await handler.execute(f"interact {AGENT_ID}")
    await handler.execute("network panne Wifi bureau")

    server.remote_operations.start_network_read.assert_called_once_with(
        server.sessions.get_session(AGENT_ID), "panne Wifi bureau"
    )


async def test_diagnostics_lists_the_catalogue(server, capsys):
    await CommandHandler(server).execute("diagnostics")

    output = capsys.readouterr().out
    assert all(f"run {name}" in output for name in ("ping", "dns", "port", "disk"))


@pytest.mark.parametrize(
    ("command", "expected"),
    [
        ("run", "Usage"),
        ("run shell whoami", "Diagnostic inconnu"),
        ("run ping", "Usage"),
        ("run ping 127.0.0.1 -t", "Usage"),
        ("run ping --help", "Destination invalide"),
        ("run port 127.0.0.1 99999", "Port invalide"),
    ],
)
async def test_invalid_diagnostic_is_not_sent(server, capsys, command, expected):
    server.remote_operations = MagicMock()
    handler = CommandHandler(server)

    await handler.execute(f"interact {AGENT_ID}")
    await handler.execute(command)

    assert expected in capsys.readouterr().out
    server.remote_operations.start_diagnostic.assert_not_called()


@pytest.mark.parametrize("command", ["search", "search rapport", "search nom=*"])
async def test_invalid_search_is_not_sent(server, command, capsys):
    server.remote_operations = MagicMock()
    handler = CommandHandler(server)

    await handler.execute(f"interact {AGENT_ID}")
    await handler.execute(command)

    assert "[!]" in capsys.readouterr().out
    server.remote_operations.start_search.assert_not_called()
