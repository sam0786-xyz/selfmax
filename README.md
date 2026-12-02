# SELFMAX

A private, personal platform for improving financial, physical, personal, and professional outcomes. Body, Skin, and Growth are modules in this app; Finance is the separate [Personal CFO](https://github.com/sam0786-xyz/personal-cfo).

The full plan, architecture, privacy rules, and roadmap are in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Layout

```text
app/
  platform/   # shared schemas; later auth, routing, recommendations, call_model()
  finance/    # adapter for the Personal CFO API
  body/
  skin/
  growth/
tests/
docs/
```

Domain modules (`finance`, `body`, `skin`, `growth`) must not import each other; shared code goes in `platform`. This is enforced by import-linter.

## Development

Requires [uv](https://docs.astral.sh/uv/).

```bash
uv sync
uv run ruff check .
uv run lint-imports
uv run pytest
```
