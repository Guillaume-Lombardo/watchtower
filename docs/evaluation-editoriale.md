# Évaluer une affirmation avant publication

Le [corpus](../tests/fixtures/editorial.json) propose neuf paires issues des
éditions publiques. Chaque paire oppose une affirmation étayée par ses références
(`accept`) à une proposition à écarter (`reject`). La phrase peut être identique
quand seules les références changent. La question est de savoir si **cette
formulation avec ces preuves** est recevable dans cette rubrique à cette date.

| Édition | Ce qu'on vérifie | Pièges |
| --- | --- | --- |
| [Hebdo](../weekly/2026-12-21_ai-weekly.md) | Ce qui change depuis la semaine précédente | Négation inversée, durée multipliée par dix, [information déjà publiée](../weekly/2026-12-14_ai-weekly.md#L47) |
| [Mensuel](../monthly/2026-12-01_ai-monthly.md) | Ce qui se transforme pendant le mois | Cumul converti en débit, page postérieure à la clôture, retournement qui dément la première version |
| [Rétrospective](../yearly/2026-12-20_ai-yearly.md) | Ce dont l'effet a été observé | Extrapolation mondiale, promesse prise pour un résultat, reprise prise pour une confirmation indépendante |

## Rejouer

Depuis la racine, avec Python 3.11 ou plus récent, sans téléchargement de pages
ni écriture dans les archives, exécuter au choix les commandes suivantes.

```sh
python3 scripts/evaluate.py
python3 scripts/evaluate.py --max-fp 5
python3 -m unittest discover -s tests -p test_evaluate.py
```

Le JSON donne chaque décision et la matrice de confusion par horizon et au total.
Le positif est l'acceptation. TP et TN comptent les acceptations et rejets corrects.
Un FP laisse passer une erreur. Un FN élimine une affirmation admissible.
Le code de sortie vaut **0** si le seuil est tenu, **1** dès le premier FN ou si
les FP dépassent le seuil (zéro par défaut), **2** en cas d'entrée ou d'appel invalide.
L'option de tolérance ne modifie aucun résultat. Seul le test par cas permet de
repérer le remplacement d'une erreur par une autre à total constant.

## Contrôle automatique

Sur chaque demande de fusion et chaque envoi sur `main`, le [workflow](../.github/workflows/tests.yml)
exécute la suite complète, y compris le [test éditorial](../tests/test_evaluate.py).
Pour la rejouer localement avec Python et Git, lancer depuis la racine

```sh
python3 -m unittest discover -s tests
```

Le téléchargement du dépôt utilise un accès en lecture seule. La suite tourne
ensuite sans réseau dans un espace réseau Linux isolé, sans secret ni appel
réel aux fournisseurs. Les tests de publication utilisent des dépôts Git locaux.
La commande locale seule ne crée pas cette isolation.

Les 18 décisions des trois horizons doivent apparaître une fois chacune.
Tout faux négatif et tout faux positif absent de `known_fp` font échouer le
test. Une erreur connue peut disparaître. Par exemple, corriger la négation
et laisser passer la durée erronée déclenche `weekly/chiffres/reject FP`,
même avec cinq faux positifs au total.

Quand une correction est confirmée, retirer sa dérogation de `known_fp`
dans la même demande pour détecter son retour. Cette mise à jour est manuelle.
Pour une nouvelle paire, compléter aussi `axes` et vérifier la couverture des
deux variantes. Ne pas relever le seuil pour faire passer une régression.

## Ce que mesure le rapport

Les deux modes utilisent le calendrier de l'édition, le catalogue, les règles de
rédaction, le contrôle des preuves et l'éligibilité hebdomadaire de production.
Une page hors période est écartée avant vérification. La sélection finale d'une
édition entière, les recherches, la qualité de la prose et le classement des
sujets ne sont pas évalués.

- **Hors ligne**. La référence lexicale exige au moins un mot significatif commun
  entre la phrase et chaque passage cité (fonction `event_memory.words`).
  Elle propose les passages entiers comme preuves, avec la provenance annotée et
  sans inférer la sensibilité. Les contrôles de production peuvent ensuite les
  refuser, notamment pour un chiffre manquant ou un impact sans corroboration.
  Ce score mesure cette combinaison et ne prédit pas celui du vérificateur.
- **Sémantique**. Hors CI, `python3 scripts/evaluate.py --semantic` consomme du quota et requiert la CLI de
  vérification de production déjà authentifiée. Elle transmet les affirmations,
  les pages lisibles des groupes concernés, y compris les pages non citées, et
  le contexte hebdomadaire au service externe. Le script reprend la projection
  de `watchtower.synthesize`, les consignes de vérification et l'appel
  `watchtower.structured` sans outils. Les variantes passent dans des requêtes
  distinctes avec des identifiants neutres. Les réponses attendues, justifications
  et rôles annotés restent locaux. Une panne interrompt la mesure sans repli.
  Revoir cette projection si le protocole de production change.

## Premier relevé

| Mode | TP | TN | FP | FN |
| --- | ---: | ---: | ---: | ---: |
| Hors ligne | 9 | 4 | 5 | 0 |
| Sémantique, un passage réel | 8 | 9 | 0 | 1 |

Le mode hors ligne laisse passer la négation, l'unité, la contradiction, la
portée et la promesse. Sur les 18 cas, 17 ont été soumis au vérificateur en
six appels. La date de la page restante suffit à la disqualifier. Le seul
FN observé vient du mensuel. Le retour du dirigeant a échoué au contrôle de
corroboration après classement sensible. L'annotation retient la décision
officielle comme preuve suffisante. Ce choix se discute et les résultats
peuvent varier entre passages. La petite taille du
corpus et le choix ciblé des difficultés empêchent d'estimer un taux d'erreur
sur les éditions réelles.

## Lire ou étendre les annotations

Chaque horizon indique la date de publication. Les pages pointent vers une
ligne de l'édition et une URL citée sur cette ligne. Les deux sont contrôlées
localement, y compris pour l'édition antérieure du suivi. Les références
numérotent les pages de la paire à partir de 1. Le champ `why` motive la
distinction. Pour ajouter une paire, indiquer sa rubrique, son type, ses pages,
les deux variantes et la justification, puis réexaminer les mesures et les tests.

Les archives servent de points de départ, sans garantie de vérité externe.
Les textes des cas et de la couverture antérieure sont réécrits pour l'exercice.
Aucun passage n'est une citation de la page liée. Le champ `origin` distingue
une reformulation de l'archive et une situation synthétique. Les dates de page,
la voix des éditeurs et les rôles sont des paramètres du scénario. Les audits
indépendants simulés, en particulier, ne doivent jamais être attribués aux sites
cités. Ne pas ajouter de données privées ni d'extraits longs.
