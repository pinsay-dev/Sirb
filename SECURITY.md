# Security Policy

## Reporting a Vulnerability

Please report security vulnerabilities privately using **GitHub Private Vulnerability Reporting**:

- https://github.com/pinsay-dev/sirb/security/advisories/new

Please do **not** open public GitHub issues for security vulnerabilities. Include steps to reproduce, affected files or commands, and any relevant impact details so the maintainers can investigate and address the issue promptly.

## Local Security Model

Sirb is designed to run locally on the user's machine:

- **Loopback-only web console:** `sirb serve` (and `company serve`) binds strictly to `127.0.0.1` and does not expose the console on public network interfaces.
- **CSRF and Origin protection:** State-changing `/api/` endpoints require a per-server session token (`X-Company-Token`) and validate the `Origin` header against the local console address.
- **Credential storage:** API keys managed via `sirb keys` are stored in the operating system's credential store (macOS Keychain, Linux Secret Service, or Windows Credential Manager) or an owner-only (`0600`) file under `$SIRB_STATE_DIR` when no system keychain is available—never in git repositories.
- **Local font serving:** User-supplied Arabic fonts configured via `sirb fonts arabic <folder>` are served strictly from `127.0.0.1` using an allowlisted set of filenames, never copied into project repositories.
