# Tillerhand — conception de l'étape 6 (finitions)

Date : 2026-12-09. Source : la conversation avec l'utilisateur après la publication de
`v0.5.0`, les limites notées par les relecteurs de l'étape 4, et la capture de la liste des
dossiers. Taille : étape moyenne, faite de points indépendants.

## Intention

Reprendre les limites laissées de côté jusqu'ici, et rapprocher la saisie de celle de l'app
Claude : autocomplétion `@fichier`, menu `/` fiable dès l'ouverture, et moins de clics
répétés sur les permissions, sans jamais rien écrire dans les réglages de l'utilisateur.

## Objectifs

1. **« Allow for this chat »** (décidé avec l'utilisateur) : sur une carte de permission
   d'outil, un troisième bouton autorise l'action et toutes celles du même type jusqu'à la
   fin de la conversation. La règle vit dans la session Claude Code (destination `session`
   du SDK), en mémoire seulement ; rien n'est écrit sur le disque.
2. **Autocomplétion `@`** (demandée par l'utilisateur) : taper `@` dans la zone de saisie
   ouvre une liste des fichiers du dossier de la conversation, filtrée au fil de la frappe ;
   choisir un fichier insère `@chemin/relatif`. Claude Code développe lui-même ces mentions
   (vérifié dans le SDK : l'option `verbatim_prompts`, qui les désactive, reste éteinte).
3. **Menu `/` avant la première réponse** : il ne propose plus de commandes réservées au
   terminal ni de noms en `__`, même avant que Claude Code ait envoyé sa liste.
4. **Changer de modèle en cours de conversation** (`client.set_model`). L'effort reste fixé
   au démarrage : le SDK ne permet pas de le changer.
5. **Gros diffs** : le serveur ne lit plus un diff sans limite ; au-delà d'un plafond, la vue
   des fichiers modifiés indique que le diff est trop gros.
6. **Pièces jointes dans l'historique** : un fichier texte joint s'affiche comme une pièce
   jointe (nom du fichier) quand on rouvre une conversation, et non comme son texte brut.
7. **Erreur de l'API affichée une seule fois.**
8. **Chemins longs dans la liste des dossiers** : coupés avec « … », entiers au survol ;
   l'heure reste visible.
9. **Tests** : un test du glisser-déposer de fichiers, et un essai réel du lanceur dans la CI
   Linux (le serveur démarre, refuse une requête sans clé, accepte le lien imprimé).

## Non-objectifs

- Écrire des règles dans `settings.json` (« toujours autoriser » permanent).
- Changer l'effort en cours de conversation.
- Mentions `@` de serveurs MCP, de dossiers ou d'agents ; recherche floue avancée.
- Indexer de très gros dépôts : la liste des fichiers a un plafond.

## Anti-objectifs

- « Allow for this chat » survit à la fermeture de la conversation, ou touche le disque.
- Le bouton autorise plus large que ce que Claude Code propose lui-même pour cette action.
- La liste `@` montre des fichiers hors du dossier de la conversation, ou des fichiers
  ignorés par git (`node_modules`, `.env` ignoré…).
- Un dépôt énorme bloque le serveur pendant la liste des fichiers ou le diff.

## Approches

**Permission pour la conversation**
- **A. Les suggestions de Claude Code, forcées en `session` — choisie.** Le SDK transmet avec
  chaque demande les règles que Claude Code proposerait (`context.suggestions`, par exemple
  `Bash(npm test:*)`). On garde seulement les ajouts de règles `allow`, on force leur
  destination à `session`, et on les renvoie avec l'autorisation (`updated_permissions`).
  La portée est exactement celle que l'app Claude proposerait. Pas de suggestion : pas de
  bouton.
- B. Une liste d'outils autorisés tenue par Tillerhand : écartée, elle autoriserait
  `Bash` en entier au lieu d'une commande précise.

**Liste des fichiers pour `@`**
- **A. `git ls-files` dans le dossier de la conversation — choisie** : rapide, respecte
  `.gitignore`, même garde que `/api/diff` (seulement un dossier ouvert dans une
  conversation, git lancé sans programmes externes). Hors dépôt git : parcours du dossier
  limité en profondeur et en nombre, en sautant les dossiers cachés.
- B. Demander la liste à Claude Code : le SDK n'expose pas cette fonction.

## Ce qui est décidé

- Le bouton s'appelle « Allow for this chat » et n'apparaît que pour les cartes d'outil
  (pas pour les questions ni l'approbation d'un plan) qui ont une suggestion utilisable. Le
  texte de la carte montre la règle (ex. `Bash(npm test:*)`).
- La liste `@` est chargée une fois à l'ouverture de la conversation (rechargeable en
  rouvrant le menu), plafonnée à quelques milliers de chemins, filtrée côté navigateur.
- Le menu `@` réutilise le composant du menu `/` (combobox, clavier, Échap).
- Le modèle se change avec le même sélecteur qu'au démarrage, désactivé pendant une
  réponse.

## Laissé au constructeur

Les plafonds exacts (taille du diff, nombre de fichiers, profondeur), la forme du message
« diff trop gros », la façon de reconnaître une pièce jointe texte dans l'historique (selon
ce que `build_user_message` écrit), la cause exacte de l'erreur en double.
