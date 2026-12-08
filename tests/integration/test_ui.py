"""The Streamlit app, driven headlessly with AppTest.

Offline replay of the recorded demo snapshot (real API responses) into a temporary Relate store:
a typed question is answered and saved, the history lists it, a later question builds on it,
and a new session reopens and re-asks questions from the history kept in the graph.
"""

import json
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from bridgefinder.graph.connection import close_all

ROOT = Path(__file__).resolve().parents[2]
DEMO = ROOT / "demo_snapshot"
MANIFEST = json.loads((DEMO / "MANIFEST.json").read_text(encoding="utf-8"))
Q1, Q2 = MANIFEST["questions"][:2]


@pytest.fixture
def app_env(tmp_path, monkeypatch):
    monkeypatch.setenv("BRIDGEFINDER_OFFLINE", "1")
    monkeypatch.setenv("BRIDGEFINDER_DB_PATH", str(tmp_path / "ui.rl"))
    monkeypatch.setenv("BRIDGEFINDER_SNAPSHOT_DIR", str(DEMO))
    monkeypatch.setenv("BRIDGEFINDER_LLM_PROVIDER", "none")
    for name, value in MANIFEST["limits"].items():
        monkeypatch.setenv(f"BRIDGEFINDER_{name.upper()}", str(value))
    for name in ("OPENALEX_EMAIL", "OPENALEX_API_KEY", "GITHUB_TOKEN", "GH_TOKEN"):
        monkeypatch.delenv(name, raising=False)
    yield
    close_all()  # release the temporary store so the next test (and tmp cleanup) can use it


def _session() -> AppTest:
    at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=180)
    at.run()
    assert not at.exception
    return at


def _ask(at: AppTest, question: str) -> AppTest:
    at.text_area(key="question").input(question)
    at.button(key="ask_submit").click().run()
    assert not at.exception
    return at


def _page(at: AppTest) -> str:
    return "\n".join(m.value for m in at.markdown)


def _history_buttons(at: AppTest, kind: str) -> list:
    return [b for b in at.button if (b.key or "").startswith(f"{kind}_")]


def test_a_typed_question_is_answered_and_kept_in_the_history(app_env):
    at = _session()
    assert not at.text_area(key="question").value  # an empty box for the user's own question
    assert "Your question history · 0" in _page(at)

    _ask(at, Q1)
    page = _page(at)
    assert f"### {Q1}" in page  # the answer view for that question
    assert "first question on these topics" in page
    assert "Your question history · 1" in page
    opens = _history_buttons(at, "open")
    assert len(opens) == 1 and opens[0].disabled  # it is the one shown below


def test_history_memory_carries_over_to_later_questions_and_new_sessions(app_env):
    at = _ask(_ask(_session(), Q1), Q2)
    page = _page(at)
    assert f"### {Q2}" in page
    assert "built on 1 earlier question" in page and "reused from memory" in page

    later = _session()  # a new browser session: the history comes from the graph
    assert "Your question history · 2" in _page(later)
    _history_buttons(later, "open")[-1].click().run()  # newest first, so the last one is Q1
    page = _page(later)
    assert f"### {Q1}" in page and "reopened from your history" in page

    _history_buttons(later, "again")[-1].click().run()  # ask Q1 again: it starts from memory
    assert not later.exception
    page = _page(later)
    assert "Your question history · 3" in page
    assert "fresh run" in page and "reused from memory" in page and "discoveries re-confirmed" in page
