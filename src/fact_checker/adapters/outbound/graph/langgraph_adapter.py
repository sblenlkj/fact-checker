from dataclasses import asdict

from langgraph.types import Command
from langgraph.graph.state import CompiledStateGraph
from pydantic import TypeAdapter

from fact_checker.application.ports.graph import Confirmation, SessionState


class LangGraphAdapter:
    def __init__(self, graph: CompiledStateGraph):
        self.graph = graph

    @staticmethod
    def _config(session_id: str) -> dict:
        return {
            "configurable": {"thread_id": session_id},
            # Correlate invoke/resume traces with the HTTP session in Langfuse.
            "metadata": {"langfuse_session_id": session_id},
        }

    def invoke(self, session_id: str, text: str) -> None:
        self.graph.invoke({"original_text": text}, config=self._config(session_id))

    def resume(self, session_id: str, decision: Confirmation) -> None:
        payload = {k: v for k, v in asdict(decision).items() if v is not None}
        self.graph.invoke(Command(resume=payload), config=self._config(session_id))

    def get_state(self, session_id: str) -> SessionState:
        state = self.graph.get_state(self._config(session_id))
        values = state.values or {}
        run_status = values.get("run_status")
        if not run_status:
            return {"status": "created"}
        result = {
            "status": "needs_confirmation" if run_status == "awaiting_confirmation" else "answer",
            "run_status": run_status,
        }
        if run_status == "awaiting_confirmation":
            if any(getattr(task, "interrupts", ()) for task in state.tasks):
                result["action"] = {key: values.get(key) for key in ("action_id", "plan_hash", "plan")}
            else:
                result.update(status="error", error="Expected pending confirmation is missing")
        for source, target in (
            ("final_report", "report"),
            ("report_view", "view"),
            ("direct_response", "message"),
        ):
            if values.get(source) is not None:
                result[target] = values[source]
        return TypeAdapter(SessionState).validate_python(
            TypeAdapter(dict).dump_python(result, mode="json")
        )
