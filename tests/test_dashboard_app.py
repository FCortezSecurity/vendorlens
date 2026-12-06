"""Smoke tests for the Streamlit page. They are skipped when Streamlit is not installed."""

from pathlib import Path

import pytest

pytest.importorskip("streamlit")
from streamlit.testing.v1 import AppTest  # noqa: E402

APP = str(Path(__file__).resolve().parents[1] / "src" / "dashboard" / "app.py")


@pytest.fixture()
def app():
    return AppTest.from_file(APP, default_timeout=60).run()


def metrics(app):
    return {m.label: m.value for m in app.metric}


def test_the_page_loads_without_errors(app):
    assert not app.exception


def test_it_has_six_tabs(app):
    assert [t.label for t in app.tabs] == ["Overview", "Vendor detail", "Review tracker", "Remediation",
                                           "Executive summary", "How it works"]


def test_the_overview_shows_the_rating_counts(app):
    m = metrics(app)
    assert (m["Critical"], m["High"], m["Medium"], m["Low"]) == ("1", "4", "7", "3")


def test_the_simulated_data_warning_is_always_visible(app):
    assert any("Simulated data" in w.value for w in app.sidebar.warning)


def test_the_vendor_detail_starts_on_the_riskiest_vendor(app):
    m = metrics(app)
    assert m["Residual risk"] == "74.9" and m["Inherent risk"] == "80.0"


def test_choosing_another_vendor_changes_the_detail(app):
    app.selectbox[0].select("V02  Skybridge Workspace").run()
    assert not app.exception
    assert metrics(app)["Residual risk"] == "60.3"


def test_a_vendor_with_nothing_to_fix_says_so(app):
    app.selectbox[0].select("V08  PhishSafe Training").run()
    assert any("Nothing is open" in i.value for i in app.info)


def test_choosing_fixes_shows_the_new_score_and_rating(app):
    keys = ["questionnaire:QUESTIONNAIRE", "technical:DMARC-001", "technical:SPF-003", "assurance:SOC2"]
    app.multiselect[1].set_value(keys).run()       # the first multiselect is the rating filter
    assert not app.exception
    m = metrics(app)
    assert m["Residual risk after the fixes"] == "48.0" and m["Rating after the fixes"] == "Medium"


def test_fixing_just_the_questionnaire_is_flagged_as_a_best_case(app):
    app.multiselect[1].set_value(["questionnaire:QUESTIONNAIRE"]).run()
    assert any("best case" in c.value for c in app.caption)
    assert metrics(app)["Residual risk after the fixes"] == "62.1"


def test_the_review_tracker_counts_match_the_cli(app):
    m = metrics(app)
    assert (m["Response overdue"], m["Review overdue"], m["Due soon"]) == ("1", "2", "1")


def test_the_executive_summary_is_on_the_page(app):
    assert any("Executive Summary" in md.value for md in app.markdown)


def test_moving_the_report_date_forward_changes_the_tracker(app):
    from datetime import date
    app.sidebar.date_input[0].set_value(date(2027, 3, 1)).run()
    assert not app.exception
    assert metrics(app)["Review overdue"] == "4"


def test_the_remediation_tab_shows_before_and_after(app):
    m = metrics(app)
    assert (m["Today"], m["After all fixes"], m["Rating after all fixes"]) == ("74.9", "49.4", "Medium")


def test_the_remediation_tab_warns_that_the_result_is_borderline(app):
    assert any("Borderline" in w.value and "49.4" in w.value for w in app.warning)
