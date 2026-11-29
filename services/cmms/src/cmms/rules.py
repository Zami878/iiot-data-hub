"""Prescription rules: a diagnosis becomes actions, parts, downtime and an urgency (ADR-014).

Pure functions over the YAML rule table, so every outcome is reproducible and testable.
"""

from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field

Urgency = Literal["none", "low", "medium", "high", "urgent"]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class PartRef(_Strict):
    sku: str
    qty: int = Field(ge=1)


class Rule(_Strict):
    actions: list[str] = Field(min_length=1)
    parts: list[PartRef] = Field(default_factory=list)
    downtime_hours: float = Field(gt=0)
    skill: str


class UrgencyStep(_Strict):
    max_hours: float = Field(gt=0)
    level: Urgency


class RuleTable(_Strict):
    version: str
    urgency: list[UrgencyStep]
    rules: dict[str, Rule]


def load_rules(path: Path) -> RuleTable:
    return RuleTable.model_validate(yaml.safe_load(path.read_text()))


def urgency_for(rul_hours: float | None, table: RuleTable) -> Urgency:
    if rul_hours is None:
        return "low"
    for step in table.urgency:
        if rul_hours <= step.max_hours:
            return step.level
    return "low"


class PrescribedPart(BaseModel):
    sku: str
    name: str
    qty: int
    in_stock: int
    available: bool
    lead_time_days: int


class Prescription(BaseModel):
    motor_id: str
    rule_version: str
    fault: str
    urgency: Urgency
    act_within_hours: float | None
    actions: list[str]
    parts: list[PrescribedPart]
    all_parts_available: bool
    downtime_hours: float
    skill: str | None
    basis: str


def prescribe(
    motor_id: str, prediction: dict[str, Any], table: RuleTable, stock: dict[str, dict[str, Any]]
) -> Prescription:
    fault = prediction.get("fault_class", "none")
    rule = table.rules.get(fault)
    if fault == "none" or rule is None:
        return Prescription(
            motor_id=motor_id,
            rule_version=table.version,
            fault=fault,
            urgency="none",
            act_within_hours=None,
            actions=["No action needed; keep monitoring."],
            parts=[],
            all_parts_available=True,
            downtime_hours=0,
            skill=None,
            basis=f"No fault predicted (health {prediction.get('health_score', '?')}).",
        )
    rul = prediction.get("rul_hours")
    parts = []
    for ref in rule.parts:
        item = stock.get(ref.sku, {"name": "unknown part", "stock": 0, "lead_time_days": 0})
        parts.append(
            PrescribedPart(
                sku=ref.sku,
                name=item["name"],
                qty=ref.qty,
                in_stock=item["stock"],
                available=item["stock"] >= ref.qty,
                lead_time_days=item["lead_time_days"],
            )
        )
    return Prescription(
        motor_id=motor_id,
        rule_version=table.version,
        fault=fault,
        urgency=urgency_for(rul, table),
        act_within_hours=None if rul is None else round(rul, 2),
        actions=list(rule.actions),
        parts=parts,
        all_parts_available=all(p.available for p in parts),
        downtime_hours=rule.downtime_hours,
        skill=rule.skill,
        basis=(
            f"{fault} predicted with {prediction.get('fault_probability', 0):.0%} confidence, "
            f"severity {prediction.get('severity', '?')}, "
            f"time to failure {'unknown' if rul is None else f'{rul:.1f} h'}."
        ),
    )
