# Changelog

## Unreleased

- Atomic application state writes and run locking.
- Dry-run no longer modifies application records.
- Fail closed on configured Gemini errors and invalid decisions.
- Require explicit live action and manual reconciliation of uncertain submissions.
- Recheck login, report navigation errors and disable HTML debug capture by default.
- Migrate from the retired google-generativeai SDK to google-genai with configurable model and request timeout.
- Add offline regression tests and CI.

## 2025-02-10

- Added JobVision auto-apply script: `jobvision_auto_apply.py`.
- Filter accepts only jobs with دورکاری (remote), گلستان (Golestan), or گرگان (Gorgan).
- Skip internship titles (کارآموز, Intern).
- Optional Gemini scoring; progress saved in `data/sent_jobs.json` and `data/applications.json`/`.csv`.
- Config in `config.py` and `.env.example`; debug HTML saved on errors.
- Added `--dry-run` and `--headless` CLI options.
- Added `.gitignore` for .env, logs, data, debug_html.
