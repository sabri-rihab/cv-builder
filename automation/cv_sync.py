"""GitHub -> CV builder sync.

Every run:
  1. lists the public repos of the GitHub user in automation/config.json
  2. analyses each repo (languages, dependency files, README, tests, CI, Docker, live demo...)
  3. adds NEW portfolio projects (with a short EN/FR description) and NEW skills to
     data/github-sync.json, which the CV builder merges into its lists on load
  4. rewrites reports/projects-report.md: which projects are the most valuable for a
     job search, and what to fix in each of them

Claude writes the descriptions and the advice when credentials are available
(ANTHROPIC_API_KEY, or `ant auth login` on your own machine). Without them the
sync still runs, using the GitHub description and the rule-based checks only.

Run it with:  python -m automation.run_sync   (see run_sync.py for options)
"""
from __future__ import annotations

import base64
import datetime as dt
import json
import logging
import os
import re
from dataclasses import dataclass, field
from pathlib import Path

import requests

log = logging.getLogger("cv_sync")

ROOT = Path(__file__).resolve().parent.parent
CONFIG_PATH = ROOT / "automation" / "config.json"
SYNC_PATH = ROOT / "data" / "github-sync.json"      # read by the CV builder
STATE_PATH = ROOT / "data" / "github-state.json"    # cache, so unchanged repos are not re-downloaded
REPORT_PATH = ROOT / "reports" / "projects-report.md"
BUILDER_PATH = ROOT / "cv-builder.html"

ANALYSIS_VERSION = 1  # detection rules run again on cached repos, see collect()  # bump to force every repo to be analysed again
API = "https://api.github.com"
MONTHS_EN = ["January", "February", "March", "April", "May", "June", "July", "August",
             "September", "October", "November", "December"]

# Skill categories, same ids as the CV builder (skillCats in cv-builder.html)
CATEGORIES = {
    "fe": "Frontend Development", "fw": "Frameworks & Libraries", "be": "Backend Development",
    "data": "Data & ML Tools", "an": "Analysis & Design", "db": "Databases", "tools": "Tools",
    "pm": "Project Management", "meth": "Methodologies", "design": "Web Design",
}

# GitHub language -> (category, skill name as written in the CV)
LANGUAGE_SKILLS = {
    "JavaScript": ("fe", "JavaScript"), "TypeScript": ("fe", "TypeScript"), "HTML": ("fe", "HTML5"),
    "CSS": ("fe", "CSS"), "SCSS": ("fe", "Sass"), "PHP": ("be", "PHP"), "Python": ("be", "Python"),
    "C": ("be", "C"), "C++": ("be", "C++"), "Java": ("be", "Java"), "Go": ("be", "Go"),
    "Vue": ("fw", "Vue.js"), "Blade": ("fw", "Blade"), "Dockerfile": ("data", "Docker"),
    "Jupyter Notebook": ("data", "Jupyter"),
}

# Keyword found in a dependency file (package.json, composer.json, requirements.txt, pyproject.toml)
DEPENDENCY_SKILLS = [
    (r"laravel/framework", "be", "Laravel"), (r"laravel/sanctum", "be", "Laravel Sanctum"),
    (r"laravel/reverb", "be", "Laravel Reverb"), (r"livewire/livewire", "fw", "Livewire"),
    (r"filament/filament", "fw", "Filament"), (r"barryvdh/laravel-dompdf|dompdf", "be", "Dompdf"),
    (r"stripe", "be", "Stripe API"), (r'"react"', "fw", "React.js"), (r'"vue"', "fw", "Vue.js"),
    (r'"next"', "fw", "Next.js"), (r"alpinejs", "fw", "Alpine.js"), (r"tailwindcss", "fw", "Tailwind CSS"),
    (r'"bootstrap"', "fw", "Bootstrap"), (r'"jquery"', "fe", "jQuery"), (r'"express"', "be", "Express.js"),
    (r'"vite"', "tools", "Vite"), (r"\bfastapi\b", "be", "FastAPI"), (r"\bflask\b", "be", "Flask"),
    (r"\bdjango\b", "be", "Django"), (r"\bsqlalchemy\b", "be", "SQLAlchemy"), (r"\bpydantic\b", "be", "Pydantic"),
    (r"\bstreamlit\b", "data", "Streamlit"), (r"scikit-learn|sklearn", "data", "Scikit-learn"),
    (r"\btensorflow\b|\bkeras\b", "data", "TensorFlow / Keras"), (r"\btorch\b", "data", "PyTorch"),
    (r"\bpandas\b", "data", "Pandas"), (r"\bnumpy\b", "data", "NumPy"), (r"opencv", "data", "OpenCV"),
    (r"\bmlflow\b", "data", "MLflow"), (r"apache-airflow", "data", "Apache Airflow"),
    (r"\bultralytics\b", "data", "YOLO (Ultralytics)"), (r"\btransformers\b", "data", "Hugging Face Transformers"),
    (r"\blangchain\b", "data", "LangChain"), (r"\bxgboost\b", "data", "XGBoost"), (r"\bnltk\b|\bspacy\b", "data", "NLP (NLTK / spaCy)"),
    (r"\bmatplotlib\b", "data", "Matplotlib"), (r"\bseaborn\b", "data", "Seaborn"), (r"\bplotly\b", "data", "Plotly"),
    (r"psycopg|postgres", "db", "PostgreSQL"), (r"mysql|pymysql", "db", "MySQL"), (r"\bredis\b", "db", "Redis"),
    (r"mongo", "db", "MongoDB"), (r"azure", "tools", "Microsoft Azure"), (r"boto3|aws-sdk", "tools", "AWS"),
]
# testing tools count as a skill only when the repo has real tests (frameworks list them by default)
TEST_SKILLS = [(r"pestphp", "PHPUnit / Pest"), (r"phpunit", "PHPUnit"), (r"\bpytest\b", "Pytest"), (r'"jest"', "Jest"), (r'"vitest"', "Vitest")]
DEPENDENCY_FILES = ("package.json", "composer.json", "requirements.txt", "pyproject.toml", "environment.yml")

# Technologies employers ask for most in junior full-stack / AI offers (used by the score)
IN_DEMAND = {"Laravel", "React.js", "Vue.js", "TypeScript", "Docker", "PostgreSQL", "FastAPI", "Tailwind CSS",
             "Scikit-learn", "TensorFlow / Keras", "PyTorch", "MLflow", "Apache Airflow", "Redis", "Next.js",
             "Hugging Face Transformers", "LangChain", "Microsoft Azure", "AWS"}


# --------------------------------------------------------------------------- config / files
def load_json(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return default


def save_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def builder_skills() -> set[str]:
    """Skill names already in the CV builder's default list (lower-case)."""
    try:
        html = BUILDER_PATH.read_text(encoding="utf-8")
    except FileNotFoundError:
        return set()
    block = html[html.find("skillCats:["):html.find("soft:[", html.find("skillCats:["))]
    return {m.lower() for m in re.findall(r"\{en:'([^']+)'", block)}


# --------------------------------------------------------------------------- GitHub
class GitHub:
    def __init__(self, token: str | None = None):
        self.s = requests.Session()
        self.s.headers.update({"Accept": "application/vnd.github+json", "User-Agent": "cv-builder-sync",
                               "X-GitHub-Api-Version": "2022-11-28"})
        if token:
            self.s.headers["Authorization"] = f"Bearer {token}"

    def get(self, path: str, raw: bool = False, **params):
        headers = {"Accept": "application/vnd.github.raw"} if raw else {}
        r = self.s.get(API + path, params=params, headers=headers, timeout=30)
        if r.status_code == 404:
            return None
        if r.status_code == 403 and r.headers.get("X-RateLimit-Remaining") == "0":
            raise RuntimeError("GitHub rate limit reached. Set GITHUB_TOKEN to get 5000 requests/hour.")
        r.raise_for_status()
        return r.text if raw else r.json()

    def repos(self, user: str) -> list[dict]:
        out, page = [], 1
        while True:
            batch = self.get(f"/users/{user}/repos", per_page=100, page=page, type="owner", sort="pushed")
            out += batch or []
            if not batch or len(batch) < 100:
                return out
            page += 1


@dataclass
class Repo:
    name: str
    url: str
    description: str
    homepage: str
    topics: list[str]
    created_at: str
    pushed_at: str
    size_kb: int
    stars: int
    fork: bool
    archived: bool
    languages: dict[str, int] = field(default_factory=dict)
    paths: list[str] = field(default_factory=list)
    readme: str = ""
    deps_text: str = ""
    skills: list[list[str]] = field(default_factory=list)  # [[category, name], ...]

    @classmethod
    def from_api(cls, r: dict) -> "Repo":
        return cls(r["name"], r["html_url"], r.get("description") or "", r.get("homepage") or "",
                   r.get("topics") or [], r["created_at"], r["pushed_at"], r.get("size", 0),
                   r.get("stargazers_count", 0), r.get("fork", False), r.get("archived", False))

    # facts used by the score and the report
    @property
    def lower_paths(self): return [p.lower() for p in self.paths]
    @property
    def test_files(self):
        # real test files only: Laravel/Jest scaffolds ship an ExampleTest that proves nothing
        return [p for p in self.lower_paths if re.search(r"(^|/)tests?/.+test\.php$|(^|/)test_[^/]+\.py$|_test\.py$|\.(test|spec)\.[jt]sx?$", p)
                and "exampletest" not in p and "/vendor/" not in p and "node_modules" not in p]
    @property
    def has_tests(self): return bool(self.test_files)
    @property
    def has_ci(self): return any(p.startswith(".github/workflows/") for p in self.lower_paths)
    @property
    def has_docker(self): return any(re.search(r"(^|/)(dockerfile|docker-compose\.ya?ml|compose\.ya?ml)$", p) for p in self.lower_paths)
    @property
    def has_license(self): return any(re.match(r"licen[cs]e", p) for p in self.lower_paths)
    @property
    def has_demo(self): return bool(self.homepage.strip())
    @property
    def readme_has_images(self): return bool(re.search(r"!\[[^\]]*\]\(|<img\s", self.readme, re.I))
    @property
    def readme_has_setup(self): return bool(re.search(r"install|setup|getting started|usage|lancer|d[ée]marrage", self.readme, re.I))
    @property
    def readme_words(self): return len(re.findall(r"\w+", self.readme))


def analyse(gh: GitHub, api_repo: dict) -> Repo:
    repo = Repo.from_api(api_repo)
    owner = api_repo["owner"]["login"]
    base = f"/repos/{owner}/{repo.name}"
    repo.languages = gh.get(base + "/languages") or {}
    tree = gh.get(f"{base}/git/trees/{api_repo.get('default_branch') or 'main'}", recursive=1) or {}
    repo.paths = [t["path"] for t in tree.get("tree", []) if t.get("type") == "blob"]
    repo.readme = gh.get(base + "/readme", raw=True) or ""
    # dependency files, at most 2 folders deep (monorepos keep them in backend/, frontend/...)
    dep_paths = [p for p in repo.paths if p.split("/")[-1].lower() in DEPENDENCY_FILES and p.count("/") <= 2
                 and "node_modules" not in p and "vendor/" not in p][:6]
    texts = []
    for p in dep_paths:
        c = gh.get(f"{base}/contents/{p}")
        if c and c.get("encoding") == "base64":
            texts.append(base64.b64decode(c["content"]).decode("utf-8", "replace"))
    repo.deps_text = "\n".join(texts)
    repo.skills = detect_skills(repo)
    return repo


def detect_skills(repo: Repo) -> list[list[str]]:
    found: dict[str, str] = {}
    total = sum(repo.languages.values()) or 1
    for lang, size in repo.languages.items():
        if lang in LANGUAGE_SKILLS and size / total >= 0.03:  # ignore a stray 1% of CSS
            cat, name = LANGUAGE_SKILLS[lang]
            found.setdefault(name, cat)
    deps = repo.deps_text.lower()
    for pattern, cat, name in DEPENDENCY_SKILLS:
        if re.search(pattern, deps):
            found.setdefault(name, cat)
    if repo.has_tests:
        for pattern, name in TEST_SKILLS:
            if re.search(pattern, deps) or (name == "Pytest" and any(p.endswith(".py") for p in repo.test_files)):
                found.setdefault(name, "tools")
                break
    if repo.has_docker:
        found.setdefault("Docker", "data")
    if repo.has_ci:
        found.setdefault("GitHub Actions", "tools")
    return [[cat, name] for name, cat in found.items()]


def is_candidate(repo: Repo, cfg: dict) -> tuple[bool, str]:
    """Is this repo a portfolio project (vs. an exercise, a fork, this repo...)?"""
    if repo.name in cfg.get("known_repos", []):
        return True, ""  # already on the CV: always analysed and scored
    if repo.name in cfg.get("ignore_repos", []):
        return False, "in ignore_repos"
    if repo.fork and not cfg.get("include_forks"):
        return False, "fork"
    if repo.archived:
        return False, "archived"
    for pat in cfg.get("ignore_patterns", []):
        if re.search(pat, repo.name, re.I):
            return False, f"exercise name ({pat})"
    if repo.size_kb < cfg.get("min_size_kb", 0):
        return False, f"too small ({repo.size_kb} KB)"
    return True, ""


# --------------------------------------------------------------------------- score
def score(repo: Repo) -> dict:
    """Rule-based value score out of 100, with one line per criterion."""
    parts = {}
    w = repo.readme_words
    readme = 0 if w < 30 else 8 if w < 150 else 14 if w < 400 else 17
    readme += 3 if repo.readme_has_images else 0
    parts["README (content, screenshots)"] = (min(readme, 20), 20)
    parts["Live demo link"] = (15 if repo.has_demo else 0, 15)
    parts["Automated tests"] = (15 if repo.has_tests else 0, 15)
    parts["CI (GitHub Actions)"] = (10 if repo.has_ci else 0, 10)
    parts["Docker"] = (10 if repo.has_docker else 0, 10)
    parts["Description & topics"] = ((5 if repo.description else 0) + (5 if repo.topics else 0), 10)
    names = {n for _, n in repo.skills}
    parts["In-demand stack"] = (min(10, 3 * len(names & IN_DEMAND)), 10)
    age_days = (dt.datetime.now(dt.timezone.utc) - dt.datetime.fromisoformat(repo.pushed_at.replace("Z", "+00:00"))).days
    size_pts = 3 if repo.size_kb > 300 else 1
    parts["Recent activity & size"] = (min(10, (7 if age_days < 120 else 4 if age_days < 365 else 1) + size_pts), 10)
    return {"total": sum(v for v, _ in parts.values()), "parts": parts, "age_days": age_days}


def project_kind(repo: Repo) -> str:
    names = {n for _, n in repo.skills}
    ai = {"Scikit-learn", "TensorFlow / Keras", "PyTorch", "MLflow", "Apache Airflow", "Jupyter", "Streamlit",
          "YOLO (Ultralytics)", "Hugging Face Transformers", "LangChain", "Pandas", "XGBoost", "NLP (NLTK / spaCy)"}
    return "ai" if len(names & ai) >= 2 or "Jupyter" in names else "fs"


def readme_summary(repo: Repo, limit: int = 170) -> str:
    """First real sentence of the README (fallback description when Claude is not available)."""
    # paragraphs, not lines: READMEs often wrap one sentence over several lines
    paragraphs = [" ".join(l.strip() for l in block.splitlines()) for block in re.split(r"\n\s*\n", repo.readme)]
    for line in paragraphs:
        line = re.sub(r"!\[[^\]]*\]\([^)]*\)|<[^>]+>|\[([^\]]*)\]\([^)]*\)", r"\1", line).strip(" #*>_-|`")
        if len(line.split()) >= 6 and not line.lower().startswith(("table of", "sommaire", "install", "git clone")):
            line = re.sub(r"\*\*|__|`", "", line)
            sentence = re.split(r"(?<=[.!?])\s", line)[0]
            return sentence if len(sentence) <= limit else sentence[:limit - 1].rsplit(" ", 1)[0] + "…"
    return ""


def tech_line(repo: Repo, n: int = 8) -> str:
    names = [name for _, name in repo.skills]
    minor = {"Jupyter", "HTML5", "CSS", "Blade", "Vite", "GitHub Actions"}
    return ", ".join(sorted(names, key=lambda x: x in minor)[:n])


def deploy_hint(repo: Repo) -> str:
    names = {n for _, n in repo.skills}
    if repo.has_demo:
        return f"Already online: {repo.homepage}"
    if "Streamlit" in names:
        return "Streamlit Community Cloud (free) - connect the repo, pick the app file."
    if "Laravel" in names:
        return "Render or Railway (free tier) with a managed MySQL/PostgreSQL database; record a 1-minute demo video as a backup."
    if "FastAPI" in names or "Flask" in names:
        return "Render (free web service) or Hugging Face Spaces (Docker)."
    if project_kind(repo) == "ai":
        return "Hugging Face Spaces (Gradio or Streamlit) so recruiters can try the model without installing anything."
    if set(repo.languages) <= {"HTML", "CSS", "JavaScript"}:
        return "GitHub Pages (free, 2 clicks: Settings > Pages)."
    return "Render or Railway (free tier)."


def missing_items(repo: Repo) -> list[str]:
    out = []
    if repo.readme_words < 150:
        out.append("Write a real README: problem, features, stack, how to run, your role (it is the first thing recruiters open).")
    if not repo.readme_has_images:
        out.append("Add 2-3 screenshots or a GIF at the top of the README.")
    if not repo.has_demo:
        out.append("Deploy it and put the link in the repo's 'Website' field.")
    if not repo.has_tests:
        out.append("Add a few automated tests (PHPUnit/Pest or Pytest) for the core logic.")
    if not repo.has_ci:
        out.append("Add a GitHub Actions workflow that runs the tests on every push.")
    if not repo.has_docker:
        out.append("Add a Dockerfile / docker-compose so anyone can run it with one command.")
    if not repo.description:
        out.append("Fill in the one-line repo description.")
    if not repo.topics:
        out.append("Add topics (laravel, machine-learning, ...) so the repo shows up in GitHub search.")
    return out


# --------------------------------------------------------------------------- Claude
class Claude:
    """Thin wrapper; disabled (returns None) when the SDK or credentials are missing."""

    def __init__(self, model: str, enabled: bool = True):
        self.model, self.client = model, None
        if not enabled:
            return
        try:
            import anthropic
            self.anthropic = anthropic
            self.client = anthropic.Anthropic()
        except Exception as e:  # SDK not installed or no credentials
            log.warning("Claude disabled (%s). Falling back to rule-based text.", e)

    def json(self, prompt: str, schema: dict, effort: str = "medium") -> dict | None:
        if not self.client:
            return None
        a = self.anthropic
        try:
            # fallbacks="default": if a safety classifier declines, the API retries on a fallback model
            resp = self.client.beta.messages.create(
                model=self.model,
                max_tokens=16000,
                betas=["server-side-fallback-2026-07-01"],
                fallbacks="default",
                output_config={"effort": effort, "format": {"type": "json_schema", "schema": schema}},
                messages=[{"role": "user", "content": prompt}],
            )
        except a.AuthenticationError:
            log.warning("Claude: no valid credentials (set ANTHROPIC_API_KEY or run `ant auth login`). Using rule-based text.")
            self.client = None
            return None
        except a.RateLimitError as e:
            log.warning("Claude rate limited: %s", e)
            return None
        except a.APIStatusError as e:
            log.warning("Claude API error %s: %s", e.status_code, e.message)
            return None
        except a.APIConnectionError as e:
            log.warning("Claude unreachable: %s", e)
            return None
        except a.AnthropicError as e:  # e.g. no credentials could be resolved
            log.warning("Claude unavailable (%s). Using rule-based text.", e)
            self.client = None
            return None
        if resp.stop_reason == "refusal":
            log.warning("Claude declined the request: %s", resp.stop_details)
            return None
        if resp.stop_reason == "max_tokens":
            log.warning("Claude answer was cut off (max_tokens).")
            return None
        text = next((b.text for b in resp.content if b.type == "text"), "")
        return json.loads(text)


def repo_brief(repo: Repo, with_readme: bool = True) -> dict:
    d = {"repo": repo.name, "url": repo.url, "github_description": repo.description, "topics": repo.topics,
         "languages": list(repo.languages), "detected_skills": [n for _, n in repo.skills],
         "created": repo.created_at[:10], "last_push": repo.pushed_at[:10], "live_demo": repo.homepage or None,
         "has_tests": repo.has_tests, "has_ci": repo.has_ci, "has_docker": repo.has_docker,
         "readme_words": repo.readme_words, "readme_has_screenshots": repo.readme_has_images}
    if with_readme:
        # READMEs are passed whole; 30k characters is far above any README in this account,
        # the cap only protects the request from a generated/vendored file named README.
        d["readme"] = repo.readme[:30000]
    return d


DESCRIBE_SCHEMA = {
    "type": "object", "additionalProperties": False, "required": ["projects"],
    "properties": {"projects": {"type": "array", "items": {
        "type": "object", "additionalProperties": False,
        "required": ["repo", "is_portfolio_project", "reason", "type", "name_en", "name_fr", "desc_en", "desc_fr", "tech", "extra_skills"],
        "properties": {
            "repo": {"type": "string"},
            "is_portfolio_project": {"type": "boolean"},
            "reason": {"type": "string"},
            "type": {"type": "string", "enum": ["fs", "ai"]},
            "name_en": {"type": "string"}, "name_fr": {"type": "string"},
            "desc_en": {"type": "string"}, "desc_fr": {"type": "string"},
            "tech": {"type": "string"},
            "extra_skills": {"type": "array", "items": {
                "type": "object", "additionalProperties": False, "required": ["category", "name"],
                "properties": {"category": {"type": "string", "enum": list(CATEGORIES)}, "name": {"type": "string"}}}},
        }}}},
}

DESCRIBE_PROMPT = """You maintain the CV of Rihab Sabri, a junior full-stack (Laravel, Vue, React) and AI/data developer \
trained at YouCode - UM6P (Morocco), looking for a job or internship.

Below are GitHub repositories that are not on her CV yet. For each one:
- is_portfolio_project: false for exercises, tutorials, katas, course notes, empty or near-empty repos, and \
  front-end-only halves of a project already listed; true for a real project worth a CV line. Explain in `reason`.
- type: "ai" for machine learning / data / NLP / MLOps work, otherwise "fs".
- name_en / name_fr: the product name (usually the repo name cleaned up, e.g. "NewsClassifier"), no tagline.
- desc_en / desc_fr: ONE sentence, at most 170 characters, saying what the project does and for whom, in the style of:
  "Platform connecting plant nurseries with customers, simplifying catalog management and the search for available plants."
  "Plateforme reliant les pépinières aux clients, simplifiant la gestion du catalogue et la recherche de plantes disponibles."
  Natural French (not a word-for-word translation). Only state what the README, code or metadata support - never invent \
  metrics, users or features.
- tech: the main technologies, comma separated, at most 8, most important first.
- extra_skills: technologies clearly used that are missing from detected_skills (category ids: {cats}). Empty if none.

Repositories (JSON):
{repos}
"""

ADVISE_SCHEMA = {
    "type": "object", "additionalProperties": False,
    "required": ["summary", "best_for_applications", "projects", "career_tips"],
    "properties": {
        "summary": {"type": "string"},
        "best_for_applications": {"type": "array", "items": {
            "type": "object", "additionalProperties": False, "required": ["repo", "why"],
            "properties": {"repo": {"type": "string"}, "why": {"type": "string"}}}},
        "projects": {"type": "array", "items": {
            "type": "object", "additionalProperties": False,
            "required": ["repo", "value", "improvements", "quick_win", "deploy"],
            "properties": {
                "repo": {"type": "string"},
                "value": {"type": "string"},
                "improvements": {"type": "array", "items": {"type": "string"}},
                "quick_win": {"type": "string"},
                "deploy": {"type": "string", "enum": ["yes, high priority", "yes", "optional", "not needed"]},
            }}},
        "career_tips": {"type": "array", "items": {"type": "string"}},
    },
}

ADVISE_PROMPT = """You are a technical recruiter and senior mentor reviewing the GitHub portfolio of Rihab Sabri, a junior \
full-stack (Laravel, Vue, React) and AI/data developer from Morocco (YouCode - UM6P) who is looking for her first job.

For the projects below you get the repository facts, a rule-based score out of 100 and the README.
- summary: 3-4 sentences on how the portfolio reads to a recruiter today.
- best_for_applications: the 3-4 projects she should pin on GitHub and put first on her CV, with why. Prefer projects \
  that are complete, use in-demand technologies and show real engineering (tests, Docker, deployment).
- projects: for EVERY project, `value` (one sentence: what it proves to an employer), `improvements` (2-5 concrete, \
  specific actions ranked by impact for a job search; name files, features or tools - not generic advice), `quick_win` \
  (the single change doable in under an hour), and `deploy` (whether putting it online is worth it).
- career_tips: 3-5 tips to grow (skills to learn next, kinds of project missing from the portfolio), tied to what you saw.
Be honest and specific. Do not invent facts that are not in the data.

Projects (JSON):
{repos}
"""


# --------------------------------------------------------------------------- main steps
@dataclass
class RunResult:
    new_projects: list[dict]
    new_skills: list[dict]
    report_path: Path
    skipped: dict[str, str]


def collect(cfg: dict, token: str | None) -> dict[str, Repo]:
    """Analyse all repos, re-downloading only those pushed since the last run."""
    gh = GitHub(token)
    state = load_json(STATE_PATH, {"repos": {}})
    repos: dict[str, Repo] = {}
    for api_repo in gh.repos(cfg["github_user"]):
        name = api_repo["name"]
        cached = state["repos"].get(name)
        if cached and cached.get("pushed_at") == api_repo["pushed_at"] and cached.get("v") == ANALYSIS_VERSION:
            repo = Repo(**cached["repo"])
            repo.skills = detect_skills(repo)
            # metadata (description, website, topics) can change without a push
            fresh = Repo.from_api(api_repo)
            repo.description, repo.homepage, repo.topics, repo.stars = fresh.description, fresh.homepage, fresh.topics, fresh.stars
        elif not is_candidate(Repo.from_api(api_repo), cfg)[0]:
            repo = Repo.from_api(api_repo)  # exercises, forks...: metadata is enough, save API calls
        else:
            log.info("analysing %s", name)
            repo = analyse(gh, api_repo)
            state["repos"][name] = {"pushed_at": api_repo["pushed_at"], "v": ANALYSIS_VERSION, "repo": repo.__dict__}
            save_json(STATE_PATH, state)  # after each repo, so a rate-limited run resumes where it stopped
        repos[name] = repo
    return repos


def update_cv_data(cfg: dict, repos: dict[str, Repo], claude: Claude) -> tuple[list[dict], list[dict], dict]:
    sync = load_json(SYNC_PATH, {"version": 1, "projects": [], "skills": [], "rejected": [], "log": []})
    known = set(cfg.get("known_repos", [])) | {p["repo"] for p in sync["projects"]} | set(sync.get("rejected", []))
    skipped, candidates = {}, []
    for repo in repos.values():
        ok, why = is_candidate(repo, cfg)
        if not ok:
            skipped[repo.name] = why
        elif repo.name not in known:
            candidates.append(repo)

    # ---- new projects
    new_projects = []
    described = {}
    if candidates:
        out = claude.json(DESCRIBE_PROMPT.replace("{cats}", ", ".join(f"{k}={v}" for k, v in CATEGORIES.items()))
                          .replace("{repos}", json.dumps([repo_brief(r) for r in candidates], ensure_ascii=False, indent=1)),
                          DESCRIBE_SCHEMA, effort="medium")
        described = {p["repo"]: p for p in (out or {}).get("projects", [])}
    for repo in candidates:
        d = described.get(repo.name)
        if not d and repo.readme_words < 100 and not repo.description:
            # without Claude we cannot tell a project from an exercise: wait until it has a README
            skipped[repo.name] = "no README or description yet (it will be added once it has one)"
            continue
        if d and not d["is_portfolio_project"]:
            skipped[repo.name] = "Claude: " + d["reason"]
            sync.setdefault("rejected", []).append(repo.name)  # don't ask again next run
            continue
        created = dt.datetime.fromisoformat(repo.created_at.replace("Z", "+00:00"))
        names = [n for _, n in repo.skills]
        entry = {
            "id": "gh-" + re.sub(r"[^a-z0-9]+", "-", repo.name.lower()).strip("-"),
            "repo": repo.name,
            "type": d["type"] if d else project_kind(repo),
            "name": {"en": d["name_en"], "fr": d["name_fr"]} if d else {"en": repo.name.strip("-_"), "fr": repo.name.strip("-_")},
            "month": str(created.month), "year": str(created.year),
            "link": repo.url,
            "desc": {"en": d["desc_en"], "fr": d["desc_fr"]} if d else {"en": repo.description or readme_summary(repo), "fr": repo.description or readme_summary(repo)},
            "tech": d["tech"] if d else tech_line(repo),
            "added": dt.date.today().isoformat(),
            "source": "claude" if d else "github",
        }
        if d:
            repo.skills += [[s["category"], s["name"]] for s in d["extra_skills"]
                            if s["name"].lower() not in {n.lower() for n in names}]
        sync["projects"].append(entry)
        new_projects.append(entry)

    # ---- new skills (from every portfolio project, not only the new ones)
    have = builder_skills() | {s["en"].lower() for s in sync["skills"]}
    new_skills = []
    for repo in repos.values():
        if repo.name in skipped:
            continue
        for cat, name in repo.skills:
            if name.lower() not in have:
                have.add(name.lower())
                s = {"cat": cat, "en": name, "from": repo.name, "added": dt.date.today().isoformat()}
                sync["skills"].append(s)
                new_skills.append(s)

    sync["updated_at"] = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
    sync["log"] = (sync.get("log", []) + [{"date": dt.date.today().isoformat(),
                                           "projects": [p["repo"] for p in new_projects],
                                           "skills": [s["en"] for s in new_skills]}])[-24:]
    save_json(SYNC_PATH, sync)
    return new_projects, new_skills, skipped


def build_report(cfg: dict, repos: dict[str, Repo], skipped: dict, new_projects: list, new_skills: list, claude: Claude) -> Path:
    sync = load_json(SYNC_PATH, {})
    cv_repos = set(cfg.get("known_repos", [])) | {p["repo"] for p in sync.get("projects", [])}
    projects = sorted((r for r in repos.values() if r.name in cv_repos), key=lambda r: -score(r)["total"])
    scores = {r.name: score(r) for r in projects}

    briefs = []
    for r in projects:
        b = repo_brief(r)
        b["score"] = scores[r.name]["total"]
        briefs.append(b)
    advice = claude.json(ADVISE_PROMPT.replace("{repos}", json.dumps(briefs, ensure_ascii=False, indent=1)),
                         ADVISE_SCHEMA, effort="high") if projects else None
    per = {p["repo"]: p for p in (advice or {}).get("projects", [])}

    today = dt.date.today().isoformat()
    L = [f"# Portfolio report - {cfg['github_user']}", "",
         f"_Updated automatically on {today}. Next run in about two weeks._  ",
         f"_Advice: {'Claude (' + cfg['model'] + ') + rule-based checks' if advice else 'rule-based checks only (no Claude credentials)'}._", ""]

    L += ["## What changed since the last run", ""]
    L += [f"- **New project:** [{p['name']['en']}]({p['link']}) - {p['desc']['en']}" for p in new_projects] or ["- No new project."]
    L += [f"- **New skill:** {s['en']} ({CATEGORIES.get(s['cat'], s['cat'])}, seen in {s['from']})" for s in new_skills] or ["- No new skill."]
    L += ["", "New items appear in the CV builder automatically (marked NEW); tick them to put them on a CV.", ""]

    if advice:
        L += ["## Summary", "", advice["summary"], "", "## Put these first (pin them on GitHub, top of the CV)", ""]
        L += [f"{i}. **{b['repo']}** - {b['why']}" for i, b in enumerate(advice["best_for_applications"], 1)] + [""]

    L += ["## Ranking", "", "| # | Project | Score | Type | Demo | Tests | CI | Docker | README |",
          "|---:|---|---:|---|:-:|:-:|:-:|:-:|:-:|"]
    y = lambda b: "yes" if b else "-"
    for i, r in enumerate(projects, 1):
        L.append(f"| {i} | [{r.name}]({r.url}) | **{scores[r.name]['total']}** | {'AI' if project_kind(r) == 'ai' else 'Full-Stack'} "
                 f"| {y(r.has_demo)} | {y(r.has_tests)} | {y(r.has_ci)} | {y(r.has_docker)} | {r.readme_words} words |")
    L += ["", "The score (out of 100) rewards what recruiters check first: README 20, live demo 15, tests 15, CI 10, "
          "Docker 10, description & topics 10, in-demand stack 10, recent activity 10.", ""]

    L += ["## Project by project", ""]
    for r in projects:
        s, a = scores[r.name], per.get(r.name)
        L += [f"### {r.name} - {s['total']}/100", ""]
        if a:
            L += [f"**What it proves:** {a['value']}", "", f"**Quick win (under 1 hour):** {a['quick_win']}", "", "**Improve next:**"]
            L += [f"- {x}" for x in a["improvements"]]
            L += ["", f"**Deploy it?** {a['deploy']} - {deploy_hint(r)}", ""]
        missing = missing_items(r)
        if missing:
            L += ["<details><summary>Checklist (rule-based)</summary>", ""] + [f"- [ ] {m}" for m in missing] + ["", "</details>", ""]
        if not a:
            L += [f"**Deploy it?** {deploy_hint(r)}", ""]

    if advice:
        L += ["## To grow as a developer", ""] + [f"- {t}" for t in advice["career_tips"]] + [""]

    if skipped:
        L += ["## Repos not treated as CV projects", "", "<details><summary>Show</summary>", ""]
        L += [f"- {n}: {why}" for n, why in sorted(skipped.items())]
        L += ["", "To force one in, remove it from `ignore_repos` / `ignore_patterns` in `automation/config.json` "
              "(and from `rejected` in `data/github-sync.json`).", "", "</details>", ""]

    history = sync.get("log", [])[-6:]
    if history:
        L += ["## Run history", ""] + [f"- {h['date']}: {len(h['projects'])} project(s), {len(h['skills'])} skill(s) added" for h in history] + [""]

    REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
    REPORT_PATH.write_text("\n".join(L), encoding="utf-8")
    return REPORT_PATH


def run(use_claude: bool = True, token: str | None = None) -> RunResult:
    cfg = load_json(CONFIG_PATH, None)
    if cfg is None:
        raise SystemExit(f"Missing {CONFIG_PATH}")
    token = token or os.environ.get("GITHUB_TOKEN")
    claude = Claude(cfg.get("model", "claude-opus-5-5"), enabled=use_claude)
    repos = collect(cfg, token)
    new_projects, new_skills, skipped = update_cv_data(cfg, repos, claude)
    report = build_report(cfg, repos, skipped, new_projects, new_skills, claude)
    return RunResult(new_projects, new_skills, report, skipped)
