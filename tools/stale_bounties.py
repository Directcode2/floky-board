#!/usr/bin/env python3
"""Coup diabolique n°2 — primes ouvertes dont la PR liée est bloquée.

Une prime est « prenable » si sa PR liée est :
  - en `changes requested` sans activité depuis > STALE_DAYS jours, ou
  - sans aucune activité depuis > STALE_DAYS jours.
Sortie : une ligne JSON par candidat (repo, issue, pr, raison, jours).

Usage : GITHUB_TOKEN=... python tools/stale_bounties.py [--days 7] [--repo tenstorrent/tt-metal]
"""

import argparse
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import gh  # noqa: E402

API = "https://api.github.com"
STALE_DAYS = 7
OURS = "saidanihocine063-lab"


def headers():
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN") or ""
    h = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"}
    if token:
        h["Authorization"] = f"Bearer {token}"
    return h


def get(url, params=None):
    return gh.get_json(url, headers(), params=params)


def linked_prs(repo, number):
    """Numéros des PR ouvertes qui référencent l'issue (recherche GitHub)."""
    data = get(
        f"{API}/search/issues",
        {"q": f"repo:{repo} is:pr state:open {number}", "per_page": 20},
    )
    prs = []
    for item in data.get("items", []):
        text = f"{item.get('title') or ''}\n{item.get('body') or ''}"
        if f"#{number}" in text or f"{number}" in text:
            prs.append(item["number"])
    return sorted(set(prs))


def pr_status(repo, number):
    pr = get(f"{API}/repos/{repo}/pulls/{number}")
    reviews = get(f"{API}/repos/{repo}/pulls/{number}/reviews", {"per_page": 100})
    latest = {}
    for rev in reviews if isinstance(reviews, list) else []:
        latest[rev["user"]["login"]] = rev["state"]
    updated = datetime.fromisoformat(pr["updated_at"].replace("Z", "+00:00"))
    age_days = (datetime.now(timezone.utc) - updated).total_seconds() / 86400
    return {
        "pr": number,
        "author": pr["user"]["login"],
        "updated_at": pr["updated_at"],
        "age_days": round(age_days, 1),
        "changes_requested": "CHANGES_REQUESTED" in latest.values(),
        "draft": bool(pr.get("draft")),
        "mergeable_state": pr.get("mergeable_state"),
    }


def candidates(repo, days=STALE_DAYS):
    issues = get(
        f"{API}/search/issues",
        {"q": f"repo:{repo} label:bounty state:open is:issue", "per_page": 100, "sort": "created", "order": "desc"},
    ).get("items", [])
    out = []
    for issue in issues:
        prs = linked_prs(repo, issue["number"])
        if not prs:
            out.append({"repo": repo, "issue": issue["number"], "pr": None, "reason": "aucune PR liée",
                        "title": issue["title"][:90]})
            continue
        statuses = [pr_status(repo, n) for n in prs]
        if any(s["author"] == OURS for s in statuses):
            continue  # on a déjà notre PR
        if any(s["age_days"] <= days and not s["changes_requested"] for s in statuses):
            continue  # au moins une PR concurrente est encore active
        s = max(statuses, key=lambda x: x["age_days"])
        reason = "changes requested" if s["changes_requested"] else "inactive"
        out.append({"repo": repo, "issue": issue["number"], "pr": s["pr"], "reason": reason,
                    "age_days": s["age_days"], "title": issue["title"][:90]})
    return out


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--days", type=int, default=STALE_DAYS)
    parser.add_argument("--repo", default="tenstorrent/tt-metal")
    args = parser.parse_args()
    for row in candidates(args.repo, args.days):
        print(json.dumps(row, ensure_ascii=False))


if __name__ == "__main__":
    main()
