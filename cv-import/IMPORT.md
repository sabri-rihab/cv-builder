# Bilingual CV data import (EN / FR)

The CV builder is at https://sabri-rihab.github.io/cv/ (or open `index.html` locally).

## Import every project and technical skill

1. Download **[all_data.json](./all_data.json)** from this directory (use GitHub's **Download raw file** option or local file).
2. Open the CV builder and click **+ Import data (EN / FR)**.
3. Choose `all_data.json`.
4. The importer merges **12 projects, education, experience, and 10 technical-skills categories**, each with English and French titles and descriptions. It updates entries by stable ID, prevents duplicates on repeated imports, and preserves your existing CVs, profile and unrelated saved information.
5. Go to **2. Create CV**, add any skills and projects you want, and select **EN** or **FR**. Both versions are stored in the same data.

For projects only, you can still import **[projects-items-only.json](./projects-items-only.json)** using the same button.

## Full Backup and Restore

You can also use **cv-backup.json** via **Import JSON / Backup** in the header to restore the full preconfigured profile, CV templates, and items.

## JSON format

`all_data.json` has a top-level `items` array with entries having `type: "project"`, `type: "technologies"`, `type: "experience"`, or `type: "education"`. Each entry has a stable `id` and bilingual `title`, `sub`, and `text` properties:

```json
{
  "items": [
    {
      "id": "tech-frontend",
      "type": "technologies",
      "title": {"en": "Front-End", "fr": "Front-End"},
      "text": {"en": "HTML5 / CSS3 - JavaScript (ES6+) - Blade - Tailwind CSS - Alpine.js", "fr": "HTML5 / CSS3 - JavaScript (ES6+) - Blade - Tailwind CSS - Alpine.js"},
      "sub": {"en": "", "fr": ""},
      "link": "",
      "date": ""
    }
  ]
}
```

## Editing, backups, and compatibility

In **1. My Info**, edit English and French independently. In **2. Create CV**, the selected language determines which version is displayed and which headline is edited. Data is stored locally in your browser under `cvbuilder.v1`.
