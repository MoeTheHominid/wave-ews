# Contributing to Wave EWS

Thank you for your interest in contributing to **Wave EWS**! Community contributions help improve alert accuracy, anti-spoofing resilience, geometry calculations, and overall reliability.

## How Can I Contribute?

* **Report Bugs:** Open an issue describing the unexpected behavior, steps to reproduce it, and your environment (OS and Python version).
* **Add Simulation Scenarios:** Create new JSON scenario files in `scenarios/` to test edge cases (e.g., multi-drone tracks, curved flight paths, dense grids, or coordinated spoofing attacks).
* **Suggest Enhancements:** Have ideas for items on the roadmap (such as SQLite persistence, anti-spoofing, or geodesic geometry)? Open an issue to discuss your approach before writing major code.
* **Submit Pull Requests:** Fix bugs, refine clustering/scoring logic, add simulation scenarios, or improve documentation.

## Development Setup

1. **Fork and clone the repository:**

   ```bash
   git clone https://github.com<your-username>/wave-ews.git
   cd wave-ews
   ```

2. **Create a virtual environment and install dependencies:**

   ```bash
   python -m venv .venv
   # Windows:
   .venv\Scripts\activate
   # macOS / Linux:
   source .venv/bin/activate

   pip install -r requirements.txt
   ```

3. **Configure environment variables (optional for offline engine work):**

   ```bash
   cp .env.example .env
   ```

   Add a test `BOT_TOKEN` from [@BotFather](https://t.me) if you are modifying `bot.py`.

## Pull Request Workflow

1. **Create a new branch** from `main` for your feature or bug fix:

   ```bash
   git checkout -b feat/your-feature-name
   ```

2. **Keep changes focused:** Make small, logical commits with clear messages.

3. **Verify your changes:**
   * Run the default offline simulation (`python -m wave_ews.simulate`) and existing scenario files (e.g., `python -m wave_ews.simulate scenarios/two_drones_spoof.json`) to verify that clustering, scoring, and track triangulation work without regressions.
   * Run `ruff check .` to ensure code formatting and linting rules pass.
   * If you modified `bot.py`, test the `/start`, `/whereami`, `/report`, and `/status` commands with a test Telegram bot.
   * Never commit your `.env` file or real bot tokens.
4. **Open a Pull Request** against `main` describing what changed and why.

## Code & Asset Guidelines

* Follow standard [PEP 8](https://python.org) Python style conventions and the `ruff` rules configured in `pyproject.toml`.
* Use clear type hints and docstrings, especially for geometry (`geo.py`), data models (`models.py`), and scoring logic (`engine.py`).
* Place any new diagrams or UI screenshots inside `assets/` and update `README.md` if setup steps, scenario defaults, or project structure change.

## Community Standards

Be respectful, constructive, and collaborative in all issues, reviews, and discussions.
