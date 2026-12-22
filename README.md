# Roblox Social Graph

Explore the friendship network between Roblox users **who have agreed to be included**.

**Live site: <https://SirLugami.github.io/>** (shows synthetic demo data, not real users)

- **[`collector/`](collector/README.md)**: a Python tool that runs on your computer. It crawls friendships breadth-first, stores them in SQLite and exports JSON.
- **[`website/`](website)**: a static React + TypeScript + Cytoscape.js dashboard, deployed to GitHub Pages. There is no backend.

*Unofficial project, not affiliated with or endorsed by Roblox Corporation.*

## Privacy and Roblox rules

**Read this before you collect real data. Using this tool on real accounts may break Roblox's rules, even with consent.**

Roblox treats user IDs, usernames and friend lists as user data.

- Its [data stewardship post](https://devforum.roblox.com/t/roblox-data-stewardship-principles-cookie-based-api-update/4579220) (April 2026) allows gathering user data with the user's consent through official channels. It also announces a rule against deriving "a user's connections social graph", and states no consent exception.
- Its [privacy reminder](https://devforum.roblox.com/t/a-reminder-about-user-privacy-and-third-party-integrations/4665118) (June 2026) says not to build tools that expose one user's data to another, or that analyze or share friend lists publicly.
- The [Third-Party App Policy](https://en.help.roblox.com/hc/en-us/articles/37924211313044-Creator-Third-Party-App-Policy), as checked on 22 December 2026, does not contain the social graph rule yet. It lists `friend:read` as an allowed scope for no app category.

So the public website shows demo data only, and real data is viewed on your own computer. To limit the risk, this project:

- only stores people on your **consent list**, and only friendships between two of them. Other friend IDs are discarded before anything is written.
- publishes only **synthetic demo data**: the deploy check refuses anything else.
- can write a **pseudonymized** copy (`Member 1`, `Member 2`, with no IDs, profile links or friend counts).
- keeps identified exports on your computer (`exports/`, git-ignored).
- deletes a person's data with `consent remove`.
- only authenticates with **your own** Open Cloud API key, never with cookies.

You are responsible for having that consent (for under-16s, a parent's permission), and for following Roblox's terms and the data protection law that applies to you, such as the GDPR.

## Quick start

Requirements: Python 3.10+, Node.js 22.12+ and git.

```bash
git clone https://github.com/SirLugami/SirLugami.github.io.git
cd SirLugami.github.io

python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r collector/requirements.txt

cp .env.example .env               # then paste your API key, see collector/README.md

python collector/main.py consent add YourName FriendName
python collector/main.py crawl --seed YourName --depth 3
python collector/main.py export             # for you only: exports/graph.json
```

**View your graph:** open <https://SirLugami.github.io/> and use **Import JSON** (or drag `exports/graph.json` onto the page). The file is read in your browser only. The site has no server to send it to, and its Content Security Policy blocks requests to other origins. Reloading the page brings back the demo.

## Website

```bash
cd website
npm install
npm run dev        # http://localhost:5173/
```

- Force-directed graph with zoom, pan, drag, fit-to-screen and a legend colored by distance from the seed
- Search by username, display name or ID; keyboard shortcuts `/` search, `+` `-` zoom, `F` fit, `Esc` close
- Details panel: direct connections and mutual counts, profile link (identified data only), focus on a user's circle, shortest path between two users
- Statistics: users, connections, average, groups, density, unconnected, most connected
- Filters: distance from seed, minimum connections, hide unconnected, names on/off
- JSON import with validation, clear loading, empty and error states, and a badge that shows where the data came from
- Responsive: on small screens the panels become a drawer and a bottom sheet

Other scripts: `npm test`, `npm run typecheck`, `npm run build`, `npm run preview`.

The committed `website/public/data/graph.json` is **synthetic demo data**. To restore it: `python collector/main.py demo`.

## Data format

The collector writes, and the website reads:

```json
{
  "metadata": {
    "generated_at": "2026-12-22T12:00:00.000000Z",
    "total_users": 2,
    "total_connections": 1,
    "crawl_depth": 3,
    "source": "collector",
    "seed_id": "123456"
  },
  "nodes": [
    {
      "id": "123456",
      "username": "ExampleUser",
      "displayName": "Example",
      "profileUrl": "https://www.roblox.com/users/123456/profile",
      "depth": 0,
      "friendCount": 42
    },
    {
      "id": "789012",
      "username": "OtherUser",
      "displayName": "Other",
      "profileUrl": "https://www.roblox.com/users/789012/profile",
      "depth": 1
    }
  ],
  "edges": [{ "source": "123456", "target": "789012" }]
}
```

| Field | Meaning |
| --- | --- |
| `nodes[].id` | Roblox User ID as a string (pseudonym such as `m1` in public exports) |
| `nodes[].username`, `displayName` | Required by the format; the site falls back gracefully if missing |
| `nodes[].profileUrl` | Optional; only `roblox.com` profile links are used |
| `nodes[].depth` | Optional; steps from the seed user |
| `nodes[].friendCount` | Optional; all friends Roblox reports, including people not in the graph |
| `edges[]` | Undirected friendship; each pair appears once |
| `metadata.source` | Optional: `collector` (identified), `anonymized` or `demo` |

Entries that are broken (duplicates, unknown IDs, self-links) are skipped with a visible warning.

## Deployment

[`.github/workflows/deploy.yml`](.github/workflows/deploy.yml) tests the collector (Linux and Windows) and tests and builds the website on every push to `main` and every pull request. Pushes to `main` deploy `website/dist` to <https://SirLugami.github.io/>. To redeploy without a change, run the workflow from the *Actions* tab. The repository's Pages source must be **GitHub Actions** (*Settings → Pages*).

The deploy fails unless `graph.json` is demo data. Publishing anything else means changing [`publishedData.test.ts`](website/src/publishedData.test.ts) on purpose; read [Privacy and Roblox rules](#privacy-and-roblox-rules) first, and remember that the repository itself is public.

## Project layout

```
collector/          Python collector (CLI, API client, SQLite, exporter, tests)
website/            React app
  public/data/      graph.json served by the site
  src/graph/        data format, analytics, layout, canvas styling
  src/components/   UI panels and the Cytoscape canvas
  src/hooks/        data loading, layout worker, shortcuts, drag and drop
database/           local SQLite database (git-ignored)
exports/            identified exports (git-ignored, created on first export)
```

## Limitations

- **Not yet run against the live Roblox API.** The collector is tested against a local mock that follows the documented request and response formats.
- **Access to other users' friend lists is unconfirmed.** Roblox's documentation does not say whether an API key may read the list of anyone but its owner. If it cannot, the graph only contains your own connections to other members.
- Roblox hides some data (for example, friend lists of Australian under-16 users are empty by default), and its web APIs can change without notice.
- Very large graphs work, but get slower to interact with. In a test without a GPU, 5,000 users took about 10 s to lay out, and each selection redraw took about 0.5–1.3 s.
- The public website shows demo data only; that is deliberate (see above).
- Pseudonyms are not anonymity. People who know a small group may recognise one another from the shape of the graph, so don't treat a pseudonymized export as safe to share.
