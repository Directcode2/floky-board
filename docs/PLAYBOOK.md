# PLAYBOOK — course à la prime (senior, chirurgical, sécurisé)

Objectif : être **le premier** à ouvrir une PR propre sur une prime réelle, puis la faire merger.

## 1. Cadence (automatique)
- `ticker` : boucle auto-entretenue toutes les **5 min** → `bounty-scan` + `auto-merge` + ré-armement.
- `watchdog` : alerte Telegram si aucun scan réussi depuis **25 min**.
- Réveil Cherry : toutes les **5 min** (timeout 15 min) → rapport + suivi des PR externes.

## 2. Choix de la cible (ordre strict)
1. Prime **ouverte**, **non assignée**, **0 PR ouverte** liée (vérifier `linked PR` / `Fixes #N`).
2. Fraîcheur : ≤ 48 h de préférence (le filtre board coupe à 45 jours).
3. Difficulté `easy` / montant $50–$250 : moins de concurrence que les $2k–$5k.
4. Prime **réelle** : repo actif, issue d'origine ouverte, pas un miroir de notre board.
5. Si une PR concurrente existe déjà : ne l'attaquer que si elle est bloquée (changes requested, CI rouge, en retard sur main).

## 3. Résolution (≤ 60 min)
1. Lire l'issue en entier + le « Proposed Fix » s'il existe.
2. Lire le code source concerné (fichiers complets, pas des extraits).
3. Patch **minimal** : même idiome que le code voisin, pas de refactor.
4. Écrire en **LF** (pas CRLF) — sinon diff de 500 lignes.
5. Vérifier le diff (`+X −Y`, 1–3 fichiers) avant de pousser.

## 4. PR (via l'UI GitHub, l'API PAT est 403 sur les repos externes)
- Branche sur le fork `Directcode2/<repo>`, nom explicite `fix/<sujet>`.
- Titre court et factuel ; corps : `Fixes #<issue>` + problème + changement + note CI.
- Cocher « Allow edits by maintainers ».
- Vérifier que l'issue affiche le lien vers la PR.

## 5. Suivi (réveil 15 min)
- Nouveau commentaire / review → répondre et appliquer la modif dans l'heure.
- CI rouge → corriger immédiatement.
- PR mergée → noter le montant gagné dans la mémoire ECC et le rapport.
- PR fermée sans merge → passer à la cible suivante (étape 2).

## 6. Sécurité (non négociable)
- Jamais de secret dans un fichier suivi, un log, un commentaire ou un rapport.
- Actions épinglées par SHA, permissions minimales, `persist-credentials: false`.
- Ne jamais merger une PR du board sans commission déclarée ou vérifiée on-chain.
- Dédup stricte : une prime = une issue board.

## 7. Les 3 coups diaboliques
1. **Veille `jberkowitzTT`** (créateur des primes tt-metal) : requête de scan dédiée
   `repo:tenstorrent/tt-metal author:jberkowitzTT is:issue state:open "Bounty" in:title`
   → détecte la prime **avant même que le label `bounty` soit posé** (quelques minutes d'avance).
2. **Primes bloquées** : `python tools/stale_bounties.py` liste les primes ouvertes dont
   **toutes** les PR liées sont inactives (> 7 j) ou en `changes requested` → ouvrir notre PR
   et ping le mainteneur en commentaire.
3. **Sources élargies** : requête `org:tenstorrent label:bounty state:open is:issue`
   (tout le org, pas seulement tt-metal) + labels `bounty`, `💎 Bounty` (Algora), `bounty-available`.
   Huntr / opire : pas de listing GitHub exploitable aujourd'hui (vérifié le 2026-12-16).

## 8. Comptes, board et paiement
- Board : `https://github.com/Directcode2/floky-board` — compte GitHub `Directcode2` (l'ancien `saidanihocine063-lab` est suspendu).
- Telegram : `@Houhounagbot`, chat id dans le secret Actions `TELEGRAM_CHAT_ID`.
- Commission 10 % : USDT BEP20 `0x81aeb19ee2a991d416ca7b038b92465842e9b684` (secret `PAYMENT_LINK`) ou Binance Pay ID `788371583` (`config.json` → `binance_pay_id`).
- Miroirs à ignorer : `config.json` → `mirror_repos` (`bounty-plaza`, `bounty-board`).
- Secrets Actions du dépôt : `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID`, `PAYMENT_LINK`.
