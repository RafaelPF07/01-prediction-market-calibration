---
description: Review Rafael's core code against the domain primer without rewriting it
---
Review the core file(s) Rafael names (default: `git diff` in `src/pmcal/core/`). Check against
CLAUDE.md section 4 and the pitfalls in section 12. Run `uv run pytest tests/core -q` and
`uv run ruff check .`. For each problem give: file and line, what is wrong, why it matters, and
a test that would expose it. Do NOT paste a corrected implementation. Order by severity, say
plainly if the code is correct, and end with the one thing to fix first.
