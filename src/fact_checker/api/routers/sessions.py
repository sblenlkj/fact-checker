"""Protected session endpoints; routers never invoke individual tools."""

from fastapi import APIRouter, Depends
from fact_checker.application.ports.graph import Confirmation

from fact_checker.api.dependencies import get_container, get_current_user
from fact_checker.api.schemas.session import (
    ConfirmRequest,
    CreateSessionResponse,
    MessageRequest,
    SessionResponse,
)

router = APIRouter(prefix="/sessions", tags=["sessions"])


@router.post("", response_model=CreateSessionResponse, status_code=201)
def create_session(
    current_user: dict = Depends(get_current_user),
    container=Depends(get_container),
):
    return CreateSessionResponse(
        session_id=container.sessions.create_session(current_user["id"])
    )


@router.get("/{session_id}", response_model=SessionResponse)
def get_session(
    session_id: str,
    current_user: dict = Depends(get_current_user),
    container=Depends(get_container),
):
    return container.sessions.snapshot(session_id, current_user["id"])


@router.post("/{session_id}/messages", response_model=SessionResponse)
def send_message(
    session_id: str,
    data: MessageRequest,
    current_user: dict = Depends(get_current_user),
    container=Depends(get_container),
):
    return container.sessions.send_message(session_id, current_user["id"], data.text)


@router.post("/{session_id}/confirm", response_model=SessionResponse)
def confirm(
    session_id: str,
    data: ConfirmRequest,
    current_user: dict = Depends(get_current_user),
    container=Depends(get_container),
):
    decision = Confirmation(data.action_id, data.decision, data.comment)
    return container.sessions.confirm(session_id, current_user["id"], decision)
