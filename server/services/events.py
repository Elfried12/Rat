"""Flux d'évènements de l'opérateur, partagé par la console et le web.

Mémoire tampon bornée : les évènements récents sont conservés pour que
l'interface web puisse les relire, les plus anciens sont oubliés.
"""

from collections import deque
from datetime import UTC, datetime

from shared.validators import sanitize_text

MAX_EVENTS = 200
MAX_EVENT_LENGTH = 300


class ServerEvents:
    def __init__(self, capacity=MAX_EVENTS):
        self._events = deque(maxlen=capacity)
        self._counter = 0

    @property
    def latest_id(self):
        return self._counter

    def emit(self, text):
        """Ajoute un évènement et retourne le texte nettoyé affiché."""

        # Les retours à la ligne sont réduits : le flux est fait de lignes.
        collapsed = sanitize_text(" ".join(str(text).split()), MAX_EVENT_LENGTH)

        if "[!]" in collapsed:
            level = "warn"
        elif "[+]" in collapsed:
            level = "ok"
        else:
            level = "info"

        self._counter += 1
        self._events.append(
            {
                "id": self._counter,
                "time": datetime.now(UTC).isoformat(timespec="seconds"),
                "level": level,
                "text": collapsed,
            }
        )
        return collapsed

    def since(self, after):
        """Retourne les évènements dont l'identifiant dépasse `after`."""

        try:
            threshold = int(after)
        except TypeError, ValueError:
            threshold = 0

        return [event for event in self._events if event["id"] > threshold]
