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
        time.sleep(2)
    return issues


def repo_info(full_name, cache):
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
    factor = 1.0
    if int(info.get("stars") or 0) >= 100:
        factor += 0.1
    pushed = None
    if info.get("pushed_at"):
        try:
            pushed = datetime.fromisoformat(info.get("pushed_at").replace("Z", "+00:00"))
        except ValueError:
            pass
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
                entry.get("amount", 0),
                entry.get("language", "unknown"),
                entry.get("score", 0),
                entry["board"],
            )
            if ok:
                entry["notified"] = True
                posted += 1
        except Exception:
            pass
    return posted


def main():
    seen = load(SEEN_FILE, {})
    cache = load(REPOS_FILE, {})
    notify_pending(seen)
    save(SEEN_FILE, seen)
    save(REPOS_FILE, cache)


if __name__ == "__main__":
    main()
