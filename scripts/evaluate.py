#!/usr/bin/env python3
"""Mesurer l'acceptation d'affirmations sur un corpus public annoté, sans publication."""
import argparse
import datetime as dt
import json
import sys
import tempfile
from collections import Counter
from pathlib import Path

if __package__:
    from . import watchtower as wt
else:
    import watchtower as wt

claims = wt.claims
CORPUS = wt.ROOT / "tests/fixtures/editorial.json"


def check_anchor(ed: wt.EditionSpec, page: dict) -> None:
    lines = ed.path.read_text(encoding="utf-8").splitlines()
    line = page["line"]
    url = page["url"]
    if (type(line) is not int or not 1 <= line <= len(lines) or not wt.sources.public_url(url)
            or f"]({url})" not in lines[line - 1]):
        raise ValueError(f"ancre invalide dans {ed.path.name}")


def prepare(ed: wt.EditionSpec, pairs: dict):
    """Construire le catalogue et séparer les deux variantes de chaque paire."""
    rows, pages, roles = [], {}, {}
    batches = [[], []]
    for index, (axis, pair) in enumerate(pairs.items()):
        group = f"G{index + 1}"
        if not pair["why"].strip() or pair["accept"] == pair["reject"]:
            raise ValueError(f"paire incomplète : {axis}")
        previous = None
        if prior := pair.get("previous"):
            old = wt.edition("weekly", dt.date.fromisoformat(prior["published"]))
            check_anchor(old, prior)
            if ed.kind != "weekly" or old.published >= ed.published:
                raise ValueError("antécédent invalide")
            previous = dict(published=prior["published"], title=prior["text"], kind="fait",
                            coverage=[prior["text"]])
        refs = {}
        kind = pair["kind"]
        for n, page in enumerate(pair["pages"], 1):
            check_anchor(ed, page)
            url = page["url"]
            date = dt.date.fromisoformat(page["date"]).isoformat()
            if (url in pages or page["origin"] not in ("reformulé", "synthétique")
                    or page["role"] not in ("primaire", "indépendante", "reprise")
                    or not 12 <= len(page["excerpt"].strip()) <= 300):
                raise ValueError(f"page invalide : {axis}")
            rows.append(dict(group=group, url=url, role="source" if kind == "fait" else kind,
                             origin="update" if previous else "new", previous=previous,
                             fresh=True, pending=None))
            pages[url] = dict(verdict="ok", page_date=date, excerpt=page["excerpt"])
            refs[n] = f"P{len(rows)}"
            roles[refs[n]] = page["role"]
        for side, label in enumerate(("accept", "reject")):
            case = pair[label]
            if set(case) != {"text", "refs"} or any(type(r) is not int for r in case["refs"]):
                raise ValueError(f"cas invalide : {axis}")
            row = dict(group=group, section=pair["section"], kind=kind, text=case["text"],
                       refs=[refs[r] for r in case["refs"]])
            batches[(index + side) % 2].append((f"{axis}/{label}", label == "accept", row))
    pool = claims.catalogue(rows, pages, ed.start.isoformat(), ed.end.isoformat())
    return pool, roles, batches


def lexical(batch: list[wt.DraftClaim], pool: claims.Catalogue, roles):
    """Référence naïve : au moins un mot significatif commun avec chaque page citée."""
    decisions = []
    for claim in batch:
        words = wt.memory.words(claim["text"])
        proofs = [dict(ref=r, quote=pool[r]["excerpt"], role=roles[r]) for r in claim["refs"]
                  if words & wt.memory.words(pool[r]["excerpt"])]
        match = len(proofs) == len(claim["refs"])
        decisions.append(dict(id=claim["id"], sensitive=False, verdict="appuyé" if match else "insuffisant",
                              proofs=proofs if match else []))
    return {"decisions": decisions}


def verify(ed: wt.EditionSpec, batch: list[wt.DraftClaim], pool: claims.Catalogue, workdir: Path, verifier: str):
    """Même projection, consignes et appel sans outils que dans watchtower.synthesize."""
    groups = {c["group"] for c in batch}
    fields = ("group", "date", "url", "excerpt")
    rules = wt.render("verify-weekly.md" if ed.kind == "weekly" else "verify-reports.md")
    if ed.kind == "weekly":
        fields += ("previous", "fresh", "pending")
    pages = {ref: {k: page[k] for k in fields} for ref, page in pool.items()
             if page["state"] == "lisible" and page["group"] in groups}
    prompt = rules + wt.render("verify.md", period=wt.fr_range(ed.start, ed.end),
                               data=json.dumps({"claims": batch, "pages": pages}, ensure_ascii=False))
    return wt.structured(prompt, workdir, "evaluation", "verification", verifier)


def evaluate(ed: wt.EditionSpec, pool: claims.Catalogue, roles, batches, workdir: Path | None, verifier: str):
    results = []
    for cases in batches:
        rows, labels = [], []
        for name, expected, row in cases:
            if any(pool[r]["state"] == "hors_période" for r in row["refs"]):
                results.append(score(name, expected, "hors_période"))
            else:
                rows.append(row)
                labels.append((name, expected))
        if not rows:
            continue
        draft = claims.parse_draft({"claims": rows}, ed.kind, pool, wt.EMOJI)
        offset = 0
        usable = {r: p for r, p in pool.items() if p["state"] == "lisible"}
        for batch in claims.batches(draft, usable):
            response = verify(ed, batch, pool, workdir, verifier) if workdir else lexical(batch, pool, roles)
            audit = claims.decisions(batch, response, pool)
            for claim, decision in zip(batch, audit, strict=True):
                verdict = decision["verdict"]
                if (verdict == "appuyé" and ed.kind == "weekly"
                        and not wt.weekly.eligible(claim, decision, pool)):
                    verdict = "inéligible"
                results.append(score(*labels[offset], verdict))
                offset += 1
    return results


def score(name, expected, verdict):
    accepted = verdict == "appuyé"
    outcome = ("TP" if expected else "FP") if accepted else ("FN" if expected else "TN")
    return dict(case=name, verdict=verdict, outcome=outcome)


def counts(results):
    totals = Counter(r["outcome"] for r in results)
    return {key: totals[key] for key in ("TP", "TN", "FP", "FN")}


def run(corpus, semantic, verifier="claude"):
    if claims.contains_private(corpus) or set(corpus) != set(claims.SECTIONS):
        raise ValueError("corpus privé ou horizons incomplets")
    editions = []
    for horizon, data in corpus.items():
        ed = wt.edition(horizon, dt.date.fromisoformat(data["published"]))
        if not data["pairs"]:
            raise ValueError("horizon vide")
        editions.append((ed, *prepare(ed, data["pairs"])))

    report = {"mode": "semantic" if semantic else "offline", "horizons": {}}
    if semantic:
        report.update(verifier=verifier, model=wt.MODEL_NAMES[verifier])
    results = []
    with tempfile.TemporaryDirectory() as tmp:
        for ed, pool, roles, batches in editions:
            rows = evaluate(ed, pool, roles, batches, Path(tmp) if semantic else None, verifier)
            report["horizons"][ed.kind] = dict(counts=counts(rows), cases=rows)
            results.extend(rows)
    report["total"] = counts(results)
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--semantic", action="store_true", help="appeler le vérificateur de production")
    parser.add_argument("--verifier", choices=wt.PROVIDERS, help="fournisseur du contrôle sémantique")
    parser.add_argument("--max-fp", type=int, default=0, help="faux positifs tolérés (défaut 0)")
    args = parser.parse_args(argv)
    if args.verifier and not args.semantic:
        parser.error("--verifier exige --semantic")
    if args.max_fp < 0:
        parser.error("--max-fp doit être positif ou nul")
    try:
        report = run(json.loads(CORPUS.read_text(encoding="utf-8")), args.semantic, args.verifier or "claude")
    except (OSError, ValueError, TypeError, KeyError, AttributeError, wt.PipelineError) as exc:
        print(f"Évaluation interrompue ({type(exc).__name__})", file=sys.stderr)
        return 2
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return int(report["total"]["FP"] > args.max_fp or report["total"]["FN"] > 0)


if __name__ == "__main__":
    sys.exit(main())
