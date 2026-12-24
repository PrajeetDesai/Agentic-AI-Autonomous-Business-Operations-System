"""Mock AI engine, Pydantic output validation and LLM provider fallback."""
from __future__ import annotations

from datetime import datetime

import pytest
from pydantic import ValidationError

from app.agents import heuristics
from app.agents.llm import AIService, LLMError, provider_catalog
from app.schemas.ai import ActionItem, EmailAnalysis, OrchestrationPlan
from app.services import settings_service

REF = datetime(2026, 12, 22, 9, 30)  # a Tuesday


def test_email_analysis_detects_urgency_deadlines_and_actions():
    body = ("Hi team,\nThe payment gateway is down. This is urgent!\n"
            "Please investigate the outage immediately and restore service by end of day.\n"
            "Could you send a status update to the client by tomorrow?\nThanks")
    result = heuristics.analyze_email("URGENT: gateway outage", body, "Mark Lee", "mark@client.com", REF)
    assert isinstance(result, EmailAnalysis)
    assert result.is_urgent and result.urgency_score >= 50
    assert result.category == "support"
    assert result.requires_action
    titles = [a.title for a in result.action_items]
    assert any(t.startswith("Investigate the outage") for t in titles)
    assert any(d.due_date == "2026-12-23" for d in result.deadlines)
    assert "Hi Mark" in result.reply_draft


def test_marketing_and_spam_need_no_action():
    promo = heuristics.analyze_email("20% off webinar", "Special offer, limited time. Unsubscribe here.", "P",
                                     "promo@x.com", REF)
    spam = heuristics.analyze_email("You have won", "You are the winner of our lottery, claim your prize", "L",
                                    "w@x.biz", REF)
    assert promo.category == "marketing" and not promo.requires_action and promo.action_items == []
    assert spam.category == "spam" and spam.reply_draft == ""


@pytest.mark.parametrize("phrase,expected", [
    ("due 2027-01-15", "2027-01-15"),
    ("by Friday", "2026-12-25"),
    ("before Dec 30", "2026-12-30"),
    ("within 3 business days", "2026-12-25"),
    ("on 5th January 2027", "2027-01-05"),
    ("tomorrow", "2026-12-23"),
])
def test_date_extraction(phrase, expected):
    matches = heuristics.extract_dates(f"Please finish this {phrase}.", REF)
    assert matches and matches[0].value.strftime("%Y-%m-%d") == expected


def test_document_analysis_reads_tables_and_entities():
    tables = [[["Task", "Owner", "Due Date", "Status", "Priority"],
               ["Renew SSL certificates", "Noah", "2026-12-28", "Open", "High"],
               ["Archive old tickets", "Sofia", "2027-01-10", "Done", "Low"]]]
    result = heuristics.analyze_document("Task | Owner\nRenew SSL certificates | Noah", "plan.xlsx", "xlsx", tables, REF)
    assert result.document_type == "spreadsheet"
    assert [(a.title, a.priority) for a in result.action_items] == [("Renew SSL certificates", "high")]
    notes = heuristics.analyze_document(
        "Meeting minutes\nAttendees: Priya Sharma, David Chen\nThe approved budget is $250,000 with Globex Corporation.\n"
        "Action items:\n- Finalize the vendor contract by January 15, 2027\n", "notes.txt", "txt", [], REF)
    assert notes.document_type == "meeting_notes"
    assert "Priya Sharma" in notes.entities.people
    assert "$250,000" in notes.entities.amounts
    assert notes.action_items[0].due_date == "2027-01-15"


def test_schema_validation_normalises_and_rejects():
    analysis = EmailAnalysis.model_validate({
        "category": "request", "is_urgent": False, "urgency_score": 250, "summary": "x" * 5000,
        "action_items": [{"title": "do the work", "due_date": "2026-12-24T10:00:00Z"}], "deadlines": [],
    })
    assert analysis.urgency_score == 100
    assert len(analysis.summary) <= 1200
    assert analysis.action_items[0].title == "Do the work"
    assert analysis.action_items[0].due_date == "2026-12-24"
    with pytest.raises(ValidationError):
        EmailAnalysis.model_validate({"category": "not-a-category", "is_urgent": True, "urgency_score": 1,
                                      "summary": "s"})
    with pytest.raises(ValidationError):
        ActionItem.model_validate({"title": "x"})
    plan = OrchestrationPlan.model_validate({"steps": ["email", "task"], "reasoning": "r"})
    assert plan.steps == ["email", "task"]


def test_llm_failure_falls_back_to_mock(client, db, monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    settings_service.update_settings(db, {"ai.provider": "openai", "ai.fallback_to_mock": True})
    try:
        ai = AIService(db)
        result, meta = ai.structured("test", "system", "prompt", OrchestrationPlan,
                                     lambda: OrchestrationPlan(steps=["monitoring"], reasoning="fallback"))
        assert meta.used_fallback and "OPENAI_API_KEY" in (meta.error or "")
        assert result.steps == ["monitoring"]
        settings_service.update_settings(db, {"ai.fallback_to_mock": False})
        with pytest.raises(LLMError):
            AIService(db).structured("test", "s", "p", OrchestrationPlan,
                                     lambda: OrchestrationPlan(steps=[], reasoning=""))
    finally:
        settings_service.update_settings(db, {"ai.provider": "mock", "ai.fallback_to_mock": True})


def test_provider_catalog_lists_all_providers():
    names = {p["name"] for p in provider_catalog()}
    assert names == {"mock", "anthropic", "openai", "ollama"}
