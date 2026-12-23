# Relire une publication

Chaque nouvelle édition hebdomadaire, mensuelle ou annuelle conserve son audit dans
`raw/<type>/<date>/claims.json`. La version 2 permet de retrouver les phrases dans les
données publiques sans découper les listes Markdown. Pour obtenir les faits contrôlés
et leurs preuves, utiliser [la mémoire des faits](../README.md#retrouver-un-événement-et-ses-preuves).

## Lire le format v2

1. Vérifier que `version` est l’entier `2`. Dans `decisions`, garder les lignes dont
   `published_section` est non nulle et les trier par `position` croissante, à partir de 1.
   Un verdict `appuyé` seul ne suffit pas. Un doublon peut avoir ce verdict et rester écarté.
2. Lire `text`, `kind` et la rubrique finale `published_section`. Le champ `section`
   garde la rubrique proposée. Dans un fil mensuel ou un rapprochement annuel,
   `continued: true` rattache la phrase à la précédente. Dans un dossier hebdomadaire,
   les phrases suivantes du même `group` sont en retrait.
3. Suivre chaque identifiant de `refs` dans l’ordre des citations. La table `sources`
   fournit le groupe, l’origine, la date de page, son état, son rôle et les empreintes
   de l’URL et de l’extrait. La décision porte l’attribution dans `roles` et les empreintes
   des passages dans `passages_sha256`, avec les mêmes identifiants. Le groupe désigne
   une occurrence du registre ou un sujet d’impact de cette rétrospective.

Seuls les textes retenus sont recopiés. Les autres décisions conservent leur empreinte
`text_sha256`. Les propositions mal formées restent dans `rejected` avec leur numéro
et leur motif. Les extraits et citations de contrôle restent absents de l’audit.

## Contrôler une édition

La mémoire lit les fichiers du même arbre Git. Elle vérifie les identifiants et les rangs,
l’empreinte de la phrase, la correspondance avec le groupe et ses URL, les dates, les
rôles et la corroboration requise. L’hebdo doit aussi avoir la même mention dans
`events.json`. [Le module de rendu](../scripts/rendering.py) reçoit des lignes avec
leurs liens, ordonnées et affectées à leur rubrique finale. Il recompose le bloc entier
pour le comparer à l’édition, y compris les retraits et les séparations entre groupes.
Le lien « Ouvrez une issue » en fin d’en-tête et le titre « Méthode » délimitent ce
bloc en v2. Avant de changer leur libellé ou l’URL du dépôt, conserver la lecture des
anciens repères pour que les faits déjà publiés restent confirmés.

Le champ `publication_sha256` lie l’audit au Markdown original complet, méthode comprise.
Pour le reproduire, retirer ce seul champ, sérialiser l’objet avec
`json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"))`, ajouter un
saut de ligne LF puis le Markdown original avec son LF final. Calculer le SHA-256 des
octets UTF-8 et l’écrire en hexadécimal minuscule.

Ajouter toute rectification après l’édition sous un titre `## Correction du JJ/MM/AAAA`.
La vérification s’arrête au premier de ces titres et rétablit un seul LF final avant lui.
Les corrections sont datées séparément. Elles concernent toute la parution et l’excluent
du contexte des bilans dès leur date. Elles n’ajoutent aucune affirmation à la mémoire.

En v2, si une preuve manque, si le bloc diverge ou si l’empreinte diffère, les phrases
sélectionnées de cette édition restent `unconfirmed`. L’empreinte détecte une incohérence
mais ne signe pas le contenu. La confiance repose sur l’historique Git. Les empreintes
seules ne permettent ni de retrouver un extrait supprimé ni de refaire le contrôle du sens.

## Compatibilité

- Sans audit, les anciennes recherches restent des pistes.
- En v1, [l’adaptateur historique](../scripts/publication_audit.py) retrouve les phrases
  dans le Markdown et contrôle chaque ligne séparément. Les [références v1](../tests/fixtures/reference/)
  servent aussi à comparer les résultats des deux versions.
- Une version inconnue ou un audit v1 portant les champs propres à la v2 interrompt la
  relecture. Aucune conversion des archives ni des reçus de publication n’est nécessaire.
  Une reprise attestée republie les octets déjà produits.
