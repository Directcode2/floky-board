#!/usr/bin/env python3
# bounty-broker/bot.py — Python 3.11, GitHub Actions, coût 0
"""Scanne les bounties, score, publie sur le board + Telegram, synchronise les primes réglées."""

import json
import os
import re
import time
from datetime import datetime, timezone
from pathlib import Path

import requests

import gh

API = "https://api.github.com"
TOKEN = os.environ["GITHUB_TOKEN"]
BOARD_REPO = os.environ["BOARD_REPO"]
TELEGRAM_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "")
TELEGRAM_CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID", "")
PAYMENT_LINK = os.environ.get("PAYMENT_LINK", "")
USDT_BEP20 = "0x55d398326f99059fF775485246999027B3197955"
BSC_RPC = "https://bsc-dataseed.binance.org/"
HEADERS = {
    "Authorization": f"Bearer {TOKEN}",
    "Accept": "application/vnd.github+json",
    "X-GitHub-Api-Version": "2022-11-28",
}

CFG = json.loads(Path("config.json").read_text())
BINANCE_PAY_ID = CFG.get("binance_pay_id", "")
MIRROR_REPOS = {name.lower() for name in CFG.get("mirror_repos", ["bounty-plaza", "bounty-board"])}
STATE_DIR = Path("state")
SEEN_FILE = STATE_DIR / "seen.json"
REPOS_FILE = STATE_DIR / "repos.json"

AMOUNT_PATTERNS = [
    (re.compile(r"(?:US)?\$\s?([\d,]+(?:\.\d+)?)\s?k\b", re.I), 1000),
    (re.compile(r"(?:US)?\$\s?([\d,]+(?:\.\d+)?)"), 1),
    (re.compile(r"([\d,]+(?:\.\d+)?)\s?(?:USD|USDT)"), 1),
    (re.compile(r"💎\s*([\d,]+)"), 1),
    (re.compile(r"([\d,]+)\s?€"), 1),
]
MAX_AGE_DAYS = int(CFG.get("max_age_days", 45))

PAYMENT_RX = re.compile(
    r"(paid|payment|payout|reward(ed)?|sent|transfer(red)?|\btx\b|transaction|0x[a-fA-F0-9]{8,}|✅|💰)",
    re.I,
)
TX_RX = re.compile(r"0x[a-fA-F0-9]{64}")
CLAIMED_RX = re.compile(r"✅\s*\*\*@([\w-]+)\*\*\s+(?:a réclamé cette prime|claimed this bounty)")
REMIND_AFTER_HOURS = 6
REMIND_EVERY_HOURS = 48


def payment_evidence(comments):
    """Retourne le lien du commentaire qui atteste le paiement, sinon None."""
    for item in comments or []:
        if PAYMENT_RX.search(item.get("body") or ""):
            return item.get("html_url") or "commentaire"
    return None


def load(path, default):
    return json.loads(path.read_text()) if path.exists() else default


def save(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False))


def parse_amount(text):
    best = 0.0
    for rx, mult in AMOUNT_PATTERNS:
        for match in rx.finditer(text or ""):
            try:
                best = max(best, float(match.group(1).replace(",", "")) * mult)
            except ValueError:
                pass
    return best


def is_fresh(issue, now=None):
    """Prime encore ouverte et récente : évite les miroirs périmés (issue source déjà fermée)."""
    if issue.get("state", "open") != "open":
        return False
    try:
        created = datetime.fromisoformat(issue["created_at"].replace("Z", "+00:00"))
    except (KeyError, ValueError):
        return True
    now = now or datetime.now(timezone.utc)
    return (now - created).days <= MAX_AGE_DAYS


def is_mirror(issue):
    """Issue qui pointe vers notre propre board (boucle de miroirs bounty-plaza → board)."""
    text = f"{issue.get('title') or ''}\n{issue.get('body') or ''}".lower()
    board_name = BOARD_REPO.lower()
    repo = (issue.get("repository_url") or "").split("/repos/")[-1].lower()
    repo_name = repo.split("/")[-1]
    return (
        board_name in text
        or f"{board_name.split('/')[-1]}#" in text
        or "bounty-plaza" in text
        or repo_name in MIRROR_REPOS
    )


def gh_get(url, params=None):
    return gh.get_json(url, HEADERS, params=params)


def gh_post(url, payload):
    return gh.post_json(url, HEADERS, payload)


def gh_patch(url, payload):
    return gh.patch_json(url, HEADERS, payload)


def search_bounties():
    issues = []
    for query in CFG["queries"]:
        data = gh_get(f"{API}/search/issues", {"q": query, "sort": "created", "order": "desc", "per_page": 100})
        issues.extend(data.get("items", []))
        time.sleep(2)  # limite search : 30 requêtes/min
    return issues


def repo_info(full_name, cache):
    """Langage + méta (étoiles, dernière activité) du dépôt, mis en cache dans repos.json."""
    cached = cache.get(full_name)
    if isinstance(cached, dict):
        return cached
    lang = cached if isinstance(cached, str) else None
    info = {"lang": lang or "unknown", "stars": 0, "pushed_at": None}
    try:
        data = gh_get(f"{API}/repos/{full_name}")
        info = {
            "lang": lang or data.get("language") or "unknown",
            "stars": int(data.get("stargazers_count") or 0),
            "pushed_at": data.get("pushed_at"),
        }
    except requests.HTTPError:
        pass
    cache[full_name] = info
    return info


def trust_factor(info):
    """Multiplicateur de fiabilité : dépôt populaire et actif = mieux, dépôt abandonné = moins."""
    factor = 1.0
    if int(info.get("stars") or 0) >= 100:
        factor += 0.1
    pushed = _parse_dt(info.get("pushed_at"))
    if pushed:
        age_days = (datetime.now(timezone.utc) - pushed).days
        if age_days <= 30:
            factor += 0.1
        elif age_days > 180:
            factor -= 0.2
    return round(max(0.5, min(1.3, factor)), 2)


def score(amount, comments, created_at):
    created = datetime.fromisoformat(created_at.replace("Z", "+00:00"))
    age_hours = max(1.0, (datetime.now(timezone.utc) - created).total_seconds() / 3600)
    freshness = 1.0 + max(0.0, (48 - age_hours) / 48)
    return round(amount / (1 + comments) * freshness, 1)


def create_board_issue(issue, amount, language, sc):
    full_name = issue["repository_url"].split("/repos/")[-1]
    title = f"[BOUNTY ${amount:g}] {full_name}#{issue['number']} — {issue['title'][:80]}"
    body = (
        f"Bounty: ${amount:g}\n"
        f"Language: {language}\n"
        f"Score: {sc}\n"
        f"Link: {issue['html_url']}\n\n"
        f"---\n"
        f"Comment `/claim` on this issue to claim it.\n"
        f"Broker fee: {int(CFG['commission_rate'] * 100)}%."
    )
    response = gh_post(
        f"{API}/repos/{BOARD_REPO}/issues",
        {"title": title, "body": body, "labels": ["bounty", f"lang:{language.lower()}", "open"]},
    )
    return response.json()["number"]


def telegram_post(issue, amount, language, sc, board_number):
    """Poste l'annonce ; True si Telegram l'a acceptée (HTTP 2xx), False si non configuré."""
    if not (TELEGRAM_TOKEN and TELEGRAM_CHAT_ID):
        return False
    text = (
        f"${amount:g} {language} · score {sc}\n"
        f"{issue['title'][:100]}\n"
        f"{issue['html_url']}\n"
        f"Claim: {CFG['board_url']}/issues/{board_number}"
    )
    url = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendMessage"
    payload = {"chat_id": TELEGRAM_CHAT_ID, "text": text, "disable_web_page_preview": True}
    for attempt in range(3):
        try:
            response = requests.post(url, json=payload, timeout=30)
            response.raise_for_status()
            return True
        except requests.RequestException:
            if attempt == 2:
                raise
            time.sleep(2 * (attempt + 1))
    return False


def notify_pending(seen):
    """Poste sur Telegram les primes déjà publiées sur le board mais pas encore annoncées."""
    if not (TELEGRAM_TOKEN and TELEGRAM_CHAT_ID):
        return 0
    posted = 0
    for entry in seen.values():
        if entry.get("notified") or entry.get("solved") or not entry.get("board"):
            continue
        url = entry.get("url") or ""
        try:
            issue = gh_get(url.replace("https://github.com/", f"{API}/repos/"))
        except requests.HTTPError:
            continue
        try:
            ok = telegram_post(
                issue,
                float(entry.get("amount", 0.0)),
                entry.get("lang", "unknown"),
                entry.get("score", 0),
                entry["board"],
            )
        except requests.RequestException as exc:
            print(f"telegram: annonce #{entry['board']} non partie — {exc}")
            continue
        if not ok:
            continue
        entry["notified"] = True
        posted += 1
        time.sleep(1)
    return posted


def ensure_labels():
    """Répare les labels manquants sur les issues du board (ex. création via token restreint)."""
    issues = gh_get(f"{API}/repos/{BOARD_REPO}/issues", {"state": "open", "per_page": 100})
    fixed = 0
    for issue in issues:
        if issue.get("pull_request"):
            continue
        title = issue.get("title") or ""
        if not title.startswith("[BOUNTY"):
            continue
        names = {label["name"] for label in issue.get("labels", [])}
        wanted = []
        if "bounty" not in names:
            wanted.append("bounty")
        if "open" not in names:
            wanted.append("open")
        match = re.search(r"(?:Langage|Language)\s*:\s*\**\s*([A-Za-z+#]+)", issue.get("body") or "")
        if match:
            lang_label = f"lang:{match.group(1).lower()}"
            if lang_label not in names:
                wanted.append(lang_label)
        if wanted:
            response = gh_post(
                f"{API}/repos/{BOARD_REPO}/issues/{issue['number']}/labels",
                {"labels": wanted},
            )
            if response.ok:
                fixed += 1
    return fixed


def sync_claimed(seen):
    """Ferme les issues du board dont l'issue d'origine est fermée (prime réglée)."""
    board_issues = gh_get(f"{API}/repos/{BOARD_REPO}/issues", {"labels": "claimed", "state": "all", "per_page": 100})
    known = {issue["number"] for issue in board_issues}
    for issue in gh_get(f"{API}/repos/{BOARD_REPO}/issues", {"state": "open", "per_page": 100}):
        if issue["number"] in known or issue.get("pull_request"):
            continue
        if (issue.get("title") or "").startswith("[BOUNTY"):
            board_issues.append(issue)
    rate = float(CFG.get("commission_rate", 0.10))
    solved = 0
    for board_issue in board_issues:
        labels = {label["name"] for label in board_issue.get("labels", [])}
        if "solved" in labels:
            continue
        match = re.search(r"https://github\.com/[^\s]+/issues/\d+", board_issue.get("body") or "")
        if not match:
            continue
        try:
            original = gh_get(match.group(0).replace("https://github.com/", f"{API}/repos/"))
        except requests.HTTPError:
            continue
        if original.get("state") != "closed":
            continue
        path = match.group(0).split("github.com/", 1)[-1].split("/")
        repo = "/".join(path[:2])
        number = path[-1]
        try:
            comments = gh_get(f"{API}/repos/{repo}/issues/{number}/comments", {"per_page": 100})
        except requests.HTTPError:
            comments = []
        evidence = payment_evidence(comments)
        claimed = "claimed" in labels
        amount = 0.0
        for entry in seen.values():
            if entry.get("board") == board_issue["number"]:
                amount = float(entry.get("amount", 0.0))
                entry["solved"] = True
                entry["paid"] = bool(evidence)
                entry["paid_evidence"] = evidence
                if claimed:
                    entry["commission"] = round(amount * rate, 2)
                entry["solved_at"] = datetime.now(timezone.utc).isoformat()
                break
        commission = round(amount * rate, 2)
        if not claimed:
            body = "Source issue closed, bounty paid. No claim on this issue."
        elif evidence:
            body = f"Bounty paid, payment confirmed ({evidence}). Broker fee due: ${commission:g}."
        else:
            body = (
                f"Source issue closed, no payment proof found. "
                f"Broker fee due: ${commission:g} (to confirm)."
            )
        gh_post(
            f"{API}/repos/{BOARD_REPO}/issues/{board_issue['number']}/comments",
            {"body": body},
        )
        gh_post(
            f"{API}/repos/{BOARD_REPO}/issues/{board_issue['number']}/labels",
            {"labels": ["solved"]},
        )
        gh_patch(
            f"{API}/repos/{BOARD_REPO}/issues/{board_issue['number']}",
            {"state": "closed"},
        )
        solved += 1
    return solved


def dedupe_board(seen):
    """Ferme les doublons d'issues du board (même prime source) et réaligne seen.json."""
    issues = gh_get(f"{API}/repos/{BOARD_REPO}/issues", {"state": "open", "per_page": 100})
    by_url = {}
    for issue in issues:
        if issue.get("pull_request") or not (issue.get("title") or "").startswith("[BOUNTY"):
            continue
        match = re.search(r"https://github\.com/[^\s]+/issues/\d+", issue.get("body") or "")
        if match:
            by_url.setdefault(match.group(0), []).append(issue)
    closed = 0
    for url, group in by_url.items():
        if len(group) < 2:
            continue
        known = {entry.get("board") for entry in seen.values() if entry.get("url") == url}
        group.sort(key=lambda item: (item["number"] not in known, item["number"]))
        canonical = group[0]["number"]
        for duplicate in group[1:]:
            gh_post(
                f"{API}/repos/{BOARD_REPO}/issues/{duplicate['number']}/comments",
                {"body": f"Duplicate of #{canonical}, closed automatically."},
            )
            gh_patch(f"{API}/repos/{BOARD_REPO}/issues/{duplicate['number']}", {"state": "closed"})
            closed += 1
        for entry in seen.values():
            if entry.get("url") == url and entry.get(
                "board"
            ) != canonical:
                entry["board"] = canonical
    return closed


def reopen_unsettled():
    """Rouvre les issues claimed fermées par un merge de PR alors que la prime source est ouverte."""
    board_issues = gh_get(f"{API}/repos/{BOARD_REPO}/issues", {"labels": "claimed", "state": "closed", "per_page": 100})
    reopened = 0
    for board_issue in board_issues:
        if "solved" in {label["name"] for label in board_issue.get("labels", [])}:
            continue
        match = re.search(r"https://github\.com/[^\s]+/issues/\d+", board_issue.get("body") or "")
        if not match:
            continue
        try:
            original = gh_get(match.group(0).replace("https://github.com/", f"{API}/repos/"))
        except requests.HTTPError:
            continue
        if original.get("state") == "closed":
            continue
        try:
            gh_patch(f"{API}/repos/{BOARD_REPO}/issues/{board_issue['number']}", {"state": "open"})
        except requests.HTTPError as exc:
            print(f"reopen: #{board_issue['number']} non rouverte — {exc}")
            continue
        reopened += 1
    return reopened


def bsc_rpc(method, params):
    """Appel JSON-RPC BSC en lecture seule (sans clé)."""
    response = requests.post(
        BSC_RPC,
        json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params},
        timeout=30,
    )
    response.raise_for_status()
    return response.json().get("result")


def verify_usdt_payment(tx_hash, to_address, amount):
    """Vrai si la tx est un transfert USDT BEP20 réussi du montant exact vers `to_address`."""
    if not to_address:
        return False
    tx = bsc_rpc("eth_getTransactionByHash", [tx_hash])
    if not tx or (tx.get("to") or "").lower() != USDT_BEP20.lower():
        return False
    data = (tx.get("input") or "").lower()
    if not data.startswith("0xa9059cbb") or len(data) < 138:
        return False
    recipient = "0x" + data[34:74]
    if recipient.lower() != to_address.lower():
        return False
    if int(data[74:138], 16) != int(round(amount * 1e18)):
        return False
    receipt = bsc_rpc("eth_getTransactionReceipt", [tx_hash])
    return bool(receipt and receipt.get("status") == "0x1")


def _parse_dt(value):
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def sync_commissions(seen):
    """Suit la commission courtier : due → déclarée (tx) → vérifiée on-chain ; relance à J+1."""
    rate = float(CFG.get("commission_rate", 0.10))
    now = datetime.now(timezone.utc)
    changed = 0
    for entry in seen.values():
        board = entry.get("board")
        if not board or entry.get("commission_status") == "verified":
            continue
        amount = float(entry.get("amount", 0.0))
        commission = round(amount * rate, 2)
        if commission <= 0:
            continue
        try:
            comments = gh_get(f"{API}/repos/{BOARD_REPO}/issues/{board}/comments", {"per_page": 100})
        except requests.HTTPError:
            comments = []
        
        tx_hash = None
        for c in comments:
            match = TX_RX.search(c.get("body") or "")
            if match:
                tx_hash = match.group(0)
                break
        
        status = entry.get("commission_status", "due")
        if tx_hash and status == "due":
            entry["tx_hash"] = tx_hash
            status = "declared"
            entry["commission_status"] = status
            changed += 1
        
        if status == "declared" and entry.get("tx_hash"):
            if verify_usdt_payment(entry["tx_hash"], PAYMENT_LINK or USDT_BEP20, commission):
                entry["commission_status"] = "verified"
                changed += 1
                gh_post(
                    f"{API}/repos/{BOARD_REPO}/issues/{board}/comments",
                    {"body": "✅ USDT payment for broker commission verified on-chain."},
                )
                gh_post(
                    f"{API}/repos/{BOARD_REPO}/issues/{board}/labels",
                    {"labels": ["paid"]},
                )
    return changed


def main():
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    seen = load(SEEN_FILE, {})
    repos_cache = load(REPOS_FILE, {})

    issues = search_bounties()
    for issue in issues:
        if not is_fresh(issue) or is_mirror(issue):
            continue
        url = issue["html_url"]
        if url in seen:
            continue
        amount = parse_amount(f"{issue.get('title', '')} {issue.get('body', '')}")
        if amount <= 0:
            continue
        repo_full = issue["repository_url"].split("/repos/")[-1]
        info = repo_info(repo_full, repos_cache)
        lang = info["lang"]
        comments_count = int(issue.get("comments", 0))
        sc = score(amount, comments_count, issue["created_at"])
        
        try:
            board_number = create_board_issue(issue, amount, lang, sc)
        except requests.HTTPError as exc:
            print(f"Error creating board issue for {url}: {exc}")
            continue
        
        seen[url] = {
            "board": board_number,
            "amount": amount,
            "lang": lang,
            "score": sc,
            "url": url,
            "notified": False,
            "solved": False,
            "created_at": issue["created_at"],
        }
        time.sleep(1)

    notify_pending(seen)
    ensure_labels()
    sync_claimed(seen)
    dedupe_board(seen)
    reopen_unsettled()
    sync_commissions(seen)

    save(SEEN_FILE, seen)
    save(REPOS_FILE, repos_cache)


if __name__ == "__main__":
    main()
