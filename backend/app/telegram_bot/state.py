import os
from collections import OrderedDict
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from app.schemas.telegram_intent import IntentEntities, IntentName


@dataclass
class PendingConfirmation:
    telegram_id: int
    created_update_id: int | None
    intent: IntentName
    entities: IntentEntities
    action: dict[str, Any]
    preview: str
    expires_at: float


@dataclass
class PendingClarification:
    intent: IntentName
    messages: list[str]
    expires_at: float


class ConversationState:
    def __init__(self) -> None:
        self.confirmations: dict[int, PendingConfirmation] = {}
        self.clarifications: dict[int, PendingClarification] = {}


class UpdateDeduplicator:
    def __init__(self, capacity: int) -> None:
        self.capacity = capacity
        self._seen: OrderedDict[int, None] = OrderedDict()

    def remember(self, update_id: int) -> bool:
        if update_id in self._seen:
            return False
        self._seen[update_id] = None
        if len(self._seen) > self.capacity:
            self._seen.popitem(last=False)
        return True


class PollingStateError(Exception):
    """Raised when a polling update offset cannot be read or written."""


class PollingOffsetStore:
    def __init__(self, path: Path) -> None:
        self.path = path

    def load(self) -> int | None:
        try:
            raw_value = self.path.read_text(encoding="ascii").strip()
        except FileNotFoundError:
            return None
        except OSError as exc:
            raise PollingStateError("Polling offset could not be read") from exc
        try:
            offset = int(raw_value)
        except ValueError as exc:
            raise PollingStateError("Polling offset file is invalid") from exc
        if offset < 0:
            raise PollingStateError("Polling offset file is invalid")
        return offset

    def save(self, offset: int) -> None:
        temporary_path = self.path.with_suffix(self.path.suffix + ".tmp")
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with temporary_path.open("w", encoding="ascii") as state_file:
                state_file.write(str(offset))
                state_file.flush()
                os.fsync(state_file.fileno())
            os.replace(temporary_path, self.path)
        except OSError as exc:
            raise PollingStateError("Polling offset could not be saved") from exc
