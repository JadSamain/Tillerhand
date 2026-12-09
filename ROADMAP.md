# Roadmap Tillerhand

Tillerhand est une interface web locale pour **le Claude Code déjà installé sur ta machine** :
même binaire, même connexion, mêmes réglages (`~/.claude`), mêmes projets.
Projet indépendant, non affilié à Anthropic.

## Principes

- **Un seul Claude Code : celui de la machine.** Tillerhand n'en installe pas d'autre et
  ne gère jamais la connexion : il lance `claude` tel quel. Pas de Docker.
- **Local uniquement.** Le serveur n'écoute que sur `127.0.0.1`. Pas d'accès réseau, pas
  de multi-utilisateur.
- **Ne jamais affaiblir la sécurité de Claude Code.** Les permissions de l'utilisateur
  (`settings.json`, hooks, modes) s'appliquent telles quelles. Tillerhand se contente de
  les afficher et d'y répondre.
- **Petit et lisible.** Python (FastAPI) côté serveur, React (Vite) côté interface, comme
  le prototype. Pas de dépendance ajoutée sans raison.

## Hors périmètre

- Installer, mettre à jour ou configurer Claude Code.
- Lire, stocker ou transmettre les identifiants Anthropic.
- Exposer Tillerhand sur un réseau ou à d'autres personnes.
- Copier l'apparence de l'app officielle d'Anthropic.

## Point de départ

Prototype (branche `prototype`) : chat web qui lance `claude -p` dans Docker, avec une
réponse en flux, la reprise de session dans l'onglet, la protection contre les autres
sites (hôte et origine vérifiés) et 4 tests. Les actions qui demandent une permission
sont bloquées.

---

## Étape 1 — Passer au Claude Code de la machine

Le serveur tourne directement sur la machine et lance le `claude` du `PATH`.

- Supprimer `Dockerfile`, `compose.yaml`, `.dockerignore` et `workspace/`.
- Lancer en une commande : un script qui construit l'interface si besoin et démarre
  le serveur sur `127.0.0.1:8787` (`uv` pour Python, `npm` pour l'interface).
- **Choisir le dossier de travail** de chaque conversation : chemin saisi ou projet
  récent. Le serveur refuse un dossier qui n'existe pas.
- Garder les protections existantes (hôte, origine, message passé par stdin) et les
  retester : le serveur voit maintenant toute la machine.
- Mettre à jour le README et les tests.

**Terminé quand :** `./tillerhand` (ou équivalent) ouvre l'interface, on choisit un dépôt
de la machine, Claude y répond, et les tests passent sans Docker.

## Étape 2 — Utilisable au quotidien

Chaque point est indépendant des autres.

- **Avertissements séparés de la réponse** : stderr n'est plus mélangé au flux, il s'affiche
  à part et discrètement (exemple : l'avertissement MCP « issuer »).
- **Markdown** dans les réponses : code, listes, titres.
- **Activité visible** : les outils utilisés par Claude (fichier lu, commande lancée,
  recherche), repliés par défaut.
- **Bouton Stop** : interrompt la réponse en cours et arrête le processus `claude`.
- **Historique** : liste des conversations d'un dossier, tirée de `~/.claude/projects`,
  y compris celles lancées depuis le terminal, et reprise d'une conversation.

**Terminé quand :** on peut travailler une journée dans Tillerhand sans repasser par le
terminal pour lire, relancer ou retrouver une conversation.

## Étape 3 — Permissions

Le plus gros chantier : Claude peut modifier des fichiers et lancer des commandes, avec
ton accord donné dans l'interface.

- Quand Claude demande une permission, l'interface affiche l'action exacte (commande,
  fichier, diff) avec **Autoriser** / **Refuser**.
- Les règles déjà présentes dans les réglages de l'utilisateur s'appliquent sans demander.
- Choix du mode par conversation : normal, accepter les modifications, plan.
- Approche technique à trancher au début de l'étape : outil de permission de la CLI
  (`--permission-prompt-tool`) ou SDK Agent, à condition qu'il utilise le `claude` de la
  machine.
- Tests : une demande refusée n'exécute rien ; une demande sans réponse finit refusée.

**Terminé quand :** Claude modifie un fichier dans un dépôt de la machine après un clic sur
« Autoriser », et ne fait rien après « Refuser ».

## Étape 4 — Confort

À prioriser selon l'usage réel après l'étape 3.

- Choix du modèle et de l'effort par conversation.
- Coût et nombre de jetons de chaque réponse.
- Vue des fichiers modifiés pendant la conversation (diff).
- Images et fichiers joints au message.
- Commandes `/` de l'utilisateur (skills, commandes personnalisées).

## Étape 5 — Publication open source

- Installation en une commande, documentée dans le README (prérequis : Claude Code, Python,
  Node).
- Tests lancés automatiquement sur GitHub (CI).
- Clé secrète par lancement : les autres comptes de la machine ne peuvent pas utiliser
  Tillerhand (la clé n'apparaît dans aucune ligne de commande).
- Captures d'écran, mention « non affilié à Anthropic », guide de contribution.
- Première version publiée (tag `v0.5.0` : les tags `v0.1` à `v0.4` marquent déjà les
  étapes 1 à 4, un `v0.1.0` passerait avant eux).

## Étape 6 — Finitions

- « Allow for this chat » sur les cartes de permission d'outil : la règle que Claude Code
  propose, gardée dans la session seulement ; rien n'est écrit sur le disque.
- Autocomplétion `@fichier` à partir des fichiers du dossier de la conversation (ceux que
  git n'ignore pas), avec un plafond.
- Menu `/` sans commandes réservées au terminal, même avant la première réponse.
- Changement de modèle en cours de conversation ; l'effort reste fixé au démarrage.
- Gros diffs lus jusqu'à un plafond, avec un message quand le diff est coupé.
- Pièces jointes affichées par leur nom quand on rouvre une conversation.
- Une erreur de l'API affichée une seule fois.
- Chemins longs coupés dans la liste des dossiers, l'heure reste visible.
- Essai réel du lanceur dans la CI Linux.
