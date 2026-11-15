"""Typed extraction contract and source/temporal validation for manager episodes."""

from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class Record(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class Situation(Record):
    unit_price: float = Field(gt=0)
    unit_cost: float = Field(ge=0)
    available_quantity: int = Field(ge=0)
    last_7d_units_sold: int = Field(ge=0)
    previous_7d_units_sold: int = Field(
        ge=0,
        description="Units sold in the preceding/previous comparison week, explicitly recorded in every baseline note.",
    )
    last_7d_page_visits: int | None = Field(ge=0)
    last_7d_purchases: int | None = Field(ge=0)
    expiring_batch_quantity: int | None = Field(
        ge=0,
        description="Quantity in the dated batch; if all stock belongs to it, use available_quantity. Null for appliances without expiry.",
    )
    batch_expiry_date: date | None = Field(
        description="The explicitly stated battery batch expiry date; null only when no expiry applies."
    )
    replenishment_expected_date: date | None
    replenishment_status: Literal["confirmed", "delayed"] | None

    @model_validator(mode="after")
    def check_snapshot(self):
        if (self.batch_expiry_date is None) != (self.expiring_batch_quantity is None):
            raise ValueError(
                "expiry date and expiring quantity must both be known or both null"
            )
        if (
            self.expiring_batch_quantity is not None
            and self.expiring_batch_quantity > self.available_quantity
        ):
            raise ValueError("expiring quantity exceeds total available quantity")
        if self.last_7d_purchases is not None:
            if self.last_7d_purchases > self.last_7d_units_sold:
                raise ValueError("purchases exceed units sold")
            if (
                self.last_7d_page_visits is not None
                and self.last_7d_purchases > self.last_7d_page_visits
            ):
                raise ValueError("purchases exceed visits")
        if (self.replenishment_expected_date is None) != (
            self.replenishment_status is None
        ):
            raise ValueError(
                "replenishment date and status must both be known or both null"
            )
        return self


class Parameters(Record):
    discount_pct: float | None = Field(gt=0, lt=100)
    increase_pct: float | None = Field(gt=0)
    budget_inr: float | None = Field(gt=0)
    duration_days: int | None = Field(gt=0)
    review_after_days: int | None = Field(gt=0)
    channel: str | None


class Outcome(Record):
    recorded_date: date
    window_start: date
    window_end: date
    units_sold: int | None = Field(ge=0)
    page_visits: int | None = Field(ge=0)
    source_passage: str = Field(min_length=1)


class Episode(Record):
    episode_id: str = Field(pattern=r"^E\d{2}$")
    product_id: str = Field(pattern=r"^[BAF]\d{2}$")
    decision_date: date
    situation: str = Field(
        min_length=1,
        description="Exact source passage describing the historical situation.",
    )
    snapshot: Situation
    action: Literal["discount", "advertise", "increase_price", "keep_unchanged"]
    parameters: Parameters
    action_source_passage: str = Field(
        min_length=1, description="Exact decision passage from the note."
    )
    recorded_reasoning: str | None = Field(
        description="Exact reasoning passage; null if absent."
    )
    outcome: Outcome | None = Field(
        description="Extract the dated follow-up when the note records one. Null only if no outcome follow-up was recorded."
    )

    @model_validator(mode="after")
    def check_action_and_dates(self):
        p = self.parameters
        needed = {
            "discount": {"discount_pct", "duration_days"},
            "advertise": {"budget_inr", "duration_days"},
            "increase_price": {"increase_pct", "duration_days"},
            "keep_unchanged": {"review_after_days"},
        }[self.action]
        supplied = {name for name, value in p.model_dump().items() if value is not None}
        allowed = needed | ({"channel"} if self.action == "advertise" else set())
        if not needed <= supplied or not supplied <= allowed:
            raise ValueError(
                f"{self.action} requires {sorted(needed)}; unexpected or missing action parameters"
            )
        s = self.snapshot
        if s.batch_expiry_date and s.batch_expiry_date < self.decision_date:
            raise ValueError("historical expiry precedes the decision")
        if (
            s.replenishment_expected_date
            and s.replenishment_expected_date < self.decision_date
        ):
            raise ValueError("historical pending arrival precedes the decision")
        if self.outcome:
            o = self.outcome
            if (
                not self.decision_date
                <= o.window_start
                <= o.window_end
                < o.recorded_date
            ):
                raise ValueError(
                    "outcome dates must follow the decision and precede the follow-up record"
                )
        return self


def validate_source(episode, note_id, text, graph):
    """Source quotes must actually exist; historical amounts never use today's prices."""
    if episode.episode_id != note_id:
        raise ValueError("episode ID must match the source filename")
    product = f"Product:{episode.product_id}"
    if product not in graph:
        raise ValueError(f"unknown product {episode.product_id}")
    if (
        graph.nodes[product]["properties"]["category_id"] == "BAT"
        and episode.snapshot.batch_expiry_date is None
    ):
        raise ValueError(
            "battery baseline notes require their recorded batch expiry and quantity"
        )
    if "SYNTHETIC POC NOTE" not in text:
        raise ValueError("manager note must be labeled synthetic")
    # These are completeness checks on the note's labeled sections, not an
    # alternative extractor. The LLM still supplies every structured field.
    if "Follow-up recorded" in text and episode.outcome is None:
        raise ValueError(
            "a dated follow-up is present; extract its outcome instead of null"
        )
    if "No outcome follow-up has been recorded" in text and episode.outcome is not None:
        raise ValueError("no outcome has been recorded; preserve it as null")
    if "Reasoning:" in text and episode.recorded_reasoning is None:
        raise ValueError(
            "a reasoning section is present; retain its recorded explanation"
        )
    passages = [
        episode.situation,
        episode.action_source_passage,
        episode.recorded_reasoning,
    ]
    if episode.outcome:
        passages.append(episode.outcome.source_passage)
    for passage in passages:
        if passage is not None and passage not in text:
            raise ValueError(
                "extracted source passage is not an exact substring of the note"
            )
    as_of = date.fromisoformat(graph.graph["as_of_date"])
    if episode.decision_date >= as_of:
        raise ValueError("historical decision must precede the business snapshot")
    if episode.outcome and episode.outcome.recorded_date > as_of:
        raise ValueError("outcome was not available by the business snapshot")
    return episode
