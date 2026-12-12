"""Thin HTTP client; reuse the API's request and response DTOs."""

import httpx

from fact_checker.api.schemas.auth import RegisterRequest, TokenResponse
from fact_checker.api.schemas.session import (
    ConfirmRequest,
    CreateSessionResponse,
    MessageRequest,
    SessionResponse,
)


class FactCheckerClient:
    def __init__(self, http: httpx.Client):
        self.http = http

    def authenticate(self, username: str, password: str) -> None:
        registration = RegisterRequest(username=username, password=password)
        self.http.post("/auth/register", json=registration.model_dump()).raise_for_status()
        token = TokenResponse.model_validate(
            self.http.post(
                "/auth/login", data={"username": username, "password": password}
            ).raise_for_status().json()
        )
        self.http.headers["Authorization"] = f"Bearer {token.access_token}"

    def create_session(self) -> CreateSessionResponse:
        return CreateSessionResponse.model_validate(
            self.http.post("/sessions").raise_for_status().json()
        )

    def get_session(self, session_id: str) -> SessionResponse:
        response = self.http.get(f"/sessions/{session_id}").raise_for_status()
        return self._session_response(response, session_id)

    def send_message(self, session_id: str, text: str) -> SessionResponse:
        payload = MessageRequest(text=text)
        response = self.http.post(
            f"/sessions/{session_id}/messages", json=payload.model_dump()
        ).raise_for_status()
        return self._session_response(response, session_id)

    def confirm(self, session_id: str, decision: ConfirmRequest) -> SessionResponse:
        response = self.http.post(
            f"/sessions/{session_id}/confirm",
            json=decision.model_dump(exclude_none=True),
        ).raise_for_status()
        return self._session_response(response, session_id)

    @staticmethod
    def _session_response(response: httpx.Response, session_id: str) -> SessionResponse:
        result = SessionResponse.model_validate(response.json())
        if result.session_id != session_id:
            raise ValueError("API returned a different session_id")
        return result
