"""Frontend regression checks (static source assertions)."""
from pathlib import Path

APP_JS = Path(__file__).resolve().parent.parent / "static" / "app.js"


def test_frontend_formats_epoch_timestamps():
    # Regression: the workflows table, runs table, and approval cards
    # rendered raw epoch floats (e.g. 1796767022.5403152) instead of
    # human-readable dates.
    js = APP_JS.read_text()
    assert "const fmtTs" in js
    assert "esc(wf.updated_at)" not in js
    assert "esc(r.started_at)" not in js
    assert "esc(a.created_at)" not in js
