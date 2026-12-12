from dataclasses import dataclass
from typing import Any, Literal, Protocol, TypedDict, NotRequired


@dataclass(frozen=True)
class Confirmation:
    action_id: str
    decision: Literal["approve", "reject", "comment"]
    comment: str | None = None


class PendingAction(TypedDict):
    action_id: str
    plan_hash: str
    plan: dict[str, Any]


class SessionState(TypedDict):
    status: Literal["created", "needs_confirmation", "answer", "error"]
    run_status: NotRequired[str]
    action: NotRequired[PendingAction]
    report: NotRequired[dict[str, Any]]
    view: NotRequired[dict[str, Any]]
    message: NotRequired[str]
    error: NotRequired[str]


class SessionSnapshot(SessionState):
    session_id: str


class GraphPort(Protocol):
    def invoke(self, session_id: str, text: str) -> None: ...
    def resume(self, session_id: str, decision: Confirmation) -> None: ...
    def get_state(self, session_id: str) -> SessionState: ...
