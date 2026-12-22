# Quand une page devient lisible

Le [lecteur](../scripts/sources.py) analyse une seule fois les 600 000 premiers
octets HTML. Il ne suit ni redirection ni lien de la page. Il sépare les articles
du reste du document, reconnaît aussi les conteneurs `articleBody` et garde
entre 80 et 3 000 caractères normalisés. Les scripts ne fournissent aucun texte.
Une page vide ou tronquée avant son contenu reste inutilisable.

Les [dates](../scripts/publication.py) explicites de publication en tête de
document sont prioritaires. À défaut, le lecteur examine les articles JSON-LD
de premier niveau ou du graphe, les microdonnées de publication et deux formes
d’en-tête OpenAI observées avant le titre. Sur le site des rapports de sécurité,
le libellé « Published » est requis. Un horodatage avec décalage donne le jour
à Paris. Une date civile reste telle quelle. Si plusieurs jours subsistent
au même niveau, la page reste sans date. Une modification, une date générique,
un événement ou un lien voisin ne suffit pas. Ces indices restent déclaratifs.

Le balisage ne permet pas toujours de distinguer un corps de texte d’un renvoi.
Sous un titre externe, la reprise d’un corps daté sans balisage principal exige
une date de page concordante et aucun intertitre, même dans un lien. Des corps
légitimes peuvent donc rester vides. À l’inverse, un premier article non daté
plus long que le texte principal peut être une carte voisine. Ce risque subsiste
quand ni le titre ni le balisage ne permettent d’identifier l’article.

## Rejeu des hebdos de décembre 2026

Le 22 décembre, on a repris les URL principales et secondaires des entrées
`kept` des recherches validées des [14](../raw/weekly/2026-12-14/research.validated.json)
et [21](../raw/weekly/2026-12-21/research.validated.json) décembre.
Après dédoublonnage par édition, on a retenu celles classées `à_lire` par
`claims.page_info` pour un fait, hors github.com. Pour chaque URL, une seule
lecture avec `read_page`, puis rejeu de la même réponse dans `check_url` et
`page_info`, avant changement (`0fb1311`) et après. Les fenêtres vont du 7 au
13 et du 14 au 20 inclus. La mesure porte sur les pages disponibles lors du
relevé. Les réponses et les extraits ne sont pas publiés.

| Édition | URL | Lisibles avant | Gains | Pertes | Lisibles après |
| --- | ---: | ---: | ---: | ---: | ---: |
| 14 décembre | 136 | 85 | 5 | 1 | 89 |
| 21 décembre | 148 | 89 | 8 | 3 | 94 |
| Total | 284 | 174 | 13 | 4 | 183 |

- Neuf gains viennent des deux en-têtes OpenAI. MIT News, Magenta et deux
  pages de Data Center Dynamics balisent explicitement la publication.
  La page de lancement de GPT-6.3 Astra reste sans date exploitable.
- Quatre pages perdent leur date. KQED la fournissait dans un état JavaScript,
  deux pages Yahoo désignaient une autre URL en JSON-LD et les métadonnées
  de The Star donnaient deux jours différents à Paris.
- Après changement, 28 pages ont du texte sans date. Les 55 indisponibles,
  3 hors période et 15 vides restent dans leurs catégories. Pour certaines
  pages vides, seule la tête du document tient dans la limite de lecture.
  Sur la page DeepMind consacrée aux kinases, le texte principal remplace
  93 caractères de liens voisins et atteint la limite de 3 000 caractères.

Le [test hors ligne](../tests/test_sources.py) reproduit les structures avec du
texte synthétique. Le nombre de pages lisibles ne mesure ni les affirmations
prouvées ni l’indépendance des sources. Le brouillon de référence de 355 mots
comptait 14 rejets pour corroboration absente sur 30 propositions. Le rejeu
ne permet pas de déduire combien de ces rejets changeraient.
