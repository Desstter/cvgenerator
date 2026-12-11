"""Resolve routine form decisions within campaign scope, without browser side effects."""
from decimal import Decimal, ROUND_HALF_UP
from pydantic import BaseModel, ConfigDict, Field
from typing import Literal

from app.cli import canonical_url, fingerprint, now, read_json, write_json
from app.services.workspace import workspace_lock


class Question(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    source_url: str
    question: str = Field(min_length=1, max_length=600)
    kind: Literal["expectation", "salary_history", "application_terms", "marketing"]
    destination_verified: bool = False
    in_scope: bool = False
    required: bool = True
    currency: str = ""
    period: str = ""
    basis: str = ""
    contract_type: str = ""
    low: Decimal | None = Field(default=None, gt=0)
    high: Decimal | None = Field(default=None, gt=0)
    accepts_text: bool = False
    language: Literal["es", "en"] = "es"


def comparable(amount, form):
    return (amount.get("currency") == form.currency and amount.get("period") == form.period
            and all(not amount.get(key) or amount[key] == getattr(form, key)
                    for key in ("basis", "contract_type")))


def resolve(campaign, form, apply=False):
    permissions = campaign.get("permissions", {})
    allowed = (apply and permissions.get("mode") == "apply"
               and permissions.get("submit_authorized") is True
               and permissions.get("authorized_destinations")
               and permissions.get("authorized_data_categories")
               and form.destination_verified and form.in_scope)
    if form.kind == "marketing":
        return {"action": "decline"}
    if form.kind == "application_terms":
        return {"action": "accept" if allowed and form.required else "skip"}
    if form.kind == "salary_history":
        return {"action": "decline_or_skip"}
    answers = campaign.get("application_answers", {})
    expectation = answers.get("salary_expectation", {})
    policy = answers.get("salary_policy", {})
    criteria = campaign.get("criteria", {})
    if not form.currency or not form.period:
        if form.accepts_text and policy.get("mode") == "hire_first":
            return {"action": "propose", "text": "Negociable" if form.language == "es" else "Negotiable"}
        return {"action": "skip", "reason": "ambiguous_units"}
    if form.low and form.high and form.low > form.high:
        raise ValueError("Invalid salary band")
    floor = Decimal("0")
    for minimum in (policy.get("minimum"), criteria.get("minimum_salary")):
        if minimum is None:
            continue
        if not isinstance(minimum, dict):
            minimum = dict(value=minimum, currency=criteria.get("salary_currency"),
                           period=criteria.get("salary_period"))
        if not comparable(minimum, form):
            return {"action": "skip", "reason": "incomparable_floor"}
        floor = max(floor, Decimal(str(minimum["value"])))
    if form.high and floor > form.high:
        return {"action": "skip", "reason": "below_floor"}
    if expectation.get("verified") is True and expectation.get("value") and comparable(expectation, form):
        amount = Decimal(str(expectation["value"]))
        source = "verified"
    elif policy.get("mode") == "hire_first":
        if form.accepts_text:
            return {"action": "propose", "text": "Negociable" if form.language == "es" else "Negotiable"}
        if not (form.low and form.high):
            return {"action": "research_or_skip", "reason": "missing_band"}
        quantile = Decimal(str(policy.get("target_percentile", 0.25)))
        if not 0 <= quantile <= 1:
            raise ValueError("target_percentile must be between 0 and 1")
        amount = max(floor, form.low + quantile * (form.high - form.low))
        amount = min(form.high, max(floor, form.low, amount.quantize(Decimal("1"), rounding=ROUND_HALF_UP)))
        source = "delegated"
    else:
        return {"action": "skip", "reason": "no_applicable_policy"}
    if amount < floor or (form.high and amount > form.high) or (form.low and amount < form.low):
        return {"action": "skip", "reason": "outside_limits"}
    return {"action": "propose", "value": str(amount), "currency": form.currency,
            "period": form.period, "source": source}


def decide(root, profile, form, apply=False):
    if not (root / "campaign.json").is_file():
        raise ValueError("Place this candidate's campaign.json in the workspace before using decide")
    config = read_json(root / "campaign.json")
    if config["profile"] != profile:
        raise ValueError("Wrong campaign profile")
    form.source_url = canonical_url(form.source_url)
    context = {"form": form.model_dump(mode="json"), "apply": apply, "profile": profile,
               "campaign_hash": fingerprint(config)}
    path = root / "decisions" / (fingerprint(context) + ".json")
    with workspace_lock(root / "data"):
        if not path.exists():
            write_json(path, {**context, "at": now(), "decision": resolve(config, form, apply)})
        return read_json(path)
