# watchtower

Veille sur l'intelligence artificielle, en français : IA générative surtout, mais aussi modèles,
hardware, logiciel, sociétés, recherche et régulation.

> **Les textes de ce dépôt sont générés automatiquement par IA**, sans relecture humaine
> systématique. Chaque information renvoie à sa source : vérifiez-la avant de la reprendre.
> Une erreur ? [Ouvrez une issue](https://github.com/Guillaume-Lombardo/watchtower/issues).

## Les éditions

| Newsletter | Dossier | Parution | Contenu |
|---|---|---|---|
| **ai-weekly** | [`weekly/`](weekly/) | chaque lundi vers 7 h (heure de Paris) | l'actualité de la semaine précédente, du lundi au dimanche |
| **ai-monthly** | [`monthly/`](monthly/) | le 1er de chaque mois | synthèse du mois précédent : tendances, chiffres, ce qui monte et ce qui retombe |
| **ai-yearly** | [`yearly/`](yearly/) | vers le 20 décembre | rétrospective de l'année et analyse d'impact : ce qui semblait important sans l'être, ce qui semblait annexe et a compté |

Les fichiers sont nommés `AAAA-MM-JJ_<newsletter>.md`, d'après leur date de parution. Première
édition : ai-weekly du 23 novembre 2026.

## Méthode

0. **Relevé des tendances X.** Avant chaque recherche hebdomadaire ou complémentaire, le script
   tente de lire les pages tendances proposées. Il garde celles de la période dont le titre ou la
   description contient des termes associés à l'IA. Le journal et la Méthode signalent un échec,
   une réponse manquante, un relevé vide, zéro tendance retenue ou au moins 50 % de propositions
   sans métadonnées ou indisponibles. La recherche continue avec les pistes disponibles.
1. **Recherche.** Jusqu'à deux fournisseurs reçoivent les mêmes consignes et les mêmes pistes.
   Deux noms dans `found_by` indiquent qu'ils ont proposé la même URL principale après
   normalisation. Cela ne garantit ni deux sources indépendantes ni l'exactitude du résumé.
   Les recherches regardent aussi X (Twitter) pour repérer les sujets qui font parler : chaque
   sujet porte une estimation de sa discussion sur X (`x_buzz`), et l'hebdo a une section « Ce qui
   fait parler sur X ». C'est un avis des assistants sur ce qu'ils ont vu, pas une mesure : le
   pipeline n'a pas accès à l'API de X. Les tendances qu'aucun sujet sourcé ne cite sont
   publiées dans `raw/` et comptées dans la section « Méthode ».
2. **Contrôle des liens.** Le script écarte les liens invalides ou classés morts et les pages
   datées hors de la fenêtre admise (trois jours avant et un jour après, jusqu'à soixante jours
   avant pour l'impact). Il distingue les pages lues et datées de la période, celles dans la
   marge, les pages lues sans date et celles qu'il n'a pas pu lire (blocage, panne). Ces deux
   derniers cas restent admissibles. Sur X, seuls les posts et les tendances sont acceptés,
   avec la date de leur identifiant. Une tendance doit avoir passé le filtre IA lors de sa
   lecture ou de son archivage, et ne suffit jamais à établir un fait ou un impact.
3. **Synthèse.** Un assistant rédige l'édition à partir des seuls sujets retenus. Le script refuse
   toute édition qui cite un lien absent des sujets vérifiés.
4. **Traçabilité.** Les réponses brutes reçues, les sujets retenus et les sujets
   écartés (avec la raison) sont publiés dans [`raw/`](raw/). Chaque édition se termine par une
   section « Méthode » qui donne ces chiffres et la version des prompts utilisée.

L'édition mensuelle part des éditions hebdomadaires du mois, complétées par une recherche sur les
jours qu'aucune ne couvre. La rétrospective part des archives de l'année et d'une recherche
d'impact dédiée, qui confronte pour chaque sujet la perception de l'époque (source d'alors et
tendances X archivées dans `raw/`) et l'impact constaté (source récente).

Les limites sont celles de l'outil : une IA peut mal résumer une source, rater un sujet ou en
surestimer un autre. Le contrôle automatique ne garantit ni l'accessibilité de chaque lien, ni sa date,
ni l'exactitude du texte.

## Contenu du dépôt

| Chemin | Rôle |
|---|---|
| [`prompts/`](prompts/) | prompts de recherche et de synthèse, versionnés |
| [`schemas/`](schemas/) | format JSON imposé aux recherches |
| [`scripts/watchtower.py`](scripts/watchtower.py) | le pipeline : recherche, vérification, synthèse, publication |
| [`raw/`](raw/) | sorties brutes et vérifications de chaque passage |
| [`tests/`](tests/) | tests du pipeline (`python3 -m unittest discover -s tests`) |

Un passage quotidien à 4 h 30 (heure de Paris) lance `python3 scripts/watchtower.py due`, qui
produit ce qui est attendu ce jour-là et rattrape un passage manqué. On peut aussi lancer une
édition à la main :

```sh
python3 scripts/watchtower.py due --dry-run          # ce qui serait produit aujourd'hui
python3 scripts/watchtower.py weekly --no-push       # l'hebdo de la semaine, écrit sans commit ni push
python3 scripts/watchtower.py monthly --date 2026-12-01 --providers claude
```

Les brouillons (`--no-push`, y compris avec `--force`) et leurs données restent dans un dossier
unique sous `runs/`. Les synthèses lisent les archives de `origin/main`, sans reprendre de brouillon,
même pendant le même `due --no-push`. Utilisez `--force --no-push` pour simuler une édition existante.

Avant publication, le script enregistre sous `runs/` les chemins et les SHA-256 des fichiers
générés, avec une empreinte du manifeste dans les métadonnées locales du checkout. Conservez
ces deux emplacements pour reprendre après une panne Git sans relancer les recherches.
Les résidus non suivis sont mis de côté dans `runs/quarantine-*/`. Une divergence sur des fichiers
suivis ou un commit sortant sans attestation valide exige une intervention manuelle.
Si deux passages publient la même édition depuis des copies différentes et que la synchronisation
échoue, comparez le commit local à la version publiée avant de retirer le doublon local.

Prérequis : Python 3.11 ou plus récent (bibliothèque standard seulement), les CLI `codex` et
`claude` authentifiées, `git` avec droit de push.

## Licence

- Les textes (éditions, prompts) sont sous licence
  [Creative Commons Attribution 4.0 International](LICENSE) (CC BY 4.0).
- Le code (`scripts/`, `tests/`, `schemas/`) est sous [licence MIT](LICENSE-CODE).
- Les articles et pages cités restent la propriété de leurs auteurs et éditeurs : les éditions n'en
  donnent que des résumés reformulés et des liens.
