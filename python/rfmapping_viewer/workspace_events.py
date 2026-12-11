"""Public event and toolbar values shared by workspace extensions."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import TYPE_CHECKING, Literal, NamedTuple

if TYPE_CHECKING:
    from rfmapping_viewer.addon_api import WorkspaceDocument
    from rfmapping_viewer.settings import ViewerSettings
    from rfmapping_viewer.viewer_state import ViewerSyncState


class WorkspaceEventKind(StrEnum):
    READY = "ready"
    CLOSED = "closed"
    CHANGED = "changed"
    UNITS_CHANGED = "units_changed"
    SETTINGS = "settings"
    GROUPS_CHANGED = "groups_changed"


@dataclass(frozen=True)
class WorkspaceEvent:
    kind: WorkspaceEventKind
    document: WorkspaceDocument | None
    changed_fields: frozenset[str] = frozenset()
    state: ViewerSyncState | None = None
    settings: ViewerSettings | None = None

    @property
    def scope(self) -> Literal["document", "workspace"]:
        return "workspace" if self.document is None else "document"


class WorkspaceToolbarAction(NamedTuple):
    label: str
    enabled: bool
    status_text: str = ""
