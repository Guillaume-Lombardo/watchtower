"""Rendu Markdown déterministe, sans accès à Git, aux fournisseurs ni aux fichiers."""
from __future__ import annotations

from dataclasses import dataclass

if __package__:
    from . import weekly, retrospective
    from .domain import Catalogue, Claim, EditionSpec, citation_date
    from .edition_calendar import fr_range
    from .watchtower_config import MODEL_NAMES, REPO_URL, TREND_REASONS
else:
    import weekly
    import retrospective
    from domain import Catalogue, Claim, EditionSpec, citation_date
    from edition_calendar import fr_range
    from watchtower_config import MODEL_NAMES, REPO_URL, TREND_REASONS

# Repère du format v2. Préserver sa lecture avant de modifier ce libellé ou REPO_URL.
ISSUE = f"Une erreur ? [Ouvrez une issue]({REPO_URL}/issues)."
KINDS = {"fait": "Fait", "annonce": "Annonce", "perception": "Perception", "impact": "Impact"}


@dataclass(frozen=True)
class Entry:
    """Une ligne avec ses liens, dans sa rubrique finale et dans l'ordre de lecture."""

    section: str
    line: str
    group: str
    continued: bool


def render_line(claim: Claim, pool: Catalogue) -> str:
    links = []
    for ref in claim["refs"]:
        page = pool[ref]
        day = "/".join(reversed(citation_date(page).split("-")))
        links.append(f'[{page["host"]}]({page["url"]}), {day}')
    return f'- **{KINDS[claim["kind"]]}** : {claim["text"]} ({" · ".join(links)})'


def body(entries: list[Entry]) -> str:
    """Les rubriques et les groupes sont déjà ordonnés par la sélection éditoriale."""
    lines = []
    section = None
    groups = set()
    for entry in entries:
        line = entry.line
        if entry.section != section:
            if lines:
                lines.append("")
            section = entry.section
            lines.extend([f"## {section}", ""])
        elif section in (retrospective.CHANGES, retrospective.PAIRS) and not entry.continued:
            lines.append("")
        if entry.continued or (section == weekly.DOSSIERS and entry.group in groups):
            line = "  " + line
        lines.append(line)
        groups.add(entry.group)
    return "\n".join(lines)


def matches(original: str, entries: list[Entry]) -> bool:
    """Comparer le bloc complet régénéré, sans analyser les phrases du Markdown."""
    return original.count(ISSUE) == 1 and f"{ISSUE}\n\n{body(entries)}\n\n---\n\n## Méthode\n" in original


def header(ed: EditionSpec, title: str, subtitle: str, steps: dict[str, dict]) -> str:
    providers = sorted({p for st in steps.values() for p in st["per_provider"]})
    research = ("Recherche effectuée par " + " et ".join(providers) + "." if providers else
                "Synthèse des hebdos sans recherche complémentaire.")
    return (
        "<!--\n"
        f"type: {ed.kind}\n"
        f"newsletter: {ed.name}\n"
        f"published: {ed.published.isoformat()}\n"
        f"period_start: {ed.start.isoformat()}\n"
        f"period_end: {ed.end.isoformat()}\n"
        "language: fr\n"
        "generated_by_ai: true\n"
        "-->\n\n"
        f"# {title}\n\n"
        f"*{subtitle}*[^generation-ia]\n\n"
        "[^generation-ia]: **Texte généré automatiquement par IA**, sans relecture humaine systématique. "
        f"{research} Un script a contrôlé les liens et les dates disponibles. "
        "Vérifiez les sources avant de les reprendre. "
        f"{ISSUE}\n\n"
    )


def method_section(ed: EditionSpec, stats_by_step: dict[str, dict], missing: list[str], extra: str,
                   *, version: str, alerts: list[str], writer: str) -> str:
    raw_rel = f"../raw/{ed.kind}/{ed.published.isoformat()}/"
    lines = ["", "---", "", "## Méthode", ""]
    lines.append(f"- Période couverte : {fr_range(ed.start, ed.end)} (heure de Paris).")
    if not stats_by_step:
        lines.append("- Mois entièrement couvert par les hebdos, sans recherche complémentaire.")

    def counts(values: dict) -> str:
        return ", ".join(f"{key} ({n})" for key, n in sorted(values.items()))

    for step, st in stats_by_step.items():
        per = ", ".join(f"{p} ({MODEL_NAMES[p]}) : {n}" for p, n in sorted(st["per_provider"].items()))
        lines.append(
            f"- {step} : {per}. Sujets présélectionnés : {st['kept']}."
            + (f" Les deux recherches ont proposé la même URL principale normalisée pour {st['both']} sujet(s)."
               if st.get("both") else "")
            + f" Propositions écartées : {st['rejected']}"
            + (f" pour les motifs suivants : {counts(st['reasons'])}." if st.get("reasons") else "."))
        dates = st["date_checks"]
        lines.append(
            f"- Liens présélectionnés, {step.lower()} : {dates.get('in_period', 0)} réponse(s) HTTP 200 datée(s) dans la période,"
            f" {dates.get('margin', 0)} dans la marge admise, {dates.get('undated', 0)} réponse(s) sans date,"
            f" {dates.get('unread', 0)} non lue(s)"
            + (f", {dates['archived']} tendance(s) archivée(s)" if dates.get("archived") else "") + ".")
        if (rss := st.get("feeds")) is not None:
            lines.append(f"- Flux RSS, {step.lower()} : {rss['sent']} piste(s) transmises"
                         + (f" ({counts(rss['sources'])})" if rss["sources"] else "")
                         + ". Un flux ne suffit pas à étayer une affirmation.")
        if (tr := st.get("trends")) is not None:
            lines.append(
                f"- Relevé des tendances X, {step.lower()} : "
                + ("en échec, recherche faite sans tendances." if tr.get("error") else
                   f"{tr['kept']} tendance(s) IA vérifiée(s) ({tr['rejected']} écartée(s)), données comme pistes aux"
                   f" recherches ; {tr.get('covered', 0)} rattachée(s) à un sujet sourcé,"
                   f" {tr.get('uncovered', 0)} non rattachée(s)."))
            if tr["per_provider"]:
                lines.append(f"  Propositions par fournisseur : {counts(tr['per_provider'])}.")
            if tr.get("reasons"):
                lines.append(f"  Motifs des rejets : {counts(tr['reasons'])}.")
            if tr.get("alert"):
                lines.append(f"- **{tr['alert']}**")
        if st.get("x_buzz") or st.get("x_posts"):
            lines.append(
                f"- Signal X (Twitter), {step.lower()} : {st.get('x_buzz', 0)} sujet(s) jugé(s) très discuté(s)"
                f" par les recherches (estimation, pas une mesure), {st.get('x_posts', 0)} citant un lien X."
                f" Pages tendances X retenues : {st.get('x_trends', 0)}.")
        if st.get("x_trend_failures"):
            lines.append(f"- Tendances X écartées, {step.lower()} : "
                         + counts({reason: st[f"x_trends_{code}"] for code, reason in TREND_REASONS.items()
                                   if st[f"x_trends_{code}"]}) + ".")
    if alerts:
        lines.append("- **Alerte flux RSS : " + ", ".join(alerts) + ".**")
    if missing:
        lines.append(f"- Indisponibilité pendant le passage : {', '.join(missing)}.")
    if extra:
        lines.append(f"- {extra}")
    lines.append(f"- Rédaction : {writer} ({MODEL_NAMES[writer]}).")
    lines.append(f"- Données brutes et liens écartés : [{raw_rel.strip('./')}]({raw_rel}) ; "
                 f"prompts : [prompts/](../prompts/) (version `{version}`).")
    return "\n".join(lines) + "\n"
