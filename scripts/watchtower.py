#!/usr/bin/env python3
"""Pipeline de la newsletter watchtower : ai-weekly, ai-monthly, ai-yearly.

Étapes d'un passage :
  0. collecte RSS quotidienne et relevé des tendances X (Twitter) comme pistes de recherche ;
  1. recherche indépendante par Codex et par Claude (même prompt, sortie JSON) ;
  2. contrôle des liens et des dates disponibles par script ;
  3. rédaction d’affirmations structurées et vérification contradictoire sur extraits ;
  4. rendu des affirmations étayées et de leurs liens, puis commit et push.

Usage :
  watchtower.py due [--today AAAA-MM-JJ] [--dry-run] [--no-push]
  watchtower.py weekly|monthly|yearly [--date AAAA-MM-JJ] [--no-push] [--force]
                                      [--providers codex,claude]

--force régénère une édition existante ; il exige --no-push (une édition publiée ne se réécrit pas).

Bibliothèque standard uniquement (Python >= 3.11).
"""

import argparse
import datetime as dt
import json
import subprocess
import sys
import time
from collections.abc import Callable
from dataclasses import replace
from functools import partial
from pathlib import Path

if __package__:
    from . import event_memory as memory, claims, feeds, weekly, checkpoints, source_archive
    from . import providers as routing, fact_memory, retrospective, research, verification
    from . import publication_audit, transports, sources, links, pipeline
    from .domain import DraftClaim, EditionSpec, Event, Item, Page
    from .edition_calendar import default_publication, fr_range, now_paris, parse_day, today_paris, uncovered_ranges
    from .git_publication import Publisher, lock_runs, write_atomic
    from .git_repository import Repository
    from .links import X_EPOCH_MS, check_url, extract_page_date, is_ai_related, x_post_date
    from .pipeline import (BUILDERS, EMOJI, Pipeline, RunContext, impact_timeline, method_section,
                           normalize_typography, rebuild, synthesize)
    from .run_budget import Budget
    from .watchtower_config import (CLAUDE_MODEL, GIT_TIMEOUT, LINKS_TIMEOUT, MODEL_NAMES, PROMPTS, REPO_URL,
                                     ROOT, RUNS, SCHEMAS, TZ, USER_AGENT)
else:
    import event_memory as memory
    import claims
    import feeds
    import weekly
    import checkpoints
    import source_archive
    import providers as routing
    import fact_memory
    import retrospective
    import research
    import verification
    import publication_audit
    import transports
    import sources
    import links
    import pipeline
    from domain import DraftClaim, EditionSpec, Event, Item, Page
    from edition_calendar import default_publication, fr_range, now_paris, parse_day, today_paris, uncovered_ranges
    from git_publication import Publisher, lock_runs, write_atomic
    from git_repository import Repository
    from links import X_EPOCH_MS, check_url, extract_page_date, is_ai_related, x_post_date
    from pipeline import (BUILDERS, EMOJI, Pipeline, RunContext, impact_timeline, method_section,
                           normalize_typography, rebuild, synthesize)
    from run_budget import Budget
    from watchtower_config import (CLAUDE_MODEL, GIT_TIMEOUT, LINKS_TIMEOUT, MODEL_NAMES, PROMPTS, REPO_URL,
                                     ROOT, RUNS, SCHEMAS, TZ, USER_AGENT)

# Points d'entrée et imports conservés pour les appelants, dont l'évaluation hors ligne.
__all__ = [
    "main", "compose", "edition", "default_edition", "produce", "render", "structured", "Pipeline", "PipelineError",
    "EditionSpec", "RunContext", "DraftClaim", "Event", "Item", "Page", "EMOJI", "CLAUDE_MODEL",
    "MODEL_NAMES", "TZ", "X_EPOCH_MS", "claims", "weekly", "checkpoints", "source_archive", "fact_memory",
    "retrospective", "research", "verification", "publication_audit", "links", "fr_range", "parse_day",
    "uncovered_ranges", "check_url", "extract_page_date", "x_post_date", "impact_timeline", "method_section",
    "normalize_typography", "rebuild", "synthesize",
]

normalize_url = memory.normalize_url
RUNNERS = transports.RUNNERS
provider_levels = transports.provider_levels
PROVIDERS = routing.PROVIDERS
PipelineError = routing.PipelineError


def log(msg: str) -> None:
    print(f"[{now_paris()}] {msg}", flush=True)


def check_urls(urls: set[str], *, budget: Budget = Budget()) -> dict[str, Page]:
    log(f"vérification de {len(urls)} liens")
    if not urls:
        return {}
    if len(urls) > sources.MAX_URLS:
        raise PipelineError("trop de liens à contrôler")
    # Une limite de lecture par socket ne borne ni la résolution DNS ni un débit très lent.
    try:
        result = subprocess.run(
            [sys.executable, "-c", "import links; links.read_batch()"],
            cwd=Path(__file__).resolve().parent, input=json.dumps(sorted(urls)), capture_output=True,
            text=True, timeout=budget.timeout(LINKS_TIMEOUT), check=True)
        return json.loads(result.stdout)
    except (subprocess.SubprocessError, ValueError) as exc:
        raise PipelineError("lecture des sources interrompue") from exc


def clients() -> transports.Clients:
    return transports.Clients(SCHEMAS, RUNNERS.copy(), provider_levels)


def structured(prompt: str, workdir: Path, label: str, schema: str, provider: str,
               *, budget: Budget = Budget()) -> dict:
    return clients().structured(prompt, workdir, label, schema, provider, budget=budget)


def collect(runs: Path, today: dt.date, *, refresh: bool, persist: bool) -> feeds.Snapshot:
    return feeds.collect(runs, today, USER_AGENT, log, is_ai_related,
                         write_atomic if persist else None, refresh=refresh)


def publisher() -> Publisher:
    repo = Repository(ROOT, GIT_TIMEOUT)
    return Publisher(repo, RUNS, REPO_URL, partial(pipeline.edition, repo), log)


def compose() -> Pipeline:
    return Pipeline(publication=publisher(), clients=clients(), prompts=PROMPTS,
                    read_pages=check_urls, collect=collect, today=today_paris)


def edition(kind: str, published: dt.date, root: Path | None = None) -> EditionSpec:
    ed = publisher().edition(kind, published)
    return replace(ed, root=root) if root else ed


def default_edition(kind: str, today: dt.date) -> EditionSpec:
    return edition(kind, default_publication(kind, today))


def render(template_name: str, **values: str) -> str:
    return compose().render(template_name, **values)


def produce(ed: EditionSpec, requested: list[str], push: bool, force: bool, *,
            researchers: list[str] | None = None, roles: routing.Roles | None = None,
            budget: Budget = Budget(), snapshot: feeds.Snapshot | None = None) -> Path | None:
    return compose().produce(ed, requested, push, force, researchers=researchers, roles=roles,
                             budget=budget, snapshot=snapshot)


def main(argv: list[str] | None = None, *, pipeline: Pipeline | None = None,
         clock: Callable[[], float] = time.monotonic) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    p_due = sub.add_parser("due", help="relève les flux RSS et produit les éditions attendues aujourd'hui")
    p_due.add_argument("--today", type=dt.date.fromisoformat, default=None)
    p_due.add_argument("--dry-run", action="store_true")
    p_due.add_argument("--no-push", action="store_true")
    routing.add_options(p_due)
    for kind in BUILDERS:
        p = sub.add_parser(kind, help=f"produit une édition {kind}")
        p.add_argument("--date", type=dt.date.fromisoformat, default=None, help="date de publication")
        p.add_argument("--no-push", action="store_true")
        p.add_argument("--force", action="store_true", help="régénère même si le fichier existe")
        routing.add_options(p)
    args = parser.parse_args(argv)
    if getattr(args, "force", False) and not args.no_push:
        parser.error("--force exige --no-push : une édition publiée ne se réécrit pas")

    pipeline = pipeline or compose()
    try:
        lock = lock_runs(pipeline.publication.runs)
    except (OSError, PipelineError) as exc:
        print(f"ÉCHEC : {exc}", file=sys.stderr)
        return 1
    if lock is None:
        print("Un autre passage est en cours : abandon.", file=sys.stderr)
        return 3

    with lock:
        try:
            dry_run = getattr(args, "dry_run", False)
            return pipeline.run(
                args.command, args.today if args.command == "due" else args.date, args.providers,
                researchers=args.researchers, writer=args.writer, verifier=args.verifier, cross_check=args.cross_check,
                push=not args.no_push and not dry_run, force=getattr(args, "force", False),
                dry_run=dry_run, clock=clock)
        except (OSError, PipelineError) as exc:
            print(f"ÉCHEC : {exc}", file=sys.stderr)
            return 1


if __name__ == "__main__":
    sys.exit(main())
