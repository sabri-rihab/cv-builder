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
