"""Airflow DAG: every 2 weeks, sync new GitHub projects/skills into the CV builder and refresh the report.

Setup (on the machine running Airflow):
  - pip install -r automation/requirements.txt   (inside the Airflow environment)
  - copy or symlink this file into your $AIRFLOW_HOME/dags folder
  - Airflow Variable  cv_repo_path   = absolute path of this cv-builder repo (a git clone with push rights)
  - optional Variables  github_token, anthropic_api_key  (or set GITHUB_TOKEN / ANTHROPIC_API_KEY in the worker env)
The same job also runs for free on GitHub Actions (.github/workflows/cv-sync.yml) without any server.
"""
from __future__ import annotations

import os
import subprocess
import sys
from datetime import datetime, timedelta

from airflow.decorators import dag, task
from airflow.models import Variable


def _setup():
    repo = Variable.get("cv_repo_path")
    if repo not in sys.path:
        sys.path.insert(0, repo)
    for var, env in (("github_token", "GITHUB_TOKEN"), ("anthropic_api_key", "ANTHROPIC_API_KEY")):
        value = Variable.get(var, default_var=None)
        if value:
            os.environ[env] = value
    from automation import cv_sync
    return repo, cv_sync


@dag(
    dag_id="cv_github_sync",
    description="Every 2 weeks: new GitHub projects & skills -> CV builder, plus a portfolio value report",
    schedule=timedelta(weeks=2),
    start_date=datetime(2027, 1, 1),
    catchup=False,
    default_args={"retries": 2, "retry_delay": timedelta(minutes=10)},
    tags=["cv", "github", "portfolio"],
)
def cv_github_sync():
    @task
    def pull_latest() -> None:
        repo, _ = _setup()
        subprocess.run(["git", "-C", repo, "pull", "--ff-only"], check=True)

    @task
    def collect_repos() -> list[str]:
        """Analyse every repo (cached by last push) and return their names."""
        _, cv_sync = _setup()
        cfg = cv_sync.load_json(cv_sync.CONFIG_PATH, {})
        return sorted(cv_sync.collect(cfg, os.environ.get("GITHUB_TOKEN")))

    @task
    def update_cv(_: list[str]) -> dict:
        """Add new projects (with EN/FR descriptions) and new skills to data/github-sync.json."""
        _, cv_sync = _setup()
        cfg = cv_sync.load_json(cv_sync.CONFIG_PATH, {})
        repos = cv_sync.collect(cfg, os.environ.get("GITHUB_TOKEN"))  # served from the cache filled by collect_repos
        claude = cv_sync.Claude(cfg.get("model", "claude-opus-5-5"))
        projects, skills, skipped = cv_sync.update_cv_data(cfg, repos, claude)
        return {"projects": projects, "skills": skills, "skipped": skipped}

    @task
    def write_report(changes: dict) -> str:
        """Rewrite reports/projects-report.md (ranking, what to fix, what to deploy)."""
        _, cv_sync = _setup()
        cfg = cv_sync.load_json(cv_sync.CONFIG_PATH, {})
        repos = cv_sync.collect(cfg, os.environ.get("GITHUB_TOKEN"))
        claude = cv_sync.Claude(cfg.get("model", "claude-opus-5-5"))
        return str(cv_sync.build_report(cfg, repos, changes["skipped"], changes["projects"], changes["skills"], claude))

    @task
    def commit_and_push(_: str) -> None:
        repo, _ = _setup()
        paths = ["data/github-sync.json", "data/github-state.json", "reports/projects-report.md"]
        subprocess.run(["git", "-C", repo, "add", *paths], check=True)
        if subprocess.run(["git", "-C", repo, "diff", "--cached", "--quiet"]).returncode == 0:
            return  # nothing changed
        subprocess.run(["git", "-C", repo, "commit", "-m", "chore: bi-weekly GitHub sync (projects, skills, report)"], check=True)
        subprocess.run(["git", "-C", repo, "push"], check=True)

    names = collect_repos()
    pull_latest() >> names
    commit_and_push(write_report(update_cv(names)))


cv_github_sync()
