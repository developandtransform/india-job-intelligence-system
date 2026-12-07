"""v2.2.0: the AI-first pipeline must give EXACTLY the same eligibility outcomes as the rules (no weakening) and must persist
cleanly in the Google Sheets layer. ALL MOCKED (scripted fake models, fake gspread). Nothing live."""
from __future__ import annotations

import re

import pytest

from integrations import sheet_schema as S
from integrations.ai_router import AIRouter
from processing.ai_assist import AIAssistant
from processing.pipeline import run_pipeline
from tests.ai_fakes import FakeProvider
from tests.fake_gspread import FakeSpreadsheet
from tests.helpers import StubConnector, mk, run, settings
from tests.test_v21_sheets_upgrade import store_for

B = "Lead generation, CRM, client outreach, negotiation, excel, business development, sales. "

TABLE = [
    ("Experience: 0-3 years. CTC 8 LPA.", {}, "Strong Matches"),
    ("Experience: 0-3.5 years. CTC 12 LPA.", {}, "Excluded"),
    ("Experience: 2-4 years. CTC 12 LPA.", {}, "Excluded"),
    ("Experience: 5+ years. CTC 12 LPA.", {}, "Excluded"),
    ("Experience: 1-2 years. CTC 7.9 LPA.", {}, "Excluded"),
    ("Experience: 1-2 years. CTC 8 LPA.", {}, "Strong Matches"),
    ("Experience: 1-2 years. CTC 6-10 LPA.", {}, "Salary Verification Required"),
    ("Experience: 1-2 years.", {}, "Salary Undisclosed"),
    ("CTC 12 LPA.", {}, "Experience Verification Required"),
    ("Experience: 1-2 years. CTC 12 LPA. Remote.", {"location": "Remote"}, "Location Verification Required"),
    ("Experience: 1-2 years. CTC 12 LPA. Remote.", {"location": "Remote, India"}, "Strong Matches"),
    ("Internship. Experience: 0-1 years. Stipend Rs 10000 per month.", {"title": "Business Development Intern"}, "Paid Internships"),
    ("Internship. Experience: 0-1 years. Stipend Rs 9999 per month.", {"title": "Business Development Intern"}, "Excluded"),
    ("CTC 40 LPA.", {"title": "Director Sales"}, "Excluded"),
]


def silent(prompt):
    return {"fields": {}}


def faithful(prompt):
    """A well-behaved model: quotes the experience and pay sentences exactly as they appear in the posting."""
    out = {}
    m = re.search(r"Experience: [^.]*\.?\d*[^.]*", prompt.split("POSTING:", 1)[1])
    if m:
        out["experience_text"] = {"value": m.group(0), "confidence": 0.95, "evidence": m.group(0).strip(), "status": "found"}
    m = re.search(r"(CTC|Stipend)[^.]*", prompt.split("POSTING:", 1)[1])
    if m:
        out["ctc"] = {"value": m.group(0), "confidence": 0.95, "evidence": m.group(0).strip(), "status": "found"}
    return {"fields": out}


def category(desc, answer, **kw):
    prov = FakeProvider("groq", answer)
    ai = AIAssistant(AIRouter([prov], {}), 0)
    j = mk("1", kw.pop("title", "Business Development Executive"), "Infosys", kw.pop("location", "Pune, India"), B + desc, **kw)
    out, _ = run([j], cfg=settings(ai_parse_enabled=True), ai=ai)
    assert prov.calls == 1                                  # the job really was read by the model
    if out.jobs:
        return out.jobs[0].category
    return "Excluded"


@pytest.mark.parametrize("desc, kw, expected", TABLE)
@pytest.mark.parametrize("model", [silent, faithful], ids=["model-finds-nothing", "model-quotes-faithfully"])
def test_ai_first_pipeline_never_changes_an_eligibility_outcome(desc, kw, expected, model):
    assert category(desc, model, **dict(kw)) == expected


def test_a_model_cannot_rescue_a_rejected_job_with_invented_evidence():
    liar = lambda p: {"fields": {"experience_text": {"value": "0-1 years", "confidence": 1.0, "evidence": "fresher role, 0-1 years", "status": "found"},
                                 "ctc": {"value": "20 LPA", "confidence": 1.0, "evidence": "CTC 20 LPA", "status": "found"}}}
    assert category("Experience: 5+ years. CTC 4 LPA.", liar) == "Excluded"


# ------------------------------------------------------------------ Google Sheets mapping (fake gspread)
def test_google_sheet_round_trip_keeps_ai_state_pending_status_and_manual_fields():
    sheet = FakeSpreadsheet({"Sheet1": []})
    st = store_for(sheet)
    st.prepare()
    ok = mk("1", "Business Development Executive", "Infosys", "Pune, India", B + "Experience: 1-2 years. CTC 12 LPA.")
    ok2 = mk("2", "Business Development Executive", "Infosys", "Mumbai, India", B + "Experience: 1-2 years. CTC 12 LPA. Mumbai office.")
    p = FakeProvider("groq", faithful)

    class OnlyOne(FakeProvider):
        def complete_json(self, prompt):
            if self.calls >= 1:
                from integrations.ai_providers import AIError
                self.calls += 1
                raise AIError(self.name, "quota", "daily quota used up", 429)
            return super().complete_json(prompt)
    p = OnlyOne("groq", faithful, model="m1")
    ai = AIAssistant(AIRouter([p], {}), 0)
    out = run_pipeline(settings(ai_parse_enabled=True), st, [StubConnector([ok, ok2])], today="2026-11-24", send_mail=False, ai=ai)
    h = sheet.by_title("Jobs").row_values(1)
    rows = [dict(zip(h, r)) for r in sheet.by_title("Jobs").values[1:] if any(r)]
    cats = sorted(r["Eligibility Category"] for r in rows)
    assert "AI Processing Pending" in cats and len(rows) == 2
    assert any('"s": "parsed"' in r["Raw Data"] and "groq/m1" in r["Raw Data"] for r in rows)
    # the user marks a row, the provider recovers, the next run resumes only the pending job and leaves the user's data alone
    ci = h.index("Application Status")
    for i, r in enumerate(sheet.by_title("Jobs").values[1:], start=1):
        if any(r):
            sheet.by_title("Jobs").values[i][ci] = "Saved"
    p2 = FakeProvider("groq", faithful, model="m1")
    ai2 = AIAssistant(AIRouter([p2], {}), 0)
    run_pipeline(settings(ai_parse_enabled=True), store_for(sheet), [StubConnector([ok, ok2])], today="2026-11-25", send_mail=False, ai=ai2)
    rows = [dict(zip(h, r)) for r in sheet.by_title("Jobs").values[1:] if any(r)]
    assert p2.calls == 1 and len(rows) == 2
    assert not any(r["Eligibility Category"] == "AI Processing Pending" for r in rows)
    assert all(r["Application Status"] == "Saved" for r in rows)
    ai_tab = sheet.by_title("AI Cache")
    assert any(r and r[1] == "jobparse" for r in ai_tab.values[1:])               # parse results persisted in the existing AI Cache tab
    assert [w.title for w in sheet.sheets].count("Jobs") == 1


def test_ai_providers_command_lists_models_without_keys(monkeypatch, capsys):
    import main
    monkeypatch.setenv("GROQ_API_KEY", "gsk_" + "b" * 30)
    monkeypatch.setenv("OPENROUTER_ENABLED", "true")
    monkeypatch.setenv("OPENROUTER_API_KEY", "fake-or-key-0123456789")
    monkeypatch.setenv("OPENROUTER_MODEL", "some/paid-model")
    assert main.main(["ai-providers"]) == 0
    out = capsys.readouterr().out
    assert "groq" in out and "USABLE" in out and "openai/gpt-oss-20b" in out
    assert "free tier not established" in out and "gsk_" not in out and "fake-or-key" not in out
