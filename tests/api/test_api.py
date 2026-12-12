"""HTTP integration tests: real SqliteSaver, fake deterministic graph, no LLM."""

from uuid import uuid4
from functools import partial
from fact_checker.entrypoints.fastapi import bootstrap
import sqlite3
from contextlib import closing
from typing import Literal

from fastapi.testclient import TestClient
from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt
from pydantic import SecretStr
from typing_extensions import NotRequired, TypedDict

from fact_checker.api.app import create_api_app
from fact_checker.api.settings import ApiSettings


class FakeState(TypedDict):
    original_text: str
    action_id: NotRequired[str | None]
    plan_hash: NotRequired[str | None]
    plan: NotRequired[dict | None]
    run_status: NotRequired[str]
    final_report: NotRequired[dict | None]
    direct_response: NotRequired[str | None]


def graph_factory(checkpointer):
    def prepare(state: FakeState):
        if state["original_text"] == "Какая сегодня погода?":
            return {
                "run_status": "completed",
                "direct_response": "Я проверяю факты только о компании «Лепесток».",
                "action_id": None,
                "plan_hash": None,
                "plan": None,
                "final_report": None,
            }
        return {
            "direct_response": None,
            "final_report": None,
            "action_id": "action_" + uuid4().hex,
            "plan_hash": "test_hash",
            "plan": {"claims": [state["original_text"]]},
            "run_status": "awaiting_confirmation",
        }

    def review(state: FakeState):
        decision = interrupt({"action_id": state["action_id"]})
        if decision["action_id"] != state["action_id"]:
            raise ValueError("Stale action")
        return {
            "run_status": "rejected" if decision["decision"] == "reject"
                          else "approved"
        }

    def route(state: FakeState) -> Literal["finalize", "__end__"]:
        return END if state["run_status"] == "rejected" else "finalize"

    def finalize(state: FakeState):
        return {
            "run_status": "completed",
            "final_report": {"status": "verified", "text": state["original_text"]},
        }

    graph = StateGraph(FakeState)
    graph.add_node("prepare", prepare)
    graph.add_node("review", review)
    graph.add_node("finalize", finalize)
    graph.add_edge(START, "prepare")
    graph.add_conditional_edges(
        "prepare",
        lambda state: END if state["run_status"] == "completed" else "review",
        {"review": "review", END: END},
    )
    graph.add_conditional_edges("review", route, {"finalize": "finalize", END: END})
    graph.add_edge("finalize", END)
    return graph.compile(checkpointer=checkpointer)


def make_app(tmp_path):
    settings = ApiSettings(
        app_db_path=tmp_path / "application.sqlite3",
        checkpoint_db_path=tmp_path / "langgraph.sqlite3",
        jwt_secret=SecretStr("test-secret-of-at-least-thirty-two-characters"),
    )
    return create_api_app(bootstrap=partial(bootstrap, settings, graph_factory))


def authenticate(client: TestClient, username: str) -> dict:
    response = client.post(
        "/auth/register",
        json={"username": username, "password": "valid-password-123"},
    )
    assert response.status_code == 201, response.text
    response = client.post(
        "/auth/login", data={
            "username": username, "password": "valid-password-123"
        }
    )
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def test_auth_and_protected_session(tmp_path):
    with TestClient(make_app(tmp_path)) as client:
        assert client.get("/health").json() == {"status": "ok"}
        assert client.post("/sessions").status_code == 401
        headers = authenticate(client, "alice")
        assert client.get("/auth/me", headers=headers).json()["username"] == "alice"
        assert client.post("/auth/register", json={
            "username": "alice", "password": "valid-password-123"
        }).status_code == 409
        assert client.post("/auth/login", data={
            "username": "alice", "password": "wrong"
        }).status_code == 401
        assert client.get("/auth/me", headers={
            "Authorization": "Bearer bad-token"
        }).status_code == 401
        response = client.post("/sessions", headers=headers)
        assert response.status_code == 201, response.text
        session_id = response.json()["session_id"]
        assert client.get(f"/sessions/{session_id}", headers=headers).json()["status"] == "created"


def test_pending_restart_approve_and_replay(tmp_path):
    app = make_app(tmp_path)
    with TestClient(app) as client:
        headers = authenticate(client, "alice")
        session_id = client.post("/sessions", headers=headers).json()["session_id"]
        pending = client.post(
            f"/sessions/{session_id}/messages",
            json={"text": "Лепесток основан в 2021 году"},
            headers=headers,
        )
        assert pending.status_code == 200, pending.text
        assert pending.json()["status"] == "needs_confirmation"
        action_id = pending.json()["action"]["action_id"]
        assert client.post(
            f"/sessions/{session_id}/messages",
            json={"text": "Другое сообщение"}, headers=headers,
        ).status_code == 409
        assert client.post(
            f"/sessions/{session_id}/confirm",
            json={"action_id": "wrong", "decision": "approve"}, headers=headers,
        ).status_code == 409

    # Closing and recreating the app uses new SQLite connections and the
    # persisted checkpoint; no MemorySaver or in-process graph state is reused.
    with TestClient(make_app(tmp_path)) as client:
        assert client.get(f"/sessions/{session_id}", headers=headers).json()[
            "action"
        ]["action_id"] == action_id
        confirmed = client.post(
            f"/sessions/{session_id}/confirm",
            json={"action_id": action_id, "decision": "approve"},
            headers=headers,
        )
        assert confirmed.status_code == 200, confirmed.text
        assert confirmed.json()["status"] == "answer"
        assert confirmed.json()["run_status"] == "completed"
        assert confirmed.json()["report"]["status"] == "verified"
        assert client.post(
            f"/sessions/{session_id}/confirm",
            json={"action_id": action_id, "decision": "approve"},
            headers=headers,
        ).status_code == 409
        with closing(sqlite3.connect(tmp_path / "application.sqlite3")) as con:
            count = con.execute(
                "SELECT COUNT(*) FROM verification_jobs WHERE action_id = ?",
                (action_id,),
            ).fetchone()[0]
        assert count == 1


def test_session_ownership_and_reject(tmp_path):
    with TestClient(make_app(tmp_path)) as client:
        alice = authenticate(client, "alice")
        bob = authenticate(client, "bob")
        session_id = client.post("/sessions", headers=alice).json()["session_id"]
        assert client.get(f"/sessions/{session_id}", headers=bob).status_code == 404
        assert client.post(
            f"/sessions/{session_id}/messages",
            json={"text": "Claim"}, headers=bob,
        ).status_code == 404
        pending = client.post(
            f"/sessions/{session_id}/messages",
            json={"text": "Claim"}, headers=alice,
        ).json()
        assert client.post(
            f"/sessions/{session_id}/confirm",
            json={"action_id": pending["action"]["action_id"], "decision": "approve"},
            headers=bob,
        ).status_code == 404
        result = client.post(
            f"/sessions/{session_id}/confirm",
            json={"action_id": pending["action"]["action_id"], "decision": "reject"},
            headers=alice,
        )
        assert result.status_code == 200, result.text
        assert result.json()["run_status"] == "rejected"
        with closing(sqlite3.connect(tmp_path / "application.sqlite3")) as con:
            assert con.execute("SELECT COUNT(*) FROM verification_jobs").fetchone()[0] == 0



def test_direct_response_is_persisted_and_does_not_create_job(tmp_path):
    with TestClient(make_app(tmp_path)) as client:
        headers = authenticate(client, "alice")
        session_id = client.post("/sessions", headers=headers).json()["session_id"]
        url = f"/sessions/{session_id}"
        pending = client.post(
            f"{url}/messages", json={"text": "Лепесток основан в 2021 году"},
            headers=headers,
        ).json()
        action_id = pending["action"]["action_id"]
        approved = client.post(
            f"{url}/confirm",
            json={"action_id": action_id, "decision": "approve"}, headers=headers,
        )
        assert approved.status_code == 200, approved.text
        assert approved.json()["report"]

        response = client.post(
            f"{url}/messages", json={"text": "Какая сегодня погода?"}, headers=headers,
        )
        assert response.status_code == 200, response.text
        answer = response.json()
        assert answer["status"] == "answer"
        assert answer["run_status"] == "completed"
        assert answer["message"] == "Я проверяю факты только о компании «Лепесток»."
        assert answer["action"] is answer["report"] is answer["view"] is None
        assert client.post(
            f"{url}/confirm",
            json={"action_id": action_id, "decision": "approve"}, headers=headers,
        ).status_code == 409
        with closing(sqlite3.connect(tmp_path / "application.sqlite3")) as con:
            assert con.execute("SELECT COUNT(*) FROM verification_jobs").fetchone()[0] == 1

    with TestClient(make_app(tmp_path)) as client:
        assert client.get(url, headers=headers).json() == answer
        pending = client.post(
            f"{url}/messages", json={"text": "Кто директор Лепестка?"},
            headers=headers,
        ).json()
        assert pending["status"] == "needs_confirmation"
        assert pending["message"] is None
        assert pending["action"]["action_id"] != action_id
