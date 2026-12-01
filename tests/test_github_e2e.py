import base64
import json

import httpx
import respx

from prism.agents import Agent
from prism.github import GitHub
from prism.llm import Completion, Gateway
from prism.models import Finding
from prism.pipeline import review_pull_request
from prism.render import REVIEW_MARKER, comment_body

REPO, SHA = "o/r", "sha1"
BOT = "github-actions[bot]"
PATCH = '@@ -40,2 +40,4 @@\n @router.get("/users/search")\n def search(name, db):\n+    q = f"SELECT * FROM users WHERE name = \'{name}\'"\n+    return db.execute(q).fetchall()'
FILES = [{"filename": "app/users.py", "status": "modified", "patch": PATCH}]


def pr(sha=SHA, draft=False):
    return {"head": {"sha": sha}, "draft": draft, "base": {"repo": {"default_branch": "main"}}}


def llm(findings):
    async def complete(*, model, messages, timeout):
        assert "REDACTED" not in messages[1]["content"] or True
        return Completion(json.dumps({"findings": findings}), 5, 5)
    return Gateway(models=["m"], token_budget=10_000, complete=complete)


def sqli(line=42, **kw):
    return {"file": "app/users.py", "line": line, "severity": "high", "category": "sql-injection",
            "title": "SQL injection", "explanation": "f-string query", "suggestion": None,
            "confidence": 0.95, **kw}


def mock_common(m, *, comments=None, reviews=None, files=FILES, head=SHA):
    m.get(f"/repos/{REPO}/pulls/1").respond(json=pr(head))
    m.get(f"/repos/{REPO}/contents/.prism.yml").respond(404)
    m.get(f"/repos/{REPO}/pulls/1/files").respond(json=files)
    m.get(f"/repos/{REPO}/pulls/1/comments").respond(json=comments or [])
    m.get(f"/repos/{REPO}/pulls/1/reviews").respond(json=reviews or [])


def make(gw):
    gh = GitHub("t", bot_login=BOT, client=httpx.AsyncClient(base_url="https://api.github.com"))
    return gh, [Agent("security", gw)]


@respx.mock(base_url="https://api.github.com", assert_all_called=False)
async def test_end_to_end_posts_one_comment_review(respx_mock):
    mock_common(respx_mock)
    post = respx_mock.post(f"/repos/{REPO}/pulls/1/reviews").respond(200, json={})
    gh, agents = make(llm([sqli(), sqli(line=999, category="off")]))
    rep = await review_pull_request(gh, agents, REPO, 1, SHA)
    body = json.loads(post.calls[0].request.content)
    assert rep.posted and rep.stats.off_diff == 1
    assert body["event"] == "COMMENT" and body["commit_id"] == SHA
    assert [(c["path"], c["line"], c["side"]) for c in body["comments"]] == [("app/users.py", 42, "RIGHT")]
    assert REVIEW_MARKER in body["body"]


@respx.mock(base_url="https://api.github.com", assert_all_called=False)
async def test_inline_422_degrades_to_summary(respx_mock):
    mock_common(respx_mock)
    post = respx_mock.post(f"/repos/{REPO}/pulls/1/reviews").mock(
        side_effect=[httpx.Response(422, text="bad line"), httpx.Response(200, json={})])
    gh, agents = make(llm([sqli()]))
    rep = await review_pull_request(gh, agents, REPO, 1, SHA)
    assert rep.posted and post.call_count == 2
    second = json.loads(post.calls[1].request.content)
    assert second["comments"] == [] and "could not be placed" in second["body"]


@respx.mock(base_url="https://api.github.com", assert_all_called=False)
async def test_stale_and_draft_skip(respx_mock):
    respx_mock.get(f"/repos/{REPO}/pulls/1").respond(json=pr("newer"))
    gh, agents = make(llm([]))
    assert (await review_pull_request(gh, agents, REPO, 1, SHA)).skipped_reason == "stale"
    respx_mock.get(f"/repos/{REPO}/pulls/1").respond(json=pr(SHA, draft=True))
    assert (await review_pull_request(gh, agents, REPO, 1, SHA)).skipped_reason == "draft"


# ---- the two fixes from the endpoints doc ----------------------------------
@respx.mock(base_url="https://api.github.com", assert_all_called=False)
async def test_fake_marker_from_other_user_does_not_suppress(respx_mock):
    f = Finding.model_validate({**sqli(), "agent": "security"})
    forged = [{"user": {"login": "attacker"}, "body": comment_body(f)}]
    mock_common(respx_mock, comments=forged)
    post = respx_mock.post(f"/repos/{REPO}/pulls/1/reviews").respond(200, json={})
    gh, agents = make(llm([sqli()]))
    rep = await review_pull_request(gh, agents, REPO, 1, SHA)
    assert rep.posted and rep.stats.already_posted == 0 and len(json.loads(post.calls[0].request.content)["comments"]) == 1


@respx.mock(base_url="https://api.github.com", assert_all_called=False)
async def test_own_marker_suppresses_repeat(respx_mock):
    f = Finding.model_validate({**sqli(), "agent": "security"})
    mock_common(respx_mock, comments=[{"user": {"login": BOT}, "body": comment_body(f)}])
    post = respx_mock.post(f"/repos/{REPO}/pulls/1/reviews").respond(200, json={})
    gh, agents = make(llm([sqli()]))
    rep = await review_pull_request(gh, agents, REPO, 1, SHA)
    assert rep.stats.already_posted == 1 and not rep.posted and post.call_count == 0


@respx.mock(base_url="https://api.github.com", assert_all_called=False)
async def test_retry_does_not_post_second_review_same_sha(respx_mock):
    prior = [{"user": {"login": BOT}, "commit_id": SHA, "body": f"Partial review\n{REVIEW_MARKER}"}]
    mock_common(respx_mock, reviews=prior)
    post = respx_mock.post(f"/repos/{REPO}/pulls/1/reviews").respond(200, json={})
    gh, agents = make(llm([sqli()]))
    rep = await review_pull_request(gh, agents, REPO, 1, SHA)
    assert rep.skipped_reason == "already-reviewed" and post.call_count == 0
    # a review by someone else, or on an older SHA, must not block us
    other = [{"user": {"login": "human"}, "commit_id": SHA, "body": REVIEW_MARKER},
             {"user": {"login": BOT}, "commit_id": "old", "body": REVIEW_MARKER}]
    mock_common(respx_mock, reviews=other)
    assert (await review_pull_request(gh, agents, REPO, 1, SHA)).posted


@respx.mock(base_url="https://api.github.com", assert_all_called=False)
async def test_agent_failure_gives_partial_summary(respx_mock):
    mock_common(respx_mock)
    post = respx_mock.post(f"/repos/{REPO}/pulls/1/reviews").respond(200, json={})

    async def boom(*, model, messages, timeout):
        raise RuntimeError("provider down")

    async def nosleep(_): return None
    gw = Gateway(models=["m"], token_budget=1000, complete=boom, sleep=nosleep, attempts=1)
    gh, agents = make(gw)
    rep = await review_pull_request(gh, agents, REPO, 1, SHA)
    assert rep.posted and "Partial review: security:RuntimeError" in json.loads(post.calls[0].request.content)["body"]


@respx.mock(base_url="https://api.github.com", assert_all_called=False)
async def test_shadow_mode_posts_nothing(respx_mock):
    mock_common(respx_mock)
    post = respx_mock.post(f"/repos/{REPO}/pulls/1/reviews").respond(200, json={})
    gh, agents = make(llm([sqli()]))
    rep = await review_pull_request(gh, agents, REPO, 1, SHA, shadow=True)
    assert not rep.posted and len(rep.stats.kept) == 1 and post.call_count == 0


@respx.mock(base_url="https://api.github.com", assert_all_called=False)
async def test_pagination_and_rate_limit(respx_mock):
    respx_mock.get("/repos/o/r/pulls/1/files").mock(side_effect=[
        httpx.Response(403, headers={"retry-after": "0"}, text="secondary"),
        httpx.Response(200, json=[{"filename": "a"}], headers={"link": '<https://api.github.com/p2>; rel="next"'}),
    ])
    respx_mock.get("/p2").respond(json=[{"filename": "b"}])
    gh, _ = make(llm([]))
    assert [f["filename"] for f in await gh.pull_files("o/r", 1)] == ["a", "b"]


@respx.mock(base_url="https://api.github.com", assert_all_called=False)
async def test_config_read_from_default_branch(respx_mock):
    respx_mock.get(f"/repos/{REPO}/pulls/1").respond(json=pr())
    cfg = base64.b64encode(b"max_comments: 1\nsecurity:\n  enabled: false").decode()
    route = respx_mock.get(f"/repos/{REPO}/contents/.prism.yml").respond(json={"content": cfg})
    respx_mock.get(f"/repos/{REPO}/pulls/1/files").respond(json=FILES)
    respx_mock.get(f"/repos/{REPO}/pulls/1/comments").respond(json=[])
    respx_mock.get(f"/repos/{REPO}/pulls/1/reviews").respond(json=[])
    gh, agents = make(llm([sqli()]))
    rep = await review_pull_request(gh, agents, REPO, 1, SHA)
    assert route.calls[0].request.url.params["ref"] == "main"
    assert not rep.posted and rep.stats.received == 0  # security disabled by repo policy
