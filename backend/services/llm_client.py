"""Provider-neutral LLM client with deterministic rule-based fallback."""

from __future__ import annotations

import json
import re
from typing import Any

import httpx
from pydantic import BaseModel, Field, ValidationError

from backend.config import get_settings

CATEGORY_TO_TEAM: dict[str, str] = {
    "Account access": "Account Support",
    "Billing": "Billing Support",
    "Technical issue": "Technical Support",
    "Bug": "Engineering Support",
    "Feature request": "Product Team",
}

VALID_CATEGORIES = tuple(CATEGORY_TO_TEAM.keys())
VALID_PRIORITIES = ("low", "medium", "high", "critical")


class TicketClassificationOutput(BaseModel):
    """Structured ticket classification produced by LLM or rule-based fallback."""

    category: str
    priority: str
    suggested_team: str
    confidence: float = Field(ge=0.0, le=1.0)
    rationale: str
    ambiguous: bool = False
    used_fallback: bool = False


class WorkflowRecommendationItem(BaseModel):
    """Structured automation recommendation for a workflow task."""

    task_name: str
    opportunity_score: float
    recommended_automation: str
    rationale: str
    assumptions: list[str]
    expected_impact: str
    suggested_next_action: str


class WorkflowRecommendationOutput(BaseModel):
    """Collection of ranked workflow automation recommendations."""

    summary: str
    recommendations: list[WorkflowRecommendationItem]
    used_fallback: bool = False


def extract_json_object(raw_text: str) -> dict[str, Any]:
    """Parse a JSON object from raw LLM text, stripping optional markdown fences."""
    cleaned = raw_text.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
        cleaned = re.sub(r"\s*```$", "", cleaned)
    data = json.loads(cleaned)
    if not isinstance(data, dict):
        raise ValueError("LLM output JSON root must be an object.")
    return data


class LLMClient:
    """Provider-neutral adapter supporting mock, OpenAI, Anthropic, and Gemini."""

    def __init__(
        self,
        provider: str | None = None,
        api_key: str | None = None,
        model: str | None = None,
        timeout_seconds: float = 20.0,
    ) -> None:
        settings = get_settings()
        self.provider = (provider if provider is not None else settings.llm_provider).strip().lower() or "mock"
        self.api_key = (api_key if api_key is not None else settings.llm_api_key).strip()
        self.model = (model if model is not None else settings.llm_model).strip()
        self.timeout_seconds = timeout_seconds

    @property
    def is_live_provider_enabled(self) -> bool:
        """Return True only when a non-mock provider and API key are configured."""
        return self.provider in {"openai", "anthropic", "gemini"} and bool(self.api_key)

    def _call_provider_text(self, system_prompt: str, user_prompt: str) -> str:
        """Invoke the configured external LLM provider and return raw text."""
        if self.provider == "openai":
            model = self.model or "gpt-4o-mini"
            resp = httpx.post(
                "https://api.openai.com/v1/chat/completions",
                headers={
                    "Authorization": f"Bearer {self.api_key}",
                    "Content-Type": "application/json",
                },
                json={
                    "model": model,
                    "temperature": 0.1,
                    "response_format": {"type": "json_object"},
                    "messages": [
                        {"role": "system", "content": system_prompt},
                        {"role": "user", "content": user_prompt},
                    ],
                },
                timeout=self.timeout_seconds,
            )
            resp.raise_for_status()
            return resp.json()["choices"][0]["message"]["content"]

        if self.provider == "anthropic":
            model = self.model or "claude-3-5-haiku-latest"
            resp = httpx.post(
                "https://api.anthropic.com/v1/messages",
                headers={
                    "x-api-key": self.api_key,
                    "anthropic-version": "2023-06-01",
                    "Content-Type": "application/json",
                },
                json={
                    "model": model,
                    "max_tokens": 1200,
                    "temperature": 0.1,
                    "system": system_prompt,
                    "messages": [{"role": "user", "content": user_prompt}],
                },
                timeout=self.timeout_seconds,
            )
            resp.raise_for_status()
            return resp.json()["content"][0]["text"]

        if self.provider == "gemini":
            model = self.model or "gemini-2.0-flash"
            resp = httpx.post(
                f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                params={"key": self.api_key},
                headers={"Content-Type": "application/json"},
                json={
                    "system_instruction": {"parts": [{"text": system_prompt}]},
                    "contents": [{"parts": [{"text": user_prompt}]}],
                    "generationConfig": {
                        "temperature": 0.1,
                        "responseMimeType": "application/json",
                    },
                },
                timeout=self.timeout_seconds,
            )
            resp.raise_for_status()
            return resp.json()["candidates"][0]["content"]["parts"][0]["text"]

        raise ValueError(f"Unsupported LLM provider: {self.provider}")

    def parse_ticket_classification_json(self, raw_text: str) -> TicketClassificationOutput:
        """Validate raw JSON from an LLM into a TicketClassificationOutput."""
        payload = extract_json_object(raw_text)
        category = str(payload.get("category", "")).strip()
        priority = str(payload.get("priority", "")).strip().lower()
        if category not in CATEGORY_TO_TEAM:
            raise ValueError(f"Invalid category returned by LLM: '{category}'")
        if priority not in VALID_PRIORITIES:
            raise ValueError(f"Invalid priority returned by LLM: '{priority}'")

        suggested_team = str(payload.get("suggested_team") or CATEGORY_TO_TEAM[category]).strip()
        confidence = float(payload.get("confidence", 0.75))
        rationale = str(payload.get("rationale", "")).strip()
        if not rationale:
            raise ValueError("Missing rationale in LLM output.")

        return TicketClassificationOutput(
            category=category,
            priority=priority,
            suggested_team=suggested_team,
            confidence=max(0.0, min(1.0, confidence)),
            rationale=rationale,
            ambiguous=bool(payload.get("ambiguous", False)),
            used_fallback=False,
        )

    def classify_ticket(self, ticket_id: str, description: str) -> TicketClassificationOutput:
        """Classify a support ticket using configured LLM or deterministic fallback."""
        if not description or not description.strip():
            return TicketClassificationOutput(
                category="Technical issue",
                priority="medium",
                suggested_team=CATEGORY_TO_TEAM["Technical issue"],
                confidence=0.25,
                rationale="Ticket description is empty or missing; flagged as ambiguous for human triage.",
                ambiguous=True,
                used_fallback=True,
            )

        if self.is_live_provider_enabled:
            system_prompt = (
                "You are OpsLens Support Classifier. Return ONLY valid JSON with keys: "
                "category (one of: Account access, Billing, Technical issue, Bug, Feature request), "
                "priority (one of: low, medium, high, critical), suggested_team, confidence (0-1), "
                "rationale, ambiguous (boolean)."
            )
            user_prompt = f"Ticket ID: {ticket_id}\nDescription: {description}"
            try:
                raw = self._call_provider_text(system_prompt, user_prompt)
                return self.parse_ticket_classification_json(raw)
            except (httpx.HTTPError, KeyError, IndexError, ValueError, json.JSONDecodeError, ValidationError) as exc:
                fallback = self._rule_based_classify(description)
                fallback.rationale = (
                    f"{fallback.rationale} (Fallback used after LLM error/malformed output: {exc})"
                )
                return fallback

        return self._rule_based_classify(description)

    def _rule_based_classify(self, description: str) -> TicketClassificationOutput:
        text = description.lower()

        category_rules: list[tuple[str, tuple[str, ...]]] = [
            (
                "Account access",
                ("password", "login", "sign in", "sso", "mfa", "2fa", "two-factor", "locked", "okta", "invitation", "permission", "role"),
            ),
            (
                "Billing",
                ("invoice", "charge", "overcharged", "billing", "receipt", "refund", "tax", "vat", "w-9", "renewal", "card", "seat", "credit memo", "payment"),
            ),
            (
                "Technical issue",
                ("503", "service unavailable", "latency", "timeout", "outage", "certificate", "database", "connection pool", "redis", "failover", "webhook", "stalled"),
            ),
            (
                "Bug",
                ("bug", "resets", "drops rows", "overlap", "hides", "nan", "duplicate log", "sorts lexicographically", "$0.00", "still receives", "404", "error"),
            ),
            (
                "Feature request",
                ("request", "feature", "dark mode", "keyboard shortcuts", "allow saving", "provide audit log", "scheduled email digest", "add slack", "support custom"),
            ),
        ]

        scores: dict[str, int] = {}
        matched_keywords: dict[str, list[str]] = {}
        for category, keywords in category_rules:
            hits = [kw for kw in keywords if kw in text]
            scores[category] = len(hits)
            matched_keywords[category] = hits

        best_category, best_hits = max(scores.items(), key=lambda item: item[1])
        if best_hits == 0:
            return TicketClassificationOutput(
                category="Technical issue",
                priority="medium",
                suggested_team=CATEGORY_TO_TEAM["Technical issue"],
                confidence=0.4,
                rationale=(
                    "No strong category keywords matched; defaulting to Technical issue for human review."
                ),
                ambiguous=True,
                used_fallback=True,
            )

        sorted_scores = sorted(scores.values(), reverse=True)
        tie_or_close = len(sorted_scores) > 1 and sorted_scores[1] == best_hits

        if any(w in text for w in ("outage", "503", "production", "critical", "expired", "exhausted", "stalled")):
            priority = "critical"
        elif any(w in text for w in ("duplicate charge", "overcharged", "locked", "cannot sign in", "failed", "latency", "hides", "duplicate log")):
            priority = "high"
        elif any(w in text for w in ("feature", "dark mode", "keyboard", "preset", "digest", "custom sla")):
            priority = "low"
        else:
            priority = "medium"

        confidence = 0.62 if tie_or_close else min(0.95, 0.72 + 0.07 * best_hits)
        hits_str = ", ".join(matched_keywords[best_category][:4])
        rationale = (
            f"Matched {best_category} signals ({hits_str}); assigned priority '{priority}' "
            f"and routed to {CATEGORY_TO_TEAM[best_category]}."
        )
        if tie_or_close:
            rationale += " Multiple category signals overlapped; human review recommended."

        return TicketClassificationOutput(
            category=best_category,
            priority=priority,
            suggested_team=CATEGORY_TO_TEAM[best_category],
            confidence=round(confidence, 2),
            rationale=rationale,
            ambiguous=tie_or_close,
            used_fallback=True,
        )

    def recommend_workflows(
        self,
        workflows: list[dict[str, Any]],
        top_n: int = 3,
    ) -> WorkflowRecommendationOutput:
        """Generate structured automation recommendations from ranked workflow metrics."""
        if not workflows:
            return WorkflowRecommendationOutput(
                summary="No workflow activity records available to generate recommendations.",
                recommendations=[],
                used_fallback=True,
            )

        selected = workflows[:top_n]
        if self.is_live_provider_enabled:
            system_prompt = (
                "You are OpsLens Workflow Intelligence Advisor. Return ONLY valid JSON with keys: "
                "summary (string) and recommendations (array of objects with task_name, opportunity_score, "
                "recommended_automation, rationale, assumptions (list of strings), expected_impact, "
                "suggested_next_action). Mark all savings/impact figures strictly as estimates."
            )
            user_prompt = json.dumps(selected, default=str)
            try:
                raw = self._call_provider_text(system_prompt, user_prompt)
                payload = extract_json_object(raw)
                parsed = WorkflowRecommendationOutput.model_validate({**payload, "used_fallback": False})
                return parsed
            except (httpx.HTTPError, KeyError, IndexError, ValueError, json.JSONDecodeError, ValidationError) as exc:
                fallback = self._rule_based_recommendations(selected)
                fallback.summary = f"{fallback.summary} (Fallback used after LLM error: {exc})"
                return fallback

        return self._rule_based_recommendations(selected)

    def _rule_based_recommendations(
        self,
        workflows: list[dict[str, Any]],
    ) -> WorkflowRecommendationOutput:
        recs: list[WorkflowRecommendationItem] = []
        for wf in workflows:
            task_name = wf["task_name"]
            freq = int(wf["frequency"])
            total_hours = float(wf["total_hours"])
            score = float(wf["opportunity_score"])
            cost_label = str(wf.get("cost_label", "Unavailable"))
            primary_tool = str(wf.get("primary_tool", "Primary Tool"))
            lowered = task_name.lower()

            est_saved_hours = round(total_hours * 0.65, 1)
            est_labor_cost = wf.get("estimated_labor_cost")
            if est_labor_cost is not None and wf.get("cost_status") == "available":
                est_savings_str = f"~{est_saved_hours} hrs (~${round(float(est_labor_cost) * 0.65, 2):,.2f} est. labor savings)"
            else:
                est_savings_str = f"~{est_saved_hours} hrs (cost savings unavailable without complete hourly rates)"

            if "ticket" in lowered or "triage" in lowered:
                automation = (
                    "Deploy LangGraph + MCP Support Triage Agent with mandatory human-in-the-loop "
                    "approval before ticket assignment."
                )
                next_action = "Review and approve Support Ticket Automation in the Support Automation tab."
            elif "invoice" in lowered or "reconcil" in lowered:
                automation = (
                    f"Automate line-item matching and exception flagging inside {primary_tool} with human sign-off on discrepancies."
                )
                next_action = "Pilot rule-based reconciliation script on the top 3 recurring invoice formats."
            elif "access" in lowered or "provision" in lowered:
                automation = (
                    f"Use role-template pre-checks in {primary_tool} to prepare approval-ready access requests."
                )
                next_action = "Standardize RBAC approval templates for common access requests."
            else:
                automation = (
                    f"Add structured intake and automated pre-drafting around {primary_tool} before human review."
                )
                next_action = f"Audit the top 5 repeated steps in '{task_name}' for template automation."

            recs.append(
                WorkflowRecommendationItem(
                    task_name=task_name,
                    opportunity_score=score,
                    recommended_automation=automation,
                    rationale=(
                        f"Observed {freq} repetitions totaling {total_hours:.1f} hrs "
                        f"(estimated cost: {cost_label}) with opportunity score {score}/100."
                    ),
                    assumptions=[
                        "Estimates are derived solely from the uploaded/sample activity dataset.",
                        "Assumes ~65% manual handling reduction while retaining human approval for state-changing actions.",
                    ],
                    expected_impact=f"Estimated impact: {est_savings_str} over the analyzed period.",
                    suggested_next_action=next_action,
                )
            )

        top_task = recs[0].task_name if recs else "N/A"
        return WorkflowRecommendationOutput(
            summary=(
                f"Identified {len(recs)} high-value automation opportunities from recorded work activity. "
                f"Top priority: '{top_task}' (all impact figures are estimates)."
            ),
            recommendations=recs,
            used_fallback=True,
        )

