import asyncio
import io
import os
import threading

import pytest
from PIL import Image

from client.modules import image_capture as module
from client.modules.image_capture import (
    IMAGE_SOURCES,
    CaptureDeclinedError,
    ImageCapturer,
    encode_capture,
)
from server.services.agent_storage import AgentStorage
from server.services.remote_operations import RemoteOperations
from shared.protocol import MAX_CAPTURE_SIZE

SCREEN = IMAGE_SOURCES["SCREEN_CAPTURE_REQUEST"]


def noise(width, height):
    """Image impossible à bien compresser : le cas le plus défavorable."""

    return Image.frombytes("RGB", (width, height), os.urandom(width * height * 3))


@pytest.fixture
def opened(monkeypatch):
    """Capture simulée ; retourne les aperçus ouverts."""

    previews = []

    def open_preview(path):
        previews.append(path.read_bytes())
        return True

    monkeypatch.setattr(module, "CAPTURE_DELAY", 0)
    monkeypatch.setattr(
        module.screenshot, "grab_screen", lambda: Image.new("RGB", (640, 480))
    )
    monkeypatch.setattr(module, "open_preview", open_preview)
    return previews


@pytest.fixture
def capturer(tmp_path):
    return ImageCapturer(tmp_path / "previews", timeout=5)


async def answer(capturer, share):
    task = asyncio.create_task(capturer.capture(SCREEN))

    async with asyncio.timeout(5):
        while not capturer.awaiting_decision:
            await asyncio.sleep(0.01)

    assert len(list(capturer.root.iterdir())) == 1
    capturer.decide(share)
    return await task


def test_small_capture_keeps_its_dimensions():
    content = encode_capture(Image.new("RGBA", (1920, 1080), "white"))

    assert Image.open(io.BytesIO(content)).size == (1920, 1080)


def test_large_capture_is_reduced_to_fit():
    content = encode_capture(noise(1920, 1080))

    image = Image.open(io.BytesIO(content))
    assert len(content) <= MAX_CAPTURE_SIZE
    assert image.width < 1920
    assert image.width / image.height == pytest.approx(16 / 9, rel=0.01)


def test_capture_that_cannot_fit_is_refused():
    with pytest.raises(ValueError):
        encode_capture(noise(400, 400), max_size=100)


async def test_shared_image_is_exactly_the_preview(opened, capturer):
    content = await answer(capturer, share=True)

    assert opened == [content]
    assert list(capturer.root.iterdir()) == []


async def test_discarded_image_is_deleted(opened, capturer):
    with pytest.raises(CaptureDeclinedError):
        await answer(capturer, share=False)

    assert list(capturer.root.iterdir()) == []


async def test_silence_deletes_the_image(opened, tmp_path):
    capturer = ImageCapturer(tmp_path / "previews", timeout=0.05)

    with pytest.raises(CaptureDeclinedError):
        await capturer.capture(SCREEN)

    assert list(capturer.root.iterdir()) == []


async def test_interruption_deletes_the_preview(opened, capturer):
    task = asyncio.create_task(capturer.capture(SCREEN))

    while not capturer.awaiting_decision:
        await asyncio.sleep(0.01)

    task.cancel()
    await asyncio.gather(task, return_exceptions=True)

    assert list(capturer.root.iterdir()) == []
    assert capturer.decide(True) is False


def test_decision_without_capture_is_refused(capturer):
    assert capturer.decide(True) is False


def test_old_previews_are_deleted_at_startup(tmp_path):
    (tmp_path / "apercu-ancien.jpg").write_bytes(b"x")

    ImageCapturer(tmp_path, timeout=1)

    assert list(tmp_path.iterdir()) == []


async def test_blocked_source_is_abandoned(capturer, monkeypatch):
    release = threading.Event()
    monkeypatch.setattr(module, "CAPTURE_DELAY", 0)
    monkeypatch.setattr(module, "GRAB_TIMEOUT", 0.05)
    monkeypatch.setattr(module.screenshot, "grab_screen", release.wait)

    try:
        with pytest.raises(TimeoutError):
            await capturer.capture(SCREEN)
    finally:
        release.set()

    assert list(capturer.root.iterdir()) == []


# --- Côté serveur


JPEG = "/9j/AP/Z"  # FF D8 FF 00 FF D9


def test_server_accepts_a_bounded_jpeg():
    assert RemoteOperations._decode_capture(JPEG) == b"\xff\xd8\xff\x00\xff\xd9"


@pytest.mark.parametrize(
    "image",
    [
        None,
        42,
        "",
        "pas du base64 !",
        "TVqQAAMAAAA=",
        "é",
        "A" * (MAX_CAPTURE_SIZE * 2),
    ],
)
def test_server_rejects_anything_else(image):
    assert RemoteOperations._decode_capture(image) is None


def test_storage_keeps_recent_files(tmp_path):
    storage = AgentStorage(tmp_path, "capture", "jpg", keep=2)

    saved = [storage.save("AGENT_001", bytes([number])) for number in range(4)]

    assert sorted((tmp_path / "AGENT_001").iterdir()) == saved[-2:]
