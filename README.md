# Roblox Social Graph

Explore your Roblox friend list as an interactive network, on your own computer.

**Live site: <https://SirLugami.github.io/>** (shows synthetic demo data, not real users)

- **[`collector/`](collector/README.md)** (Python): reads the friend list of **your own** account with your Open Cloud API key, stores it in a local SQLite database and exports JSON. Persian guide: [`collector/README_FA.md`](collector/README_FA.md).
- **[`website/`](website)** (React, TypeScript, Cytoscape.js): a static dashboard on GitHub Pages. There is no backend; your export is read in your browser only.

*Unofficial project, not affiliated with or endorsed by Roblox Corporation.*

## What you get, and what you don't

- You and your friends, with usernames, display names and profile links.
- **Red nodes** are accounts Roblox reports as unavailable (deleted, for example). No other account is colored red.
- **No links between your friends.** The collector reads only your own friend list, so the graph is a star. Mutual friends are shown as *unknown*, not as zero.

## Quick start

Requirements: Python 3.11 or newer and git. Node.js 22.12+ only if you want to run the website yourself.

```bash
git clone https://github.com/SirLugami/SirLugami.github.io.git
cd SirLugami.github.io

python -m venv .venv
source .venv/bin/activate          # Windows (PowerShell): .venv\Scripts\Activate.ps1
python -m pip install -r collector/requirements.txt

python collector/collector.py      # asks for your API key; input is hidden
```

Create the key on the [API Keys page](https://create.roblox.com/dashboard/credentials) of the Creator Dashboard with the `friend:read` permission. Details are in the [collector guide](collector/README.md#api-key).

Then open <https://SirLugami.github.io/>, click **Import JSON** and choose `data/exports/social_graph.json` (or drag it onto the page; selecting several files merges them). The file is read in your browser only: the site has no server to send it to, and its Content Security Policy blocks requests to other origins. Reloading the page brings back the demo.

## Privacy and Roblox rules

Your friends' names and friendships are their data, not only yours.

- Keep the database and exports on your computer. `data/` is git-ignored; never commit or share these files. The repository is public.
- The collector reads only the list of the account that owns the API key, uses no cookies, and never writes the key to disk.
- Roblox's rules limit what may be done with friend data. In particular, its [June 2026 privacy reminder](https://devforum.roblox.com/t/a-reminder-about-user-privacy-and-third-party-integrations/4665118) says not to build tools that expose one user's data to another or that analyze or share friend lists publicly, while private, non-social features for an individual player are fine. See also the [data stewardship post](https://devforum.roblox.com/t/roblox-data-stewardship-principles-cookie-based-api-update/4579220) and the [Third-Party App Policy](https://en.help.roblox.com/hc/en-us/articles/37924211313044-Creator-Third-Party-App-Policy). You are responsible for following them and the data protection law that applies to you, such as the GDPR.
- `python collector/collector.py --delete-data` removes everything the collector stored.

## Website

```bash
cd website
npm ci
npm run dev        # http://localhost:5173/
```

- Force-directed graph with zoom, pan, drag, fit-to-screen and a legend (distance from the seed user, who is you in your own export; unavailable accounts)
- Search by username, display name or ID; keyboard shortcuts `/` search, `+` `-` zoom, `F` fit, `Esc` close
- Details panel: direct connections, mutual friends (listed and counted where known), account status, profile link, focus on a user's circle, shortest path between two users
- Statistics: users, connections, average, groups, density, unconnected, communities, users and connections per depth, most connected and most mutual links
- Filters: maximum depth, expansion status, minimum connections, hide unconnected, names on/off
- JSON import with validation: pick or drop **several** authorized datasets at once to merge them (users and connections deduplicated, depth keeps the minimum, provenance kept); clear loading, empty and error states; a badge that shows where the data came from
- Responsive: on small screens the panels become a drawer and a bottom sheet

Other scripts: `npm test`, `npm run typecheck`, `npm run build`, `npm run preview`.

The committed `website/public/data/graph.json` is **synthetic demo data**. To restore it: `python collector/demo_data.py`.

## Data format

The collector writes, and the website reads (shortened; more metadata fields are written):

```json
{
  "metadata": {
    "generated_at": "2026-12-22T12:00:00.000000Z",
    "total_users": 3,
    "total_connections": 2,
    "crawl_depth": 1,
    "source": "collector",
    "seed_id": "1001",
    "coverage": "owner_friends_only"
  },
  "nodes": [
    { "id": "1001", "username": "ExampleOwner", "displayName": "Owner", "depth": 0, "status": "expanded",
      "sources": ["Roblox friends/find (Open Cloud API key, friend:read)"], "lastCheckedAt": "2026-12-22T12:00:00.000000Z",
      "profileUrl": "https://www.roblox.com/users/1001/profile", "directCount": 2, "friendCount": 2 },
    { "id": "1002", "username": "ExampleFriend", "displayName": "Friend", "depth": 1, "status": "not_expanded",
      "profileUrl": "https://www.roblox.com/users/1002/profile", "directCount": 1, "mutualFriendCount": null },
    { "id": "1003", "username": null, "displayName": null, "depth": 1, "status": "friend_not_available",
      "directCount": 1, "mutualFriendCount": null }
  ],
  "edges": [{ "source": "1001", "target": "1002" }, { "source": "1001", "target": "1003" }]
}
```

| Field | Meaning |
| --- | --- |
| `nodes[].id` | Roblox User ID as a string; the only required node field |
| `nodes[].username`, `displayName` | `null` if the collector has no name; the site then shows the ID |
| `nodes[].profileUrl` | Optional; only `roblox.com` profile links are used; omitted for unavailable accounts |
| `nodes[].depth` | Optional; steps from the owner (the seed) |
| `nodes[].status` | Optional expansion status: `expanded` (friend list read), `not_expanded` (not checked yet; pale outline ring), `friend_not_available` (red), `temporary_error` (yellow with a pale ring) or `permission_denied` (orange). Older exports with `accessible`/`inaccessible` still import and are mapped |
| `nodes[].lastCheckedAt` | Optional: when this user's data/status was last checked |
| `nodes[].sources`, `edges[].sources` | Optional provenance: the datasets that reported this user/relationship (`edges[]` may also carry `collectedAt`) |
| `nodes[].friendCount` | Owner only: all friends Roblox lists, including entries it hides |
| `edges[]` | Undirected friendship; each pair appears once |
| `metadata.source` | `collector` (identified data), `demo`, or `anonymized` |
| `metadata.coverage` | `owner_friends_only`: links between friends were not collected. `multi_source`: merged from several datasets |

The site skips broken entries (duplicates, unknown IDs, self-links) with a visible warning.

### Merging several datasets

Select several authorized JSON files in the import dialog (or drop several files at once) and the site merges them locally: users are deduplicated by Roblox user ID, edges by their endpoint pair, depth keeps the minimum discovered value, and provenance is preserved. Conflicts never overwrite better data with weaker data — a real name beats a missing one, a conclusive expansion status beats a temporary failure, and only a newer check replaces an older name. Relationships are shown only when a dataset actually reported them; anything a dataset did not collect stays unknown, never guessed.

The collector itself is unchanged in what it may read: only your own account's friend list, with your own API key. Deeper levels (depth 2+) can appear when you merge in other authorized datasets that legitimately collected those relationships.

## Deployment

[`.github/workflows/deploy.yml`](.github/workflows/deploy.yml) tests the collector (Linux and Windows) and tests and builds the website on every push to `main` and every pull request. Pushes to `main` deploy `website/dist` to <https://SirLugami.github.io/>. To redeploy without a change, run the workflow from the *Actions* tab. The repository's Pages source must be **GitHub Actions** (*Settings → Pages*).

The website tests fail, and so does the deploy, unless `graph.json` is demo data. Publishing anything else would mean changing [`publishedData.test.ts`](website/src/publishedData.test.ts) on purpose; read [Privacy and Roblox rules](#privacy-and-roblox-rules) first.

## Project layout

```
collector/          Python collector: CLI, API client, SQLite, exporter, tests
website/            React app
  public/data/      graph.json served by the site (demo data)
  src/graph/        data format, analytics, layout, canvas styling
  src/components/   UI panels and the Cytoscape canvas
  src/hooks/        data loading, layout worker, shortcuts, drag and drop
secrets/            ignored by git (the collector reads no files from it)
data/               local database, exports, backups and logs (git-ignored, created on first run)
```

## Limitations

- **Not yet run against the live Roblox API.** The collector is tested against a local mock that follows the documented request and response formats.
- `friends/find` with an API key is marked **experimental** by Roblox, so it may change or stop working.
- Only your own friend list is collected. Reading other people's lists is not attempted.
- Roblox hides some data (for example, friend lists of Australian under-16 users are empty by default).
- Very large graphs work but get slower to interact with. In a test without a GPU, 5,000 users took about 10 s to lay out.
