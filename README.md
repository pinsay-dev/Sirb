[English](README.md) · [العربية](README.ar.md)

# Sirb (سِرْب)

**Sirb** is an open-source, local-first multi-agent orchestrator that runs a software product as a small product company of AI coding agents.

You act as the **CEO** (the human owner), and Sirb organizes your AI tools into specialized roles—`pm`, `lead`, `builder`, `reviewer`, `qa`, and `devops` (plus optional specialists like `db-architect`, `designer`, `security`, and `docs`). It includes a local web console (`127.0.0.1`), git-backed recorded state (`state: v2`), and multi-provider model routing so each role runs on a model suited to its tier with cross-family review and automatic backups.

![Sirb console](docs/console.png)

## Requirements

- **Python 3.9+** and `PyYAML` ([`requirements.txt`](requirements.txt))
- **git** (and `bash` on macOS/Linux, or PowerShell on Windows)
- At least one supported AI coding CLI signed in on your machine:
  - **Claude Code** (`claude`)
  - **OpenAI Codex CLI** (`codex`)
  - **Antigravity CLI** (`agy`)
  - **OpenCode** (`opencode`)

## Install

Clone the repository and run the installer once per machine:

**macOS / Linux:**
```bash
git clone https://github.com/pinsay-dev/sirb.git
cd sirb
./install.sh
```

**Windows (PowerShell):**
```powershell
git clone https://github.com/pinsay-dev/sirb.git
cd sirb
.\install.ps1
```

`sirb` is the primary command, with `company` available as a compatibility alias. The installer links `sirb`, `company`, and `agency` into `~/.local/bin` (on Windows, `%LOCALAPPDATA%\sirb\bin`) and installs the agent skills into the AI tool config folders it finds.

Verify the installation:
```bash
sirb where
```

## Update

Update your checkout and restart any running local consoles:

```bash
sirb update
```

`sirb update` runs `git pull --ff-only` in the kit directory and restarts running consoles on the same ports (pass `--no-restart` to keep running consoles on the previous code). You can also run `git pull --ff-only` directly inside the cloned directory.

## Start your first company

Inside any product git repository:

```bash
cd path/to/your-product
sirb start
```

`sirb start` (and `company start`) opens the console on "Start a company" and prints its local address. The wizard walks through your product details, detected AI tools, lead model family, and each core role's onboarding questions—marking pre-filled answers as **from your files** or **suggestion**.

Prefer the terminal? Run `company start --terminal` to answer in the CLI, or ask your AI tool to **"start company"** (which uses `company onboarding <role>`).

By default, Sirb creates a local git-backed recorded-state repository (`state: v2`) outside your project (`~/company-data/<product>`), keeping `company/company.yml` in your repo while storing work folders, hand-offs, and the append-only event log separately. Use `sirb start --files` if you prefer keeping state files inside the repository.

Open or return to the console anytime:

```bash
sirb open
```

## Supported AI tools

| Tool | Sign in | Check |
|---|---|---|
| Claude Code | `claude auth login` | `claude auth status` |
| OpenAI Codex CLI | `codex login` | `codex login status` |
| Antigravity CLI | Run `agy` once and sign in | `agy models` |
| OpenCode | `opencode auth login` | `opencode auth list` |

## Arabic typography (optional)

Sirb ships with **Noto Sans Arabic** (`ui/assets/noto-sans-arabic/`, SIL OFL 1.1) so the Arabic RTL interface works out of the box offline. If you already hold your own local copy of **Thmanyah Sans**, you can point Sirb at your `.woff2` folder without copying files into the repository:

```bash
sirb fonts arabic /path/to/thmanyah-woff2-folder
```

## License, Contributing, and Security

- **License:** [Apache License 2.0](LICENSE) — see [`NOTICE`](NOTICE) for third-party component and font notices.
- **Contributing:** See [`CONTRIBUTING.md`](CONTRIBUTING.md) for local setup, tests, and project conventions.
- **Security:** See [`SECURITY.md`](SECURITY.md) for Sirb's local security model and how to report vulnerabilities privately.
