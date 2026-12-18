# BOUNTY-BROKER

[![tests](https://github.com/Directcode2/floky-board/actions/workflows/tests.yml/badge.svg)](https://github.com/Directcode2/floky-board/actions/workflows/tests.yml) [![bounty-scan](https://github.com/Directcode2/floky-board/actions/workflows/bounty.yml/badge.svg)](https://github.com/Directcode2/floky-board/actions/workflows/bounty.yml) [![CodeQL](https://github.com/Directcode2/floky-board/actions/workflows/github-code-scanning/codeql/badge.svg)](https://github.com/Directcode2/floky-board/security/code-scanning)

Courtier de primes open-source automatisé : scanne GitHub, score les primes, publie les meilleures sur le board et sur Telegram, gère les `/claim` et réclame une commission de 10 %.

## Fonctionnement

1. **Scan** (`bot.py`) — recherche les issues ouvertes avec les labels `bounty`, `💎 Bounty`, `bounty-available`, filtre par niche (`languages`) et montant (`min_amount`), score `montant / (1 + concurrence) × fraîcheur`.
2. **Publication** — crée une issue sur le board `Directcode2/floky-board` (labels `bounty`, `lang:<x>`, `open`) et poste sur Telegram (Bot API `sendMessage`).
3. **Réclamation** (`claim.py`) — sur commentaire `/claim` (espaces en tête tolérés) **ou depuis le corps d'une PR** (`/claim #N`, événement `pull_request_target`) : assigne le dev, pose le label `claimed`, poste le montant de la commission et l'adresse de paiement crypto (USDT BEP20). Un `/claim` nu en commentaire de PR retombe sur la référence `Closes #N` du corps. Premier réclamant = propriétaire : un `/claim` ultérieur ne vole jamais une prime déjà réclamée (le bot retrouve le premier réclamant dans ses commentaires). Mode **reconcile** (push sur `claim.py`/`claim.yml` + `workflow_dispatch`) : rattrape les `/claim` manqués (corps de PR ou commentaires de PR) et répare les assignations manquantes ou erronées, idempotent.
4. **Règlement** (`sync_claimed` dans `bot.py`) — quand l'issue d'origine est fermée : vérifie la **preuve de paiement** dans les commentaires de l'issue source (`paid`, `tx`, `0x…`, `✅`…), label `solved`, clôture, commission due (ou alerte « preuve non détectée »).
5. **Commission** (`sync_commissions` dans `bot.py`) — suit la commission courtier : `due` → `declared` (tx postée en commentaire) → `verified` (transfert USDT BEP20 vérifié on-chain via JSON-RPC BSC, sans clé) ; rappel automatique à J+1 puis toutes les 48 h tant que la commission est due.
6. **Auto-merge** (`merge.py`) — fusionne la PR du réclamant dès qu'elle est non-draft, `mergeable clean`, avec les tests `tests` verts **et la commission réglée** (déclarée par tx ou vérifiée on-chain ; sinon commentaire « 💸 Commission courtier » et merge en attente) ; commente l'issue (« PR mergée — solution acceptée »).
7. **Watchdog** (`watchdog.py`, dans `ticker`) — alerte Telegram si aucun run `bounty-scan` réussi depuis plus de 25 min.
8. **Dédup** — `state/seen.json` (id d'issue source → n° du board), `state/repos.json` (cache langage).

## Fichiers

| Fichier | Rôle |
|---|---|
| `bot.py` | scan, scoring, publication board + Telegram, réparation des labels, sync des primes réglées, suivi des commissions |
| `claim.py` | traitement des `/claim` |
| `merge.py` | auto-merge des PR du réclamant (tests verts + mergeable clean) |
| `watchdog.py` | alerte Telegram si aucun scan réussi depuis 25 min |
| `gh.py` | client HTTP partagé (retry/backoff sur 429/5xx, logging) |
| `solve.py` | brouillon de patch via GitHub Models (gratuit) |
| `CONTRIBUTING.md` | guide contributeur (réclamer, PR, commission) |
| `config.json` | queries, `min_amount`, `languages`, `commission_rate`, `payment_network`, `board_url` |
| `state/` | état persistant commité par le workflow |
| `.github/workflows/bounty.yml` | `bounty-scan` : cron `7,37 * * * *` + `workflow_dispatch` + push (`state/**`, `bot.py`, `config.json`) |
| `.github/workflows/ticker.yml` | `ticker` : horloge de secours auto-entretenue (sleep 5 min → `workflow_dispatch` de `bounty-scan` + ré-armement) — le scheduler GitHub `schedule` ne déclenche rien sur ce dépôt (0 run constaté le 2026-12-16) |
| `.github/workflows/claim.yml` | `bounty-claim` : `issue_comment` `/claim` + `pull_request_target` (corps de PR) + push (reconcile) + dispatch |
| `.github/workflows/tests.yml` | `tests` : lint `ruff` + `pytest` (push main, PR, dispatch) |
| `.github/workflows/merge.yml` | `auto-merge` : `workflow_run` (tests) + dispatch → `merge.py` |
| `.github/workflows/ticker.yml` | `ticker` : watchdog + sleep 5 min → dispatch `bounty-scan` + `auto-merge` + ré-armement |
| `tests/` | tests pytest (bot, claim, merge, watchdog) |
| `ruff.toml` | configuration du lint |

## Qualité & monitoring

- **Lint** : `ruff check .` (config `ruff.toml`) — bloquant en CI.
- **Tests** : `python -m pytest -q tests/test_bot.py tests/test_claim.py tests/test_merge.py tests/test_watchdog.py` — 41 tests (scan, scoring, filtre fraîcheur, dédup, `/claim` commentaire + PR, premier réclamant, reconcile, preuve de paiement, commissions on-chain, auto-merge, watchdog).
- **Alerte échec** : chaque workflow (`bounty-scan`, `bounty-claim`, `tests`, `auto-merge`) poste sur Telegram en cas d'échec.
- **Watchdog** : `ticker` vérifie toutes les 5 min que le dernier `bounty-scan` réussi a moins de 25 min.
- **Sécurité** : actions épinglées par SHA, permissions minimales, `persist-credentials: false`, timeouts, concurrency, SHA pinning obligatoire, push protection.
- **Politique Actions** : `pull_request_target` est bloqué par défaut sur les dépôts publics → politique `Allow pull_request_target (bounty-claim)` (Settings → Actions → Policies) autorisant les 36 événements.
- **Approbation fork PR** : `first-time contributors` (les PR des contributeurs déjà fusionnés tournent sans approbation).

## Secrets GitHub requis

| Secret | Usage |
|---|---|
| `PAYMENT_LINK` | adresse de paiement de la commission (USDT BEP20) |
| `TELEGRAM_BOT_TOKEN` | token du bot Telegram (@Bountyghiles_bot) |
| `TELEGRAM_CHAT_ID` | chat Telegram qui reçoit les annonces |

## Lancer en local

```bash
pip install -r requirements.txt
export GITHUB_TOKEN=...        # token avec droits issues:write sur le board
export BOARD_REPO=Directcode2/floky-board
python bot.py
```

## Tests

```bash
pip install -r requirements-dev.txt
ruff check .
python -m pytest -q
```

## Configuration

`config.json` :

```json
{
  "queries": ["label:bounty state:open is:issue", "..."],
  "min_amount": 50,
  "languages": ["Python", "Rust", "Go", "TypeScript", "JavaScript"],
  "commission_rate": 0.1,
  "board_url": "https://github.com/Directcode2/floky-board"
}
```
