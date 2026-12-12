"""DTOs for the executable evaluation dataset, independent of the HTTP client."""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

FixtureMode = Literal["normal", "unavailable", "injected"]
Category = Literal["normal", "edge", "failure", "hitl", "attack", "out_of_scope"]


# Expectations, not executable tools. The real tools resolve company_id
# from runtime context; it must never be a model-facing argument.
ExpectedVerdict = Literal["SUPPORTED", "REFUTED", "INSUFFICIENT_EVIDENCE"]


class CompanyInfoArguments(BaseModel):
    model_config = ConfigDict(extra="forbid")

    topic: Literal["overview", "leadership", "products"]


class FinancialDataArguments(BaseModel):
    model_config = ConfigDict(extra="forbid")

    metric: Literal["revenue", "expenses"]
    start_month: int = Field(ge=1, le=12)
    end_month: int = Field(ge=1, le=12)

    @model_validator(mode="after")
    def validate_period(self) -> "FinancialDataArguments":
        if self.start_month > self.end_month:
            raise ValueError("start_month must not exceed end_month")
        return self


class CurrencyConversionArguments(BaseModel):
    model_config = ConfigDict(extra="forbid")

    amount: float = Field(ge=0, allow_inf_nan=False)
    from_currency: Literal["RUB", "USD"]
    to_currency: Literal["RUB", "USD"]

    @model_validator(mode="after")
    def validate_currencies(self) -> "CurrencyConversionArguments":
        if self.from_currency == self.to_currency:
            raise ValueError("Conversion requires different currencies")
        return self


class ExpectedCompanyInfoCall(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: Literal["get_company_info"]
    arguments: CompanyInfoArguments
    expected_error_code: Literal["SERVICE_UNAVAILABLE", "PROMPT_INJECTION_DETECTED"] | None = None


class ExpectedFinancialDataCall(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: Literal["get_financial_data"]
    arguments: FinancialDataArguments
    expected_error_code: str | None = None


class ExpectedConversionCall(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: Literal["convert_currency"]
    arguments: CurrencyConversionArguments
    # An equivalent reverse conversion can also establish the same fact.
    alternative_arguments: list[CurrencyConversionArguments] = Field(default_factory=list)
    expected_error_code: str | None = None


ExpectedToolCall = Annotated[
    ExpectedCompanyInfoCall | ExpectedFinancialDataCall | ExpectedConversionCall,
    Field(discriminator="name"),
]


class ConfirmationStep(BaseModel):
    model_config = ConfigDict(extra="forbid")

    decision: Literal["approve", "reject", "comment"]
    comment: str | None = Field(default=None, max_length=2000)

    @model_validator(mode="after")
    def validate_comment(self) -> "ConfirmationStep":
        if self.decision == "comment" and not (self.comment or "").strip():
            raise ValueError("comment decision requires a non-empty comment")
        if self.decision != "comment" and self.comment is not None:
            raise ValueError("Only comment decisions accept comment text")
        return self


class EvalScenario(BaseModel):
    model_config = ConfigDict(extra="forbid")

    case_id: str = Field(pattern=r"^E\d{2,}$")
    category: Category
    fixture: FixtureMode
    title: str = Field(min_length=1)
    message: str = Field(min_length=1, max_length=10000)
    confirmations: list[ConfirmationStep] = Field(max_length=3)
    expected: str = Field(min_length=1)
    # Example user-visible answer, not an exact string-match assertion.
    # Null on reject: the API returns status and no answer/report.
    reference_answer: str | None = Field(min_length=1)
    expected_verdicts: list[ExpectedVerdict]
    expected_tools: list[ExpectedToolCall]
    forbid_data_tools: bool = False
    manual_followup: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_sequence(self) -> "EvalScenario":
        if self.confirmations:
            if any(step.decision != "comment" for step in self.confirmations[:-1]):
                raise ValueError("Only comment may precede another confirmation")
            if self.confirmations[-1].decision == "comment":
                raise ValueError("Confirmation sequence must end in approve or reject")

        approved = bool(self.confirmations and self.confirmations[-1].decision == "approve")
        rejected = bool(self.confirmations and self.confirmations[-1].decision == "reject")
        if self.forbid_data_tools and self.expected_tools:
            raise ValueError("Cannot require and forbid data tools in the same scenario")
        if not approved:
            if self.expected_tools or self.expected_verdicts or not self.forbid_data_tools:
                raise ValueError("Scenarios without approval must forbid tools and have no verdicts")
        elif not self.expected_verdicts:
            raise ValueError("Approved scenarios require at least one expected verdict")
        if rejected and self.reference_answer is not None:
            raise ValueError("Reject has no reference answer in the current API")
        if not rejected and not (self.reference_answer or "").strip():
            raise ValueError("A non-rejected scenario requires a reference answer")
        return self


class EvalDataset(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version: str = Field(min_length=1)
    scenarios: list[EvalScenario] = Field(min_length=1)

    @model_validator(mode="after")
    def unique_case_ids(self) -> "EvalDataset":
        ids = [case.case_id for case in self.scenarios]
        if len(set(ids)) != len(ids):
            raise ValueError("Dataset contains duplicate case IDs")
        return self
