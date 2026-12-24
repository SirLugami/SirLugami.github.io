# Collector

Reads the friend list of **your own** Roblox account with your Open Cloud API key, stores it in a local SQLite database and exports JSON for the [website](../README.md). Persian guide: [README_FA.md](README_FA.md).

Read [Privacy and Roblox rules](../README.md#privacy-and-roblox-rules) first.

## Setup

Python 3.11 or newer. From the repository root:

```bash
python -m venv .venv
source .venv/bin/activate          # Windows (PowerShell): .venv\Scripts\Activate.ps1
python -m pip install -r collector/requirements.txt
```

## API key

Since 2 November 2026 Roblox's friend endpoints require authentication. The collector uses an **Open Cloud API key** and never your account cookie.

1. Open the [API Keys page](https://create.roblox.com/dashboard/credentials) in the Creator Dashboard and create a key with the account whose friends you want to see.
2. Under *Access Permissions*, add the permission that grants the `friend:read` scope. Reading names needs no extra permission.
3. Optional but recommended: restrict the key to your IP address and give it an expiry date.

Treat the key like a password: never commit or share it, and don't ask other people for theirs. Roblox disables keys that are unused for 60 days; you can re-enable them on the same page.

The collector asks for the key with a hidden prompt. For unattended runs, set the `ROBLOX_API_KEY` environment variable instead. It does not read `.env` files and never writes the key anywhere.

## Usage

```bash
python collector/collector.py          # collect (or continue), then export
```

A run checks the key, reads your friend list page by page, looks up each friend's name and writes `data/exports/social_graph.json`. Import that file on the website. For a few hundred friends, expect a few minutes.

| Option | What it does |
| --- | --- |
| *(none)* | Start or continue a collection, then export |
| `--status` | Show what the database holds (no API) |
| `--export` | Rewrite the JSON export (no API) |
| `--check` | Check Python, packages, the data folder, the database and `ROBLOX_API_KEY` |
| `--backup` | Write a verified, timestamped copy of the database to `data/backups/` |
| `--restore FILE` | Replace the database with a backup; the current one is backed up first |
| `--reset-state` | Forget an unfinished collection's position; collected data is kept |
| `--delete-data` | Delete the database, exports, logs and backups (`--keep-backups` keeps those) |
| `--yes` | Skip the confirmation for `--restore` and `--delete-data` |
| `--accept-empty` | Accept an empty friend list although friends are stored |
| `-v` | Show details |

## How it behaves

**Stop and continue.** Progress is saved after every page and every name. Press Ctrl+C once to stop after the current request. Run the collector again within an hour to continue from the saved page; later, the list is read again from the start.

**Updates.** Each completed run updates the friendships. A friend who is no longer listed is kept in the database as history but left out of new exports. An interrupted or failed run never removes anything. If Roblox suddenly returns an empty list, nothing changes unless you pass `--accept-empty`. Names are refreshed after 7 days.

**Account status**

| Status | Meaning |
| --- | --- |
| `expanded` | The friend list was collected (you) |
| `not_expanded` | The friend list was not collected (your friends); pale outline ring on the website |
| `friend_not_available` | Roblox reports the account as not found, so no friend list can be available; red on the website |
| `temporary_error` | Could not be checked this time; tried again on the next run |
| `permission_denied` | Access was denied for missing permissions. The collector does not set this for name lookups (a refused name says nothing about the friend list); it is understood when importing other authorized datasets |

Exports also carry per-user `lastCheckedAt` and `sources`, and per-relationship `sources`/`collectedAt`, so the website can show where every user and link came from. Databases from older versions are upgraded automatically (with a backup first).

**Requests**

| Purpose | Endpoint | Pace |
| --- | --- | --- |
| Whose key is it | `POST apis.roblox.com/api-keys/v1/introspect` | once per run |
| Friend IDs, 50 per page | `GET friends.roblox.com/v1/users/{id}/friends/find` | at most 80/min (Roblox: 100) |
| Names | `GET apis.roblox.com/cloud/v2/users/{id}` | at most 600/min (Roblox: 1000) |

- On `429` the collector waits as `retry-after` / `x-ratelimit-reset` asks. Timeouts, network errors, `408` and `5xx` are retried with exponential back-off; other errors are not retried.
- Redirects are not followed, and the key is only sent to `*.roblox.com` over HTTPS (or to localhost, for tests).
- `friends/find` is marked *experimental* by Roblox. An unexpected response is an error, never "no friends".

## Files and privacy

Everything is stored under `data/` (git-ignored):

```
data/Roblox_Social_Graph.db     SQLite database
data/exports/social_graph.json  website import
data/backups/                   database backups
data/logs/collector.log         log, with the key redacted
```

On Linux and macOS these files are readable by you only. One collector at a time may write to a data folder.

## Settings

Environment variables:

| Variable | Default |
| --- | --- |
| `ROBLOX_API_KEY` | none (hidden prompt) |
| `ROBLOX_OWNER_ID` | none; if set, the key must belong to this user |
| `RSG_DATA_DIR` | `data/` (not inside `website/`) |
| `RSG_FRIENDS_INTERVAL`, `RSG_USERS_INTERVAL` | `0.75`, `0.1` seconds between requests |
| `RSG_CONNECT_TIMEOUT`, `RSG_READ_TIMEOUT` | `10`, `30` seconds |
| `RSG_MAX_RETRIES`, `RSG_BACKOFF_BASE` | `5` retries, `1` second |
| `RSG_FRIENDS_URL`, `RSG_APIS_URL` | Roblox hosts (used by tests) |

## Troubleshooting

| Message | Fix |
| --- | --- |
| `Unauthorized (401)` | Key mistyped, expired, disabled or blocked by its IP restriction |
| `Forbidden (403)` or a `friend:read` warning | Add the permission that grants `friend:read` |
| `Rate limited (429)` | Nothing to do; it waits and continues |
| `Roblox returned no friends, but N are stored` | Try later and check your privacy settings; use `--accept-empty` only if you really have no friends |
| `Another collector is already working` | Wait for the other run to finish |
| `The Python package 'requests' is missing` | Activate the virtual environment, then install the requirements |
| PowerShell refuses to run `Activate.ps1` | Run `Set-ExecutionPolicy -Scope Process RemoteSigned` first |

Exit codes: `0` success, `1` cancelled, `2` setup or usage error, `3` authentication, `4` Roblox error, `5` database or export error, `130` interrupted.

## Demo data

`python collector/demo_data.py` rewrites the synthetic graph the public website shows. It uses no API.

## Tests

```bash
python -m pip install -r collector/requirements-dev.txt
python -m pytest collector
```

The tests use a local mock of the Roblox endpoints and need no network access or key.
