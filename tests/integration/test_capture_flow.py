"""Capture d'écran de bout en bout : vrai serveur, vrai client, TLS."""

import pytest
from PIL import Image

from client.modules import screenshot


@pytest.fixture
def grabbed(monkeypatch):
    """Remplace l'écran réel ; compte les captures."""

    captures = []

    def grab_screen():
        captures.append(1)
        return Image.new("RGB", (640, 480), "navy")

    monkeypatch.setattr(screenshot, "CAPTURE_DELAY", 0)
    monkeypatch.setattr(screenshot, "grab_screen", grab_screen)
    monkeypatch.setattr(screenshot, "open_preview", lambda path: False)
    return captures


@pytest.fixture
def screenshot_request(lab, wait_until):
    _, client, _, handler = lab

    async def run(approved):
        await handler.execute("screenshot message d'erreur")
        await wait_until(client.consents.pending_requests)
        request = client.consents.pending_requests()[0]
        assert request.reason == "message d'erreur"
        await client._answer_consent(str(request.number), approved=approved)

    return run


@pytest.fixture
def wait_done(lab, wait_until):
    async def run():
        await wait_until(lambda: not lab[0].remote_operations._running)

    return run


def saved(server):
    return list(server.remote_operations._captures.root.rglob("*.*"))


async def test_image_is_sent_only_after_share(
    lab, grabbed, screenshot_request, wait_until, wait_done
):
    server, client, _, _ = lab

    await screenshot_request(approved=True)
    await wait_until(lambda: client.capturer.awaiting_decision)
    (preview,) = client.capturer.root.iterdir()
    content = preview.read_bytes()
    assert saved(server) == []

    client._decide_capture(share=True)
    await wait_done()

    (path,) = saved(server)
    assert path.read_bytes() == content
    assert list(client.capturer.root.iterdir()) == []
    assert client.consents.active_permissions() == {}


async def test_discarded_image_never_leaves_the_client(
    lab, grabbed, screenshot_request, wait_until, wait_done, capsys
):
    server, client, _, _ = lab

    await screenshot_request(approved=True)
    await wait_until(lambda: client.capturer.awaiting_decision)
    client._decide_capture(share=False)
    await wait_done()

    assert saved(server) == []
    assert "image non partagée" in capsys.readouterr().out


async def test_refusal_captures_nothing(lab, grabbed, screenshot_request, wait_done):
    await screenshot_request(approved=False)
    await wait_done()

    assert grabbed == []


async def test_heartbeats_continue_while_user_decides(
    lab, grabbed, screenshot_request, wait_until, wait_done
):
    """Les autres messages du serveur restent traités pendant la décision."""

    _, client, _, _ = lab

    await screenshot_request(approved=True)
    await wait_until(lambda: client.capturer.awaiting_decision)
    await client.control_queue.join()

    client._decide_capture(share=False)
    await wait_done()


async def test_second_capture_is_rejected_meanwhile(
    lab, grabbed, screenshot_request, wait_until, wait_done
):
    _, client, _, _ = lab

    await screenshot_request(approved=True)
    await wait_until(lambda: client.capturer.awaiting_decision)
    await client._start_screen_capture({"request_id": "R2", "operation_id": "OP2"})
    assert len(grabbed) == 1

    client._decide_capture(share=False)
    await wait_done()


async def test_server_cannot_capture_without_consent(lab, grabbed):
    _, client, _, _ = lab

    await client._start_screen_capture({"request_id": "R1", "operation_id": "OP1"})
    await client.capture_task

    assert grabbed == []


async def test_disconnection_deletes_the_preview(
    lab, grabbed, screenshot_request, wait_until, wait_done
):
    server, client, _, _ = lab

    await screenshot_request(approved=True)
    await wait_until(lambda: client.capturer.awaiting_decision)
    await client._close_connection()
    await wait_done()

    assert list(client.capturer.root.iterdir()) == []
    assert saved(server) == []
