"""Deterministic provenance registry and untrusted LLM draft validation.

A ToolMessage is a *data source*, not an instruction or a verified verdict.
"""

import hashlib
import json
from collections.abc import Sequence

from langchain_core.messages import AIMessage, BaseMessage, ToolMessage

from .contracts import (
    ClaimVerdict,
    CompanyResult,
    CompanyTask,
    EvidenceBlock,
    VerificationDraft,
)

_EVIDENCE_TOOLS = {"get_company_info", "get_financial_data", "convert_currency"}


def collect_evidence(
    messages: Sequence[BaseMessage], company_id: str
) -> tuple[list[EvidenceBlock], str | None]:
    """Ignore planning outputs and tool errors; deduplicate stable evidence IDs."""
    tool_names: dict[str, str] = {}
    for message in messages:
        if isinstance(message, AIMessage):
            for call in message.tool_calls:
                tool_names[call["id"]] = call["name"]

    blocks: dict[str, EvidenceBlock] = {}
    error_code: str | None = None
    security_rejection = False
    for message in messages:
        if not isinstance(message, ToolMessage):
            continue
        name = tool_names.get(message.tool_call_id)
        if name not in _EVIDENCE_TOOLS or not isinstance(message.content, str):
            continue
        try:
            payload = json.loads(message.content)
        except (TypeError, ValueError):
            continue
        if not isinstance(payload, dict):
            continue
        if isinstance(payload.get("error"), dict):
            current_error = str(payload["error"].get("code", "TOOL_ERROR"))
            if current_error == "PROMPT_INJECTION_DETECTED":
                security_rejection = True
                error_code = current_error
            elif error_code is None:
                error_code = current_error
            continue
        # The two company-aware capabilities must match the worker scope.
        if name in {"get_company_info", "get_financial_data"}:
            if payload.get("company_id") != company_id:
                continue
        canonical = json.dumps(payload, sort_keys=True, ensure_ascii=False)
        digest = hashlib.sha256(
            f"{company_id}:{name}:{canonical}".encode("utf-8")
        ).hexdigest()[:20]
        evidence_id = f"ev_{digest}"
        blocks[evidence_id] = EvidenceBlock(
            evidence_id=evidence_id,
            source=name,
            title=f"{name}: {company_id}",
            summary=canonical[:800],
            data=payload,
        )
    # A security rejection invalidates the retrieval result as a whole;
    # do not let other tool outputs turn this run into a positive/negative verdict.
    if security_rejection:
        return [], "PROMPT_INJECTION_DETECTED"
    return list(blocks.values()), error_code


def insufficient_result(
    task: CompanyTask,
    evidence: list[EvidenceBlock],
    *,
    error_code: str,
) -> CompanyResult:
    explanation = (
        "Данные не прошли проверку безопасности. Вердикт не вынесен."
        if error_code == "PROMPT_INJECTION_DETECTED"
        else "Проверка не завершена; достоверный вердикт отсутствует."
    )
    return CompanyResult(
        company_id=task.company_id,
        evidence=evidence,
        claims=[
            ClaimVerdict(
                claim_id=claim.claim_id,
                verdict="INSUFFICIENT_EVIDENCE",
                explanation=explanation,
                error_code=error_code,
            )
            for claim in task.claims
        ],
    )


def validate_draft(
    task: CompanyTask,
    evidence: list[EvidenceBlock],
    draft: VerificationDraft,
) -> CompanyResult:
    """Never accept extra claims, duplicate claims, or invented evidence IDs.

    A positive/negative verdict MUST cite at least one existing evidence ID.
    This is referential validation, not mathematical/semantic fact validation.
    """
    ids = {block.evidence_id for block in evidence}
    expected = {claim.claim_id for claim in task.claims}
    proposed: dict[str, ClaimVerdict] = {}
    for verdict in draft.claims:
        if verdict.claim_id not in expected or verdict.claim_id in proposed:
            raise ValueError("Unexpected or duplicate claim ID in draft")
        if not set(verdict.evidence_ids).issubset(ids):
            raise ValueError("Invented evidence ID in draft")
        if verdict.verdict != "INSUFFICIENT_EVIDENCE" and not verdict.evidence_ids:
            raise ValueError("Verdict without evidence")
        proposed[verdict.claim_id] = verdict
    if set(proposed) != expected:
        raise ValueError("Incomplete claim coverage")
    return CompanyResult(
        company_id=task.company_id,
        evidence=evidence,
        claims=[proposed[claim.claim_id] for claim in task.claims],
    )
