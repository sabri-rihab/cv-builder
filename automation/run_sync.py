"""Command line entry point:  python -m automation.run_sync [--no-claude]

Used by the GitHub Actions schedule (.github/workflows/cv-sync.yml) and handy to run by hand.
"""
import argparse
import logging

from automation import cv_sync


def main() -> None:
    ap = argparse.ArgumentParser(description="Sync new GitHub projects and skills into the CV builder, and refresh the portfolio report.")
    ap.add_argument("--no-claude", action="store_true", help="skip Claude: GitHub descriptions and rule-based advice only")
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    res = cv_sync.run(use_claude=not args.no_claude)
    print(f"New projects: {[p['repo'] for p in res.new_projects] or 'none'}")
    print(f"New skills:   {[s['en'] for s in res.new_skills] or 'none'}")
    print(f"Report:       {res.report_path.relative_to(cv_sync.ROOT)}")


if __name__ == "__main__":
    main()
