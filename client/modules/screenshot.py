"""Capture d'écran ponctuelle, montrée à l'utilisateur avant tout envoi.

L'image aperçue est exactement celle qui sera transmise, octet pour octet.
"""

import asyncio
import io
import os
import uuid
from pathlib import Path

from PIL import Image, ImageGrab

from client.services.logger import logger
from shared.protocol import MAX_CAPTURE_SIZE

# Laisse le temps de masquer une fenêtre ou de changer d'avis.
CAPTURE_DELAY = 3
JPEG_QUALITIES = (85, 70, 55)
MIN_WIDTH = 320


class CaptureDeclinedError(Exception):
    """L'utilisateur n'a pas partagé l'image, ou n'a pas répondu."""


def grab_screen():
    """Capture l'écran principal uniquement."""

    return ImageGrab.grab()


def encode_capture(image, max_size=MAX_CAPTURE_SIZE):
    """Encode en JPEG sous la limite d'un message, en réduisant si nécessaire."""

    image = image.convert("RGB")

    while True:
        for quality in JPEG_QUALITIES:
            buffer = io.BytesIO()
            image.save(buffer, "JPEG", quality=quality)

            if buffer.tell() <= max_size:
                return buffer.getvalue()

        if image.width <= MIN_WIDTH:
            raise ValueError("Capture trop volumineuse.")

        image = image.resize(
            (max(1, image.width * 3 // 4), max(1, image.height * 3 // 4)),
            Image.Resampling.LANCZOS,
        )


def open_preview(path):
    """Ouvre l'aperçu dans la visionneuse. Retourne False si c'est impossible."""

    if not hasattr(os, "startfile"):
        return False

    try:
        os.startfile(path)
    except OSError:
        return False

    return True


class ScreenCapturer:
    """Capture, présente l'image, puis attend la décision de l'utilisateur."""

    def __init__(self, preview_root, timeout):
        self.root = Path(preview_root).resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self._timeout = timeout
        self._decision = None

        # Aperçus laissés par un arrêt brutal ou verrouillés par la visionneuse.
        for path in self.root.glob("apercu-*.jpg"):
            self._delete(path)

    @staticmethod
    def _delete(path):
        try:
            path.unlink(missing_ok=True)
        except OSError:
            logger.warning("Capture preview not deleted yet: %s", path.name)

    @property
    def awaiting_decision(self):
        return self._decision is not None and not self._decision.done()

    def decide(self, share):
        """Enregistre la réponse. Retourne False si aucune image n'attend."""

        if not self.awaiting_decision:
            return False

        self._decision.set_result(share)
        return True

    async def capture(self):
        """Retourne l'image à envoyer, ou lève CaptureDeclinedError."""

        print(f"[CAPTURE] Écran principal capturé dans {CAPTURE_DELAY} s.")
        await asyncio.sleep(CAPTURE_DELAY)

        content = await asyncio.to_thread(lambda: encode_capture(grab_screen()))

        path = self.root / f"apercu-{uuid.uuid4().hex}.jpg"
        self._decision = asyncio.get_running_loop().create_future()

        try:
            path.write_bytes(content)
            self._present(path, len(content))

            async with asyncio.timeout(self._timeout):
                shared = await self._decision

        except TimeoutError:
            print("\n[CAPTURE] Sans réponse : image supprimée, rien n'a été envoyé.")
            raise CaptureDeclinedError from None

        finally:
            self._decision = None
            self._delete(path)

        if not shared:
            raise CaptureDeclinedError

        return content

    def _present(self, path, size):
        opened = open_preview(path)

        print("\n========== APERÇU DE LA CAPTURE ==========")
        print(f"Image     : {path} ({size // 1024} Ko)")
        print(
            "Vérifiez l'image qui vient de s'ouvrir."
            if opened
            else "Ouvrez ce fichier pour vérifier l'image."
        )
        print("Envoyer   : share")
        print("Supprimer : discard")
        print(f"Sans réponse sous {self._timeout} s, l'image est supprimée.")
        print("==========================================")
