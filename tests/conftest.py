"""Testele nu vorbesc niciodata cu Google: fara cheie reala si fara retea catre Gemini, chiar
daca pe calculator e pusa GEMINI_API_KEY sau data/gemini_key.txt."""
import pytest

from clipbot.editor import gemini


@pytest.fixture(autouse=True)
def fara_gemini_real(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.setattr(gemini, "cheie", lambda: "")

    def interzis(*a, **k):
        raise AssertionError("un test a incercat sa apeleze Gemini pe bune")
    monkeypatch.setattr(gemini, "_post", interzis)
    gemini.reseteaza()
    yield
    gemini.reseteaza()
