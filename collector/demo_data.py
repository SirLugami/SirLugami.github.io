"""Deterministic synthetic graph for the public demo. No real Roblox data."""

from __future__ import annotations

import random
from typing import Any

from exporter import bfs_depths, graph_document, write_json

ADJECTIVES = [
    "Amber", "Azure", "Cobalt", "Coral", "Crimson", "Dusty", "Ember", "Fern", "Frost", "Golden",
    "Indigo", "Ivory", "Jade", "Lilac", "Lunar", "Maple", "Misty", "Neon", "Ocean", "Onyx",
    "Pixel", "Quartz", "Rusty", "Sable", "Scarlet", "Silver", "Solar", "Teal", "Velvet", "Willow",
]
ANIMALS = [
    "Badger", "Bison", "Crane", "Dingo", "Falcon", "Ferret", "Gecko", "Heron", "Ibex", "Jackal",
    "Koala", "Lemur", "Lynx", "Marten", "Newt", "Ocelot", "Otter", "Panda", "Quail", "Raven",
    "Seal", "Stoat", "Tapir", "Toucan", "Viper", "Walrus", "Wombat", "Yak",
]

GENERATED_AT = "2026-12-22T00:00:00.000000Z"


def demo_graph(size: int = 180, communities: int = 6, depth: int = 3, seed: int = 2026) -> dict[str, Any]:
    """Clusters with preferential attachment plus a few bridges, seeded at user 1."""
    if size < communities or communities < 1:
        raise ValueError("size must be at least the number of communities (>= 1)")
    rng = random.Random(seed)
    groups: list[list[int]] = [[] for _ in range(communities)]
    edges: set[tuple[int, int]] = set()
    degree = [0] * (size + 1)

    def connect(a: int, b: int) -> None:
        if a != b and (min(a, b), max(a, b)) not in edges:
            edges.add((min(a, b), max(a, b)))
            degree[a] += 1
            degree[b] += 1

    for user in range(1, size + 1):
        group = groups[(user - 1) % communities]
        if group:
            weights = [degree[u] + 1 for u in group]
            for _ in range(rng.randint(1, 4)):
                connect(user, rng.choices(group, weights)[0])
        group.append(user)

    # The seed bridges to every community; a few extra random bridges.
    for group in groups:
        connect(1, rng.choice(group))
    for _ in range(size // 12):
        a, b = rng.sample(range(1, size + 1), 2)
        connect(a, b)

    depths = bfs_depths(1, edges, depth)
    names = [f"{a} {n}" for a in ADJECTIVES for n in ANIMALS]
    rng.shuffle(names)
    nodes = [
        {
            "id": f"demo-{user}",
            "username": f"demo_{names[user % len(names)].replace(' ', '')}_{user}",
            "displayName": names[user % len(names)],
            "depth": depths[user],
        }
        for user in sorted(depths)
    ]
    edge_list = [
        {"source": f"demo-{a}", "target": f"demo-{b}"} for a, b in sorted(edges) if a in depths and b in depths
    ]
    return graph_document(
        nodes, edge_list, crawl_depth=depth, source="demo", generated_at=GENERATED_AT, seed_id="demo-1"
    )


def main(argv: list[str] | None = None) -> int:
    """``python collector/demo_data.py`` restores the public demo graph."""
    import argparse
    from pathlib import Path

    from config import PROJECT_ROOT

    parser = argparse.ArgumentParser(description="Write the synthetic demo graph (no Roblox data).")
    parser.add_argument("--output", type=Path, default=PROJECT_ROOT / "website/public/data/graph.json")
    args = parser.parse_args(argv)
    write_json(demo_graph(), args.output, private=False)
    print(f"Synthetic demo graph written to {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
