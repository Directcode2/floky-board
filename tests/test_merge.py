import importlib
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def load_merge(monkeypatch):
    monkeypatch.setenv("GITHUB_TOKEN", "test-token")
    monkeypatch.setenv("BOARD_REPO", "owner/board")
    import merge

    importlib.reload(merge)
    return merge


class Resp:
    status_code = 200

    def json(self):
        return {"data": {"mergePullRequest": {"pullRequest": {"merged": True}}}}


def test_merge_merges_claimant_green_pr(monkeypatch, tmp_path):
    merge = load_merge(monkeypatch)
    monkeypatch.setattr(merge, "SEEN_FILE", tmp_path / "none.json")
    pr = {
        "number": 16,
        "node_id": "PR_16",
        "draft": False,
        "user": {"login": "dev1"},
        "body": "Closes #4 /claim #4",
        "head": {"sha": "abc"},
    }
    issue = {"number": 4, "state": "open", "labels": [{"name": "claimed"}], "assignee": None}
    comments = [{"body": "✅ **@dev1** claimed this bounty (PR #16)."}]
    runs = {
        "workflow_runs": [
            {"name": "tests", "head_sha": "abc", "conclusion": "success", "created_at": "2026-12-16T00:00:00Z"}
        ]
    }

    def fake_get(url, params=None):
        if url.endswith("/pulls"):
            return [pr]
        if url.endswith("/pulls/16"):
            return {"mergeable_state": "clean"}
        if url.endswith("/issues/4"):
            return issue
        if url.endswith("/issues/4/comments"):
            return comments
        if url.endswith("/actions/runs"):
            return runs
        raise AssertionError(url)

    monkeypatch.setattr(merge, "gh_get", fake_get)
    posts, patches = [], []
    monkeypatch.setattr(merge.gh, "post_json", lambda url, headers, payload: posts.append((url, payload)) or Resp())
    monkeypatch.setattr(merge.gh, "patch_json", lambda url, headers, payload: patches.append((url, payload)) or Resp())

    assert merge.main() == [16]
    assert posts[0][0].endswith("/graphql")
    assert posts[0][1]["variables"] == {"id": "PR_16"}
    assert patches[0][0].endswith("/issues/4")
    assert patches[0][1]["state"] == "closed"
    assert any("merged" in p["body"] for _, p in posts[1:])


def test_merge_skips_non_claimant(monkeypatch):
    merge = load_merge(monkeypatch)
    pr = {"number": 32, "draft": False, "user": {"login": "dev2"}, "body": "Fixes #4", "head": {"sha": "abc"}}
    issue = {"number": 4, "state": "open", "labels": [{"name": "claimed"}], "assignee": None}
    comments = [{"body": "✅ **@dev1** claimed this bounty (PR #16)."}]

    def fake_get(url, params=None):
        if url.endswith("/pulls"):
            return [pr]
        if url.endswith("/pulls/32"):
            return {"mergeable_state": "clean"}
        if url.endswith("/issues/4"):
            return issue
        if url.endswith("/issues/4/comments"):
            return comments
        if url.endswith("/actions/runs"):
            return {"workflow_runs": []}
        raise AssertionError(url)

    monkeypatch.setattr(merge, "gh_get", fake_get)
    monkeypatch.setattr(merge.gh, "post_json", lambda *a, **k: (_ for _ in ()).throw(AssertionError("merge")))
    assert merge.main() == []


def test_merge_skips_red_or_draft(monkeypatch):
    merge = load_merge(monkeypatch)
    pr = {"number": 16, "draft": False, "user": {"login": "dev1"}, "body": "Closes #4", "head": {"sha": "abc"}}
    issue = {"number": 4, "state": "open", "labels": [{"name": "claimed"}], "assignee": None}
    comments = [{"body": "✅ **@dev1** claimed this bounty (PR #16)."}]
    runs = {"workflow_runs": [{"name": "tests", "head_sha": "abc", "conclusion": "failure"}]}

    def fake_get(url, params=None):
        if url.endswith("/pulls"):
            return [pr]
        if url.endswith("/pulls/16"):
            return {"mergeable_state": "clean"}
        if url.endswith("/issues/4"):
            return issue
        if url.endswith("/issues/4/comments"):
            return comments
        if url.endswith("/actions/runs"):
            return runs
        raise AssertionError(url)

    monkeypatch.setattr(merge, "gh_get", fake_get)
    monkeypatch.setattr(merge.gh, "post_json", lambda *a, **k: (_ for _ in ()).throw(AssertionError("merge")))
    assert merge.main() == []


def test_merge_waits_for_commission_and_reminds_once(monkeypatch, tmp_path):
    import json

    merge = load_merge(monkeypatch)
    seen = tmp_path / "seen.json"
    entry = {"board": 4, "commission": 300, "commission_dev": "dev1", "commission_status": "due"}
    seen.write_text(json.dumps({"1": entry}))
    monkeypatch.setattr(merge, "SEEN_FILE", seen)
    monkeypatch.setattr(merge, "PAYMENT_LINK", "0xabc")
    pr = {
        "number": 16,
        "node_id": "PR_16",
        "draft": False,
        "user": {"login": "dev1"},
        "body": "/claim #4",
        "head": {"sha": "abc"},
    }
    issue = {"number": 4, "state": "open", "labels": [{"name": "claimed"}], "assignee": None}
    comments = [{"body": "✅ **@dev1** claimed this bounty (PR #16)."}]
    runs = {"workflow_runs": [{"name": "tests", "head_sha": "abc", "conclusion": "success", "created_at": "x"}]}

    def fake_get(url, params=None):
        if url.endswith("/pulls"):
            return [pr]
        if url.endswith("/pulls/16"):
            return {"mergeable_state": "clean"}
        if url.endswith("/issues/4"):
            return issue
        if url.endswith("/issues/4/comments"):
            return comments
        if url.endswith("/actions/runs"):
            return runs
        raise AssertionError(url)

    monkeypatch.setattr(merge, "gh_get", fake_get)
    posts = []
    monkeypatch.setattr(merge.gh, "post_json", lambda url, headers, payload: posts.append((url, payload)) or Resp())

    assert merge.main() == []
    assert len(posts) == 1 and "Broker fee" in posts[0][1]["body"]
    assert "0xabc" in posts[0][1]["body"]
    assert "Binance Pay" in posts[0][1]["body"]
    assert "788371583" in posts[0][1]["body"]

    comments.append({"body": posts[0][1]["body"]})
    assert merge.main() == []
    assert len(posts) == 1  # pas de second rappel


def test_merge_merges_when_commission_declared(monkeypatch, tmp_path):
    import json

    merge = load_merge(monkeypatch)
    seen = tmp_path / "seen.json"
    seen.write_text(json.dumps({"1": {"board": 4, "commission": 300, "commission_status": "declared"}}))
    monkeypatch.setattr(merge, "SEEN_FILE", seen)
    pr = {
        "number": 16,
        "node_id": "PR_16",
        "draft": False,
        "user": {"login": "dev1"},
        "body": "/claim #4",
        "head": {"sha": "abc"},
    }
    issue = {"number": 4, "state": "open", "labels": [{"name": "claimed"}], "assignee": None}
    comments = [{"body": "✅ **@dev1** claimed this bounty (PR #16)."}]
    runs = {"workflow_runs": [{"name": "tests", "head_sha": "abc", "conclusion": "success", "created_at": "x"}]}

    def fake_get(url, params=None):
        if url.endswith("/pulls"):
            return [pr]
        if url.endswith("/pulls/16"):
            return {"mergeable_state": "clean"}
        if url.endswith("/issues/4"):
            return issue
        if url.endswith("/issues/4/comments"):
            return comments
        if url.endswith("/actions/runs"):
            return runs
        raise AssertionError(url)

    monkeypatch.setattr(merge, "gh_get", fake_get)
    posts = []
    monkeypatch.setattr(merge.gh, "post_json", lambda url, headers, payload: posts.append((url, payload)) or Resp())
    monkeypatch.setattr(merge.gh, "patch_json", lambda url, headers, payload: Resp())

    assert merge.main() == [16]
    assert posts[0][0].endswith("/graphql")
