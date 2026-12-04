# Repository Guidelines

## Project Structure & Module Organization

This repository contains the Home Assistant side of Habi Panel.

- `custom_components/habi_panel/` contains the integration backend.
  - `__init__.py` manages setup and unloading.
  - `config_flow.py` handles UI configuration.
  - `pairing.py` manages panel pairing and credentials.
  - `session.py` implements authenticated WebSocket sessions and per-panel layout delivery.
  - `layout.py` validates panel documents, including the `display` carousel.
  - `library.py` stores the shared screen library, logical displays, and per-display local/archived screens.
  - `layout_api.py` exposes the admin editor WebSocket commands.
  - `demo_services.py` polls the standalone notification/time demo services.
  - `cards.py` describes the per-card entity/title/action metadata.
  - `state.py` formats Home Assistant entity values for placed cards.
  - `switch.py` exposes the panel-advertised relays as switches.
  - `editor.py` registers the admin-only frontend panel and serves the editor bundle.
  - `static/` is the committed, built editor bundle; never hand-edit it.
  - `const.py` defines shared constants and protocol values.
  - `translations/` contains user-facing localized strings.
- `frontend/` is the TypeScript + React + Vite source for the editor. Run `npm run build` there to regenerate `custom_components/habi_panel/static/`, and commit both.
- `demo_services/` holds two standalone Python HTTP demos (`notification-service`, `time-service`) for the panel's dynamic header icons. They use only the standard library and are intentionally not part of the integration.
- `tests/` mirrors backend behavior with `test_*.py` modules. Shared fixtures live in `conftest.py`; `fake_panel.py` simulates panel hardware.
- `docs/ha-integration.md` is the canonical Home Assistant architecture and protocol design.
- The sibling `habi-panel` repository contains firmware and UI code.

## Build, Test, and Development Commands

This Python integration has no separate build step. Run commands from the repository root:

```bash
.venv/bin/pip install -r requirements_test.txt   # test tooling only
.venv/bin/pytest
.venv/bin/pytest tests/test_session.py
.venv/bin/ruff check .
.venv/bin/ruff format --check .
cd frontend && npm run build
python3 demo_services/notification-service/server.py   # demo services
python3 demo_services/time-service/server.py
```

The panel's service URLs default to `http://127.0.0.1:8099` and
`http://127.0.0.1:8100`; set them per panel in **Configure → Demo
services** when they run elsewhere.

Use the full test suite before submitting changes. Run a focused test module while developing a specific feature. Rebuild the frontend bundle whenever you change `frontend/` and commit `custom_components/habi_panel/static/` with it.

## Coding Style & Naming Conventions

Target Python 3.14 and follow Ruff’s configured 88-character line limit. Use four-space indentation, type annotations, and async Home Assistant APIs.

Use `snake_case` for modules, functions, fixtures, and variables; `PascalCase` for classes; and `UPPER_SNAKE_CASE` for constants. Keep integration-specific values in `const.py`. Name tests after behavior, for example `test_rejects_expired_pairing_code`.

Run Ruff before committing. Do not add dependencies without updating the project metadata and documenting why Home Assistant core APIs are insufficient.

## Testing Guidelines

Tests use `pytest`, `pytest-asyncio`, and Home Assistant’s custom-component test helpers. Add regression tests for fixes and cover successful, failure, authentication, and cleanup paths where relevant. Prefer existing fixtures and the fake panel instead of external network services.

## Commit & Pull Request Guidelines

The repository currently has no commit history. Use short, imperative commit subjects such as `Add pairing code validation`.

Pull requests should explain the user-visible or protocol impact, identify relevant tests, and link related issues or design sections. Include screenshots for config-flow or future editor changes. Keep protocol behavior consistent with `docs/ha-integration.md`, or update that document in the same change.

## Security & Configuration

Never log or commit panel access tokens, refresh tokens, Home Assistant secrets, or generated credentials. Tests must use synthetic identities and loopback-only services.
