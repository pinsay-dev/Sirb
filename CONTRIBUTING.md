# Contributing to Sirb (سِرْب)

Thank you for your interest in contributing to Sirb!

## Local Setup

1. Clone the repository:
   ```bash
   git clone https://github.com/pinsay-dev/sirb.git
   cd sirb
   ```
2. Install the only external Python dependency (`PyYAML`, see [`requirements.txt`](requirements.txt)):
   ```bash
   python3 -m pip install -r requirements.txt
   ```
   (When contributing to the codebase, you do not need to run `install.sh` against your personal `HOME`; the test suite runs hermetically in temporary directories.)

## Running Tests

Run the unit test suite from `company/tests/` with non-interactive stdin (`< /dev/null`):

```bash
cd company/tests
python3 -m unittest discover < /dev/null
```

Or use the CI test runner (prints tracebacks immediately on failure):

```bash
cd company/tests
python3 ci_unit.py < /dev/null
```

To run a specific test module or test case:

```bash
cd company/tests
python3 -m unittest test_ui_i18n test_install test_sirb_compat -v < /dev/null
```

Browser acceptance tests (Playwright for Node) skip automatically when Playwright or Chromium is not found. To point them at an existing Chromium binary, set `QA_CHROMIUM`:

```bash
QA_CHROMIUM=/path/to/chrome-headless-shell python3 -m unittest test_qa_one_family_console -v < /dev/null
```

## Project Rules and Conventions

- **Minimal dependencies:** Use the Python 3.9+ standard library and `PyYAML` only. Do not add new third-party runtime dependencies or build steps for the web console (the UI is plain HTML, CSS, and ES modules).
- **i18n parity:** Every UI string must exist in both [`ui/i18n/en.json`](ui/i18n/en.json) and [`ui/i18n/ar.json`](ui/i18n/ar.json) with identical keys and `{placeholder}` names. Verify with:
  ```bash
  cd company/tests && python3 -m unittest test_ui_i18n -v < /dev/null
  ```
- **Logical CSS for RTL:** The console supports both English (LTR) and Arabic (RTL). Use CSS logical properties (`margin-inline`, `padding-inline`, `inset-inline-start`, `border-inline-start`, `text-align: start/end`) rather than physical `left`/`right` properties.
- **Font licensing:** Sirb ships **Noto Sans Arabic** under SIL OFL 1.1. Never commit proprietary or non-redistributable font files (such as Thmanyah Sans) or CSS `url()` references pointing to them.
- **No secrets or personal paths:** Never commit API keys, tokens, credentials, local user paths, or personal email addresses in code, tests, fixtures, or documentation.

## Licensing

By submitting a contribution to this repository, you agree that your contribution is licensed under the **Apache License, Version 2.0** (see [`LICENSE`](LICENSE), Section 5).
