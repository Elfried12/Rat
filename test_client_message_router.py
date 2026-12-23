import asyncio
import json
import struct

from client.core.client import PRASClient
from shared.protocol import (
    MESSAGE_HEARTBEAT_ACK,
    MESSAGE_TRANSFER_REQUEST,
)


def encode_message(message):
    payload = json.dumps(message).encode("utf-8")
    return struct.pack("!I", len(payload)) + payload


async def test_message_routing():
    # Création d'un client de test sans connexion réseau.
    client = object.__new__(PRASClient)

    client.running = True
    client.connected = True
    client.reader = asyncio.StreamReader()

    client.heartbeat_queue = asyncio.Queue()
    client.control_queue = asyncio.Queue()

    # Préparation de deux messages distincts.
    heartbeat_message = {"type": MESSAGE_HEARTBEAT_ACK}

    control_message = {
        "type": MESSAGE_TRANSFER_REQUEST,
        "request_id": "TEST_001",
    }

    # Injection des messages dans le flux de test.
    client.reader.feed_data(encode_message(heartbeat_message))
    client.reader.feed_data(encode_message(control_message))
    client.reader.feed_eof()

    # Le lecteur termine normalement après la fermeture du flux.
    try:
        await client._message_reader()
    except asyncio.IncompleteReadError:
        pass

    # Vérification du routage.
    heartbeat = client.heartbeat_queue.get_nowait()
    control = client.control_queue.get_nowait()

    assert heartbeat["type"] == MESSAGE_HEARTBEAT_ACK
    assert control["type"] == MESSAGE_TRANSFER_REQUEST

    assert client.heartbeat_queue.empty()
    assert client.control_queue.empty()

    print("[OK] HEARTBEAT_ACK dirigé vers heartbeat_queue.")
    print("[OK] TRANSFER_REQUEST dirigé vers control_queue.")
    print("[OK] Aucun message mal acheminé.")
    print("\nTous les tests sont réussis.")


if __name__ == "__main__":
    asyncio.run(test_message_routing())
