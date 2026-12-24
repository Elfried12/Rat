import sys
from types import SimpleNamespace

import numpy
import pytest

from client.modules import camera


class FakeDevice:
    def __init__(self, frames, opened=True):
        self.frames = list(frames)
        self.opened = opened
        self.released = False

    def isOpened(self):  # noqa: N802
        return self.opened

    def read(self):
        if not self.frames:
            return False, None

        frame = self.frames.pop(0)
        if isinstance(frame, Exception):
            raise frame
        return True, frame

    def release(self):
        self.released = True


@pytest.fixture
def install(monkeypatch):
    def run(device):
        fake = SimpleNamespace(
            CAP_DSHOW=700,
            CAP_ANY=0,
            COLOR_BGR2RGB=4,
            VideoCapture=lambda index, backend: device,
            cvtColor=lambda frame, code: frame[:, :, ::-1].copy(),
        )
        monkeypatch.setitem(sys.modules, "cv2", fake)
        return device

    return run


def frame(blue=0, red=0):
    pixels = numpy.zeros((2, 3, 3), dtype=numpy.uint8)
    pixels[:, :] = (blue, 0, red)
    return pixels


def test_photo_uses_the_last_frame_with_true_colors(install):
    dark = [frame()] * (camera.WARM_UP_FRAMES - 1)
    device = install(FakeDevice([*dark, frame(red=200)]))

    image = camera.take_photo()

    assert image.size == (3, 2)
    assert image.getpixel((0, 0)) == (200, 0, 0)
    assert device.released


@pytest.mark.parametrize(
    "device", [FakeDevice([], opened=False), FakeDevice([], opened=True)]
)
def test_unavailable_camera_is_reported_and_released(install, device):
    install(device)

    with pytest.raises(camera.CameraUnavailableError):
        camera.take_photo()

    assert device.released


def test_camera_is_released_after_an_error(install):
    device = install(FakeDevice([RuntimeError("pilote")]))

    with pytest.raises(RuntimeError):
        camera.take_photo()

    assert device.released


def test_opencv_exposes_what_is_used():
    """Vérifie la vraie bibliothèque, sans ouvrir de caméra."""

    import cv2

    assert cv2.CAP_DSHOW and cv2.VideoCapture
    red = cv2.cvtColor(frame(red=200), cv2.COLOR_BGR2RGB)
    assert tuple(red[0, 0]) == (200, 0, 0)
