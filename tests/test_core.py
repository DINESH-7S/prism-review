
import hashlib
import hmac

import pytest
from pydantic import ValidationError

from prism.aggregate import aggregate
from prism.config import RepoConfig, load_config
from prism.diff import chunk, parse_patch, to_file_diffs
from prism.llm import BudgetExceeded, Completion, Gateway, parse_json_object
from prism.models import FileDiff, Finding
from prism.redact import redact
from prism.render import comment_body, extract_fingerprints
from prism.webhook import review_job, verify_signature

PATCH = """@@ -10,4 +12,6 @@ def f():
 ctx
-old
+new1
+new2
 ctx2
\\ No newline at end of file
@@ -40,2 +50,3 @@
 a
+b
 c"""


def finding(**kw):
    base = {"agent": "security", "file": "a.py", "line": 13, "severity": "high",
            "category": "sql-injection", "title": "SQLi", "explanation": "x", "confidence": 0.9}
    return Finding.model_validate({**base, **kw})


# ---- diff ------------------------------------------------------------------
def test_parse_patch_line_numbers():
    h = parse_patch(PATCH)
    assert len(h) == 2
    added = [(l.number, l.text) for l in h[0].lines if l.added]
    assert added == [(13, "new1"), (14, "new2")]  # deleted line did not advance the counter
    assert [l.number for l in h[0].lines] == [12, 13, 14, 15]
    assert [(l.number) for l in h[1].lines if l.added] == [51]


def test_to_file_diffs_filters():
    files = [
        {"filename": "a.py", "status": "modified", "patch": PATCH},
        {"filename": "gone.py", "status": "removed", "patch": PATCH},
        {"filename": "img.png", "status": "added"},
        {"filename": "poetry.lock", "status": "modified", "patch": PATCH},
        {"filename": "app.min.js", "status": "modified", "patch": PATCH},
    ]
    assert [d.path for d in to_file_diffs(files, ["*.lock", "*.min.js"])] == ["a.py"]


def test_chunk_respects_budget_and_splits_big_hunk():
    patch = "@@ -1,0 +1,200 @@\n" + "\n".join(f"+line number {i} with some padding text" for i in range(200))
    diffs = [FileDiff("big.py", parse_patch(patch))]
    chunks = chunk(diffs, 300)
    assert len(chunks) > 3
    assert all(len(c) // 4 <= 300 + 20 for c in chunks)
    joined = "\n".join(chunks)
    assert "line number 0 " in joined and "line number 199 " in joined  # nothing lost


# ---- redaction -------------------------------------------------------------
def test_redact_keeps_names_hides_values():
    src = 'API_KEY = "sk-abcdefghijklmnopqrstuvwx"\npassword = "hunter2hunter2"\nk="AKIAABCDEFGHIJKLMNOP"'
    out, n = redact(src)
    assert n >= 3
    assert "hunter2" not in out and "AKIA" not in out and "abcdefghij" not in out
    assert "password" in out and "[REDACTED]" in out


def test_redact_noop_on_clean_code():
    assert redact("x = 1\nprint(x)") == ("x = 1\nprint(x)", 0)


# ---- models / aggregate ----------------------------------------------------
def test_fingerprint_ignores_line_and_validates():
    assert finding(line=5).fingerprint == finding(line=99).fingerprint
    with pytest.raises(ValidationError):
        finding(severity="catastrophic")
    with pytest.raises(ValidationError):
        finding(confidence=1.5)


def test_aggregate_filters_and_counts():
    diffs = [FileDiff("a.py", parse_patch(PATCH))]  # added lines 13, 14, 51
    fs = [
        finding(line=13, confidence=0.9),
        finding(line=13, severity="critical", confidence=0.8, title="other"),  # dup, more severe wins
        finding(line=14, confidence=0.3, category="x"),                          # low confidence
        finding(line=15, category="y"),                                          # context line, off-diff
        finding(line=999, category="z"),                                         # off-diff
        finding(line=51, category="w", title="seen"),                            # already posted
    ]
    seen = frozenset({fs[5].fingerprint})
    st = aggregate(fs, diffs, min_confidence=0.6, max_comments=10, posted_fingerprints=seen)
    assert (st.received, st.low_confidence, st.off_diff, st.already_posted, st.duplicates) == (6, 1, 2, 1, 1)
    assert len(st.kept) == 1 and st.kept[0].severity.value == "critical"


def test_aggregate_caps():
    diffs = [FileDiff("a.py", parse_patch(PATCH))]
    fs = [finding(line=13, category="a"), finding(line=14, category="b"), finding(line=51, category="c")]
    st = aggregate(fs, diffs, min_confidence=0.5, max_comments=2)
    assert len(st.kept) == 2 and st.truncated == 1


def test_marker_roundtrip():
    f = finding()
    assert extract_fingerprints(comment_body(f)) == {f.fingerprint}


# ---- config ----------------------------------------------------------------
def test_config_defaults_and_strict():
    assert load_config(None) == RepoConfig()
    assert load_config("max_comments: 5\nsecurity:\n  min_confidence: 0.5").max_comments == 5
    with pytest.raises(ValidationError):
        load_config("max_comment: 5")  # typo fails loudly
    with pytest.raises(ValidationError):
        load_config("min_confidence: 2")


# ---- webhook ---------------------------------------------------------------
def test_signature_and_job():
    body = b'{"a":1}'
    good = "sha256=" + hmac.new(b"s3", body, hashlib.sha256).hexdigest()
    assert verify_signature("s3", body, good)
    assert not verify_signature("s3", body, "sha256=bad")
    assert not verify_signature("s3", body, None)
    ev = {"action": "opened", "installation": {"id": 7}, "repository": {"full_name": "o/r"},
          "pull_request": {"number": 3, "draft": False, "head": {"sha": "abc"}}}
    assert review_job("pull_request", ev) == {"installation_id": 7, "repo": "o/r", "number": 3, "head_sha": "abc"}
    assert review_job("pull_request", {**ev, "action": "closed"}) is None
    assert review_job("push", ev) is None
    ev["pull_request"]["draft"] = True
    assert review_job("pull_request", ev) is None


# ---- gateway ---------------------------------------------------------------
async def _nosleep(_): return None


def scripted(*results):
    calls = []

    async def complete(*, model, messages, timeout):
        calls.append(model)
        r = results[min(len(calls) - 1, len(results) - 1)]
        if isinstance(r, Exception):
            raise r
        return Completion(r, 10, 10)
    complete.calls = calls
    return complete


async def test_gateway_retries_malformed_then_succeeds():
    c = scripted("not json", '```json\n{"findings": []}\n```')
    gw = Gateway(models=["m1"], token_budget=1000, complete=c, sleep=_nosleep)
    assert await gw.json([]) == {"findings": []}
    assert len(c.calls) == 2


async def test_gateway_falls_back_to_next_model():
    c = scripted(RuntimeError("429"), RuntimeError("429"), RuntimeError("429"), '{"ok": 1}')
    gw = Gateway(models=["m1", "m2"], token_budget=1000, complete=c, sleep=_nosleep)
    assert await gw.json([]) == {"ok": 1}
    assert c.calls == ["m1", "m1", "m1", "m2"]


async def test_gateway_budget_and_total_failure():
    c = scripted('{"a":1}')
    gw = Gateway(models=["m"], token_budget=15, complete=c, sleep=_nosleep)
    await gw.json([])
    with pytest.raises(BudgetExceeded):
        await gw.json([])
    gw2 = Gateway(models=["m"], token_budget=1000, complete=scripted(RuntimeError("x")), sleep=_nosleep)
    with pytest.raises(RuntimeError, match="all models failed"):
        await gw2.json([])


def test_parse_json_object_variants():
    assert parse_json_object('Sure! {"a": 1} hope that helps') == {"a": 1}
    with pytest.raises(TypeError):
        parse_json_object("[1,2]")
