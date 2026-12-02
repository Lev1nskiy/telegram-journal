"""Малые общие контракты будущих модулей; содержимое не выходит из профиля."""
from dataclasses import dataclass
from typing import Protocol
from search_contracts import SearchProvider


@dataclass(frozen=True)
class SourceReference:
    owner: int
    scope: bytes
    source_id: int
    source_version: str


@dataclass(frozen=True)
class ExtractedText:
    source: SourceReference
    text: str
    source_type: str
    expires_at: int
    producer_version: str


@dataclass(frozen=True)
class StructuredEvent:
    source: SourceReference
    event_type: str
    observed_at: float


@dataclass(frozen=True)
class BackgroundJob:
    source: SourceReference
    state: str
    attempts: int
    lease: float


@dataclass(frozen=True)
class SemanticDocument:
    source: SourceReference
    model_version: str
    text_version: str


@dataclass(frozen=True)
class TaskCandidate:
    source: SourceReference
    text: str
    requires_confirmation: bool = True


@dataclass(frozen=True)
class ContextReference:
    source: SourceReference
    before: int = 1
    after: int = 1


@dataclass(frozen=True)
class NotificationPolicy:
    owner: int
    category: str
    enabled: bool


class IntelligenceSource(Protocol):
    def extract(self, reference: SourceReference) -> ExtractedText | None: ...


class ModelRegistry(Protocol):
    def resolve(self, model_id: str) -> dict: ...
