"""Photo unique par la webcam.

La caméra n'est ouverte que le temps de la photo, soit une à deux secondes. Son
voyant, s'il existe, est commandé par le matériel : PRAS n'y touche pas.
"""

import os

from PIL import Image

CAMERA_INDEX = 0
# Les premières images sont sombres, le temps que l'exposition se règle.
WARM_UP_FRAMES = 15


class CameraUnavailableError(Exception):
    """Caméra absente, déjà utilisée ou bloquée par Windows."""


def take_photo():
    # Importé à l'usage : OpenCV est lourd et la plupart des sessions s'en passent.
    import cv2

    backend = cv2.CAP_DSHOW if os.name == "nt" else cv2.CAP_ANY
    device = cv2.VideoCapture(CAMERA_INDEX, backend)

    try:
        frame = None

        if device.isOpened():
            for _ in range(WARM_UP_FRAMES):
                success, latest = device.read()
                frame = latest if success else frame
    finally:
        # Éteint la caméra, même en cas d'erreur.
        device.release()

    if frame is None:
        raise CameraUnavailableError("Aucune caméra utilisable.")

    return Image.fromarray(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB))
