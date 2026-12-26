"""Who is connected right now. Held in memory, so the server runs as one process."""

import asyncio
import contextlib
import uuid
from typing import Literal

from fastapi import WebSocket

Role = Literal["device", "viewer"]

CLOSE_UNAUTHORIZED = 4401
CLOSE_REPLACED = 4001
CLOSE_IDLE = 4002
CLOSE_POLICY = 1008


class Connection:
    def __init__(self, websocket: WebSocket, role: Role, principal_id: uuid.UUID, family_id: uuid.UUID | None = None):
        self.websocket = websocket
        self.role = role
        self.principal_id = principal_id  # device id, or viewer's user id
        self.family_id = family_id  # viewer's login, so logout can drop it
        self._lock = asyncio.Lock()

    async def send(self, message: dict) -> None:
        # A peer that is already gone is handled by its own disconnect path.
        with contextlib.suppress(Exception):
            async with self._lock:
                await self.websocket.send_json(message)

    async def close(self, code: int) -> None:
        with contextlib.suppress(Exception):
            async with self._lock:
                await self.websocket.close(code)


class Hub:
    def __init__(self) -> None:
        self._connections: dict[tuple[Role, uuid.UUID], Connection] = {}
        self.grace_tasks: dict[tuple[Role, uuid.UUID], asyncio.Task] = {}

    def get(self, role: Role, principal_id: uuid.UUID) -> Connection | None:
        return self._connections.get((role, principal_id))

    async def register(self, connection: Connection) -> None:
        key = (connection.role, connection.principal_id)
        previous = self._connections.get(key)
        self._connections[key] = connection
        if previous:
            await previous.close(CLOSE_REPLACED)

    def unregister(self, connection: Connection) -> bool:
        """False if a newer connection has already taken this one's place."""
        key = (connection.role, connection.principal_id)
        if self._connections.get(key) is not connection:
            return False
        del self._connections[key]
        return True

    async def send(self, role: Role, principal_id: uuid.UUID, message: dict) -> None:
        if connection := self.get(role, principal_id):
            await connection.send(message)

    async def disconnect(self, role: Role, principal_id: uuid.UUID, code: int = CLOSE_UNAUTHORIZED) -> None:
        if connection := self.get(role, principal_id):
            await connection.close(code)

    def cancel_grace(self, role: Role, principal_id: uuid.UUID) -> None:
        if task := self.grace_tasks.pop((role, principal_id), None):
            task.cancel()

    def clear(self) -> None:
        for task in self.grace_tasks.values():
            task.cancel()
        self.grace_tasks.clear()
        self._connections.clear()


hub = Hub()
