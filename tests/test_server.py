import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from server.core.server import PRASServer
from server.services.transfer_authorization import TransferAuthorization


def test_validate_system_info_accepts_valid_data():
    data = {
        "hostname": "PC-TEST",
        "platform": "Windows",
        "platform_version": "11",
        "architecture": "64bit",
        "processor": "Intel",
        "cpu_cores": 8,
        "logical_processors": 16,
        "ram_total_gb": 16.567,
        "ram_available_gb": 8.234,
        "disk_total_gb": 512,
        "disk_free_gb": 256.789,
    }

    result = PRASServer.validate_system_info(data)

    assert result["hostname"] == "PC-TEST"
    assert result["platform"] == "Windows"
    assert result["cpu_cores"] == 8
    assert result["logical_processors"] == 16
    assert result["ram_total_gb"] == 16.57
    assert result["ram_available_gb"] == 8.23
    assert result["disk_total_gb"] == 512
    assert result["disk_free_gb"] == 256.79


def test_validate_system_info_rejects_non_dictionary():
    assert PRASServer.validate_system_info(None) == {}
    assert PRASServer.validate_system_info("invalid") == {}
    assert PRASServer.validate_system_info([]) == {}


def test_validate_system_info_limits_string_length():
    data = {
        "hostname": "A" * 200,
        "platform": 123,
    }

    result = PRASServer.validate_system_info(data)

    assert len(result["hostname"]) == 128
    assert result["platform"] == "Unknown"


def test_validate_system_info_rejects_invalid_integers():
    data = {
        "cpu_cores": -1,
        "logical_processors": True,
    }

    result = PRASServer.validate_system_info(data)

    assert result["cpu_cores"] is None
    assert result["logical_processors"] is None


def test_validate_system_info_rejects_invalid_numeric_values():
    data = {
        "ram_total_gb": -1,
        "ram_available_gb": True,
        "disk_total_gb": 1000001,
        "disk_free_gb": "256",
    }

    result = PRASServer.validate_system_info(data)

    assert result["ram_total_gb"] is None
    assert result["ram_available_gb"] is None
    assert result["disk_total_gb"] is None
    assert result["disk_free_gb"] is None


def test_validate_system_info_ignores_unknown_fields():
    data = {
        "hostname": "PC-TEST",
        "unknown_field": "sensitive information",
    }

    result = PRASServer.validate_system_info(data)

    assert "hostname" in result
    assert "unknown_field" not in result


def test_validate_network_info_accepts_valid_interface():
    data = {
        "hostname": "PC-TEST",
        "interfaces": [
            {
                "name": "Ethernet",
                "is_up": True,
                "mtu": 1500,
                "speed_mbps": 1000,
                "is_primary": True,
                "addresses": [
                    {
                        "type": "IPv4",
                        "address": "192.168.1.10",
                        "netmask": "255.255.255.0",
                    },
                    {
                        "type": "MAC",
                        "address": "AA-BB-CC-DD-EE-FF",
                    },
                ],
                "bytes_sent": 1000,
                "bytes_received": 2000,
            }
        ],
    }

    result = PRASServer.validate_network_info(data)

    interface = result["interfaces"][0]

    assert result["hostname"] == "PC-TEST"
    assert interface["name"] == "Ethernet"
    assert interface["is_up"] is True
    assert interface["is_primary"] is True
    assert interface["has_valid_ipv4"] is True
    assert interface["mtu"] == 1500
    assert interface["speed_mbps"] == 1000
    assert len(interface["addresses"]) == 2


def test_validate_network_info_rejects_non_dictionary():
    assert PRASServer.validate_network_info(None) == {}
    assert PRASServer.validate_network_info("invalid") == {}
    assert PRASServer.validate_network_info([]) == {}


def test_validate_network_info_rejects_invalid_ipv4():
    data = {
        "hostname": "PC-TEST",
        "interfaces": [
            {
                "name": "Ethernet",
                "is_up": True,
                "is_primary": True,
                "addresses": [
                    {
                        "type": "IPv4",
                        "address": "999.999.999.999",
                    }
                ],
            }
        ],
    }

    result = PRASServer.validate_network_info(data)
    interface = result["interfaces"][0]

    assert interface["addresses"] == []
    assert interface["has_valid_ipv4"] is False
    assert interface["is_primary"] is False


def test_validate_network_info_rejects_invalid_mac():
    data = {
        "interfaces": [
            {
                "name": "Ethernet",
                "addresses": [
                    {
                        "type": "MAC",
                        "address": "INVALID-MAC",
                    }
                ],
            }
        ]
    }

    result = PRASServer.validate_network_info(data)

    assert result["interfaces"][0]["addresses"] == []


def test_validate_network_info_validates_interface_counters():
    data = {
        "interfaces": [
            {
                "name": "Ethernet",
                "bytes_sent": -100,
                "bytes_received": True,
            }
        ]
    }

    result = PRASServer.validate_network_info(data)
    interface = result["interfaces"][0]

    assert interface["bytes_sent"] == 0
    assert interface["bytes_received"] == 0


def test_validate_network_info_limits_interfaces():
    data = {"interfaces": [{"name": f"Interface-{index}"} for index in range(40)]}

    result = PRASServer.validate_network_info(data)

    assert len(result["interfaces"]) == 32


def test_validate_network_info_limits_addresses():
    data = {
        "interfaces": [
            {
                "name": "Ethernet",
                "addresses": [
                    {
                        "type": "IPv4",
                        "address": "192.168.1.10",
                    }
                    for _ in range(20)
                ],
            }
        ]
    }

    result = PRASServer.validate_network_info(data)

    assert len(result["interfaces"][0]["addresses"]) == 16


def test_validate_network_info_rejects_invalid_mtu_and_speed():
    data = {
        "interfaces": [
            {
                "name": "Ethernet",
                "mtu": 70000,
                "speed_mbps": -1,
            }
        ]
    }

    result = PRASServer.validate_network_info(data)
    interface = result["interfaces"][0]

    assert interface["mtu"] is None
    assert interface["speed_mbps"] is None


@pytest.mark.asyncio
async def test_send_session_message_success():
    writer = MagicMock()
    writer.is_closing.return_value = False

    session = SimpleNamespace(
        writer=writer,
        send_lock=asyncio.Lock(),
    )

    message = {
        "type": "TEST",
        "content": "Hello PRAS",
    }

    with patch(
        "server.core.server.send_message",
        new_callable=AsyncMock,
    ) as mock_send:
        server = PRASServer.__new__(PRASServer)

        await server._send_session_message(session, message)

        mock_send.assert_awaited_once_with(writer, message)


@pytest.mark.asyncio
async def test_send_session_message_rejects_closing_writer():
    writer = MagicMock()
    writer.is_closing.return_value = True

    session = SimpleNamespace(
        writer=writer,
        send_lock=asyncio.Lock(),
    )

    server = PRASServer.__new__(PRASServer)

    with patch(
        "server.core.server.send_message",
        new_callable=AsyncMock,
    ) as mock_send:
        with pytest.raises(ConnectionError, match="writer is closing"):
            await server._send_session_message(
                session,
                {"type": "TEST"},
            )

        mock_send.assert_not_awaited()


def test_schedule_transfer_decision_rejects_missing_loop():
    server = PRASServer.__new__(PRASServer)
    server.loop = None

    assert (
        server.schedule_transfer_decision(
            SimpleNamespace(agent_id="AGENT_001", session_id="SESSION_001"),
            True,
        )
        is False
    )


def test_schedule_transfer_decision_rejects_closed_loop():
    server = PRASServer.__new__(PRASServer)
    server.loop = MagicMock()
    server.loop.is_closed.return_value = True

    assert (
        server.schedule_transfer_decision(
            SimpleNamespace(agent_id="AGENT_001", session_id="SESSION_001"),
            True,
        )
        is False
    )


def test_schedule_transfer_decision_rejects_missing_session():
    server = PRASServer.__new__(PRASServer)
    server.loop = MagicMock()
    server.loop.is_closed.return_value = False

    server.sessions = MagicMock()
    server.sessions.get_session.return_value = None

    request = SimpleNamespace(
        agent_id="AGENT_001",
        session_id="SESSION_001",
    )

    assert server.schedule_transfer_decision(request, True) is False
    server.loop.call_soon_threadsafe.assert_not_called()


def test_schedule_transfer_decision_rejects_wrong_session():
    server = PRASServer.__new__(PRASServer)
    server.loop = MagicMock()
    server.loop.is_closed.return_value = False

    current_session = SimpleNamespace(session_id="SESSION_002")

    server.sessions = MagicMock()
    server.sessions.get_session.return_value = current_session

    request = SimpleNamespace(
        agent_id="AGENT_001",
        session_id="SESSION_001",
    )

    assert server.schedule_transfer_decision(request, True) is False
    server.loop.call_soon_threadsafe.assert_not_called()


def test_schedule_transfer_decision_schedules_valid_request():
    server = PRASServer.__new__(PRASServer)
    server.loop = MagicMock()
    server.loop.is_closed.return_value = False

    session = SimpleNamespace(session_id="SESSION_001")

    server.sessions = MagicMock()
    server.sessions.get_session.return_value = session

    request = SimpleNamespace(
        agent_id="AGENT_001",
        session_id="SESSION_001",
    )

    result = server.schedule_transfer_decision(request, True)

    assert result is True
    server.loop.call_soon_threadsafe.assert_called_once()


@pytest.mark.asyncio
async def test_send_transfer_decision_sends_approved_request():
    server = PRASServer.__new__(PRASServer)

    session = SimpleNamespace(agent_id="AGENT_001")

    server.sessions = MagicMock()
    server.sessions.get_session.return_value = session
    server._send_session_message = AsyncMock()

    request = SimpleNamespace(
        request_id="REQ_001",
        status="Approved",
        filename="document.txt",
        expected_size=100,
        expected_sha256="a" * 64,
    )

    await server._send_transfer_decision(session, request, True)

    server._send_session_message.assert_awaited_once_with(
        session,
        {
            "type": "TRANSFER_DECISION",
            "request_id": "REQ_001",
            "approved": True,
            "filename": "document.txt",
            "size": 100,
            "sha256": "a" * 64,
        },
    )


@pytest.mark.asyncio
async def test_send_transfer_decision_rejects_replaced_session():
    server = PRASServer.__new__(PRASServer)

    session = SimpleNamespace(agent_id="AGENT_001")
    replacement_session = SimpleNamespace(agent_id="AGENT_001")

    server.sessions = MagicMock()
    server.sessions.get_session.return_value = replacement_session
    server._send_session_message = AsyncMock()

    request = SimpleNamespace(
        request_id="REQ_001",
        status="Approved",
        filename="document.txt",
        expected_size=100,
        expected_sha256="a" * 64,
    )

    await server._send_transfer_decision(session, request, True)

    server._send_session_message.assert_not_awaited()


@pytest.mark.asyncio
async def test_send_transfer_decision_rejects_changed_status():
    server = PRASServer.__new__(PRASServer)

    session = SimpleNamespace(agent_id="AGENT_001")

    server.sessions = MagicMock()
    server.sessions.get_session.return_value = session
    server._send_session_message = AsyncMock()

    request = SimpleNamespace(
        request_id="REQ_001",
        status="Denied",
        filename="document.txt",
        expected_size=100,
        expected_sha256="a" * 64,
    )

    await server._send_transfer_decision(session, request, True)

    server._send_session_message.assert_not_awaited()


@pytest.mark.asyncio
async def test_send_transfer_result_sends_success_message():
    server = PRASServer.__new__(PRASServer)
    server._send_session_message = AsyncMock()

    session = SimpleNamespace(agent_id="AGENT_001")

    await server._send_transfer_result(
        session,
        "REQ_001",
        True,
        "Transfer completed successfully.",
    )

    server._send_session_message.assert_awaited_once_with(
        session,
        {
            "type": "TRANSFER_RESULT",
            "request_id": "REQ_001",
            "success": True,
            "message": "Transfer completed successfully.",
        },
    )


def create_server_for_handle_client_test():
    server = PRASServer.__new__(PRASServer)

    server.sessions = MagicMock()
    server.sessions.get_session.return_value = None
    server.sessions.add_session.return_value = True
    server.permission_manager = MagicMock()
    server.remote_operations = MagicMock()
    server.transfer_manager = MagicMock()
    server._send_session_message = AsyncMock()
    server.handle_agent_messages = AsyncMock()

    return server


def create_mock_writer():
    writer = MagicMock()
    writer.get_extra_info.return_value = ("127.0.0.1", 50000)
    writer.wait_closed = AsyncMock()
    return writer


@pytest.mark.asyncio
async def test_handle_client_rejects_non_hello_message():
    server = create_server_for_handle_client_test()
    writer = create_mock_writer()

    with patch(
        "server.core.server.receive_message",
        new=AsyncMock(return_value={"type": "INVALID"}),
    ):
        await server.handle_client(MagicMock(), writer)

    server.sessions.add_session.assert_not_called()
    server._send_session_message.assert_not_called()
    writer.close.assert_called_once()
    writer.wait_closed.assert_awaited_once()


@pytest.mark.asyncio
@pytest.mark.parametrize("agent_id", ["INVALID ID!", "NUL", "com1"])
async def test_handle_client_rejects_invalid_agent_id(agent_id):
    server = create_server_for_handle_client_test()
    writer = create_mock_writer()

    hello = {
        "type": "HELLO",
        "agent_id": agent_id,
        "token": "secret",
    }

    with (
        patch(
            "server.core.server.receive_message",
            new=AsyncMock(return_value=hello),
        ),
        patch("server.core.server.SHARED_TOKEN", "secret"),
    ):
        await server.handle_client(MagicMock(), writer)

    server.sessions.add_session.assert_not_called()
    writer.close.assert_called_once()


@pytest.mark.asyncio
async def test_handle_client_rejects_invalid_token():
    server = create_server_for_handle_client_test()
    writer = create_mock_writer()

    hello = {
        "type": "HELLO",
        "agent_id": "AGENT_001",
        "token": "wrong-token",
    }

    with (
        patch(
            "server.core.server.receive_message",
            new=AsyncMock(return_value=hello),
        ),
        patch("server.core.server.SHARED_TOKEN", "secret"),
    ):
        await server.handle_client(MagicMock(), writer)

    server.sessions.add_session.assert_not_called()
    server._send_session_message.assert_not_called()
    writer.close.assert_called_once()


@pytest.mark.asyncio
async def test_handle_client_accepts_valid_agent():
    server = create_server_for_handle_client_test()
    writer = create_mock_writer()
    reader = MagicMock()

    hello = {
        "type": "HELLO",
        "agent_id": "AGENT_001",
        "token": "secret",
        "system_info": {},
        "network_info": {},
    }

    with (
        patch(
            "server.core.server.receive_message",
            new=AsyncMock(return_value=hello),
        ),
        patch("server.core.server.SHARED_TOKEN", "secret"),
    ):
        await server.handle_client(reader, writer)

    server.sessions.add_session.assert_called_once()
    server._send_session_message.assert_awaited_once()
    server.handle_agent_messages.assert_awaited_once()

    server.transfer_manager.abort_session.assert_called_once()
    server.permission_manager.revoke_session.assert_called_once()
    revocation_args = server.permission_manager.revoke_session.call_args.args

    assert revocation_args[0] == "AGENT_001"
    assert (
        revocation_args[1] == server.sessions.add_session.call_args.args[1].session_id
    )
    server.sessions.remove_session.assert_called_once_with("AGENT_001")

    writer.close.assert_called_once()
    writer.wait_closed.assert_awaited_once()


@pytest.mark.asyncio
async def test_handle_client_rejects_connection_timeout():
    server = create_server_for_handle_client_test()
    writer = create_mock_writer()

    with patch(
        "server.core.server.receive_message",
        new=AsyncMock(side_effect=TimeoutError),
    ):
        await server.handle_client(MagicMock(), writer)

    server.sessions.add_session.assert_not_called()
    server._send_session_message.assert_not_called()
    server.handle_agent_messages.assert_not_awaited()

    server.transfer_manager.abort_session.assert_not_called()
    server.sessions.remove_session.assert_not_called()

    writer.close.assert_called_once()
    writer.wait_closed.assert_awaited_once()


@pytest.mark.asyncio
async def test_handle_client_handles_incomplete_read():
    server = create_server_for_handle_client_test()
    writer = create_mock_writer()

    disconnect_error = asyncio.IncompleteReadError(
        partial=b"",
        expected=1,
    )

    with patch(
        "server.core.server.receive_message",
        new=AsyncMock(side_effect=disconnect_error),
    ):
        await server.handle_client(MagicMock(), writer)

    server.sessions.add_session.assert_not_called()
    server._send_session_message.assert_not_called()
    server.handle_agent_messages.assert_not_awaited()

    server.transfer_manager.abort_session.assert_not_called()
    server.sessions.remove_session.assert_not_called()

    writer.close.assert_called_once()
    writer.wait_closed.assert_awaited_once()


@pytest.mark.asyncio
async def test_handle_client_rejects_duplicate_agent_id():
    server = create_server_for_handle_client_test()
    writer = create_mock_writer()

    existing_session = SimpleNamespace(
        agent_id="AGENT_001",
    )
    server.sessions.get_session.return_value = existing_session

    hello = {
        "type": "HELLO",
        "agent_id": "AGENT_001",
        "token": "secret",
        "system_info": {},
        "network_info": {},
    }

    with (
        patch(
            "server.core.server.receive_message",
            new=AsyncMock(return_value=hello),
        ),
        patch("server.core.server.SHARED_TOKEN", "secret"),
        patch("server.core.server.logger") as logger,
    ):
        await server.handle_client(MagicMock(), writer)

    server.sessions.add_session.assert_not_called()
    server._send_session_message.assert_not_awaited()
    server.handle_agent_messages.assert_not_awaited()

    server.transfer_manager.abort_session.assert_not_called()
    server.sessions.remove_session.assert_not_called()

    writer.close.assert_called_once()
    writer.wait_closed.assert_awaited_once()

    # L'agent légitime est toujours connecté : le journal ne doit pas
    # annoncer sa déconnexion.
    messages = [call.args[0] for call in logger.info.call_args_list]
    assert not any("disconnected" in message for message in messages)


@pytest.mark.asyncio
async def test_stop_cleans_up_all_active_sessions():
    server = PRASServer.__new__(PRASServer)

    server.server = MagicMock()
    server.server.wait_closed = AsyncMock()

    server.sessions = MagicMock()
    server.transfer_manager = MagicMock()
    server.permission_manager = MagicMock()
    server.remote_operations = MagicMock()

    writer_1 = MagicMock()
    writer_2 = MagicMock()

    session_1 = SimpleNamespace(
        agent_id="AGENT_001",
        session_id="SESSION_001",
        writer=writer_1,
    )

    session_2 = SimpleNamespace(
        agent_id="AGENT_002",
        session_id="SESSION_002",
        writer=writer_2,
    )

    server.sessions.list_sessions.return_value = {
        "AGENT_001": session_1,
        "AGENT_002": session_2,
    }

    await server.stop()

    # Fermeture du serveur.
    server.server.close.assert_called_once()
    server.server.wait_closed.assert_awaited_once()

    # Arrêt global des transferts.
    server.transfer_manager.abort_all.assert_called_once()

    # Fermeture des connexions.
    writer_1.close.assert_called_once()
    writer_2.close.assert_called_once()

    # Interruption des transferts par session.
    assert server.transfer_manager.abort_session.call_count == 2

    aborted_sessions = {
        args[0] for args, _ in server.transfer_manager.abort_session.call_args_list
    }

    assert aborted_sessions == {"SESSION_001", "SESSION_002"}

    # Révocation des permissions par session.
    assert server.permission_manager.revoke_session.call_count == 2

    revoked_sessions = {
        args for args, _ in server.permission_manager.revoke_session.call_args_list
    }

    assert revoked_sessions == {
        ("AGENT_001", "SESSION_001"),
        ("AGENT_002", "SESSION_002"),
    }

    # Suppression des sessions.
    assert server.sessions.remove_session.call_count == 2

    removed_agents = {
        args[0] for args, _ in server.sessions.remove_session.call_args_list
    }

    assert removed_agents == {"AGENT_001", "AGENT_002"}


def create_transfer_confirmation_context():
    server = PRASServer.__new__(PRASServer)

    server.transfer_authorization = TransferAuthorization()
    server.transfer_manager = MagicMock()
    server._send_session_message = AsyncMock()
    server._send_transfer_result = AsyncMock()

    session = SimpleNamespace(
        agent_id="AGENT_001",
        session_id="SESSION_001",
    )

    request = server.transfer_authorization.create_request(
        agent_id="AGENT_001",
        session_id="SESSION_001",
        filename="document.txt",
        expected_size=12,
        expected_sha256="a" * 64,
    )

    server.transfer_authorization.approve(
        request.request_id,
        operator_confirmed=True,
    )

    message = {
        "request_id": request.request_id,
        "filename": "document.txt",
        "size": 12,
        "sha256": "a" * 64,
    }

    return server, session, request, message


@pytest.mark.asyncio
async def test_transfer_confirmation_accepts_valid_request():
    server, session, request, message = create_transfer_confirmation_context()

    server.transfer_manager.start_upload.return_value = "TRANSFER_001"

    await server._handle_transfer_confirmation(session, message)

    assert request.status == "Consumed"

    server.transfer_manager.start_upload.assert_called_once_with(request)

    server._send_session_message.assert_awaited_once()

    server._send_transfer_result.assert_not_awaited()


@pytest.mark.asyncio
async def test_transfer_confirmation_rejects_wrong_agent():
    server, session, request, message = create_transfer_confirmation_context()

    session.agent_id = "AGENT_002"

    await server._handle_transfer_confirmation(session, message)

    assert request.status == "Approved"

    server.transfer_manager.start_upload.assert_not_called()

    server._send_transfer_result.assert_awaited_once()


@pytest.mark.asyncio
async def test_transfer_confirmation_rejects_wrong_session():
    server, session, request, message = create_transfer_confirmation_context()

    session.session_id = "SESSION_002"

    await server._handle_transfer_confirmation(session, message)

    assert request.status == "Approved"

    server.transfer_manager.start_upload.assert_not_called()

    server._send_transfer_result.assert_awaited_once()


@pytest.mark.asyncio
async def test_transfer_confirmation_marks_request_failed_on_start_error():
    server, session, request, message = create_transfer_confirmation_context()

    server.transfer_manager.start_upload.side_effect = RuntimeError(
        "Transfer initialization failed."
    )

    await server._handle_transfer_confirmation(session, message)

    assert request.status == "Failed"

    server.transfer_manager.start_upload.assert_called_once_with(request)

    server._send_transfer_result.assert_awaited_once()

    server._send_session_message.assert_not_awaited()
