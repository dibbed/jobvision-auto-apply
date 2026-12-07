# Local validation, 2026-12-07

- Fourteen hand-labelled synthetic location/title cases and ten job-link cases; real local Chromium fixture for job cards and unique button association; mocked redirect and rejection cases.
- Reproduce with TEST_BROWSER=1 in the environment and `python -m pytest -q`.
- No authenticated JobVision activity, application submission, representative real job dataset, or live Gemini evaluation. Synthetic cases do not estimate real-world accuracy.

Results are local observations, not production guarantees or published CI runs.

Final local pytest: 42 passed with TEST_BROWSER=1.
