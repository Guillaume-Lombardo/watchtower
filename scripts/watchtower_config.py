"""Chemins et réglages communs aux passages de la newsletter."""
import datetime as dt
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent.parent
PROMPTS = ROOT / "prompts"
SCHEMAS = ROOT / "schemas"
RUNS = ROOT / "runs"
TZ = ZoneInfo("Europe/Paris")
REPO_URL = "https://github.com/Guillaume-Lombardo/watchtower"

# Premières éditions : rien n'est rattrapé avant ces dates.
FIRST_WEEKLY = dt.date(2026, 11, 23)
FIRST_MONTHLY = dt.date(2026, 12, 1)
FIRST_YEARLY = 2026
NEWSLETTER_START_FR = "23 novembre 2026"

CODEX_MODEL = "gpt-6.3-astra"
CODEX_EFFORT = "high"
CLAUDE_MODEL = "claude-opus-5-5"
CLAUDE_EFFORT = "high"
MODEL_NAMES = {"codex": CODEX_MODEL, "claude": CLAUDE_MODEL}

RESEARCH_TIMEOUT = 60 * 60
# Le relevé des tendances n'est qu'une aide : court et sans second essai, pour préserver la recherche.
TRENDS_TIMEOUT = 15 * 60
SYNTHESIS_TIMEOUT = 30 * 60
# Budget total d'un passage `due` : la tâche planifiée l'attend au plus 2 h.
RUN_BUDGET = 100 * 60
GIT_TIMEOUT = 5 * 60
LEVELS_TIMEOUT = 120
LINKS_TIMEOUT = 5 * 60
MIN_REMAINING = 120
# Alerte si au moins la moitié des tendances proposées n'ont pas de métadonnées exploitables.
TREND_FAILURE_RATE = 0.5

CATEGORIES = ["modeles", "hardware", "logiciel", "societes", "recherche", "regulation", "usages"]
USER_AGENT = "Mozilla/5.0 (X11; Linux x86_64; rv:140.0) Gecko/20100101 Firefox/140.0 link-checker/1.0"
# Codes HTTP qui signalent un site qui bloque les robots plutôt qu'une page absente.
BLOCKED_CODES = {401, 402, 403, 405, 406, 408, 425, 429, 451, 999}
BUZZ_LEVELS = ["inconnu", "faible", "moyen", "fort"]

TREND_REASONS = {
    "unavailable": "page tendance X indisponible",
    "no_metadata": "page tendance X sans métadonnées",
    "off_topic": "page tendance X sans rapport avec l'IA",
}
