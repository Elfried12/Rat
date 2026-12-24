"""Lecture de l'écran."""

from PIL import ImageGrab


def grab_screen():
    """Capture l'écran principal uniquement."""

    return ImageGrab.grab()
