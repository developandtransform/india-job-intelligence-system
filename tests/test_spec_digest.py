"""Daily e-mail: new vs updated vs historical, caps, reconciliation, subject, links, escaping."""
import pytest

from core.models import Job
from processing import categories as C
from reports.daily_digest import build_digest, classify
from tests.helpers import mk, settings

TODAY = "2026-11-26"


def job(i, cat, first_seen=TODAY, score=80, reported="", app="New", status="Active", **kw):
    j = mk(i, title=f"Role {i}", company=f"Co {i}", **kw)
    j.internal_id, j.category, j.match_score = f"id{i}", cat, score
    j.job_status, j.application_status, j.first_seen = status, app, first_seen
    j.content_hash, j.last_reported_hash = f"h{i}", reported
    j.apply_url = f"https://example.com/apply/{i}"
    j.match_explanation = "Marketing role; experience 0-2 yrs; CTC 10 LPA"
    return j


def build(jobs, cfg=None, summary=None):
    return build_digest(jobs, summary or {"fetched": 1017, "unique": 780, "new": 597, "updated": 12, "sources": [], "dropped": 183}, cfg or settings(), TODAY, "https://sheet.example/x")


def test_classification_new_updated_new_verification_and_backlog():
    assert classify(job("1", C.STRONG), TODAY) == "A"
    assert classify(job("2", C.STRONG, first_seen="2026-11-20", reported="old"), TODAY) == "B"
    assert classify(job("3", C.EXPERIENCE_VERIFY), TODAY) == "C"
    assert classify(job("4", C.EXPERIENCE_VERIFY, first_seen="2026-11-01"), TODAY) == "D"


def test_unchanged_reported_jobs_are_never_resent():
    j = job("1", C.STRONG, reported="h1")
    assert classify(j, TODAY) == "" and build([j]).total == 0


def test_excluded_closed_and_already_handled_jobs_are_never_sent():
    for kw in ({"cat": C.EXCLUDED}, {"cat": C.STRONG, "status": "Closed"}, {"cat": C.STRONG, "app": "Applied"}, {"cat": C.STRONG, "app": "Rejected"}):
        j = job("1", kw["cat"], status=kw.get("status", "Active"), app=kw.get("app", "New"))
        assert classify(j, TODAY) == ""


def test_verification_jobs_are_not_resent_when_only_their_content_changes():
    assert classify(job("1", C.COMPANY_VERIFY, reported="old"), TODAY) == ""


def test_a_verification_job_that_became_strong_comes_back_as_updated():
    assert classify(job("1", C.STRONG, first_seen="2026-11-01", reported="old"), TODAY) == "B"


def test_history_is_not_presented_as_new():
    jobs = [job("1", C.STRONG), job("2", C.EXPERIENCE_VERIFY, first_seen="2026-10-01"), job("3", C.EXPERIENCE_VERIFY, first_seen="2026-10-02")]
    d = build(jobs)
    assert "A. New opportunities" in d.text and "D. Historical backlog" in d.text and "not new opportunities" in d.text.lower()
    assert d.text.index("A. New opportunities") < d.text.index("D. Historical backlog")


def test_priority_order_strong_then_possible_then_internships_then_verification():
    d = build([job("i", C.INTERNSHIP), job("p", C.POSSIBLE), job("s", C.STRONG), job("v", C.EXPERIENCE_VERIFY)])
    t = d.text
    assert t.index("-- Strong Matches --") < t.index("-- Possible Matches --") < t.index("-- Paid Internships --") < t.index("C. New today")


def test_subject_reports_dynamic_counts():
    d = build([job("s1", C.STRONG), job("s2", C.STRONG), job("p1", C.POSSIBLE), job("i1", C.INTERNSHIP)])
    assert d.subject == "Job Intelligence | 26 Nov | 2 Strong Matches | 1 Possible Matches | 1 Internships"
    d2 = build([job("1", C.EXPERIENCE_VERIFY), job("2", C.COMPANY_VERIFY)])
    assert "No new qualifying jobs" in d2.subject and "2 to verify" in d2.subject
    d3 = build([job("1", C.STRONG), job("2", C.POSSIBLE, first_seen="2026-11-01", reported="old")])
    assert d3.subject.endswith("| 1 updated")


def test_the_email_is_never_padded_to_a_limit():
    d = build([job("1", C.STRONG)], settings(email_max_jobs_total=40))
    assert d.total == 1


def test_caps_are_ceilings_and_omitted_jobs_are_not_marked_reported():
    jobs = [job(f"s{i}", C.STRONG, score=90 - i) for i in range(20)]
    d = build(jobs, settings(email_max_jobs_per_category=5, email_max_jobs_total=40))
    assert d.total == 5 and len(d.marks) == 5 and d.recon["omitted"]["A"] == 15
    assert set(d.marks) == {f"ids{i}" for i in range(5)}                                # the best-scoring ones; others come back tomorrow


def test_reconciliation_block_matches_the_snapshot():
    jobs = [job("s", C.STRONG), job("v1", C.EXPERIENCE_VERIFY), job("v2", C.EXPERIENCE_VERIFY, first_seen="2026-10-01"), job("x", C.EXCLUDED),
            job("c", C.STRONG, status="Closed")]
    d = build(jobs)
    r = d.recon
    assert r["stored"] == 5 and r["active"] == 4 and r["by_category"][C.STRONG] == 1 and r["by_category"][C.EXPERIENCE_VERIFY] == 2
    assert sum(r["selected"].values()) == d.total == 3 and "Reconciliation" in d.text and "Stored in database: 5" in d.text
    assert "Fetched 1017 postings" in d.text and "not all eligible" in d.text


def test_overview_distinguishes_fetched_from_eligible():
    d = build([job("1", C.STRONG)])
    assert "raw postings - not all eligible" in d.html


def test_card_has_all_requested_fields():
    j = job("1", C.STRONG, location="Pune, India")
    j.function, j.exp_display, j.ctc_display, j.source, j.company_classification = "Marketing", "0-2 yrs", "10-12", "naukri", "MNC"
    t = build([j]).text
    for needle in ("Role 1", "Co 1", "Pune, India", "Marketing", "Exp: 0-2 yrs", "10-12", "[80]", "Why:", "https://example.com/apply/1", "via naukri"):
        assert needle in t


def test_warnings_are_shown_and_salary_is_marked_unconfirmed():
    j = job("1", C.SALARY_VERIFY)
    j.ctc_display, j.verification_flags = "3-8", "Salary: range 3-8 LPA crosses the 8 LPA threshold"
    d = build([j])
    assert "(unconfirmed)" in d.text and "crosses the 8 LPA threshold" in d.html


@pytest.mark.parametrize("bad", ["javascript:alert(1)", "data:text/html,x", "ftp://x", ""])
def test_unsafe_or_missing_application_links_are_never_rendered_as_links(bad):
    j = job("1", C.STRONG)
    j.apply_url, j.job_url = bad, bad
    d = build([j])
    assert "javascript:" not in d.html and "(no valid application link)" in d.html


def test_html_is_escaped_in_every_field():
    j = job("1", C.STRONG)
    j.title, j.company, j.location = "<script>x</script>", '"><img src=x onerror=1>', "<b>Pune</b>"
    j.match_explanation, j.verification_flags = "<i>why</i>", "Salary: <u>x</u>"
    d = build([j])
    assert "<script>" not in d.html and "<img" not in d.html and "<b>Pune" not in d.html and "<i>why" not in d.html


def test_empty_day_message_is_kept():
    d = build([])
    assert d.total == 0 and "No new or changed" in d.text and d.subject.startswith("Job Intelligence | 26 Nov | No new qualifying jobs")


def test_backlog_is_previewed_a_few_a_day_not_dumped():
    jobs = [job(f"h{i}", C.EXPERIENCE_VERIFY, first_seen="2026-10-01", score=50 + i) for i in range(40)]
    d = build(jobs)
    assert d.total == 5 and d.recon["omitted"]["D"] == 35 and "+35 more in the sheet" in d.text


def test_every_category_label_comes_from_the_single_definition():
    from core.models import CATEGORIES
    assert CATEGORIES == C.ALL_CATEGORIES and set(C.SHORT_LABEL) == set(C.ALL_CATEGORIES) and set(C.BLURB) == set(C.ALL_CATEGORIES)
    assert set(C.QUALIFYING) | set(C.VERIFICATION) | {C.EXCLUDED} == set(C.ALL_CATEGORIES)


def test_tiny_apify_spend_is_not_rounded_to_zero():
    d = build([job("1", C.STRONG)], summary={"fetched": 1, "apify_cost_usd": 0.0039})
    assert "$0.0039" in d.text and "$0.00." not in d.text
    assert "Apify spend this run: $0.00." in build([job("1", C.STRONG)], summary={"fetched": 1, "apify_cost_usd": 0.0}).text
