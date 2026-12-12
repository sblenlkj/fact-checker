"""Transport-level session and workflow DTOs."""

from typing import Any, Literal

from pydantic import BaseModel, Field


class CreateSessionResponse(BaseModel):
    session_id: str


class MessageRequest(BaseModel):
    text: str = Field(min_length=1, max_length=10000)


class ConfirmRequest(BaseModel):
    action_id: str = Field(min_length=1)
    decision: Literal["approve", "reject", "comment"]
    comment: str | None = Field(default=None, max_length=2000)


class SessionResponse(BaseModel):
    session_id: str
    status: Literal["created", "needs_confirmation", "answer", "error"]
    run_status: str | None = None
    action: dict[str, Any] | None = None
    report: dict[str, Any] | None = None
    view: dict[str, Any] | None = None
    message: str | None = None
    error: str | None = None
