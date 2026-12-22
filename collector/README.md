# Collector

Collects friendships between **consenting** Roblox users into `database/graph.db` and exports JSON you can open in the website. Read [Privacy and Roblox rules](../README.md#privacy-and-roblox-rules) first.

## Setup

Python 3.10 or newer. From the repository root:

```bash
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r collector/requirements.txt
```

### API key

Since 2 November 2026 the friends endpoints require authentication. This collector uses a Roblox **Open Cloud API key** and never your account cookie.

1. Open the [API Keys page](https://create.roblox.com/dashboard/credentials) in the Creator Dashboard and create a key.
2. Under *Access Permissions*, add the permission that grants the `friend:read` scope.
3. Optional but recommended: restrict the key to your IP address.
4. Copy `.env.example` to `.env` in the repository root and set `ROBLOX_API_KEY=...`. `.env` is git-ignored. Never commit or share the key.

Roblox disables keys that are unused for 60 days; re-enable yours on the same page. Do not ask other people for their keys: that breaks Roblox's Third-Party App Policy.

## Usage

```bash
# 1. Add people who agreed to take part (usernames or IDs; @123 for a numeric username).
python collector/main.py consent add YourName FriendName --note "asked in person, 3 Dec"
python collector/main.py consent add --file members.txt     # one per line, # for comments
python collector/main.py consent list

# 2. Crawl breadth-first from yourself (depth 0-5, default 3).
python collector/main.py crawl --seed YourName --depth 3

# 3. Export.
python collector/main.py export             # identified: exports/graph.json (stays local)
python collector/main.py export --public --output exports/public.json    # optional pseudonymized copy
```

| Command | What it does |
| --- | --- |
| `consent add / remove / list` | Manage the consent list. `remove` deletes everything stored about a person |
| `crawl --seed USER [--depth N] [--refresh-after DAYS] [--max-requests N]` | New crawl; reuses friend lists younger than 7 days |
| `resume [--max-requests N]` | Continue a paused crawl and retry failed users |
| `status` | Members, connections and the last crawl's progress |
| `export [--public] [--output PATH]` | Write the JSON file |
| `demo [--output PATH] [--size N]` | Write synthetic demo data (no API access) |

Global options go before the command: `python collector/main.py --db other.db -v status`.

**Pause and resume:** press Ctrl+C once to pause after the current request, then run `resume`. Progress is saved after every user.

**Incremental updates:** running `crawl` again only fetches lists that are older than `--refresh-after` days, or that were fetched before a new member was added (so that member's connections show up). `--refresh-after 0` refetches everything. A connection disappears once neither side reports it.

**After removing someone:** export again and delete older export files.

**Without `--output`,** `export --public` writes to `website/public/data/graph.json`, the file the website publishes. Don't commit that: the repository is public, and the deploy check accepts only demo data. `python collector/main.py demo` restores the demo.

## Request behavior

- Requests are spaced out: about 80 per minute for friend lists, and Roblox's documented limit is 100.
- On `429` the collector waits for `retry-after` / `x-ratelimit-reset`. When a response says no quota is left, it waits for the reset.
- Timeouts, network errors, `408` and `5xx` are retried with exponential back-off.
- Redirects are not followed, and the key is only sent to `*.roblox.com` over HTTPS (or to localhost, for tests).
- Errors: a `401`, or a `403` for the seed user, stops the crawl with a message; a `403` or "invalid user" for another member skips that member.

Endpoints used:

| Purpose | Endpoint | Auth |
| --- | --- | --- |
| Username → ID | `POST users.roblox.com/v1/usernames/users` | none |
| Profiles | `GET apis.roblox.com/cloud/v2/users/{id}`, falling back to `POST users.roblox.com/v1/users` | API key / none |
| Friend IDs | `GET friends.roblox.com/v1/users/{id}/friends/find` | API key (`friend:read`) |

`friends/find` is a web API that Roblox does not officially guarantee, so it may change. An unexpected response is reported as an error rather than treated as "no friends".

## Settings

Set in `.env` or as environment variables:

| Variable | Default |
| --- | --- |
| `ROBLOX_API_KEY` | none (needed for `crawl` and `resume`) |
| `RSG_DATABASE` | `database/graph.db` |
| `RSG_FRIENDS_INTERVAL`, `RSG_USERS_INTERVAL`, `RSG_CLOUD_INTERVAL` | `0.75`, `2`, `0.25` seconds between requests |
| `RSG_USERS_URL`, `RSG_FRIENDS_URL`, `RSG_CLOUD_URL` | Roblox hosts (used by tests) |

## Troubleshooting

| Message | Fix |
| --- | --- |
| `No members yet` | `consent add` yourself first |
| `Unauthorized (401)` | Key mistyped, expired, disabled, or blocked by its IP restriction |
| `Forbidden (403)` on the seed | Add the `friend:read` scope. If it persists, use your own account as the seed |
| `Rate limited (429)` | Nothing to do; it waits and continues |
| `Refusing to write identified data` | Identified exports may only go to `exports/` or outside the repository |

Exit codes: `0` success, `1` some users not found, `2` usage error, `3` authentication, `4` other Roblox error, `130` interrupted.

## Tests

```bash
pip install -r collector/requirements-dev.txt
python -m pytest collector
```

The tests use a local mock of the Roblox endpoints and need no network access or key.
