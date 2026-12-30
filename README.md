# EnglishVault Daily Feed Archive

Append-only daily Kaoyan English I reading corpus for **轻悦读 (EnglishVault)** — curated from 5 free, unpaywalled English publications with natural 420–1080 word complete articles:

- **TIME** (US society, business & opinion)
- **The Conversation** (US / UK / AU academic essays)
- **Smithsonian Smart News** (culture, history & science discoveries)
- **The Guardian** (UK opinion, science, tech, business & education)
- **NPR** (US science, tech & reporting)

## Layout (`daily-feed` branch)
- `daily-feed.json` — latest curated issue (20 balanced articles)
- `index.json` — lightweight catalog of all archived dates
- `archive/YYYY-MM/YYYY-MM-DD.json` — permanent daily full-text corpus with topic & keyword metadata

## Schedule
- Runs daily at **06:30 Beijing Time (UTC 22:30)** via GitHub Actions.
- Cross-day deduplicated against the last 45 archived days.

