from fact_checker.application.errors import Conflict
from fact_checker.application.ports.graph import Confirmation, GraphPort, SessionSnapshot
from fact_checker.application.ports.store import StorePort


class SessionService:
    def __init__(self, graph: GraphPort, store: StorePort):
        self.graph = graph
        self.store = store

    def create_session(self, user_id: str) -> str:
        return self.store.create_session(user_id)

    def snapshot(self, session_id: str, user_id: str) -> SessionSnapshot:
        self.store.assert_owner(session_id, user_id)
        return {"session_id": session_id, **self.graph.get_state(session_id)}

    def send_message(self, session_id: str, user_id: str, text: str) -> SessionSnapshot:
        with self.store.lock_session(session_id, user_id):
            state = self.snapshot(session_id, user_id)
            if state["status"] not in {"created", "answer"}:
                raise Conflict("Resolve pending confirmation before another message")
            if state.get("run_status") not in {None, "completed", "rejected"}:
                raise Conflict("Previous run cannot accept a new message")
            self.graph.invoke(session_id, text)
            return self.snapshot(session_id, user_id)

    def confirm(self, session_id: str, user_id: str, decision: Confirmation) -> SessionSnapshot:
        with self.store.lock_session(session_id, user_id):
            state = self.snapshot(session_id, user_id)
            action = state.get("action")
            if state["status"] != "needs_confirmation" or not action:
                raise Conflict("No pending action")
            if action["action_id"] != decision.action_id:
                raise Conflict("Action ID does not match pending confirmation")
            if decision.decision == "comment" and not (decision.comment or "").strip():
                raise Conflict("Comment is required")
            if decision.decision == "approve":
                if (action.get("plan") or {}).get("clarification_question"):
                    raise Conflict("Clarification required before approval")
                self.store.create_job(session_id, decision.action_id, action["plan_hash"])
            try:
                self.graph.resume(session_id, decision)
            except Exception:
                if decision.decision == "approve":
                    self.store.set_job_status(decision.action_id, "failed")
                raise
            else:
                if decision.decision == "approve":
                    self.store.set_job_status(decision.action_id, "completed")
            return self.snapshot(session_id, user_id)
