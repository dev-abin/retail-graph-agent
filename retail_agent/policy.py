"""Recommendation contracts and deterministic business-policy enforcement."""

import json
import re
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from retail_agent.common import ROOT


Action = Literal["discount", "advertise", "increase_price", "keep_unchanged"]


class StrictRecord(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class ActionParameters(StrictRecord):
    discount_pct: float | None = Field(default=None, gt=0, lt=100, strict=True)
    increase_pct: float | None = Field(default=None, gt=0, strict=True)
    budget_inr: float | None = Field(default=None, gt=0, strict=True)
    duration_days: int | None = Field(default=None, gt=0, strict=True)
    review_after_days: int | None = Field(default=None, gt=0, strict=True)
    channel: Literal["sponsored_listing"] | None = None


def check_parameters(action, parameters):
    required = {
        "discount": {"discount_pct", "duration_days"},
        "advertise": {"budget_inr", "duration_days"},
        "increase_price": {"increase_pct", "duration_days"},
        "keep_unchanged": {"review_after_days"},
    }[action]
    supplied = {k for k, v in parameters.model_dump().items() if v is not None}
    allowed = required | ({"channel"} if action == "advertise" else set())
    if not required <= supplied or not supplied <= allowed:
        raise ValueError(
            f"{action} requires {sorted(required)}; unrelated parameters must be null/absent"
        )


class Recommendation(StrictRecord):
    product_id: str = Field(pattern=r"^[BAF]\d{2}$")
    action: Action
    parameters: ActionParameters
    supporting_episode_ids: list[str] = Field(min_length=1)
    explanation: str = Field(
        min_length=1,
        description="Qualitative justification only. No numerical claims, percentages, dates or arithmetic; code supplies numerical evidence separately. Product/episode IDs are allowed.",
    )

    @model_validator(mode="after")
    def check(self):
        check_parameters(self.action, self.parameters)
        if len(set(self.supporting_episode_ids)) != len(self.supporting_episode_ids):
            raise ValueError("supporting episode IDs must be unique")
        return self


class ManagerFeedback(StrictRecord):
    decision: Literal["accept", "correct", "reject"]
    manager_id: str = Field(min_length=1)
    reason: str | None = None
    action: Action | None = None
    parameters: ActionParameters | None = None

    @model_validator(mode="after")
    def check(self):
        if self.decision == "correct":
            if (
                self.action is None
                or self.parameters is None
                or not self.reason
                or not self.reason.strip()
            ):
                raise ValueError(
                    "a correction requires action, parameters and the manager's explanation"
                )
            check_parameters(self.action, self.parameters)
        elif self.action is not None or self.parameters is not None:
            raise ValueError("only a correction can replace action/parameters")
        return self


def load_rules(path=ROOT / "config" / "business_rules.json"):
    rules = json.loads(Path(path).read_text(encoding="utf-8"))
    positive = (
        "minimum_gross_margin_pct",
        "maximum_discount_pct",
        "maximum_price_increase_pct",
        "maximum_ad_budget_inr",
        "maximum_action_duration_days",
        "maximum_review_after_days",
    )
    for key in positive:
        if (
            type(rules[key]) not in (int, float)
            or not Decimal(str(rules[key])).is_finite()
            or rules[key] <= 0
        ):
            raise ValueError(f"policy {key} must be finite and positive")
    if rules["minimum_gross_margin_pct"] >= 100 or rules["maximum_discount_pct"] >= 100:
        raise ValueError("policy margin/discount percentages must be below 100")
    return rules


def validate_recommendation(
    proposal, context, retrieval, rules, *, allow_recorded_manager_reason=False
):
    """Always run in code, including after manager edits. No LLM arithmetic is trusted."""
    try:
        rec = Recommendation.model_validate(proposal)
    except ValueError as error:
        return {"valid": False, "errors": [str(error)]}
    errors, calculations = [], {}
    p = rec.parameters
    if rec.product_id != context["product_id"]:
        errors.append("recommendation product differs from the reviewed product")
    matches = {row["episode_id"]: row for row in retrieval["matches"]}
    if retrieval["status"] != "matched" or not matches:
        errors.append("insufficient comparable historical evidence")
    if not set(rec.supporting_episode_ids) <= set(matches):
        errors.append("citations must refer to episodes retrieved during this run")
    cited = [matches[eid] for eid in rec.supporting_episode_ids if eid in matches]
    qualitative = re.sub(r"\b(?:[BAF]\d{2}|E\d+)\b", "", rec.explanation)
    if not allow_recorded_manager_reason and re.search(r"\d|%", qualitative):
        errors.append(
            "explanation must be qualitative: remove numerical claims; Python supplies verified numerical evidence separately"
        )
    if rules["require_supporting_episode"] and not any(
        row["action"] == rec.action for row in cited
    ):
        errors.append("no cited historical decision supports this action")
    supported_context = {
        "discount": "expiry_pressure",
        "advertise": "low_traffic_healthy_conversion",
        "increase_price": "rising_demand_scarcity_delayed_delivery",
    }
    if rules["require_matching_situation_context"] and rec.action in supported_context:
        if retrieval["features"]["context"] != supported_context[rec.action]:
            errors.append("current situation does not support this action")
    if rec.action != "keep_unchanged" and context["available_quantity"] <= 0:
        errors.append("active actions require available stock")
    for field, limit in (
        ("discount_pct", "maximum_discount_pct"),
        ("increase_pct", "maximum_price_increase_pct"),
        ("budget_inr", "maximum_ad_budget_inr"),
        ("duration_days", "maximum_action_duration_days"),
        ("review_after_days", "maximum_review_after_days"),
    ):
        value = getattr(p, field)
        if value is not None and value > rules[limit]:
            errors.append(f"{field} exceeds {limit}={rules[limit]}")
    price, cost = (
        Decimal(str(context["unit_price"])),
        Decimal(str(context["unit_cost"])),
    )
    if rec.action in {"discount", "increase_price"}:
        factor = (
            Decimal(1)
            + (
                Decimal(str(p.increase_pct))
                if rec.action == "increase_price"
                else -Decimal(str(p.discount_pct))
            )
            / 100
        )
        new_price = (price * factor).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        if new_price <= 0:
            errors.append("resulting selling price must be positive after rounding")
        else:
            margin = 100 * (new_price - cost) / new_price
            calculations = {
                "new_price": float(new_price),
                "unit_cost": float(cost),
                "gross_margin_pct": round(float(margin), 4),
            }
            if margin < Decimal(str(rules["minimum_gross_margin_pct"])):
                errors.append("resulting gross margin is below the configured minimum")
    return {
        "valid": not errors,
        "errors": errors,
        "policy_id": rules["policy_id"],
        "calculations": calculations,
        "checked_episode_ids": rec.supporting_episode_ids,
    }
