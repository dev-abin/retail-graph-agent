"""Recommendation contracts and deterministic business-policy enforcement."""

import json
import re
from datetime import date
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
        description="Short justification from the supplied evidence. Do not calculate; code supplies the verified figures separately.",
    )

    @model_validator(mode="after")
    def check(self):
        check_parameters(self.action, self.parameters)
        if len(set(self.supporting_episode_ids)) != len(self.supporting_episode_ids):
            raise ValueError("supporting episode IDs must be unique")
        return self


UNITS = {
    "discount_pct": "{:g}%",
    "increase_pct": "{:g}%",
    "budget_inr": "INR {:g}",
    "duration_days": "{} days",
    "review_after_days": "review within {} days",
}


def describe_action(action, parameters):
    words = [
        UNITS[k].format(v)
        for k, v in parameters.items()
        if k in UNITS and v is not None
    ]
    return f"{action.replace('_', ' ')} ({', '.join(words)})" if words else action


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


def limits_today(context, rules):
    """Largest amounts this product can take today, so the model need not calculate."""
    price, cost = context["unit_price"], context["unit_cost"]
    lowest_price = cost / (1 - rules["minimum_gross_margin_pct"] / 100)
    room = max(0, 100 * (1 - lowest_price / price))
    longest = rules["maximum_action_duration_days"]
    discount_days = longest
    if context["batch_expiry_date"]:
        expiry = date.fromisoformat(context["batch_expiry_date"])
        left = (expiry - date.fromisoformat(context["as_of_date"])).days
        discount_days = min(longest, max(left, 1))
    weekly_profit = context["last_7d_units_sold"] * (price - cost)
    # Rounded down so the margin limit still holds.
    discount = min(rules["maximum_discount_pct"], int(room * 10 + 1e-9) / 10)
    budget = min(rules["maximum_ad_budget_inr"], max(0, weekly_profit))
    return {
        "discount": {"discount_pct": discount, "duration_days": discount_days},
        "advertise": {"budget_inr": budget, "duration_days": longest},
        "increase_price": {
            "increase_pct": rules["maximum_price_increase_pct"],
            "duration_days": longest,
        },
        "keep_unchanged": {"review_after_days": rules["maximum_review_after_days"]},
    }


def validate_recommendation(
    proposal, context, retrieval, rules, *, manager_decision=False
):
    """Check a decision in code; no LLM arithmetic is trusted.

    Citation, stock and financial limits apply to everyone. The model must also
    cite a past decision that supports its action. Figures in its explanation are
    flagged for the manager rather than rejected.
    A manager may choose a different action; the result records that it was
    unsupported by the cited episodes.
    """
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
    warnings = []
    without_ids = re.sub(r"\b(?:[BAF]\d{2}|E\d+)\b", "", rec.explanation)
    if not manager_decision and re.search(r"\d", without_ids):
        warnings.append("the explanation contains figures that code has not checked")
    supported = any(row["action"] == rec.action for row in cited)
    if rules["require_supporting_episode"] and not manager_decision and not supported:
        available = sorted({row["action"] for row in matches.values()})
        errors.append(
            "no cited historical decision supports this action; choose one of "
            f"{available} and cite an episode that used it"
        )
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
    today = limits_today(context, rules)
    if rec.action == "advertise" and p.budget_inr > today["advertise"]["budget_inr"]:
        errors.append(
            f"budget_inr exceeds one week's gross profit; at most {today['advertise']['budget_inr']:g} today"
        )
    if (
        rec.action == "discount"
        and p.duration_days > today["discount"]["duration_days"]
    ):
        errors.append(
            f"discount outlasts the batch; at most {today['discount']['duration_days']} days today"
        )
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
                errors.append(
                    "resulting gross margin is below the configured minimum; "
                    f"the largest discount today is {today['discount']['discount_pct']}%"
                )
    return {
        "valid": not errors,
        "errors": errors,
        "warnings": warnings,
        "policy_id": rules["policy_id"],
        "calculations": calculations,
        "checked_episode_ids": rec.supporting_episode_ids,
        "supported_by_cited_episode": supported,
    }
