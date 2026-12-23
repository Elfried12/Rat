import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

from server.core.server import PRASServer


async def test_initialization_failure():
    server = PRASServer.__new__(PRASServer)

    request = SimpleNamespace(
        request_id="REQUEST_001",
        agent_id="AGENT_001",
        session_id="SESSION_001",
        status="Approved",
    )

    session = SimpleNamespace(
        agent_id="AGENT_001",
        session_id="SESSION_001",
    )

    server.transfer_authorization = MagicMock()
    server.transfer_authorization.get_request.return_value = request

    def consume_request(**kwargs):
        request.status = "Consumed"
        return True

    server.transfer_authorization.consume.side_effect = consume_request

    server.transfer_authorization.fail.side_effect = lambda **kwargs: (
        setattr(request, "status", "Failed") or True
    )

    server.transfer_manager = MagicMock()
    server.transfer_manager.start_upload.side_effect = OSError("Simulated disk error")

    server._send_session_message = AsyncMock()
    server._send_transfer_result = AsyncMock()

    await server._handle_transfer_confirmation(
        session,
        {
            "request_id": "REQUEST_001",
            "filename": "test.txt",
            "size": 10,
            "sha256": "a" * 64,
        },
    )

    assert request.status == "Failed"

    server.transfer_authorization.fail.assert_called_once()

    server.transfer_manager.abort_upload.assert_not_called()

    server._send_transfer_result.assert_awaited_once()

    result = server._send_transfer_result.await_args.args

    assert result[1] == "REQUEST_001"
    assert result[2] is False
    assert "Simulated disk error" in result[3]

    print("[OK] Échec de création du transfert détecté.")
    print("[OK] Autorisation Consumed -> Failed.")
    print("[OK] Aucun transfert actif conservé.")
    print("[OK] Résultat d'échec transmis au client.")


if __name__ == "__main__":
    asyncio.run(test_initialization_failure())
