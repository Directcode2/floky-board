import importlib
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
import requests

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


@pytest.fixture(autouse=True)
def env(monkeypatch):
    monkeypatch.setenv("GITHUB_TOKEN", "test-token")
    monkeypatch.setenv("BOARD_REPO", "owner/board")
    monkeypatch.chdir(ROOT)
    yield


@pytest.fixture()
def bot(env):
    import bot as bot_module

    importlib.reload(bot_module)
    return bot_module


def test_parse_amount_variants(bot):
    assert bot.parse_amount("Fix bug [Bounty $3000]") == 3000
    assert bot.parse_amount("1,500 USD reward") == 1500
    assert bot.parse_amount("💎 500") == 500
    assert bot.parse_amount("200 €") == 200
    assert bot.parse_amount("no amount here") == 0


def test_parse_amount_k_suffix(bot):
    assert bot.parse_amount("[Bounty $5k] Multicore FP32") == 5000
    assert bot.parse_amount("$2.5k reward") == 2500


def test_is_fresh_skips_closed_and_old(bot):
    now = datetime.now(timezone.utc)
    assert bot.is_fresh({"state": "open", "created_at": now.isoformat()}) is True
    assert bot.is_fresh({"state": "open", "created_at": (now - timedelta(days=60)).isoformat()}) is False
    assert bot.is_fresh({"state": "closed", "created_at": now.isoformat()}) is False


def test_is_mirror_detects_board_links(bot):
    assert bot.is_mirror({"body": "Source URL https://github.com/owner/board/issues/22"}) is True
    assert bot.is_mirror({"body": "https://github.com/a/b/issues/1"}) is False
    assert bot.is_mirror({"title": "[BOUNTY $300] board#22 — rest", "body": "Link"}) is True
    assert bot.is_mirror({"title": "[BOUNTY $300] bounty-plaza#44 — rest", "body": "Link"}) is True
    mirror_repo = {"title": "[Bounty] x", "body": "y", "repository_url": "https://api.github.com/repos/foo/bounty-plaza"}
    real_repo = {"title": "[Bounty] x", "body": "y", "repository_url": "https://api.github.com/repos/t/r"}
    assert bot.is_mirror(mirror_repo) is True
    assert bot.is_mirror(real_repo) is False


def test_main_skips_stale_and_mirror_issues(bot, tmp_path, monkeypatch):
    monkeypatch.setattr(bot, "SEEN_FILE", tmp_path / "seen.json")
    monkeypatch.setattr(bot, "REPOS_FILE", tmp_path / "repos.json")
    bot.save(bot.SEEN_FILE, {})
    bot.save(bot.REPOS_FILE, {"a/b": "Python"})
    now = datetime.now(timezone.utc)
    issues = [
        {  # périmée (60 jours)
            "id": 1,
            "repository_url": "https://api.github.com/repos/a/b",
            "html_url": "https://github.com/a/b/issues/1",
            "title": "[Bounty $900] old",
            "body": "",
            "labels": [],
            "comments": 0,
            "state": "open",
            "created_at": (now - timedelta(days=60)).isoformat(),
            "number": 1,
        },
        {  # miroir de notre board
            "id": 2,
            "repository_url": "https://api.github.com/repos/a/b",
            "html_url": "https://github.com/a/b/issues/2",
            "title": "[Bounty $900] mirror",
            "body": "Source: https://github.com/owner/board/issues/22",
            "labels": [],
            "comments": 0,
            "state": "open",
            "created_at": now.isoformat(),
            "number": 2,
        },
    ]
    monkeypatch.setattr(bot, "search_bounties", lambda: issues)
    monkeypatch.setattr(bot, "ensure_labels", lambda: 0)
    monkeypatch.setattr(bot, "dedupe_board", lambda s: 0)
    monkeypatch.setattr(bot, "reopen_unsettled", lambda: 0)
    monkeypatch.setattr(bot, "sync_claimed", lambda s: 0)
    monkeypatch.setattr(bot, "sync_commissions", lambda s: 0)
    monkeypatch.setattr(bot, "notify_pending", lambda s: 0)
    created = []
    monkeypatch.setattr(bot, "create_board_issue", lambda i, a, lang, s: created.append(i["id"]) or 42)

    bot.main()

    assert created == []


def test_score_fresh_vs_old(bot):
    now = datetime.now(timezone.utc)
    fresh = bot.score(1000, 0, now.isoformat())
    old = bot.score(1000, 0, (now - timedelta(days=10)).isoformat())
    assert fresh == pytest.approx(2000, rel=0.05)
    assert old == 1000.0
    assert bot.score(1000, 3, (now - timedelta(days=10)).isoformat()) == 250.0


def test_main_skips_board_and_seen_and_publishes_new(bot, tmp_path, monkeypatch):
    seen = {
        "111": {
            "board": 1,
            "amount": 500,
            "lang": "Python",
            "score": 500,
            "url": "https://github.com/a/b/issues/1",
            "at": "x",
        }
    }
    monkeypatch.setattr(bot, "SEEN_FILE", tmp_path / "seen.json")
    monkeypatch.setattr(bot, "REPOS_FILE", tmp_path / "repos.json")
    bot.save(bot.SEEN_FILE, seen)
    bot.save(bot.REPOS_FILE, {"a/b": "Python"})

    issues = [
        {  # déjà vu
            "id": 111,
            "repository_url": "https://api.github.com/repos/a/b",
            "html_url": "https://github.com/a/b/issues/1",
            "title": "x",
            "body": "",
            "labels": [],
            "comments": 0,
            "created_at": "2026-12-16T00:00:00Z",
            "number": 1,
        },
        {  # issue du board : ne doit jamais être republiée
            "id": 222,
            "repository_url": "https://api.github.com/repos/owner/board",
            "html_url": "https://github.com/owner/board/issues/5",
            "title": "[BOUNTY $500] a/b#2",
            "body": "",
            "labels": [{"name": "bounty"}],
            "comments": 0,
            "created_at": "2026-12-16T00:00:00Z",
            "number": 5,
        },
        {  # nouvelle prime
            "id": 333,
            "repository_url": "https://api.github.com/repos/a/b",
            "html_url": "https://github.com/a/b/issues/3",
            "title": "Fix [Bounty $800]",
            "body": "",
            "labels": [],
            "comments": 0,
            "created_at": "2026-12-16T00:00:00Z",
            "number": 3,
        },
    ]
    monkeypatch.setattr(bot, "search_bounties", lambda: issues)
    monkeypatch.setattr(bot, "ensure_labels", lambda: 0)
    monkeypatch.setattr(bot, "dedupe_board", lambda s: 0)
    monkeypatch.setattr(bot, "reopen_unsettled", lambda: 0)
    monkeypatch.setattr(bot, "sync_claimed", lambda s: 0)
    monkeypatch.setattr(bot, "sync_commissions", lambda s: 0)
    monkeypatch.setattr(
        bot,
        "gh_get",
        lambda url, params=None: {"language": "Python", "stargazers_count": 0, "pushed_at": None},
    )
    created = []
    monkeypatch.setattr(
        bot, "create_board_issue", lambda i, a, lang, s: created.append((i["id"], a, lang, s)) or 42
    )
    posted = []
    monkeypatch.setattr(bot, "telegram_post", lambda i, a, lang, s, n: posted.append(n))

    bot.main()

    assert [c[0] for c in created] == [333]
    assert created[0][1] == 800
    assert posted == [42]
    saved = json.loads(bot.SEEN_FILE.read_text())
    assert "333" in saved and saved["333"]["board"] == 42


def test_dedupe_board_closes_duplicate_and_realigns_seen(bot, monkeypatch):
    seen = {
        "444": {
            "board": 35,
            "amount": 3000,
            "lang": "Python",
            "score": 6531.3,
            "url": "https://github.com/a/b/issues/44",
            "at": "x",
        }
    }
    board_issues = [
        {"number": 34, "title": "[BOUNTY $3000] a/b#44", "body": "**Lien :** https://github.com/a/b/issues/44"},
        {"number": 35, "title": "[BOUNTY $3000] a/b#44", "body": "**Lien :** https://github.com/a/b/issues/44"},
        {"number": 36, "title": "[BOUNTY $925] a/b#45", "body": "**Lien :** https://github.com/a/b/issues/45"},
    ]
    monkeypatch.setattr(bot, "gh_get", lambda url, params=None: board_issues)
    calls = []
    monkeypatch.setattr(bot, "gh_post", lambda url, payload: calls.append(("POST", url, payload)))
    monkeypatch.setattr(bot, "gh_patch", lambda url, payload: calls.append(("PATCH", url, payload)))

    assert bot.dedupe_board(seen) == 1
    assert seen["444"]["board"] == 35
    patched = [c for c in calls if c[0] == "PATCH"]
    assert patched == [("PATCH", f"{bot.API}/repos/{bot.BOARD_REPO}/issues/34", {"state": "closed"})]
    comment = [c[2]["body"] for c in calls if c[0] == "POST"][0]
    assert "Duplicate of #35" in comment


def test_reopen_unsettled_reopens_claimed_with_open_source(bot, monkeypatch):
    board_issues = [
        {"number": 4, "body": "**Lien :** https://github.com/a/b/issues/8", "labels": [{"name": "claimed"}]},
        {"number": 9, "body": "**Lien :** https://github.com/a/b/issues/9", "labels": [{"name": "claimed"}]},
        {
            "number": 10,
            "body": "**Lien :** https://github.com/a/b/issues/10",
            "labels": [{"name": "claimed"}, {"name": "solved"}],
        },
    ]

    def fake_gh_get(url, params=None):
        if url.endswith("/issues"):
            return board_issues
        if url.endswith("/repos/a/b/issues/8"):
            return {"state": "open"}
        if url.endswith("/repos/a/b/issues/9"):
            return {"state": "closed"}
        raise AssertionError(url)

    monkeypatch.setattr(bot, "gh_get", fake_gh_get)
    patched = []
    monkeypatch.setattr(bot, "gh_patch", lambda url, payload: patched.append((url, payload)))

    assert bot.reopen_unsettled() == 1
    assert patched == [(f"{bot.API}/repos/{bot.BOARD_REPO}/issues/4", {"state": "open"})]


def test_reopen_unsettled_tolere_un_refus_http(bot, monkeypatch):
    board_issues = [
        {"number": 4, "body": "**Lien :** https://github.com/a/b/issues/8", "labels": [{"name": "claimed"}]},
        {"number": 5, "body": "**Lien :** https://github.com/a/b/issues/9", "labels": [{"name": "claimed"}]},
    ]

    def fake_gh_get(url, params=None):
        if url.endswith("/issues"):
            return board_issues
        return {"state": "open"}

    def fake_gh_patch(url, payload):
        if url.endswith("/issues/4"):
            raise requests.HTTPError("403 Forbidden")

    monkeypatch.setattr(bot, "gh_get", fake_gh_get)
    monkeypatch.setattr(bot, "gh_patch", fake_gh_patch)

    assert bot.reopen_unsettled() == 1


def test_sync_claimed_marks_solved(bot, monkeypatch):
    seen = {
        "333": {
            "board": 42,
            "amount": 800,
            "lang": "Python",
            "score": 800,
            "url": "https://github.com/a/b/issues/3",
            "at": "x",
        }
    }
    calls = []

    def fake_gh_get(url, params=None):
        if url.endswith("/issues") and params and params.get("labels") == "claimed":
            return [
                {
                    "number": 42,
                    "body": "**Lien :** https://github.com/a/b/issues/3",
                    "labels": [{"name": "claimed"}],
                }
            ]
        if url.endswith("/issues") and params and params.get("state") == "open":
            return []
        if url.endswith("/repos/a/b/issues/3"):
            return {"state": "closed"}
        if url.endswith("/repos/a/b/issues/3/comments"):
            return [
                {
                    "body": "Bounty paid ✅ tx 0xabc123def456",
                    "html_url": "https://github.com/a/b/issues/3#issuecomment-1",
                }
            ]
        raise AssertionError(url)

    monkeypatch.setattr(bot, "gh_get", fake_gh_get)

    class Resp:
        ok = True

    def fake_post(url, headers=None, json=None, timeout=None):
        calls.append(("POST", url, json))
        return Resp()

    def fake_patch(url, headers=None, json=None, timeout=None):
        calls.append(("PATCH", url, json))
        return Resp()

    monkeypatch.setattr(bot.requests, "post", fake_post)
    monkeypatch.setattr(bot.requests, "patch", fake_patch)

    assert bot.sync_claimed(seen) == 1
    assert seen["333"]["solved"] is True
    assert seen["333"]["paid"] is True
    assert seen["333"]["commission"] == 80.0
    assert any(c[0] == "PATCH" and c[2] == {"state": "closed"} for c in calls)
    comment = [c[2]["body"] for c in calls if c[0] == "POST" and c[1].endswith("/comments")][0]
    assert "payment confirmed" in comment


def test_sync_claimed_flags_missing_payment_evidence(bot, monkeypatch):
    seen = {
        "333": {
            "board": 42,
            "amount": 800,
            "lang": "Python",
            "score": 800,
            "url": "https://github.com/a/b/issues/3",
            "at": "x",
        }
    }
    calls = []

    def fake_gh_get(url, params=None):
        if url.endswith("/issues") and params and params.get("labels") == "claimed":
            return [
                {
                    "number": 42,
                    "body": "**Lien :** https://github.com/a/b/issues/3",
                    "labels": [{"name": "claimed"}],
                }
            ]
        if url.endswith("/issues") and params and params.get("state") == "open":
            return []
        if url.endswith("/repos/a/b/issues/3"):
            return {"state": "closed"}
        if url.endswith("/repos/a/b/issues/3/comments"):
            return [{"body": "Thanks, closing.", "html_url": "https://github.com/a/b/issues/3#issuecomment-2"}]
        raise AssertionError(url)

    monkeypatch.setattr(bot, "gh_get", fake_gh_get)

    class Resp:
        ok = True

    def fake_post(url, headers=None, json=None, timeout=None):
        calls.append(("POST", url, json))
        return Resp()

    def fake_patch(url, headers=None, json=None, timeout=None):
        calls.append(("PATCH", url, json))
        return Resp()

    monkeypatch.setattr(bot.requests, "post", fake_post)
    monkeypatch.setattr(bot.requests, "patch", fake_patch)

    assert bot.sync_claimed(seen) == 1
    assert seen["333"]["paid"] is False
    comment = [c[2]["body"] for c in calls if c[0] == "POST" and c[1].endswith("/comments")][0]
    assert "no payment proof found" in comment


def test_sync_claimed_closes_unclaimed_board_issue(bot, monkeypatch):
    seen = {
        "333": {
            "board": 40,
            "amount": 750,
            "lang": "Python",
            "score": 750,
            "url": "https://github.com/a/b/issues/3",
            "at": "x",
        }
    }
    calls = []

    def fake_gh_get(url, params=None):
        if url.endswith("/issues") and params and params.get("labels") == "claimed":
            return []
        if url.endswith("/issues") and params and params.get("state") == "open":
            return [
                {
                    "number": 40,
                    "title": "[BOUNTY $750] a/b#3",
                    "body": "**Lien :** https://github.com/a/b/issues/3",
                    "labels": [{"name": "bounty"}, {"name": "open"}],
                }
            ]
        if url.endswith("/repos/a/b/issues/3"):
            return {"state": "closed"}
        if url.endswith("/repos/a/b/issues/3/comments"):
            return []
        raise AssertionError(url)

    monkeypatch.setattr(bot, "gh_get", fake_gh_get)

    class Resp:
        ok = True

    def fake_post(url, headers=None, json=None, timeout=None):
        calls.append(("POST", url, json))
        return Resp()

    def fake_patch(url, headers=None, json=None, timeout=None):
        calls.append(("PATCH", url, json))
        return Resp()

    monkeypatch.setattr(bot.requests, "post", fake_post)
    monkeypatch.setattr(bot.requests, "patch", fake_patch)

    assert bot.sync_claimed(seen) == 1
    assert seen["333"]["solved"] is True
    assert "commission" not in seen["333"]
    comment = [c[2]["body"] for c in calls if c[0] == "POST" and c[1].endswith("/comments")][0]
    assert "No claim" in comment
    assert any(c[0] == "PATCH" and c[2] == {"state": "closed"} for c in calls)


def test_notify_pending_posts_unannounced_once(bot, monkeypatch):
    monkeypatch.setattr(bot, "TELEGRAM_TOKEN", "123:abc")
    monkeypatch.setattr(bot, "TELEGRAM_CHAT_ID", "42")
    seen = {
        "1": {
            "board": 1,
            "amount": 500,
            "lang": "Python",
            "score": 500,
            "url": "https://github.com/a/b/issues/1",
            "notified": True,
        },
        "2": {
            "board": 2,
            "amount": 800,
            "lang": "Python",
            "score": 800,
            "url": "https://github.com/a/b/issues/2",
        },
    }
    monkeypatch.setattr(
        bot,
        "gh_get",
        lambda url, params=None: {
            "title": "Fix [Bounty $800]",
            "html_url": url.replace("https://api.github.com/repos/", "https://github.com/"),
        },
    )
    posted = []
    monkeypatch.setattr(bot, "telegram_post", lambda i, a, lang, s, n: posted.append((n, a)) or True)
    monkeypatch.setattr(bot.time, "sleep", lambda s: None)

    assert bot.notify_pending(seen) == 1
    assert posted == [(2, 800.0)]
    assert seen["2"]["notified"] is True
    assert bot.notify_pending(seen) == 0


def test_notify_pending_noop_without_webhook(bot, monkeypatch):
    monkeypatch.setattr(bot, "TELEGRAM_TOKEN", "")
    monkeypatch.setattr(bot, "TELEGRAM_CHAT_ID", "")
    seen = {"2": {"board": 2, "amount": 800, "lang": "Python", "score": 800, "url": "https://github.com/a/b/issues/2"}}
    assert bot.notify_pending(seen) == 0
    assert "notified" not in seen["2"]


def _usdt_transfer_data(to_address, amount):
    to_word = to_address.lower().replace("0x", "").rjust(64, "0")
    value_word = hex(int(round(amount * 1e18)))[2:].rjust(64, "0")
    return "0xa9059cbb" + to_word + value_word


def test_verify_usdt_payment_ok(bot, monkeypatch):
    addr = "0x9e4b905E81B088C379b08596543B7f9c688f50a0"
    data = _usdt_transfer_data(addr, 300)

    def fake_rpc(method, params):
        if method == "eth_getTransactionByHash":
            return {"to": bot.USDT_BEP20, "input": data}
        if method == "eth_getTransactionReceipt":
            return {"status": "0x1"}
        raise AssertionError(method)

    monkeypatch.setattr(bot, "bsc_rpc", fake_rpc)
    tx = "0x" + "ab" * 32
    assert bot.verify_usdt_payment(tx, addr, 300) is True
    assert bot.verify_usdt_payment(tx, addr, 301) is False
    assert bot.verify_usdt_payment(tx, "0x" + "00" * 20, 300) is False


def test_sync_commissions_verifies_onchain_tx(bot, monkeypatch):
    addr = "0x9e4b905E81B088C379b08596543B7f9c688f50a0"
    monkeypatch.setattr(bot, "PAYMENT_LINK", addr)
    tx = "0x" + "cd" * 32
    comments = [
        {"body": "✅ **@dev1** claimed this bounty (PR #16).", "created_at": "2026-12-16T00:00:00Z"},
        {"body": f"commission envoyée tx {tx}", "created_at": "2026-12-16T01:00:00Z"},
    ]
    monkeypatch.setattr(bot, "gh_get", lambda url, params=None: comments)
    posted = []
    monkeypatch.setattr(bot, "gh_post", lambda url, payload: posted.append(payload))
    monkeypatch.setattr(bot, "verify_usdt_payment", lambda txh, to, amount: True)
    seen = {"1": {"board": 42, "amount": 3000}}

    assert bot.sync_commissions(seen) == 1
    entry = seen["1"]
    assert entry["commission_status"] == "verified"
    assert entry["commission"] == 300.0
    assert entry["commission_dev"] == "dev1"
    assert any("verified on-chain" in p["body"] for p in posted)
    assert bot.sync_commissions(seen) == 0


def test_sync_commissions_reminds_after_24h(bot, monkeypatch):
    addr = "0x9e4b905E81B088C379b08596543B7f9c688f50a0"
    monkeypatch.setattr(bot, "PAYMENT_LINK", addr)
    old = (datetime.now(timezone.utc) - timedelta(hours=30)).isoformat()
    comments = [{"body": "✅ **@dev1** claimed this bounty (PR #16).", "created_at": old}]
    monkeypatch.setattr(bot, "gh_get", lambda url, params=None: comments)
    posted = []
    monkeypatch.setattr(bot, "gh_post", lambda url, payload: posted.append(payload))
    seen = {"1": {"board": 42, "amount": 3000}}

    assert bot.sync_commissions(seen) == 1
    assert seen["1"]["commission_status"] == "due"
    assert "@dev1 reminder" in posted[0]["body"]
    assert "Binance Pay" in posted[0]["body"]
    assert "788371583" in posted[0]["body"]
    assert bot.sync_commissions(seen) == 0


def test_sync_commissions_no_reminder_before_24h(bot, monkeypatch):
    monkeypatch.setattr(bot, "PAYMENT_LINK", "0xabc")
    recent = datetime.now(timezone.utc).isoformat()
    comments = [{"body": "✅ **@dev1** claimed this bounty (PR #16).", "created_at": recent}]
    monkeypatch.setattr(bot, "gh_get", lambda url, params=None: comments)
    posted = []
    monkeypatch.setattr(bot, "gh_post", lambda url, payload: posted.append(payload))
    seen = {"1": {"board": 42, "amount": 3000}}

    assert bot.sync_commissions(seen) == 0
    assert seen["1"]["commission_status"] == "due"
    assert posted == []


def test_trust_factor_prefers_active_popular_repo(bot):
    recent = datetime.now(timezone.utc).isoformat()
    old = (datetime.now(timezone.utc) - timedelta(days=400)).isoformat()
    assert bot.trust_factor({"stars": 500, "pushed_at": recent}) == 1.2
    assert bot.trust_factor({"stars": 0, "pushed_at": old}) == 0.8
    assert bot.trust_factor({"stars": 0, "pushed_at": None}) == 1.0


def _issue():
    return {"title": "[Bounty $800] Fix", "html_url": "https://github.com/a/b/issues/1"}


def test_telegram_post_checks_http_status(bot, monkeypatch):
    monkeypatch.setattr(bot, "TELEGRAM_TOKEN", "123:abc")
    monkeypatch.setattr(bot, "TELEGRAM_CHAT_ID", "42")
    monkeypatch.setattr(bot.time, "sleep", lambda s: None)

    class Resp:
        def __init__(self, code):
            self.code = code

        def raise_for_status(self):
            if self.code >= 400:
                raise bot.requests.HTTPError(f"{self.code} from Telegram")

    monkeypatch.setattr(bot.requests, "post", lambda *a, **k: Resp(401))
    with pytest.raises(bot.requests.HTTPError):
        bot.telegram_post(_issue(), 800, "Python", 800, 7)

    monkeypatch.setattr(bot.requests, "post", lambda *a, **k: Resp(200))
    assert bot.telegram_post(_issue(), 800, "Python", 800, 7) is True


def test_notify_pending_keeps_entry_when_telegram_rejects(bot, monkeypatch):
    monkeypatch.setattr(bot, "TELEGRAM_TOKEN", "123:abc")
    monkeypatch.setattr(bot, "TELEGRAM_CHAT_ID", "42")
    monkeypatch.setattr(bot, "gh_get", lambda url, params=None: {"title": "[Bounty $800] Fix", "html_url": url})
    monkeypatch.setattr(bot.time, "sleep", lambda s: None)

    def boom(*a, **k):
        raise bot.requests.HTTPError("401 Unauthorized")

    monkeypatch.setattr(bot, "telegram_post", boom)
    seen = {"2": {"board": 2, "amount": 800, "lang": "Python", "score": 800, "url": "https://github.com/a/b/issues/2"}}
    assert bot.notify_pending(seen) == 0
    assert not seen["2"].get("notified")
    assert bot.notify_pending(seen) == 0
