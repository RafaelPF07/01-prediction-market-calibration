# Work log

One entry per session, newest at the bottom. Claude Code appends a summary at the end of each
session (`/log`). Keep entries short.

Template:

```
## YYYY-MM-DD (N h)
Goal:
Done:
Learned:
Stuck on / open questions:
Next:
```

## 2026-10-21 (scaffold)
Goal: set up the repository.
Done: plumbing written and tested (HTTP client with rate limit and retries, Kalshi and
Polymarket parsers against JSON fixtures, SQLite store, collector, CLI, plots, HTML report).
Core modules stubbed with failing (xfail) tests. API facts checked against official docs.
Learned: Polymarket Gamma returns some arrays as JSON strings; V2 markets use positionIds;
Kalshi moves old settled markets to /historical.
Next: M0 then M1 (fees and books).
