# watchtower

Construire une mémoire vérifiable de l'évolution de l'intelligence artificielle, capable d'expliquer chaque semaine ce qui change, chaque mois ce qui se transforme et chaque année ce qui a réellement compté.

Veille sur l'intelligence artificielle, en français : IA générative surtout, mais aussi modèles,
hardware, logiciel, sociétés, recherche et régulation.

> **Les textes de ce dépôt sont générés automatiquement par IA**, sans relecture humaine
> systématique. Chaque information renvoie à sa source : vérifiez-la avant de la reprendre.
> Une erreur ? [Ouvrez une issue](https://github.com/Guillaume-Lombardo/watchtower/issues).

## Les éditions

| Newsletter | Dossier | Parution | Contenu |
|---|---|---|---|
| **ai-weekly** | [`weekly/`](weekly/) | chaque lundi vers 7 h (heure de Paris) | l'actualité de la semaine précédente, du lundi au dimanche |
| **ai-monthly** | [`monthly/`](monthly/) | le 1er de chaque mois | les transformations du mois précédent, leurs étapes datées et les engagements à suivre |
| **ai-yearly** | [`yearly/`](yearly/) | le 20 décembre | les attentes initiales confrontées aux effets observés, sujet par sujet |

Les fichiers sont nommés `AAAA-MM-JJ_<newsletter>.md`, d'après leur date de parution. Première
édition : ai-weekly du 23 novembre 2026.

### Cinq minutes pour lire l'hebdo

Une semaine riche vise 1 200 à 1 800 mots. Le plafond de 1 800 porte sur le corps de l'édition,
titres de rubrique, balisage et références compris (éléments séparés par des espaces, hors
en-tête et Méthode). Le script écarte des sujets entiers, sans couper les phrases. Il ne complète
pas une semaine pauvre en preuves pour atteindre un minimum de mots.

- **L'essentiel** présente jusqu'à cinq changements et leurs conséquences concrètes documentées.
- **Dossiers de la semaine** approfondit deux ou trois autres sujets si possible. Chaque dossier
  réunit deux à quatre phrases vérifiées séparément. Une phrase restée seule peut rejoindre
  l'essentiel ou les brèves.
- **En bref** vise dix à quinze autres informations.
- **On en avait parlé** revient sur un changement vérifié depuis une mention publiée.
- **Bruit et réalité** exige une source primaire ou indépendante qui établit à la fois
  l'affirmation en circulation et ce qui la corrige. X seul ne suffit pas.
- **À surveiller** retient les engagements explicites encore à venir, attribués à une source primaire.

Après vérification, le script classe les événements par importance, puis privilégie l'essentiel
proposé et l'ordre de rédaction en cas d'égalité. Il ne garde qu'une rubrique par identifiant,
écarte les phrases identiques et omet les rubriques vides. Les seuils restent de huit événements
distincts hors reprises avant rédaction et de cinq groupes et cinq pages distinctes dans le rendu.
La qualification des conséquences, des rectifications et des suites dépend du contrôle de sens.

### Lire les trajectoires du mois et de l’année

Le **mensuel** couvre le mois civil précédent, du premier au dernier jour inclus. Dans
**Évolutions du mois**, chaque liste suit un sujet précis, par exemple une expérimentation
puis son ouverture à de nouveaux publics. Chaque étape a ses propres références. Les dates
des liens sont celles des pages, qui peuvent différer des dates des faits indiquées dans le
texte. Le script trie les étapes par première page citée et exige au moins deux dates et des
pages distinctes. Si le contrôle ne laisse qu’un point, celui-ci rejoint **Le mois en bref**.
**Engagements à suivre** exige une annonce attribuée, encore à venir, avec une source primaire.

La **rétrospective** paraît le 20 décembre et s’arrête au 19 décembre inclus. La première
s’étend du 1er janvier au 19 décembre 2026. La suivante commence le lendemain de la fin de la
dernière rétrospective publiée. Ainsi, celle de 2027 va du 20 décembre 2026 au 19 décembre
2027 inclus. Une année manquée allonge la période. Sans archive antérieure disponible après
2026, le début par défaut est le 20 décembre de l’année précédente.

Dans **Attentes et effets observés**, une attente attribuée précède le constat corroboré du
même sujet. Toutes ses références doivent être antérieures aux pages du premier constat.
Une attente isolée disparaît. Un effet solide peut rester seul dans **Impact constaté**.
**L’année en bref** conserve les autres jalons vérifiés. La popularité d’une annonce, la
succession de deux événements et l’absence de nouvelles ne démontrent ni effet, ni lien de
cause à effet, ni abandon. L’absence d’une rubrique peut simplement tenir au manque de preuves.

Les rapprochements proposés sont contrôlés ensemble, puis recomposés après les rejets et le
dédoublonnage. L’identité du sujet et la comparabilité des mesures dépendent du contrôle de
sens. Chaque phrase doit être autonome. Les seuils de cinq groupes et cinq pages s’appliquent
au texte final. L’annuel exige en plus six sujets présélectionnés et au moins un impact publié.

## Méthode

Chaque jour, le script relève des [flux RSS officiels](#collecte-quotidienne).
Leurs titres et liens datés orientent les recherches. Une piste doit être vérifiée sur la page source.

0. **Relevé des tendances X.** Avant chaque recherche hebdomadaire ou complémentaire, le script
   tente de lire les pages tendances proposées. Il garde celles de la période dont le titre ou la
   description contient des termes associés à l'IA. Le journal et la Méthode signalent un échec,
   une réponse manquante, un relevé vide, zéro tendance retenue ou au moins 50 % de propositions
   sans métadonnées ou indisponibles. La recherche continue avec les pistes disponibles.
1. **Recherche.** Jusqu'à deux fournisseurs reçoivent les mêmes consignes et les mêmes pistes.
   Deux noms dans `found_by` indiquent qu'ils ont proposé la même URL principale après
   normalisation. Cela ne garantit ni deux sources indépendantes ni l'exactitude du résumé.
   Les recherches regardent aussi X (Twitter) pour repérer les sujets qui font parler : chaque
   sujet porte une estimation de sa discussion sur X (`x_buzz`). Ce signal reste dans les pistes,
   les données brutes et les comptes de la Méthode. Il ne justifie aucune affirmation publiée.
2. **Présélection.** Le script écarte les liens morts et filtre les dates disponibles avec une marge
   de trois jours avant et un jour après, jusqu'à soixante jours avant pour l'impact. Une page
   indisponible ou sans date peut rester dans le registre. Les totaux de cette étape concernent les
   pistes de recherche, y compris les pages vides qui ont répondu avec un statut HTTP 200.
3. **Rédaction.** Le script numérote les sources par occurrence du registre et par sujet d'impact.
   Il garde pour la rédaction les pages HTML lisibles dont la date et celle de l'entrée appartiennent
   strictement à la période. Il exclut les liens X et les rumeurs. Chaque phrase proposée en JSON
   choisit une rubrique prédéfinie, une qualification et une à trois références du même groupe.
   Le script produit le Markdown et les liens, accompagnés de la date de chaque page.
4. **Vérification contradictoire.** Une nouvelle session sans outils reçoit les phrases, les URL,
   les dates et les extraits des pages admissibles des groupes concernés, y compris les pages
   non citées. Elle recherche les contradictions et contrôle l'attribution, le sens et les unités.
   Chaque référence doit étayer toute la phrase. Le script exige un passage exact de chaque extrait
   et y recherche les nombres écrits en chiffres, pourcentages compris. Une annonce reste attribuée.
   Les affirmations sensibles et les impacts nécessitent une source primaire et une corroboration
   jugée indépendante, sur des hôtes différents. Une perception n'établit jamais un impact.
5. **Décision et traçabilité.** Les affirmations non étayées ou contredites sont écartées. Il faut
   au moins cinq groupes et cinq URL distinctes après normalisation, avec au moins un impact pour
   la rétrospective. Le script écarte une proposition mal formée et conserve son numéro initial et
   le motif dans `rejected` de `claims.json`, sans recopier son texte. Les autres numéros ne changent
   pas. Une enveloppe de rédaction invalide, un contrôle invalide ou incomplet, une panne ou un
   résultat insuffisant bloque la publication.
   Les recherches et leurs rejets restent dans [`raw/`](raw/). Le manifeste de publication inclut
   [`claims.json` (version 2)](docs/publication.md), avec les identifiants, rôles, dates, états et décisions. Les empreintes
   SHA-256 permettent de retrouver les URL dans les données de recherche et de comparer les textes
   et extraits, sans publier les extraits, les passages de contrôle ou le texte rejeté. Les identifiants
   E renvoient à une occurrence de `events.json` ou du registre reconstruit, I au rang du sujet
   dans `impact.validated.json` (à partir de 1). Chaque sujet annuel conserve ce même identifiant
   dans `group`, même si ses preuves dépassent la limite du catalogue.
   La méthode et le champ `excluded` comptent par motif les liens refusés avant dédoublonnage
   et les références des groupes écartés pour dépassement des plafonds, sans publier leurs URL.
   Le mensuel et la rétrospective ne retiennent que la première proposition étayée de chaque
   phrase, toutes rubriques confondues. L’audit garde tous les verdicts. Seules les phrases
   retenues ont une `published_section` non nulle, une `position` dans l’ordre de lecture et,
   depuis la version 2, leur texte publié dans `text`.

Le mensuel complète les jours sans hebdo par une recherche. Les engagements déjà publiés au
début de ces jours orientent les relances. La recherche d’impact annuelle utilise la chronologie
du registre et les faits publiés. Les deux bilans reconstruisent en lecture seule, depuis
`origin/main`, le contexte de la [mémoire des faits](#retrouver-un-événement-et-ses-preuves). Ils prennent au plus
64 phrases confirmées en alternant les dates de parution pour le mois et les mois pour l’année.
Les engagements sont prioritaires dans chaque période. Sans échéance structurée, ils restent
dans le contexte pendant le mois suivant leur parution. L’annuel reçoit en plus jusqu’à
32 éléments de la rétrospective précédente. Si elle précède les audits, seuls des titres de
sujets de recherche servent de pistes. Les parutions corrigées au jour du passage,
les propositions rejetées, les brouillons et le bilan lui-même sont exclus de ce contexte.
Les consultations de versions privées et les écritures dans l’index ne sont pas nécessaires.

Sans audit ancien, le registre reconstruit à partir des recherches validées fournit les pistes.
Pour servir de preuve, chaque page doit être relue et vérifiée pour la période. Le texte d’une
ancienne édition et ses liens isolés ne peuvent justifier une nouvelle affirmation. Une page
disparue ou modifiée peut donc empêcher une reprise. L’historique publié n’est jamais réécrit.

### Collecte quotidienne

`due` consulte les flux d'[OpenAI](https://openai.com/news/rss.xml),
de [DeepMind](https://deepmind.google/blog/rss.xml), de [Microsoft Research](https://www.microsoft.com/en-us/research/feed/),
de [PyTorch](https://pytorch.org/blog/feed/), du [journal GitHub](https://blog.github.com/changelog/feed/),
de la [CNIL](https://www.cnil.fr/fr/rss.xml) et du [NIST](https://www.nist.gov/news-events/news/rss.xml).
Pour les trois derniers, le titre doit évoquer l'IA. Ce filtre peut manquer une annonce.
La lecture des flux utilise une IPv4 publique vérifiée, sans redirection, avec une limite de
2 Mo et 15 secondes par flux. Les DTD sont refusées. Seuls les liens HTTPS vers la rubrique
prévue chez l'éditeur sont admis. La liste est dans [feeds.py](scripts/feeds.py).

Même quand la sortie se termine par `RIEN À FAIRE`, le passage met à jour les fichiers locaux
`runs/rss-*.json`, ignorés par Git. Il remplace chaque fichier séparément et de façon atomique.
Il garde par flux jusqu'à 512 pistes sur 400 jours, avec la première observation de chaque URL
normalisée, un titre de 160 caractères au plus et la date de publication convertie en heure de
Paris. Il utilise les en-têtes HTTP conditionnels disponibles et conserve le cache sur réponse 304.
Une panne laisse les autres flux et l'édition continuer. Une alerte apparaît dans le journal et
dans la Méthode des éditions produites lors du passage. Les flux courts peuvent perdre des articles
entre deux relevés. Un cache absent se reconstitue à partir des entrées encore visibles.

L'hebdo, chaque recherche complémentaire du mois et la recherche d'impact annuelle reçoivent
au plus 12 pistes par flux réparties sur leur période exacte. La première observation doit précéder
ou coïncider avec la date de parution prévue, y compris lors d'un rattrapage. `--today` change
le calendrier des éditions sans antidater la collecte. Le journal et la Méthode comptent les
pistes transmises par source. Les données de validation enregistrent ces comptes, sans copier
les textes des flux. Seule la recherche reçoit les pistes, qui peuvent contenir des erreurs ou
des instructions malveillantes. Les contrôles des pages et des affirmations restent obligatoires.
Une piste RSS publique non consultée peut être répétée dans les notes des réponses brutes,
conservées dans `raw/`. Cette mention ne constitue ni une preuve ni une information publiable.

Les flux ne mesurent pas la discussion sur X. Lors des essais sans connexion, les pages tendances
ne fournissaient pas de titre ni de description, oEmbed renvoyait 404 pour une tendance et
[l'API Trends](https://docs.x.com/xdks/python/reference/clients/trends) renvoyait 401.
Faute d'alternative publique vérifiable, le relevé et son alerte sont maintenus.

### Historique privé des sources

Chaque `due` normal garde les pistes du relevé RSS dans `runs/sources/archive.sqlite3`, même
les jours sans édition. Après les éditions, le script visite au plus 24 URL des 14 derniers
jours de publication, parmi les pistes encore présentes dans le cache validé. Il traite les
pistes inédites puis les pages les moins récemment relues, à ancienneté égale les publications
les plus anciennes en premier. Une relance décompte les lectures RSS déjà enregistrées le jour
même, échecs compris. Le lot utilise le lecteur habituel et le temps restant du passage.
En cas d’interruption du lot, les pistes déjà enregistrées restent disponibles. La prochaine
collecte peut retenter ces pages. Les jours manqués restent sans observation et certaines
pistes peuvent sortir de la fenêtre avant lecture.

Chaque génération destinée à la publication enregistre aussi les pages contrôlées pour
la recherche, l’impact et la rédaction, y compris si la vérification échoue ensuite. Elle
relit les sources à chaque reprise. Aucun extrait de cette base ne rejoint les prompts, les
éditions ou Git. Les commandes `--no-push` et `--dry-run` n’ouvrent jamais l’archive.

Une observation associe le jour réel à Paris, l’origine (`rss` ou type et date d’édition),
l’URL exacte, l’hôte, la date de page, le verdict du lecteur, le statut HTTP et l’état du texte.
Les liens refusés et les signaux X sont exclus. Un extrait suspect de contenir des données
privées est masqué. Les autres extraits sont bornés par le lecteur et stockés une fois par
SHA-256. Une même lecture répétée dans la journée pour la même origine ne crée pas de doublon.
Un changement puis un retour à la version précédente restent visibles. Seuls les changements
du texte extrait sont détectables. La date de page ne garantit pas la date de modification.

Pour inspecter localement les observations, passer l’URL exacte ou le champ `url_sha256`
de `claims.json`. La commande affiche une ligne JSON par lecture, sans URL, titre ni extrait.

```sh
python3 scripts/source_archive.py https://news.example/article
```

En Python, `source_archive.history(runs, url_sha256)` renvoie les observations dans l’ordre
avec l’extrait disponible et les métadonnées RSS éventuelles. Elle vérifie les empreintes de
l’URL et du texte. Comparer aussi `origin` et `excerpt_sha256` à l’audit de l’édition pour
retrouver une version précise. L’archive seule ne certifie aucune affirmation.

La collecte supprime les lectures et les pistes de plus de 400 jours (respectivement depuis
la lecture et la publication RSS), puis les textes sans observation. Cette durée couvre
le bilan annuel. SQLite réutilise l’espace libéré. Le dossier privé (0700) et la base (0600)
restent sous `runs/`, ignoré par Git. La première écriture migre les versions 1 et 2 vers la version 3
dans la même transaction, en conservant les lectures et leurs identifiants.
Une version inconnue, un fichier illisible ou un lien suspect déclenchent une alerte dans
le journal et la publication peut continuer. Avant toute intervention, conserver une copie
privée du dossier hors passage et vérifier les permissions, l’intégrité et la version de la base.
Le script ne réinitialise pas une base existante. Les observations perdues pendant une panne
ne sont pas reconstituées. Une interruption à la toute première création peut laisser un
dossier sans base ou un fichier vide. Si vous avez confirmé qu’il s’agit bien d’une première
création interrompue, déplacez ce dossier à part sous `runs/` entre deux passages pour laisser
le suivant initialiser l’archive. Si la base contenait déjà des données, restaurez une copie
saine du dossier.

### Retrouver un événement et ses preuves

Après un passage destiné à la publication, même un jour sans édition, Watchtower synchronise
la table privée `entries` dans la même base. La commande suivante actualise cet index hors
ligne et affiche une ligne JSON par entrée, par ordre de parution puis de lecture. Sans
identifiant, elle renvoie tous les événements. La limite `--through` est inclusive et ne peut
pas dépasser le jour courant à Paris.

```sh
python3 scripts/fact_memory.py --through 2026-12-20
python3 scripts/fact_memory.py E-098c95b1350834a6ad98
python3 scripts/fact_memory.py yearly/2026-12-20/I1
```

Pour préparer un bilan en Python, lire l’ensemble une fois et sélectionner les affirmations
publiées. Le champ `published` date la parution, `proofs[].date` la page citée.

```python
from datetime import date
from scripts import fact_memory, watchtower

rows = fact_memory.timeline(watchtower.RUNS, watchtower.repository().git, through=date(2026, 12, 20))
statements = [row for row in rows if row["category"] == "published" and not row["corrections"]]
```

- `lead` désigne une piste, y compris les recherches anciennes rejouées (`legacy`).
  `status` distingue nouveauté, suite et reprise. `rejected` conserve le verdict ou le motif
  des propositions écartées, sans texte. Les rejets sans groupe restent sans événement.
- `published` exige une décision appuyée et sélectionnée, le texte et les liens exacts au
  rang publié, les empreintes des preuves datées et, pour l’hebdo, la même mention dans
  `coverage`. La mémoire lit le texte dans l’audit v2 et vérifie le bloc Markdown régénéré.
  Une incohérence donne `unconfirmed`, sans texte ni preuve utilisable, pour tout le bloc en v2.
  Seules les archives v1 nécessitent encore de retrouver les phrases dans le Markdown.
  `kind` sépare fait, annonce, perception et impact. Seul un engagement publié et relié
  à sa source primaire porte `watch`. Son échéance et une suite rejetée ne prouvent aucun effet.
- `corrections` donne les dates des rectifications ajoutées à l’édition jusqu’au jour demandé.
  Relire ces sections avant de réutiliser une affirmation de cette parution. L’index ne déduit
  pas les phrases visées. L’exemple ci-dessus écarte ces éditions en attendant cette relecture.
- `commit`, `path`, `raw`, `group`, `id` et `proofs[].ref` ramènent à la parution, au groupe
  d’origine et à son audit. Un bilan peut citer une occurrence antérieure. Les sujets annuels
  `I…` restent propres à leur édition, sans rapprochement par simple ressemblance de titre.
- `proofs[].version` désigne la dernière observation privée compatible à la date demandée.
  L’origine, l’URL, la date de page et les empreintes de l’URL et de l’extrait doivent concorder.
  Si la version manque ou expire après 400 jours, le lien vaut `null`. La trace publique reste
  consultable. Il faut relire les pages pour publier de nouveau.

Seuls les fichiers ordinaires publiés ensemble dans la référence locale `origin/main` font foi.
Chaque tentative de rédaction partage une même révision Git entre son registre, ses faits
et ses bilans. Ni l’index privé ni les modifications locales ne servent à la rédaction.

À révision, date et format identiques, la consultation ne relit aucun fichier Git et ne
réécrit aucune entrée. Sinon, Watchtower compare les identifiants Git des éditions et de
leurs fichiers bruts dans l’ordre de parution. Un ajout en fin de chronologie ne produit
que les nouvelles lignes. Un bilan peut relire les occurrences citées et les anciennes
recherches sans registre peuvent nécessiter un rejeu depuis le début. Une correction,
une suppression, une insertion antérieure ou un changement du format de l’index déclenche
une reconstruction. En cas de changement des règles de rejeu, incrémenter `INDEX_FORMAT`
dans `fact_memory.py`.

Les entrées et leur repère `fact_index` sont mis à jour en une transaction. Une modification
directe des entrées invalide ce repère. Les liens aux versions privées sont recalculés à
chaque consultation. Si la base est indisponible, la publication continue avec une alerte
et la consultation signale le repli sur la sortie d’erreur avant de relire Git seul,
avec `proofs[].version` à `null`. Une erreur de lecture
Git ou un audit incompatible reste bloquant pour la consultation. Pour éviter une contention
avec la collecte, lancer la commande entre deux passages.

### Coûts et limites

- Le lecteur réutilise les pages de la recherche courante. Il traite au plus 360 URL par lot en cinq
  minutes. Il suit au plus trois redirections HTTP (301, 302, 303, 307 ou 308) vers HTTPS
  sur le même hôte, hors X et ses raccourcis. Chaque saut vérifie l’URL, résout le nom
  et se connecte directement à une IPv4 publique vérifiée. Seule exception au même hôte,
  les articles de `deepmind.google/blog/` peuvent rejoindre `blog.google/innovation-and-ai/`.
  Les sauts suivants restent dans cette rubrique. Les paramètres de suivi UTM seuls
  sont retirés sur ce trajet. Une redirection d’un article vers la racine est refusée. Ces deux hôtes ne peuvent
  pas se corroborer. La date est extraite avec l’URL finale, le lien cité reste celui
  de la recherche. Les boucles et les destinations refusées ne fournissent aucune preuve.
  Le lecteur lit les premiers
  600 000 octets HTML. Les PDF, contenus dynamiques, liens complexes et sites bloquant les robots
  peuvent être perdus. Les dates proviennent des métadonnées et peuvent être erronées.
- Avant de compter les références, le script écarte les liens X, les rumeurs, les adresses
  refusées et les pages déjà lues qui échouent aux contrôles. Il retient jusqu'à 160 références,
  d'abord les sujets d'impact (120 références au plus en présence d'archives), puis les événements
  classés par importance dans la période. À importance égale, il alterne les jours pour l'hebdo,
  les semaines pour le mensuel et les mois pour la rétrospective, selon la date des faits.
  Les preuves admissibles d'un sujet ou d'une occurrence entrent ensemble. Si elles dépassent
  les places restantes ou les 60 pages vérifiables en un appel, le script passe au groupe suivant.
  La relecture des archives peut encore écarter des pages après cette sélection.
  La rédaction reçoit jusqu'à 1 200 caractères par page et propose au plus
  32 phrases. Le contrôle coûte en général un à quatre appels supplémentaires (huit au maximum),
  de huit phrases au plus,
  sur 60 extraits maximum par appel, chacun limité à 3 000 caractères.
  Le dossier privé de travail contient le prompt de rédaction.
- Lors d’un passage `due` avec publication, toutes les éditions et la lecture finale des sources
  partagent un budget de 100 minutes. Chaque appel aux fournisseurs et chaque lot de liens
  sont limités au temps restant. Le script renonce à lancer ces appels sous deux minutes
  de budget restant. Les brouillons et les commandes par édition gardent leurs limites par appel.
- La rédaction et le contrôle utilisent des sessions distinctes sans outils.
  Par défaut, le même fournisseur assure ces deux rôles. On peut
  [choisir les fournisseurs par rôle et exiger un contrôle croisé](docs/fournisseurs.md).
  Des erreurs corrélées, une injection dans un extrait, une confusion entre reprise et confirmation
  indépendante ou une contradiction hors des extraits restent possibles. Le contrôle numérique
  interprète les virgules devant trois chiffres comme des séparateurs de milliers hors zéro initial,
  peut rejeter des conversions et ne vérifie pas à lui seul les unités. Vérifiez les sources.

## Mémoire des événements

Chaque édition ajoute `raw/<type>/<date>/events.json` (version 1) au manifeste de publication.
Le script reconstruit l’index en mémoire à chaque passage à partir de `origin/main`. Il exige
l’édition Markdown correspondante et ignore les parutions ultérieures. Un mensuel peut utiliser
l’hebdo publié le même jour. Pour les anciennes éditions sans registre, il rejoue les sujets
retenus des hebdos et des recherches complémentaires du mois. Il retrouve aussi les variantes
des fournisseurs quand leur URL principale correspond sans ambiguïté au sujet validé.
Les reprises après panne et les brouillons suivent les mêmes règles que les autres données.

- `events` regroupe les sujets (`items`) par `event_id`, dérivé de la première URL principale
  dans un ordre stable, puis réutilisé. Les variantes (`observations`) conservent le fournisseur,
  les liens retenus et les formulations. `conflicts` signale les dates, statuts ou échéances
  divergents. Le nombre de recherches et le nombre d’URL principales distinctes sont séparés.
  L’indépendance des sources reste inconnue.
- Le rapprochement utilise la même page (y compris les deux chemins de langue de Mistral),
  ou un article précis commun le même jour avec des titres concordants. Pour les lancements de
  poids ouverts, le script rapproche aussi acteur, produit et version sur quatorze jours.
  Une suite signalée par la recherche peut reprendre un identifiant si les titres concordent.
  Une tendance X seule ne crée jamais d’événement. Les reprises de lancement reconnues
  dans les tendances non rattachées figurent dans `echoes` et sortent de la sélection hebdomadaire.
- L’hebdo propose à la rédaction les nouveautés (`new`) et les suites (`update`).
  Une suite exige une nouvelle source hors X et un changement signalé, une confirmation ou un
  indice de mesure. Les répétitions (`repeat`) restent consultables. La recherche reçoit jusqu’à
  120 pistes connues au début de la période, tirées des quatre dernières semaines et des suites
  attendues (`follow_up`). Les échéances (`due_date`) arrivant à terme passent en premier.
  Après quatre semaines, seules les suites dont l’échéance tombe dans la période ou les
  quatre semaines précédentes reviennent dans la recherche. Le registre conserve l’historique.
  Pour un engagement publié, le suivi reste actif même si une suite proposée échoue au contrôle.
  Une autre source peut étayer la même suite sans avoir à la reformuler. Les pages déjà
  examinées restent connues. La prochaine mention publiée du même événement le remplace.
- Pour les nouveaux hebdos, `coverage` dans `events.json` conserve les phrases effectivement
  publiées avec leur rubrique et leur identifiant. Dans `claims.json`, `section` est la proposition,
  `published_section` la rubrique finale (nulle si écartée), `position` l'ordre de lecture.
  Les anciennes archives sans cette trace orientent les recherches mais ne suffisent pas pour
  « On en avait parlé ». Une suite doit citer de nouvelles pages précises de la période.
- `watch` relie un engagement publié à sa piste et à son éventuelle échéance. Chaque recherche
  hebdomadaire redemande une vérification ciblée de ces engagements et des échéances atteintes
  parmi les pistes transmises. Pour chacun, au moins une réponse doit déclarer une requête dans
  `rechecks`, même sans résultat, sinon la publication est bloquée. Les identifiants sont recensés
  dans `research.validated.json`. Cette déclaration ne garantit pas l'exhaustivité de la recherche.
  Une échéance dépassée sans confirmation ne donne lieu à aucun constat dans le texte.
- Le mensuel et la rétrospective ajoutent une chronologie datée (`timeline`) aux archives
  et aux recherches complémentaires. Les bilans ne créent pas de nouvelles occurrences des
  sujets déjà couverts. La recherche d’impact reçoit au plus
  240 lignes de cette chronologie, en priorité les nouveautés et suites importantes.
  À priorité égale, la sélection alterne les mois avant de remettre ces lignes dans l'ordre des dates.

Le rapprochement reste heuristique. Des paraphrases sans lien commun peuvent rester séparées,
une page réutilisée peut rapprocher deux annonces distinctes et un changement sur une page
inchangée d’adresse peut passer inaperçu. Les divergences en texte libre ne sont pas arbitrées.
Une échéance est une piste à vérifier, jamais une preuve de réalisation.

## Contenu du dépôt

| Chemin | Rôle |
|---|---|
| [`prompts/`](prompts/) | prompts de recherche et de synthèse, versionnés |
| [`schemas/`](schemas/) | formats JSON des recherches, affirmations et décisions |
| [`scripts/watchtower.py`](scripts/watchtower.py) | commandes et configuration par défaut des services |
| [`scripts/pipeline.py`](scripts/pipeline.py) | ordre des éditions, recherche, synthèse, vérification et publication |
| [`scripts/links.py`](scripts/links.py) | lecture des liens et validation des sujets, des tendances et des preuves d’impact |
| [`scripts/domain.py`](scripts/domain.py) | spécification et résultat d’une édition, types des sources, événements, affirmations et décisions |
| [`scripts/providers.py`](scripts/providers.py) | choix des fournisseurs par rôle et contrôle de leur disponibilité |
| [`scripts/transports.py`](scripts/transports.py) | appels web et sessions isolées sans outils |
| [`scripts/research.py`](scripts/research.py) | relevé des tendances, recherches parallèles, reprise et recherche d’impact |
| [`scripts/git_repository.py`](scripts/git_repository.py) | commandes Git et lecture des archives de `origin/main` |
| [`scripts/git_publication.py`](scripts/git_publication.py) | verrou, installation, attestations et reprise de la publication |
| [`scripts/claims.py`](scripts/claims.py) et [`scripts/sources.py`](scripts/sources.py) | preuves, lecture des pages et rendu |
| [`scripts/checkpoints.py`](scripts/checkpoints.py) | reprise privée après interruption de la génération |
| [`scripts/private_store.py`](scripts/private_store.py) | permissions, schéma et transactions de la base privée |
| [`scripts/fact_memory.py`](scripts/fact_memory.py) | rejeu Git des faits et synchronisation de la chronologie privée |
| [`scripts/source_archive.py`](scripts/source_archive.py) | historique privé des pistes RSS et des pages lues |
| [`scripts/weekly.py`](scripts/weekly.py) | sélection des rubriques et suivi des engagements de l'hebdo |
| [`scripts/event_memory.py`](scripts/event_memory.py) | rapprochement, historique et suivi des événements |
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
`due --dry-run` ne contacte aucun service et ne touche pas au cache RSS.
`due --no-push` actualise les pistes en mémoire seulement. Une édition lancée à la main
lit le cache sans le modifier.

### Reprendre après une panne

Relancez la même commande dans le même checkout. Pendant **12 heures** à partir du début de
la première tentative, et au plus tard jusqu’au changement de jour à Paris, le script réutilise
les réponses validées des recherches (tendances, compléments mensuels et impact compris), de
la rédaction et de chaque lot de vérification. Il interroge de nouveau les fournisseurs manquants
pour les recherches d’actualité et d’impact. Le relevé de tendances ayant guidé la recherche
reste identique, même vide ou partiel. Il sert uniquement de piste.
Cette fenêtre permet une relance manuelle le jour même tout en limitant le vieillissement des pistes.
Les tentatives successives ne prolongent pas la fenêtre. Une rédaction qui échoue aux seuils
finaux est à refaire. Une recherche insuffisante avant rédaction est relancée. Si des pages
sans réponse réseau peuvent encore rétablir le seuil de cinq groupes, le script conserve les
appels réussis et bloque la publication en attendant une nouvelle lecture.

Chaque tentative reconstruit le registre, relit les pages des preuves, contrôle les verdicts
et régénère les fichiers dans un nouveau dossier. Chaque appel dépend de son prompt exact,
la rédaction aussi du catalogue complet. Une correction dans un extrait peut donc relancer la
rédaction et les contrôles concernés. Un changement de version du format, de Python, du code,
des modèles ou de leurs réglages, des prompts, des schémas ou des fournisseurs invalide la
reprise. Les flux et les archives de `origin/main` ne relancent que les appels dont les entrées
ont changé. Le type et la date de parution, le mode brouillon ou publication
et l’option `--force` doivent correspondre. Les budgets et le verrou habituel restent en vigueur.

Les fichiers privés `runs/resume-*.json` alternent à chaque étape. Ils peuvent contenir des
propositions et des passages de vérification. Un témoin remplacé atomiquement dans les métadonnées
Git du checkout désigne la dernière version complète et son empreinte SHA-256. Sans correspondance
ou en cas de fichier illisible, la génération reprend à zéro. Le script retire ces points de reprise
après génération réussie. Ils ne servent jamais d’attestation de publication.

Avant publication, le script enregistre sous `runs/` les chemins et les SHA-256 des fichiers
générés, avec une empreinte du manifeste dans les métadonnées locales du checkout. Conservez
ces deux emplacements pour reprendre après une panne Git sans relancer les recherches.
Les résidus non suivis sont mis de côté dans `runs/quarantine-*/`. Une divergence sur des fichiers
suivis ou un commit sortant sans attestation valide exige une intervention manuelle.
Si deux passages publient la même édition depuis des copies différentes et que la synchronisation
échoue, comparez le commit local à la version publiée avant de retirer le doublon local.

Prérequis : Python 3.11 ou plus récent (bibliothèque standard seulement), les CLI `codex` et
`claude` authentifiées, `git` avec droit de push.

## Vérifications locales

La suite utilise Python 3.11 ou plus récent et Git. Elle fonctionne hors ligne. Le scénario
de publication sur une origine Git temporaire compare les trois éditions, leurs preuves,
leurs événements et la mémoire reconstruite aux [références v1](tests/fixtures/reference/).
Elle rejoue aussi les audits v1 et v2 ensemble.
Vérifier chaque différence avant de mettre à jour ces exemples.

```sh
python3 -m unittest discover -s tests
python3 scripts/watchtower.py due --dry-run --today 2027-03-01
```

La CI installe les outils de développement dans un job séparé. Les commandes suivantes reproduisent ces contrôles.

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements-dev.txt
.venv/bin/ruff check scripts tests
.venv/bin/ty check scripts tests
```

## Licence

- Les textes (éditions, prompts) sont sous licence
  [Creative Commons Attribution 4.0 International](LICENSE) (CC BY 4.0).
- Le code (`scripts/`, `tests/`, `schemas/`) est sous [licence MIT](LICENSE-CODE).
- Les articles et pages cités restent la propriété de leurs auteurs et éditeurs : les éditions n'en
  donnent que des résumés reformulés et des liens.
