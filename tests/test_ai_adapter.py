"""Exercise FAQ selection and the SDK boundary without external API calls."""

from types import SimpleNamespace

import pytest
from sqlalchemy.orm import Session

from app.integrations import ai
from app.config import settings
from app.db.models import FAQ
from app.db.repositories.faq import SqlKnowledgeBase
from app.services.chat import KnowledgeAnswerer
from app.domain import faq_tokens, rank_faqs


@pytest.mark.parametrize("result", ["  Generated answer  ", "   ", RuntimeError("Simulated SDK error")])
def test_ai_response_and_fallback_preserve_request_contract(db_engine, monkeypatch, result):
    calls = []
    constructors = []

    def create(**kwargs):
        calls.append(kwargs)
        if isinstance(result, Exception):
            raise result
        return SimpleNamespace(output_text=result)

    def client(**kwargs):
        constructors.append(kwargs)
        return SimpleNamespace(responses=SimpleNamespace(create=create))

    monkeypatch.setattr(ai, "OpenAI", client)
    monkeypatch.setattr(settings, "openai_api_key", "test-only-key")
    history = [{"role": "user", "content": str(i)} for i in range(12)]
    with Session(db_engine) as db:
        db.add(FAQ(question="Where are invoices?", answer="Open billing", category="Billing"))
        db.commit()
        answer, escalated = KnowledgeAnswerer(SqlKnowledgeBase(db), ai.OpenAIResponder()).answer("invoices", history)
    assert answer == ("Generated answer" if isinstance(result, str) and result.strip() else "Open billing")
    assert escalated is False
    assert constructors == [{"api_key": "test-only-key", "timeout": 15, "max_retries": 1}]
    assert len(calls) == 1
    assert calls[0]["input"][1:-1] == history[-8:]
    assert calls[0]["input"][0] == {"role": "assistant", "content": "FAQ context:\nВопрос: Where are invoices?\nОтвет: Open billing"}
    assert calls[0]["input"][-1] == {"role": "user", "content": "invoices"}
    assert calls[0]["model"] == settings.openai_model
    assert calls[0]["max_output_tokens"] == 500
    assert calls[0]["store"] is False


@pytest.mark.parametrize("question", ["unmatched", "!?", "a an"])
def test_no_evidence_never_calls_sdk(db_engine, monkeypatch, question):
    def unexpected_client(**kwargs):
        pytest.fail("SDK must not be called without FAQ evidence")

    monkeypatch.setattr(ai, "OpenAI", unexpected_client)
    monkeypatch.setattr(settings, "openai_api_key", "test-only-key")
    with Session(db_engine) as db:
        answer, escalated = KnowledgeAnswerer(SqlKnowledgeBase(db), ai.OpenAIResponder()).answer(question, [])
    assert escalated is True
    assert answer == "Не нашёл ответа в базе знаний и создал обращение для команды поддержки."


def test_absent_api_key_uses_faq_without_sdk(db_engine, monkeypatch):
    def unexpected_client(**kwargs):
        pytest.fail("SDK must not be constructed without an API key")

    monkeypatch.setattr(ai, "OpenAI", unexpected_client)
    monkeypatch.setattr(settings, "openai_api_key", "")
    with Session(db_engine) as db:
        db.add(FAQ(question="Invoices", answer="Open billing"))
        db.commit()
        assert KnowledgeAnswerer(SqlKnowledgeBase(db), ai.OpenAIResponder()).answer("invoices", []) == ("Open billing", False)


def test_faq_search_ranks_and_limits_published_evidence(db_engine):
    with Session(db_engine) as db:
        db.add_all(FAQ(question=f"Invoices question {i}", answer="Generic answer", category="General") for i in range(10))
        best = FAQ(question="Invoices billing refunds", answer="Best answer", category="Billing")
        db.add_all([best, FAQ(question="Invoices billing refunds", answer="Hidden answer", is_published=False)])
        db.commit()
        matches = rank_faqs(SqlKnowledgeBase(db).candidates(faq_tokens("invoices billing refunds")), faq_tokens("invoices billing refunds"))
        assert len(matches) == 6
        assert matches[0].id == best.id
        assert all(item.is_published for item in matches)
