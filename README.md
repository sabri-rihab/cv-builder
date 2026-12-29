# Rihab Sabri – Bilingual CV Builder (EN / FR)

A single-page app that builds a one-page A4 CV in English or French, using the layout of the reference CV in `cv exemple/`.

Online: https://sabri-rihab.github.io/cv/ (or open `index.html` locally)

## How to use

1. **Customize CV** (left panel):
   - choose a CV (Full-Stack Developer, AI & Data Developer, or create / duplicate your own)
   - switch **English / Français** above the preview
   - tick the photo, contact links, education, **technical skills** (one chip per skill), experience,
     **Full-Stack projects** and **AI & Data projects**, soft skills and languages
2. The text size adjusts automatically so the CV always fits **on one A4 page**. The green badge shows the size and fill.
   You can switch to a manual size under **Text size**.
3. Click **Download PDF**, then choose **Save as PDF** in the print window (Margins: None/Default, Scale 100%).
4. **Edit content** lets you change every text in both languages (projects, skills, experience…).

Data is saved in your browser (`localStorage`, key `cvbuilder.v2`). Use **Export backup / Import backup** to move it to another browser.
The default photo is `photo.jpg`; uploading a new one stores it in the browser only.

## ATS notes

- The PDF has real, selectable text in a single reading order (name, title, contact, sections), not an image.
- Standard section headings (Education / Formation, Technical Skills / Compétences techniques, …).
- Icons are decorative SVGs and add no text. Links stay clickable.
- The name uses narrow letter spacing by default, because wide spacing is read as "R I H A B" by some parsers.
  Wide spacing is still available as an option.
- For the best results, select **Full address** under *Contact & links → Link text*.

`cv-backup.json` and `cv-import/` belong to the previous version (v1) of the builder and cannot be imported into this one.

## Automatic GitHub sync (every 2 weeks)

`automation/cv_sync.py` checks [github.com/sabri-rihab](https://github.com/sabri-rihab) and:

1. finds **new portfolio projects** (forks, exercises like `live-coding-*` / `Brief_*`, and repos in `ignore_repos` are skipped),
   writes a one-sentence **EN/FR description**, and adds them to `data/github-sync.json`;
2. finds **new skills** from each repo's languages and dependency files (composer.json, package.json, requirements.txt…);
3. rewrites **`reports/projects-report.md`**: projects ranked by value for a job search (score /100), what to fix in each one,
   which ones to deploy and where, and what to learn next.

The CV builder reads `data/github-sync.json` when it opens (on GitHub Pages or any web server) and adds the new projects and
skills with a **NEW** badge. Nothing is ticked automatically, and an item you delete is never re-added.

**Where it runs:** `.github/workflows/cv-sync.yml` runs it on GitHub's servers on the 1st and 15th of each month (free, your computer
can be off) and commits the changes. You can also start it from *Actions → CV sync → Run workflow*.
`automation/dags/cv_github_sync_dag.py` is the same job as an Apache Airflow DAG, if you run Airflow yourself.

**Claude:** add a repository secret `ANTHROPIC_API_KEY` (*Settings → Secrets and variables → Actions*) to get Claude-written descriptions
and recruiter-style advice (model `claude-opus-5-5`, about 2 requests per run). Without it the sync still works, using the GitHub
description and rule-based checks.

**By hand:** `pip install -r automation/requirements.txt`, then `python -m automation.run_sync` (add `--no-claude` to skip Claude).
Set `GITHUB_TOKEN` locally, otherwise GitHub allows only 60 requests per hour. Settings (ignored repos, model…) are in `automation/config.json`.
