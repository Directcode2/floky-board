import importlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def load_claim(monkeypatch, tmp_path, event):
    ev = tmp_path / "event.json"
    ev.write_text(json.dumps(event))
    monkeypatch.setenv("GITHUB_TOKEN", "test-token")
    monkeypatch.setenv("BOARD_REPO", "owner/board")
    monkeypatch.setenv("GITHUB_EVENT_PATH", str(ev))
    monkeypatch.setenv("PAYMENT_LINK", "https://pay.example/x")
    monkeypatch.chdir(ROOT)
    import claim

    importlib.reload(claim)
    return claim


def make_event(body="/claim", labels=("bounty",), assignee=None, user="dev1", number=4):
    return {
        "issue": {
            "number": number,
            "title": "[BOUNTY $3000] repo#1 — x",
            "labels": [{"name": name} for name in labels],
            "assignee": {"login": assignee} if assignee else None,
        },
        "comment": {"body": body, "user": {"login": user}},
    }


def capture_posts(claim):
    calls = []

    class Resp:
        ok = True

    def fake_post(url, headers=None, json=None, timeout=None):
        calls.append((url, json))
        return Resp()

    claim.requests.post = fake_post
    return calls


def fake_get(claim, monkeypatch, comments=()):
    """Simule GET .../issues/<n>/comments → `comments` (liste de dicts avec body)."""

    class Resp:
        def raise_for_status(self):
            return None

        def json(self):
            return list(comments)

    monkeypatch.setattr(claim.requests, "get", lambda url, headers=None, params=None, timeout=None: Resp())


def claim_comment(user, source="PR #16"):
    return {"body": f"✅ **@{user}** claimed this bounty ({source}).\nBroker fee: **$300** (10%)."}


def test_claim_assigns_labels_and_comments(monkeypatch, tmp_path):
    claim = load_claim(monkeypatch, tmp_path, make_event())
    calls = capture_posts(claim)

    claim.main()

    urls = [c[0] for c in calls]
    assert any(u.endswith("/assignees") and p == {"assignees": ["dev1"]} for u, p in calls)
    assert any(u.endswith("/labels") and p == {"labels": ["claimed"]} for u, p in calls)
    comment = [c[1]["body"] for c in calls if c[0].endswith("/comments")][0]
    assert "@dev1" in comment
    assert "$300" in comment
    assert "https://pay.example/x" in comment
    assert "USDT BEP20" in comment
    assert "Binance Pay" in comment
    assert "788371583" in comment
    assert len(urls) == 3


def test_claim_ignores_non_bounty_issue(monkeypatch, tmp_path):
    claim = load_claim(monkeypatch, tmp_path, make_event(labels=()))
    calls = capture_posts(claim)

    claim.main()

    assert calls == []


def test_claim_ignores_other_comments(monkeypatch, tmp_path):
    claim = load_claim(monkeypatch, tmp_path, make_event(body="hello"))
    calls = capture_posts(claim)

    claim.main()

    assert calls == []


def test_claim_already_claimed(monkeypatch, tmp_path):
    claim = load_claim(
        monkeypatch, tmp_path, make_event(labels=("bounty", "claimed"), assignee="other")
    )
    calls = capture_posts(claim)
    fake_get(claim, monkeypatch)

    claim.main()

    assert len(calls) == 1
    assert calls[0][0].endswith("/comments")
    assert "Already claimed" in calls[0][1]["body"]
    assert "@other" in calls[0][1]["body"]


def make_pr_event(body="Closes #4\n/claim #4", user="dev1", number=16):
    return {"pull_request": {"number": number, "body": body, "user": {"login": user}}}


class FakeResp:
    def __init__(self, payload):
        self.payload = payload

    def raise_for_status(self):
        return None

    def json(self):
        return self.payload


def test_claim_from_pr_body(monkeypatch, tmp_path):
    claim = load_claim(monkeypatch, tmp_path, make_pr_event())
    calls = capture_posts(claim)
    issue = {
        "number": 4,
        "title": "[BOUNTY $3000] repo#1 — x",
        "labels": [{"name": "bounty"}],
        "assignee": None,
    }
    monkeypatch.setattr(claim.requests, "get", lambda url, headers=None, params=None, timeout=None: FakeResp(issue))

    claim.main()

    assert any(u.endswith("/issues/4/assignees") and p == {"assignees": ["dev1"]} for u, p in calls)
    assert any(u.endswith("/issues/4/labels") and p == {"labels": ["claimed"]} for u, p in calls)
    comment = [c[1]["body"] for c in calls if c[0].endswith("/comments")][0]
    assert "@dev1" in comment
    assert "PR #16" in comment


def test_pr_without_claim_does_nothing(monkeypatch, tmp_path):
    claim = load_claim(monkeypatch, tmp_path, make_pr_event(body="Just a fix"))
    calls = capture_posts(claim)

    claim.main()

    assert calls == []


def test_claim_idempotent_when_already_assigned(monkeypatch, tmp_path):
    claim = load_claim(monkeypatch, tmp_path, make_event(labels=("bounty", "claimed"), assignee="dev1"))
    calls = capture_posts(claim)
    fake_get(claim, monkeypatch)

    claim.main()

    assert calls == []


def test_claim_assigns_when_claimed_label_without_assignee(monkeypatch, tmp_path):
    claim = load_claim(monkeypatch, tmp_path, make_event(labels=("bounty", "claimed"), assignee=None))
    calls = capture_posts(claim)
    fake_get(claim, monkeypatch)

    claim.main()

    assert len(calls) == 1
    assert calls[0][0].endswith("/assignees")
    assert calls[0][1] == {"assignees": ["dev1"]}


def test_claim_claimed_without_assignee_keeps_original_claimant(monkeypatch, tmp_path):
    claim = load_claim(
        monkeypatch, tmp_path, make_event(labels=("bounty", "claimed"), assignee=None, user="dev2")
    )
    calls = capture_posts(claim)
    fake_get(claim, monkeypatch, [claim_comment("dev1")])

    claim.main()

    assert any(u.endswith("/assignees") and p == {"assignees": ["dev1"]} for u, p in calls)
    comment = [c[1]["body"] for c in calls if c[0].endswith("/comments")][0]
    assert "Already claimed by @dev1" in comment


def test_claim_claimed_with_assignee_uses_original_claimant(monkeypatch, tmp_path):
    claim = load_claim(
        monkeypatch, tmp_path, make_event(labels=("bounty", "claimed"), assignee="dev2", user="dev3")
    )
    calls = capture_posts(claim)
    fake_get(claim, monkeypatch, [claim_comment("dev1")])

    claim.main()

    assert len(calls) == 1
    assert calls[0][0].endswith("/comments")
    assert "Already claimed by @dev1" in calls[0][1]["body"]


def test_reconcile_assignees_fixes_wrong_assignee(monkeypatch, tmp_path):
    claim = load_claim(monkeypatch, tmp_path, {"ref": "refs/heads/main"})
    calls = capture_posts(claim)
    issue = {
        "number": 4,
        "title": "[BOUNTY $3000] repo#1 — x",
        "labels": [{"name": "bounty"}, {"name": "claimed"}],
        "assignee": {"login": "dev2"},
    }
    fixed = dict(issue, assignee={"login": "dev1"})

    def fake_requests_get(url, headers=None, params=None, timeout=None):
        if url.endswith("/issues"):
            return FakeResp([issue])
        if url.endswith("/issues/4/comments"):
            return FakeResp([claim_comment("dev1")])
        if url.endswith("/issues/4"):
            return FakeResp(fixed)
        return FakeResp([])

    monkeypatch.setattr(claim.requests, "get", fake_requests_get)

    claim.main()

    assert any(u.endswith("/issues/4/assignees") and p == {"assignees": ["dev1"]} for u, p in calls)
    comment = [c[1]["body"] for c in calls if c[0].endswith("/issues/4/comments")][0]
    assert "Assignee fixed" in comment
    assert "@dev1" in comment


def test_reconcile_assignees_assigns_missing_assignee(monkeypatch, tmp_path):
    claim = load_claim(monkeypatch, tmp_path, {"ref": "refs/heads/main"})
    calls = capture_posts(claim)
    issue = {
        "number": 24,
        "title": "[BOUNTY $3000] repo#1 — x",
        "labels": [{"name": "bounty"}, {"name": "claimed"}],
        "assignee": None,
    }
    fixed = dict(issue, assignee={"login": "dev1"})

    def fake_requests_get(url, headers=None, params=None, timeout=None):
        if url.endswith("/issues"):
            return FakeResp([issue])
        if url.endswith("/issues/24/comments"):
            return FakeResp([claim_comment("dev1", "PR #26")])
        if url.endswith("/issues/24"):
            return FakeResp(fixed)
        return FakeResp([])

    monkeypatch.setattr(claim.requests, "get", fake_requests_get)

    claim.main()

    assert any(u.endswith("/issues/24/assignees") and p == {"assignees": ["dev1"]} for u, p in calls)
    assert not any(u.endswith("/issues/24/comments") for u, _ in calls)


def test_claim_accepts_leading_space(monkeypatch, tmp_path):
    claim = load_claim(monkeypatch, tmp_path, make_event(body=" /claim"))
    calls = capture_posts(claim)

    claim.main()

    assert any(u.endswith("/labels") and p == {"labels": ["claimed"]} for u, p in calls)


def test_bare_claim_comment_on_pr_uses_closes_ref(monkeypatch, tmp_path):
    event = {
        "issue": {
            "number": 25,
            "title": "Fix #20",
            "body": "Closes #20\n\n### Summary",
            "pull_request": {"url": "https://api.github.com/repos/owner/board/pulls/25"},
        },
        "comment": {"body": " /claim", "user": {"login": "dev2"}},
    }
    claim = load_claim(monkeypatch, tmp_path, event)
    calls = capture_posts(claim)
    issue = {
        "number": 20,
        "title": "[BOUNTY $925] repo#1 — x",
        "labels": [{"name": "bounty"}],
        "assignee": None,
    }
    monkeypatch.setattr(claim.requests, "get", lambda url, headers=None, params=None, timeout=None: FakeResp(issue))

    claim.main()

    assert any(u.endswith("/issues/20/assignees") and p == {"assignees": ["dev2"]} for u, p in calls)
    assert any(u.endswith("/issues/20/labels") and p == {"labels": ["claimed"]} for u, p in calls)


def test_reconcile_processes_pr_comment_claim(monkeypatch, tmp_path):
    claim = load_claim(monkeypatch, tmp_path, {"ref": "refs/heads/main"})
    calls = capture_posts(claim)
    prs = [{"number": 25, "body": "Closes #20", "user": {"login": "dev2"}}]
    comments = [{"body": " /claim", "user": {"login": "dev2"}}]
    issue = {"number": 20, "title": "[BOUNTY $925] repo#1 — x", "labels": [{"name": "bounty"}], "assignee": None}

    def fake_get(url, headers=None, params=None, timeout=None):
        if url.endswith("/pulls"):
            return FakeResp(prs)
        if url.endswith("/issues"):
            return FakeResp([])
        if url.endswith("/issues/25/comments"):
            return FakeResp(comments)
        return FakeResp(issue)

    monkeypatch.setattr(claim.requests, "get", fake_get)

    claim.main()

    assert any(u.endswith("/issues/20/labels") and p == {"labels": ["claimed"]} for u, p in calls)
    comment = [c[1]["body"] for c in calls if c[0].endswith("/issues/20/comments")][0]
    assert "@dev2" in comment
    assert "PR #25" in comment
