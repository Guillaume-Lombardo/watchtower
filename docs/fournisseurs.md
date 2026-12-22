# Choisir les fournisseurs par rôle

Les commandes `due`, `weekly`, `monthly` et `yearly` acceptent les mêmes options.
Sans option, les deux fournisseurs font la recherche. Claude rédige puis contrôle
dans une nouvelle session. Un contrôle croisé impose deux fournisseurs distincts.

```sh
python3 scripts/watchtower.py weekly --no-push --writer codex --cross-check
python3 scripts/watchtower.py monthly --no-push --researchers claude --writer claude --verifier codex
python3 scripts/watchtower.py yearly --no-push --providers codex
python3 scripts/watchtower.py due --dry-run --cross-check
python3 scripts/evaluate.py --semantic --verifier codex
```

- `--providers` borne tous les rôles. La liste par défaut est `codex,claude`.
  Un nom inconnu, une liste vide, un doublon ou un rôle exclu bloque la commande.
- `--researchers` limite la recherche à une partie de cette liste. À défaut,
  tous les fournisseurs autorisés sont sollicités.
- `--writer` choisit le rédacteur. Par défaut, c'est Claude si la sélection
  l'autorise, sinon Codex.
- `--verifier` choisit le contrôleur. Par défaut, c'est le rédacteur, ou l'autre
  fournisseur avec `--cross-check`. Cette option refuse un contrôleur identique
  au rédacteur. Le contrôle porte toujours sur chaque affirmation de chaque lot.
- L'évaluation sémantique utilise le même contrôleur, Claude par défaut, et
  indique le fournisseur et le modèle dans son rapport. Le mode hors ligne
  refuse `--verifier` et ne consulte aucun fournisseur.

Le choix précède le contrôle de disponibilité. Une CLI absente ou un budget
`red` interdit le rôle. Une recherche partielle reste possible si au moins un
fournisseur répond. La section Méthode signale les absences, les contributions,
le rédacteur et le contrôleur. Une panne de rédaction ou de contrôle arrête la
génération sans remplacement. Le niveau fourni par `agents-usage` est relu avant
chaque appel. Comme précédemment, une mesure absente laisse les appels possibles.
Les contrôles se succèdent dans l'ordre des lots. Changer les rôles ou la liste
de recherche invalide les points de reprise de génération. Une publication
déjà attestée conserve sa procédure de reprise.

## Sessions sur extraits

La rédaction et chaque lot de contrôle partent d'un répertoire temporaire vide.
Les extraits arrivent sur l'entrée standard. Aucun historique de recherche,
fichier de travail, outil local ou outil web n'est fourni au modèle.

- La CLI Claude doit accepter le mode restreint, le mode sûr, la liste vide
  d'outils, le filtrage MCP strict et la désactivation des hooks. Le schéma
  passe en texte car `--json-schema` ajouterait un outil. Ces restrictions
  s'appliquent au lancement. Après l'appel, le script vérifie aussi dans le flux
  le modèle, l'absence d'outils et de serveurs MCP et la réponse textuelle complète.
- Pour Codex, la lecture seule autorise encore des commandes. Un processus Python
  isolé adresse directement une requête Responses au service Codex, sans outil,
  sans reprise de conversation et sans stockage demandé. Seul ce transport lit la
  session ChatGPT existante du compte courant dans le fichier privé standard de
  la CLI. Il ne renouvelle aucune session et ne suit aucune redirection.
  Une session expirée, un stockage différent, une modification du protocole du
  service ou une réponse qui ne confirme pas le modèle et l'absence d'outils
  bloquent l'appel. La recherche continue à utiliser les CLI habituelles.

Les deux services reçoivent les données nécessaires à leur rôle. Un contrôle
croisé ne garantit ni l'exactitude des extraits ni l'indépendance des sources.
