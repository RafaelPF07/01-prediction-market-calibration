# data/

| Path | Contents | Committed? |
| --- | --- | --- |
| `pmcal.sqlite` | The SQLite database (markets, snapshots, books, resolutions, price history, matches, gaps). Created by `uv run pmcal init-db`. | No |
| `raw/` | Optional raw JSON dumps while debugging an API shape. | No |
| `processed/` | Parquet/CSV exports for notebooks. | No |
| `private/` | Anything you do not want Claude Code to read. Denied in `.claude/settings.json`. | No |

Publish code and aggregate statistics, not bulk raw venue data. Check each venue's terms first.
