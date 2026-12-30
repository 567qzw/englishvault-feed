# EnglishVault Daily Feed Archive

Append-only daily Kaoyan English I reading corpus for **轻悦读 (EnglishVault)** — curated for both daily intensive reading and future personal RAG retrieval.

## Layout (`daily-feed` branch)
- `daily-feed.json` — latest curated issue (12 high-purity articles)
- `index.json` — lightweight catalog of all archived dates
- `archive/YYYY-MM/YYYY-MM-DD.json` — permanent daily full-text corpus with topic & keyword metadata

## Schedule
- Runs daily at **06:30 Beijing Time (UTC 22:30)** via GitHub Actions.
- Cross-day deduplicated against the last 45 archived days.
