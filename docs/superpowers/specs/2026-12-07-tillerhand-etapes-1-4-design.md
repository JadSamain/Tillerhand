# Tillerhand — conception des étapes 1 à 4

Date : 2026-12-07. Source : [ROADMAP.md](../../../ROADMAP.md) et la conversation de cadrage.

## Intention

Tillerhand est une interface web locale pour **le Claude Code déjà installé sur la machine**
de l'utilisateur : son binaire `claude`, sa connexion, ses réglages `~/.claude` (permissions,
hooks, plugins, MCP), ses projets. L'utilisateur veut une marche à suivre claire et avancer
étape par étape, chaque étape livrée par un agent dédié, relue et testée avant la suivante.

## Objectifs (étapes 1 à 4 de la roadmap)

1. **Claude Code de la machine** : plus de Docker ; on choisit le dossier de travail.
2. **Quotidien** : avertissements à part, Markdown, activité visible, Stop, historique.
3. **Permissions** : Autoriser / Refuser dans l'interface, modes par conversation.
4. **Confort** : modèle et effort, coût et jetons, fichiers modifiés, pièces jointes, commandes `/`.

Chaque étape a son critère « Terminé quand » dans la roadmap ; il fait foi.

## Non-objectifs

- Installer, mettre à jour ou configurer Claude Code ; toucher aux identifiants Anthropic.
- Exposer Tillerhand sur un réseau, plusieurs utilisateurs, comptes, authentification.
- Étape 5 (publication, CI) : hors de cette vague.
- Copier l'apparence de l'app officielle d'Anthropic.

## Anti-objectifs (échec même si « ça marche »)

- Tillerhand **affaiblit** la sécurité de Claude Code : mode `bypassPermissions`,
  `--dangerously-skip-permissions`, ou une action exécutée sans accord quand les réglages de
  l'utilisateur demandent un accord.
- Un autre site ouvert dans le navigateur peut piloter Tillerhand ou lire ses données.
- Tillerhand utilise le Claude Code embarqué dans le SDK au lieu de celui de la machine.

## Contraintes

- macOS (Apple Silicon) en priorité ; rien ne doit empêcher Linux.
- Prérequis de l'utilisateur : `claude` dans le `PATH`, Python ≥ 3.10 avec `uv`, Node ≥ 20.
- Serveur sur `127.0.0.1:8787` uniquement.
- Le code reste petit : Python (FastAPI) côté serveur, React (Vite) côté interface, comme le
  prototype. Toute nouvelle dépendance est justifiée dans le plan de l'étape.
- Code, commentaires, README et messages de commit en anglais ; roadmap et specs en français.

## Approches considérées

Comment Tillerhand parle à Claude Code :

- **A. SDK Agent Python (`claude-agent-sdk`) branché sur le `claude` de la machine — choisie.**
  Une conversation = un `ClaudeSDKClient` gardé ouvert côté serveur, avec
  `cli_path` = chemin du `claude` de la machine et `cwd` = dossier choisi. Le SDK fournit
  `interrupt()` (Stop), `include_partial_messages` (flux), `resume` (reprise), `can_use_tool`
  (permissions) et charge les réglages utilisateur comme la CLI. Coût : une dépendance.
- B. Garder `claude -p` par message : pas de dépendance, mais Stop = tuer le processus et les
  permissions passent par un serveur MCP maison (`--permission-prompt-tool`) : plus de
  plomberie, plus fragile, sur la partie la plus sensible.
- C. Parler soi-même le protocole stream-json de la CLI : refaire le SDK sur un protocole non
  documenté. Écartée.

L'utilisateur a choisi A.

## Décisions prises avec l'utilisateur

- Le Claude Code de la machine, pas d'installation séparée, pas de Docker.
- Approche A.
- Étapes 1 → 4 dans l'ordre, un agent par étape.
- Un mode « tout autoriser » dans les réglages de l'utilisateur n'est pas suivi : Tillerhand
  démarre alors en mode normal.

## Conception

### Lancement

- `server/pyproject.toml` (géré par `uv`) remplace `requirements.txt` : `fastapi`, `uvicorn`,
  `claude-agent-sdk`.
- Script `./tillerhand` à la racine (bash) : vérifie `claude`, `uv`, `npm` ; construit
  l'interface si `web/dist` manque ou est plus ancien que `web/src` ; lance
  `uv run uvicorn main:app --host 127.0.0.1 --port 8787` ; ouvre le navigateur.
- Au démarrage, le serveur résout `shutil.which("claude")` et refuse de démarrer, avec un
  message clair, s'il ne le trouve pas. Ce chemin est passé en `cli_path` à chaque client.
- Chaque client reçoit `setting_sources=["user", "project", "local"]` **explicitement** :
  d'anciennes versions du SDK ne chargeaient aucun réglage par défaut, ce qui ignorerait en
  silence les règles de permission de l'utilisateur. Version du SDK épinglée ; un test vérifie
  l'option. *(Choix du concepteur.)*
- Supprimés : `Dockerfile`, `compose.yaml`, `.dockerignore`, `workspace/`.

### Transport navigateur ↔ serveur

Une **WebSocket par conversation** (`/api/ws`) : il faut un échange dans les deux sens
(messages, Stop, réponses aux permissions). La fermeture de la socket ferme le client SDK.

Messages du navigateur (JSON, champ `type`) :
- `start` : `{cwd, resume?, model?, effort?, permission_mode?}` — premier message, obligatoire.
- `message` : `{text, attachments?}`
- `stop`
- `permission` : `{id, allow: bool}`

Événements du serveur : `ready` (`session_id`, commandes `/` disponibles), `text` (delta),
`tool` (début d'utilisation d'un outil : nom, entrée résumée), `tool_result`,
`permission_request` (`id`, outil, entrée complète), `result` (fin de tour : `session_id`,
jetons, coût, erreur éventuelle), `notice` (stderr de Claude Code, avertissements), `error`.
Le serveur traduit les messages du SDK vers ce format ; l'interface ne dépend pas du SDK.

### Sécurité

- Gardé du prototype : `TrustedHostMiddleware` (`localhost`, `127.0.0.1`), refus de toute
  requête dont l'`Origin` diffère de l'hôte — **étendu aux GET et à la WebSocket**.
- `cwd` : chemin absolu d'un dossier existant, sinon refus.
- **Confiance du dossier (décidé avec l'utilisateur, après relecture de l'étape 1)** : comme la
  CLI, un dossier que l'utilisateur n'a jamais approuvé (`hasTrustDialogAccepted` dans
  `~/.claude.json`, pour lui ou un parent) n'est ouvert qu'après une confirmation dans
  l'interface, car ses réglages peuvent lancer des hooks dès l'ouverture. Tillerhand lit ce
  fichier sans jamais l'écrire : il redemande tant que le dossier n'est pas approuvé dans la CLI.
- `permission_mode` accepté : `default`, `acceptEdits`, `plan`. Toute autre valeur est refusée
  (jamais `bypassPermissions`).
- **Mode de départ (décidé avec l'utilisateur)** : Tillerhand envoie toujours un mode explicite
  au SDK. Si `start` n'en donne pas, il reprend `permissions.defaultMode` des réglages de
  l'utilisateur (user, project, local, dans l'ordre de priorité de Claude Code) **s'il fait
  partie des trois modes autorisés** ; sinon (`bypassPermissions`, `dontAsk`, `auto`, absent…)
  il démarre en `default` et l'interface l'indique (« Mode normal : votre réglage X n'est pas
  utilisé dans Tillerhand »). Tests : réglage `bypassPermissions` → `default` envoyé ; réglage
  `acceptEdits` → `acceptEdits` envoyé ; aucun réglage → `default`.
- Une demande de permission sans réponse est refusée quand la socket se ferme ou après
  10 minutes.
- Choix assumé : pas de jeton secret par lancement. Menace couverte : les autres sites dans le
  navigateur. Non couverte : un autre compte utilisateur sur la même machine. À revoir avant
  l'étape 5.

### Étape 1 — Claude Code de la machine

- Serveur réécrit autour de `ClaudeSDKClient` et de la WebSocket ci-dessus (texte en flux et
  fin de tour suffisent à cette étape).
- `GET /api/projects` : dossiers récents, tirés du champ `cwd` des fichiers
  `~/.claude/projects/*/*.jsonl` (le nom du dossier encode le chemin de façon ambiguë : ne pas
  le décoder), triés par date, uniquement ceux qui existent encore.
- Interface découpée en composants (`App`, choix du dossier, fil de messages, zone de saisie).
  Écran de départ : liste des projets récents + champ pour saisir un chemin.
- Tests pytest sans vrai Claude : le serveur crée ses clients via une fabrique remplaçable par
  un faux client dans les tests. Tests : hôte/origine (HTTP et WebSocket), `cwd` invalide,
  `permission_mode` interdit, flux d'un faux tour, liste des projets sur un faux `~/.claude`.
- README réécrit (lancement, prérequis, tests via `uv run pytest`).

### Étape 2 — Quotidien

- `notice` : stderr de Claude Code affiché à part, discret, repliable.
- Markdown avec `react-markdown` (sans HTML brut : pas de `rehype-raw`).
- Activité : chaque `tool` / `tool_result` en ligne repliée sous la réponse (« Lu `x.py` »,
  « Commande `npm test` »).
- Stop : `interrupt()` ; le tour se termine proprement, la conversation continue.
- Historique : `GET /api/sessions?cwd=` liste les conversations du dossier (titre = premier
  message utilisateur, date) ; `GET /api/sessions/{id}?cwd=` renvoie leurs messages pour les
  réafficher ; reprise via `start` avec `resume`.

### Étape 3 — Permissions

- `can_use_tool` envoie `permission_request` et attend la réponse `permission`.
- Carte d'autorisation selon l'outil : commande pour `Bash`, chemin + diff pour
  `Edit`/`Write`, entrée JSON lisible sinon. Boutons Autoriser / Refuser.
- Les règles des réglages de l'utilisateur s'appliquent avant : le SDK n'appelle
  `can_use_tool` que si une demande d'accord est nécessaire. Ne pas lister d'outils dans
  `allowed_tools`.
- Sélecteur de mode par conversation : normal, accepter les modifications, plan. Le mode peut
  changer en cours de conversation : message navigateur `mode` `{permission_mode}` →
  `set_permission_mode` du SDK (mêmes valeurs autorisées). *(Choix du concepteur.)*
- Fin d'un plan (`ExitPlanMode`) : carte dédiée avec le plan, et trois réponses comme dans la
  CLI — « Approuver, mode normal », « Approuver, accepter les modifications » (autoriser + changer
  de mode), « Continuer à planifier » (refuser). *(Choix du concepteur.)*
- Tests : refus → rien d'exécuté ; socket fermée → refus ; délai dépassé → refus ; mode
  interdit → refusé.

### Étape 4 — Confort

- Modèle et effort choisis au `start` ; valeurs proposées : alias de modèle de la CLI
  (`opus`, `sonnet`, `haiku`) et niveaux d'effort `low` à `max`, défaut = réglage utilisateur.
- `result` affiche jetons et coût, le coût marqué « estimé » (abonnement claude.ai possible).
- Fichiers modifiés : liste des fichiers touchés par `Edit`/`Write` dans la conversation ;
  diff via `git diff` si le dossier est un dépôt git, sinon contenu de l'édition.
- Pièces jointes : images (collées ou déposées) envoyées comme blocs image ; fichiers texte lus
  dans le navigateur et ajoutés au message avec leur nom. Limite de taille.
- Commandes `/` : menu de complétion avec la liste reçue dans `ready` ; la commande est envoyée
  telle quelle comme message.

## Déroulé du travail

- Une branche par étape (`step-1-host-claude`, etc.) depuis `main`.
- Pour chaque étape : plan détaillé écrit juste avant (il dépend du code de l'étape
  précédente) → un agent implémente → relecture indépendante → tests + vérification dans le
  navigateur → fusion dans `main` → point avec l'utilisateur. Rien n'est poussé sans son accord.

## Laissé au constructeur

- Noms exacts des fichiers et composants, style visuel (sobre, clair/sombre).
- Format exact des résumés d'outils et des diffs.
- Lecture de l'historique : fonction du SDK si elle existe, sinon lecture défensive des
  `.jsonl` (format interne de Claude Code, susceptible de changer : ignorer les lignes
  inconnues).
- Comment passer l'effort au SDK (option dédiée ou argument CLI supplémentaire).
- Affichage des outils spéciaux (`AskUserQuestion`, `ExitPlanMode`) à l'étape 3 : au minimum,
  carte générique Autoriser / Refuser lisible.
