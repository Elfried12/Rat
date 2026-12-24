import asyncio
from unittest.mock import AsyncMock, MagicMock

from client.core.client import PRASClient
from shared.protocol import (
    MESSAGE_TRANSFER_CANCEL,
    MESSAGE_TRANSFER_COMPLETE,
    MESSAGE_TRANSFER_DATA,
)


def create_client():
    client = PRASClient.__new__(PRASClient)

    client.connected = True
    client.writer = object()
    client.send_lock = asyncio.Lock()

    client.transfer_status = "Sending"
    client.pending_request_id = "REQUEST_001"
    client.active_transfer_id = "TRANSFER_001"

    client.outgoing_file = {
        "filename": "test.txt",
        "size": 10,
    }

    client.file_manager = MagicMock()
    client.receiver = MagicMock()
    client.receiver.abort.return_value = None
    client._send = AsyncMock()

    return client


async def test_cancel_during_transfer():
    client = create_client()

    result = await client._cancel_transfer()

    assert result is True
    assert client.transfer_status == "Cancelling"

    client._send.assert_awaited_once_with(
        {
            "type": MESSAGE_TRANSFER_CANCEL,
            "transfer_id": "TRANSFER_001",
        }
    )

    print("[OK] Annulation d'un transfert actif.")


async def test_cancel_after_confirmation():
    client = create_client()

    client.transfer_status = "Confirmed"
    client.active_transfer_id = None

    result = await client._cancel_transfer()

    assert result is False
    assert client.transfer_status == "Confirmed"

    client._send.assert_not_awaited()

    print("[OK] Annulation prématurée après confirmation refusée.")


async def test_cancel_without_transfer():
    client = create_client()

    client.transfer_status = "Idle"
    client.pending_request_id = None
    client.active_transfer_id = None

    result = await client._cancel_transfer()

    assert result is False
    client._send.assert_not_awaited()

    print("[OK] Annulation sans transfert refusée.")


async def test_sending_stops_after_cancellation():
    client = create_client()

    async def cancel_after_first_chunk(message):
        if message["type"] == MESSAGE_TRANSFER_DATA:
            client.transfer_status = "Cancelling"

    client._send = AsyncMock(side_effect=cancel_after_first_chunk)

    client.file_manager.read_chunks.return_value = iter(
        [
            b"bloc-1",
            b"bloc-2",
            b"bloc-3",
        ]
    )

    await client._send_file_chunks()

    sent_messages = [call.args[0] for call in client._send.await_args_list]

    data_messages = [
        message for message in sent_messages if message["type"] == MESSAGE_TRANSFER_DATA
    ]

    complete_messages = [
        message
        for message in sent_messages
        if message["type"] == MESSAGE_TRANSFER_COMPLETE
    ]

    assert len(data_messages) == 1
    assert len(complete_messages) == 0
    assert client.transfer_status == "Cancelling"

    print("[OK] Envoi interrompu après le premier bloc.")
    print("[OK] Aucun message TRANSFER_COMPLETE envoyé.")


async def main():
    await test_cancel_during_transfer()
    await test_cancel_after_confirmation()
    await test_cancel_without_transfer()
    await test_sending_stops_after_cancellation()

    print("\nTous les tests sont réussis.")


if __name__ == "__main__":
    asyncio.run(main())
