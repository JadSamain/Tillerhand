# Tillerhand — conception de l'étape 5 (publication open source)

Date : 2026-12-09. Source : [ROADMAP.md](../../../ROADMAP.md), la conception des étapes 1 à 4
([2026-12-07-tillerhand-etapes-1-4-design.md](2026-12-07-tillerhand-etapes-1-4-design.md)) et
la conversation avec l'utilisateur. Taille : petite étape ; conception courte.

## Intention

Rendre Tillerhand utilisable par d'autres : l'installer en une ligne, voir que les tests
passent, comprendre ce que c'est (captures, mention « non affilié à Anthropic »), savoir
contribuer, et publier une première version. Avant de publier, fermer le trou de sécurité
laissé « à revoir avant l'étape 5 » : un autre compte utilisateur de la même machine peut se
connecter à `localhost:8787` et piloter Claude Code au nom de l'utilisateur.

## Objectifs

1. **Clé secrète par lancement** (décidé avec l'utilisateur).
2. Installation en une ligne, documentée dans le README.
3. Tests et compilation lancés automatiquement sur GitHub (CI), Linux et macOS.
4. Captures d'écran, mention « non affilié à Anthropic », guide de contribution.
5. Première version publiée : tag `v0.5.0` et release GitHub.

## Non-objectifs

- Paquet PyPI, npm ou Homebrew ; script `curl … | sh`.
- Mise à jour automatique, exposition sur un réseau, comptes.
- Les limites connues de l'étape 4 (gros diffs en mémoire, affichage des pièces jointes dans
  l'historique, etc.).

## Anti-objectifs

- La clé apparaît dans une ligne de commande (visible par les autres comptes avec `ps`), ou
  dans l'adresse après le premier chargement.
- Une requête sans la clé atteint l'API ou la WebSocket.
- Les captures montrent le nom d'utilisateur, des projets ou des données de l'utilisateur.

## Approches pour la clé

- **A. Clé échangée contre un cookie — choisie.** Le lanceur crée la clé et la passe au
  serveur par variable d'environnement. Le navigateur s'ouvre une fois sur `/?token=…` ; le
  serveur pose un cookie `HttpOnly`, `SameSite=Strict`, propre au port, et redirige vers `/`
  (la clé quitte l'adresse). Ensuite toute requête, WebSocket comprise, doit porter le cookie.
  Aucun changement dans l'interface.
- B. Clé dans chaque requête (en-tête, ou paramètre pour la WebSocket qui n'a pas d'en-tête) :
  la clé finit dans les adresses, l'historique et les journaux ; l'interface doit la garder.
  Écartée.
- C. Socket Unix au lieu d'un port : un navigateur ne s'y connecte pas. Écartée.

## Conception

- **Lanceur** : clé aléatoire de 64 caractères hexadécimaux (`/dev/urandom`), passée en
  variable d'environnement `TILLERHAND_TOKEN`, jamais en argument. Le navigateur s'ouvre par un
  petit fichier HTML de redirection, créé dans un dossier temporaire privé (droits 0700/0600)
  et supprimé ensuite : seule la route du fichier passe dans la ligne de commande de `open`.
  Le terminal affiche aussi le lien complet, pour rouvrir un onglet fermé.
- **Serveur** : un middleware vérifie chaque requête HTTP et WebSocket après les contrôles
  d'hôte et d'origine. `GET /?token=<clé>` valide → cookie `tillerhand_<port>` et redirection
  vers `/`. Cookie valide → la requête passe. Sinon : page 401 qui dit de rouvrir Tillerhand
  avec le lien de `./tillerhand` ; WebSocket fermée (1008). Comparaison en temps constant.
  Sans `TILLERHAND_TOKEN` (lancement direct avec uvicorn), le serveur crée sa propre clé et
  affiche le lien au démarrage.
- **Installation** : `git clone https://github.com/JadSamain/Tillerhand && cd Tillerhand &&
  ./tillerhand`, prérequis inchangés (Claude Code, `uv`, Node ≥ 20).
- **CI** : GitHub Actions à chaque push et pull request ; tests serveur, tests web et
  compilation ; Linux avec Python 3.10 (version minimale) et récente, macOS ; droits en
  lecture seule.
- **Captures** : prises par le coordinateur dans le navigateur, avec un dossier de démonstration
  hors du dossier personnel, rangées dans `docs/screenshots/` et montrées dans le README.
- **Guide de contribution** (`CONTRIBUTING.md`) : lancer en développement, lancer les tests,
  une branche par changement, et les règles de sécurité à ne pas affaiblir.
- **Version** : `v0.5.0` (choix du coordinateur : les tags `v0.1` à `v0.4` existent déjà, un
  `v0.1.0` passerait avant eux). Tag et release créés par le coordinateur, après confirmation
  de l'utilisateur. La roadmap est mise à jour en conséquence.

## Laissé au constructeur

- Le texte exact de la page 401, du README et du guide de contribution.
- Les versions exactes des actions GitHub (épinglées sur une version majeure).
