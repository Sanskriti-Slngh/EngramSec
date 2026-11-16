"""Deterministic form-plan storage for the crawler. No model/LLM calls are made:
the base provider orders safe controls deterministically and persists exact
search-probe form values behind a reference so plans survive a checkpoint."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from agent1.graph.schema import ActionDescriptor, Observation, OutcomeSignal


# Deterministic results. Token/cost fields are retained at 0 so existing metric
# accounting in the explorer keeps working now that no model is ever called.
class ModelDecision(BaseModel):
    ordered_control_ids: list[str] = Field(default_factory=list)
    labels: dict[str, str] = Field(default_factory=dict)
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0
    cached: bool = False


class FormProposal(BaseModel):
    values: dict[str, str] = Field(default_factory=dict)
    plan_ref: str = ""
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0
    rejected_field_ids: list[str] = Field(default_factory=list)
    cached: bool = False


class ModelProviderError(RuntimeError):
    """Retained for import compatibility; no model is called, so it is never raised."""

    def __init__(self, message: str, *, input_tokens: int = 0, output_tokens: int = 0):
        super().__init__(message)
        self.input_tokens = input_tokens
        self.output_tokens = output_tokens


class DecisionCache:
    """A tiny local JSON store for deterministic form plans."""

    def __init__(self, path: Path):
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if not self.path.exists():
            self.path.write_text("{}\n", encoding="utf-8")

    def key(self, scope: str, purpose: str, payload: dict[str, Any]) -> str:
        raw = json.dumps([scope, purpose, payload], sort_keys=True, ensure_ascii=False)
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()

    def get_payload(self, key: str) -> dict[str, Any] | None:
        data = json.loads(self.path.read_text(encoding="utf-8"))
        value = data.get(key)
        return dict(value) if isinstance(value, dict) else None

    def put_payload(self, key: str, payload: dict[str, Any]) -> None:
        data = json.loads(self.path.read_text(encoding="utf-8"))
        data[key] = payload
        self.path.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8")


class DecisionProvider:
    """Deterministic control ordering + form-plan persistence (no model calls)."""

    name = "none"

    def __init__(self, model: str, cache: DecisionCache):
        self.model = model
        self.cache = cache

    def decide(self, observation: Observation) -> ModelDecision:
        return ModelDecision(ordered_control_ids=[c.id for c in observation.controls if c.safe])

    def propose_form(
        self,
        observation: Observation,
        action: ActionDescriptor,
        feedback: list[OutcomeSignal],
    ) -> FormProposal:
        return FormProposal()

    def resolve_form_plan(self, plan_ref: str | None) -> dict[str, str]:
        if not plan_ref:
            return {}
        payload = self.cache.get_payload(plan_ref)
        if not payload:
            return {}
        return FormProposal.model_validate(payload).values

    def store_form_plan(self, values: dict[str, str], purpose: str) -> str:
        """Persist exact deterministic values in the cache and return only a reference."""
        cache_key = self.cache.key(
            "deterministic",
            purpose,
            {
                "field_ids": sorted(values),
                "value_hashes": {
                    key: hashlib.sha256(value.encode("utf-8")).hexdigest()
                    for key, value in sorted(values.items())
                },
            },
        )
        self.cache.put_payload(cache_key, FormProposal(values=values, plan_ref=cache_key).model_dump())
        return cache_key


def build_provider(name: str | None, model: str | None, cache_path: Path) -> DecisionProvider:
    return DecisionProvider(model or "none", DecisionCache(cache_path))
