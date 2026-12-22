"""Turn the database into the JSON format the website reads.

Two modes:

* identified (default): real IDs and usernames, for viewing on your own
  computer. Refused inside the repository except in the git-ignored
  ``exports/`` folder, so it cannot be published by accident.
* public (``--public``): pseudonymous IDs and names, no profile links and no
  friend counts, written to ``website/public/data/graph.json``.
"""

from __future__ import annotations

import json
import os
import random
import tempfile
from collections import deque
from pathlib import Path
from typing import Any, Iterable

from config import EXPORTS_DIR, PROJECT_ROOT
from database import Database, utc_now

PROFILE_URL = "https://www.roblox.com/users/{id}/profile"


class ExportError(Exception):
    pass


def bfs_depths(seed: int, edges: Iterable[tuple[int, int]], max_depth: int) -> dict[int, int]:
    """Shortest hop distance from ``seed`` for every user within ``max_depth``."""
    adjacency: dict[int, list[int]] = {}
    for a, b in edges:
        adjacency.setdefault(a, []).append(b)
        adjacency.setdefault(b, []).append(a)
    depths = {seed: 0}
    queue = deque([seed])
    while queue:
        user = queue.popleft()
        if depths[user] >= max_depth:
            continue
        for neighbour in sorted(adjacency.get(user, [])):
            if neighbour not in depths:
                depths[neighbour] = depths[user] + 1
                queue.append(neighbour)
    return depths


def graph_document(
    nodes: list[dict[str, Any]],
    edges: list[dict[str, str]],
    *,
    crawl_depth: int,
    source: str,
    generated_at: str | None = None,
    seed_id: str | None = None,
) -> dict[str, Any]:
    metadata: dict[str, Any] = {
        "generated_at": generated_at or utc_now(),
        "total_users": len(nodes),
        "total_connections": len(edges),
        "crawl_depth": crawl_depth,
        "source": source,
    }
    if seed_id is not None:
        metadata["seed_id"] = seed_id
    return {"metadata": metadata, "nodes": nodes, "edges": edges}


def build_graph(db: Database, *, public: bool = False, rng: random.Random | None = None) -> dict[str, Any]:
    """Members within the latest crawl's depth of its seed, plus their connections."""
    crawl = db.latest_crawl(("completed", "paused", "running"))
    if crawl is None:
        raise ExportError("No crawl yet. Run: python main.py crawl --seed <user>")
    if db.get_member(crawl.seed_id) is None:
        raise ExportError("The seed of the last crawl is no longer a member; start a new crawl")

    all_edges = db.connections()
    depths = bfs_depths(crawl.seed_id, all_edges, crawl.max_depth)
    members = {m.user_id: m for m in db.list_members() if m.user_id in depths}
    ordered = sorted(members, key=lambda uid: (depths[uid], uid))

    if public:
        # Shuffle so pseudonyms do not follow Roblox ID order (i.e. account age).
        rng = rng or random.SystemRandom()
        seed, rest = ordered[0], ordered[1:]
        rng.shuffle(rest)
        ordered = [seed, *sorted(rest, key=lambda uid: depths[uid])]
        ids = {uid: f"m{index}" for index, uid in enumerate(ordered, 1)}
        nodes = [
            {
                "id": ids[uid],
                "username": f"member-{ids[uid][1:]}",
                "displayName": f"Member {ids[uid][1:]}",
                "depth": depths[uid],
            }
            for uid in ordered
        ]
    else:
        ids = {uid: str(uid) for uid in ordered}
        nodes = []
        for uid in ordered:
            member = members[uid]
            username = member.username or f"user_{uid}"
            node: dict[str, Any] = {
                "id": str(uid),
                "username": username,
                "displayName": member.display_name or username,
                "profileUrl": PROFILE_URL.format(id=uid),
                "depth": depths[uid],
            }
            if member.friends_total is not None:
                node["friendCount"] = member.friends_total
            nodes.append(node)

    edges = sorted(
        ({"source": ids[a], "target": ids[b]} for a, b in all_edges if a in ids and b in ids),
        key=lambda e: (e["source"], e["target"]),
    )
    return graph_document(
        nodes,
        edges,
        crawl_depth=crawl.max_depth,
        source="anonymized" if public else "collector",
        seed_id=None if public else str(crawl.seed_id),
    )


def check_destination(path: Path, *, public: bool, project_root: Path = PROJECT_ROOT, exports: Path = EXPORTS_DIR) -> None:
    """Block identified exports into places that get committed and published."""
    if public:
        return
    resolved = path.resolve()
    if resolved.is_relative_to(project_root.resolve()) and not resolved.is_relative_to(exports.resolve()):
        raise ExportError(
            f"Refusing to write identified data to {path}: files in the repository can be committed and "
            "published. Use the default exports/ folder, a path outside the repository, or --public for "
            "an anonymized export."
        )


def write_json(document: dict[str, Any], path: Path, *, private: bool = True) -> None:
    """Write atomically so a crash never leaves a half-written file.

    ``private`` files (identified exports) stay readable by the owner only.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, temp_name = tempfile.mkstemp(dir=path.parent, prefix=".graph-", suffix=".json")
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as stream:
            json.dump(document, stream, ensure_ascii=False, separators=(",", ":"))
            stream.write("\n")
        if not private:
            os.chmod(temp_name, 0o644)
        os.replace(temp_name, path)
    finally:
        if os.path.exists(temp_name):
            os.unlink(temp_name)
