import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

from server.core.server import PRASServer


def create_server():
    server = PRASServer.__new__(PRASServer)

    server.transfer_manager = MagicMock()
    server.transfer_manager.active_transfers = {}

    server._send_transfer_result = AsyncMock()

    return server


def create_session(agent_id, session_id):
    return SimpleNamespace(
        agent_id=agent_id,
        session_id=session_id,
    )


async def test_foreign_transfer_is_protected():
    server = create_server()

    owner_session = create_session(
        "AGENT_001",
        "SESSION_001",
    )

    attacker_session = create_session(
        "AGENT_002",
        "SESSION_002",
    )

    transfer = SimpleNamespace(
        transfer_id="TRANSFER_001",
        request_id="REQUEST_001",
        agent_id=owner_session.agent_id,
        session_id=owner_session.session_id,
    )

    server.transfer_manager.active_transfers["TRANSFER_001"] = transfer

    await server._handle_transfer_data(
        attacker_session,
        {
            "transfer_id": "TRANSFER_001",
            "data": "YWJj",
        },
    )

    server.transfer_manager.abort_upload.assert_not_called()

    assert "TRANSFER_001" in server.transfer_manager.active_transfers

    server._send_transfer_result.assert_awaited_once()

    print("[OK] Accès étranger refusé.")
    print("[OK] Le transfert de AGENT_001 est protégé.")


async def test_owner_invalid_data_aborts_transfer():
    server = create_server()

    session = create_session(
        "AGENT_001",
        "SESSION_001",
    )

    transfer = SimpleNamespace(
        transfer_id="TRANSFER_001",
        request_id="REQUEST_001",
        agent_id=session.agent_id,
        session_id=session.session_id,
    )

    server.transfer_manager.active_transfers["TRANSFER_001"] = transfer

    await server._handle_transfer_data(
        session,
        {
            "transfer_id": "TRANSFER_001",
            "data": "INVALID_BASE64!!!",
        },
    )

    server.transfer_manager.abort_upload.assert_called_once_with("TRANSFER_001")

    print("[OK] Données invalides détectées.")
    print("[OK] Le transfert propriétaire est annulé.")


async def main():
    await test_foreign_transfer_is_protected()
    await test_owner_invalid_data_aborts_transfer()

    print("\nTous les tests sont réussis.")


if __name__ == "__main__":
    asyncio.run(main())
