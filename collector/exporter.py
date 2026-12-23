"""Turn the database into the JSON format the website imports.

The export holds real, identified data. The collector writes it only to the
git-ignored ``data/exports`` folder; import it on the website, never commit it.
"""

from __future__ import annotations

import json
import os
import tempfile
from collections import deque
from pathlib import Path
from typing import Any, Iterable

from database import Database, utc_now

PROFILE_URL = "https://www.roblox.com/users/{id}/profile"
DATA_SOURCES = [
    "Roblox friends/find (Open Cloud API key, friend:read)",
    "Roblox Open Cloud Get User (names)",
]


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


def build_export(db: Database, owner_id: int, *, generated_at: str | None = None) -> dict[str, Any]:
    """The owner and their current friends, as of the latest successful run."""
    run = db.latest_run(owner_id, status="completed")
    if run is None:
        raise ExportError("No successful collection yet. Run: python collector/collector.py")

    friend_ids = db.current_friend_ids(owner_id)
    ids = {owner_id, *friend_ids}
    users = db.users_by_ids(ids)

    # One entry per friendship, whichever side reported it. Today only the owner's
    # list is collected, so all of these go from the owner to a friend.
    edges: dict[frozenset[int], tuple[int, int]] = {}
    for a, b in sorted(db.current_edges_among(ids), key=lambda edge: (edge[0] != owner_id, edge)):
        edges.setdefault(frozenset((a, b)), (a, b))
    neighbors: dict[int, set[int]] = {user_id: set() for user_id in ids}
    for a, b in edges.values():
        neighbors[a].add(b)
        neighbors[b].add(a)

    depths = bfs_depths(owner_id, edges.values(), len(ids))
    nodes = []
    for user_id in [owner_id, *friend_ids]:
        user = users[user_id]
        status = user["account_status"]
        node: dict[str, Any] = {
            "id": str(user_id),
            "username": user["username"],
            "displayName": user["display_name"] or user["username"],
            "depth": depths.get(user_id, 1),
            "status": status,
        }
        if status != "inaccessible":
            node["profileUrl"] = PROFILE_URL.format(id=user_id)
        node["directCount"] = len(neighbors[user_id])
        if user_id == owner_id:
            node["friendCount"] = len(friend_ids) + run["hidden_entries"]
        else:
            # Unknown (not zero) unless this friend's own list was collected.
            node["mutualFriendCount"] = (
                len(neighbors[user_id] & neighbors[owner_id]) if status == "accessible" else None
            )
        nodes.append(node)

    document = graph_document(
        nodes,
        [{"source": str(a), "target": str(b)} for a, b in sorted(edges.values())],
        crawl_depth=max(depths.values()),
        source="collector",
        generated_at=generated_at,
        seed_id=str(owner_id),
    )
    counts = db.counts(owner_id)
    accounts: dict[str, int] = {}
    for node in nodes:
        accounts[node["status"]] = accounts.get(node["status"], 0) + 1
    friends_expanded = any(users[i]["account_status"] == "accessible" for i in friend_ids)
    document["metadata"].update(
        {
            "real_data": True,
            "coverage": "partial" if friends_expanded else "owner_friends_only",
            "owner": {"id": str(owner_id), "username": users[owner_id]["username"]},
            "data_sources": DATA_SOURCES,
            "collection": {
                "run_id": run["run_id"],
                "status": run["status"],
                "started_at": run["started_at"],
                "finished_at": run["finished_at"],
                "pages_collected": run["pages_collected"],
                "users_collected": run["users_collected"],
                "hidden_entries": run["hidden_entries"],
            },
            "counts": {
                "current_friendships": len(friend_ids),
                "historical_friendships": counts["historical"],
                "accounts": accounts,
            },
        }
    )
    validate_document(document)
    return document


def validate_document(document: dict[str, Any]) -> None:
    """Refuse to write a graph the website would have to repair."""
    nodes, edges, metadata = document["nodes"], document["edges"], document["metadata"]
    ids = {node["id"] for node in nodes}
    if len(ids) != len(nodes):
        raise ExportError("Duplicate user in export")
    seen: set[frozenset[str]] = set()
    for edge in edges:
        source, target = edge["source"], edge["target"]
        if source == target or source not in ids or target not in ids:
            raise ExportError(f"Invalid connection in export: {source} - {target}")
        pair = frozenset((source, target))
        if pair in seen:
            raise ExportError(f"Duplicate connection in export: {source} - {target}")
        seen.add(pair)
    if metadata["total_users"] != len(nodes) or metadata["total_connections"] != len(edges):
        raise ExportError("Export totals do not match its contents")
    if metadata.get("seed_id") is not None and metadata["seed_id"] not in ids:
        raise ExportError("The owner is missing from the export")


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
        try:
            os.replace(temp_name, path)
        except PermissionError as exc:  # Windows: the old file is open elsewhere
            raise ExportError(f"Cannot replace {path}. Close programs that have it open and try again.") from exc
    finally:
        if os.path.exists(temp_name):
            os.unlink(temp_name)
