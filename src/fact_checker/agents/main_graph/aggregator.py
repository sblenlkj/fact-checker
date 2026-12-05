"""Deterministic aggregation of independent company workers' results.

No model calls here. The aggregator verifies ownership, coverage, uniqueness,
and evidence referential integrity, without re-assessing factual correctness.
"""

from pydantic import BaseModel, Field, model_validator

from fact_checker.agents.planner.contracts import VerificationPlan
from fact_checker.agents.simple_fact_checker.graph.contracts import (
    ClaimVerdict, CompanyResult, CompanyTask, EvidenceBlock,
)
from fact_checker.agents.simple_fact_checker.graph.evidence_service import insufficient_result


class AggregatedReport(BaseModel):
    results: list[CompanyResult]
    evidence_registry: dict[str, EvidenceBlock] = Field(default_factory=dict)

    @model_validator(mode="after")
    def validate_registry(self) -> "AggregatedReport":
        for company in self.results:
            for verdict in company.claims:
                if any(key not in self.evidence_registry for key in verdict.evidence_ids):
                    raise ValueError("Dangling evidence_id")
        return self


def aggregate_results(
    plan: VerificationPlan,
    branch_results: list[CompanyResult],
) -> AggregatedReport:
    """Align branches to the approved plan; represent missing branches explicitly."""
    expected_tasks: dict[str, CompanyTask] = {
        task.company_id: task for task in plan.tasks
    }
    received: dict[str, CompanyResult] = {}
    registry: dict[str, EvidenceBlock] = {}

    for raw in branch_results:
        result = CompanyResult.model_validate(raw)
        task = expected_tasks.get(result.company_id)
        if task is None or result.company_id in received:
            raise ValueError("Unknown or duplicate company worker result")
        expected_claims = {claim.claim_id for claim in task.claims}
        actual_claims = [item.claim_id for item in result.claims]
        if (set(actual_claims) != expected_claims or
                len(actual_claims) != len(expected_claims)):
            raise ValueError("Missing, duplicate, or foreign claim ID")
        local_evidence: set[str] = set()
        for evidence in result.evidence:
            if evidence.evidence_id in local_evidence:
                raise ValueError("Duplicate evidence ID in a company result")
            local_evidence.add(evidence.evidence_id)
            if evidence.evidence_id in registry:
                raise ValueError("Evidence ID reused across company branches")
            registry[evidence.evidence_id] = evidence
        for verdict in result.claims:
            if any(eid not in local_evidence for eid in verdict.evidence_ids):
                raise ValueError("Verdict references evidence from another branch")
            if verdict.verdict != "INSUFFICIENT_EVIDENCE" and not verdict.evidence_ids:
                raise ValueError("Positive/negative verdict has no evidence")
        received[result.company_id] = result

    ordered: list[CompanyResult] = []
    for task in plan.tasks:
        result = received.get(task.company_id)
        if result is None:
            result = insufficient_result(task, [], error_code="WORKER_MISSING")
        verdict_by_id: dict[str, ClaimVerdict] = {
            item.claim_id: item for item in result.claims
        }
        ordered.append(CompanyResult(
            company_id=task.company_id,
            claims=[verdict_by_id[claim.claim_id] for claim in task.claims],
            evidence=result.evidence,
        ))
    return AggregatedReport(results=ordered, evidence_registry=registry)
