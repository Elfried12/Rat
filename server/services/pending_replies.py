"""Association des réponses d'un agent aux questions posées par le serveur."""

import asyncio
import uuid
from dataclasses import dataclass


@dataclass(frozen=True)
class _PendingReply:
    session_id: str
    reply_type: str
    future: asyncio.Future


class PendingReplies:
    """Garantit qu'une réponse n'est acceptée qu'une fois, dans sa session."""

    def __init__(self):
        self._pending = {}

    async def exchange(self, session, message, reply_type, send, timeout):
        """Envoie un message et attend sa réponse.

        Lève TimeoutError sans réponse, ConnectionError si la session se termine.
        """

        request_id = uuid.uuid4().hex
        future = asyncio.get_running_loop().create_future()
        self._pending[request_id] = _PendingReply(
            session.session_id, reply_type, future
        )

        try:
            async with asyncio.timeout(timeout):
                await send(session, {**message, "request_id": request_id})
                return await future
        finally:
            del self._pending[request_id]

    def resolve(self, session, message):
        """Transmet une réponse. Retourne False si elle n'était pas attendue."""

        request_id = message.get("request_id")
        pending = self._pending.get(request_id) if isinstance(request_id, str) else None

        if (
            pending is None
            or pending.session_id != session.session_id
            or pending.reply_type != message.get("type")
            or pending.future.done()
        ):
            return False

        pending.future.set_result(message)
        return True

    def close_session(self, session_id):
        """Interrompt toutes les attentes d'une session terminée."""

        for pending in self._pending.values():
            if pending.session_id == session_id and not pending.future.done():
                pending.future.set_exception(ConnectionError("Session closed."))
