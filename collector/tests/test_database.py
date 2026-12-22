from database import Database


def test_member_crud_and_persistence(tmp_path):
    path = tmp_path / "graph.db"
    with Database(path) as db:
        assert db.add_member(5, "eve", "Eve", "asked on Discord") is True
        assert db.add_member(5, "eve2", "Eve") is False  # second add only refreshes the name
        assert db.get_member(5).username == "eve2"
        assert db.find_member_by_name("EVE2").user_id == 5
        assert db.count_members() == 1
    with Database(path) as db:  # reopening keeps the data
        assert [m.user_id for m in db.list_members()] == [5]
        assert db.remove_member(5) is True
        assert db.remove_member(5) is False
        assert db.count_members() == 0


def test_friend_list_keeps_only_members_and_deduplicates(db):
    for uid in (1, 2, 3):
        db.add_member(uid, f"u{uid}", f"U{uid}")
    assert db.save_friend_list(1, [2, 3, 2, 999, 1, -1]) == 2
    assert db.save_friend_list(2, [1]) == 1
    assert db.connections() == [(1, 2), (1, 3)]
    assert db.get_member(1).friends_total == 5  # 1,2,3,999,-1: only counted, strangers not stored
    stored = db.conn.execute("SELECT COUNT(*) FROM connections WHERE user_a = 999 OR user_b = 999").fetchone()[0]
    assert stored == 0


def test_refresh_removes_only_edges_nobody_reports(db):
    for uid in (1, 2, 3):
        db.add_member(uid, f"u{uid}", f"U{uid}")
    db.save_friend_list(1, [2, 3])
    db.save_friend_list(2, [1])
    db.save_friend_list(1, [])  # user 1's list is now empty (e.g. hidden)
    assert db.connections() == [(1, 2)]  # still reported by user 2
    db.save_friend_list(2, [])
    assert db.connections() == []


def test_removing_a_member_cascades(db):
    for uid in (1, 2, 3):
        db.add_member(uid, f"u{uid}", f"U{uid}")
    db.save_friend_list(1, [2, 3])
    db.remove_member(2)
    assert db.connections() == [(1, 3)]


def test_removed_member_leaves_no_trace_on_disk(tmp_path):
    with Database(tmp_path / "graph.db") as db:
        db.add_member(1, "keeper_name", "Keeper")
        db.add_member(2, "forget_me_name", "Forget Me")
        db.save_friend_list(2, [1])
        db.remove_member(2)
        on_disk = b"".join(p.read_bytes() for p in tmp_path.iterdir())
    assert b"keeper_name" in on_disk  # the scan does see stored names
    assert b"forget_me_name" not in on_disk


def test_queue_is_breadth_first_and_keeps_lowest_depth(db):
    crawl = db.create_crawl(seed_id=1, max_depth=3, refresh_after_days=7)
    db.enqueue(crawl.id, [20, 30], 2)
    db.enqueue(crawl.id, [10], 1)
    db.enqueue(crawl.id, [10, 20], 3)  # ignored: already queued with a lower depth
    order = []
    while item := db.next_pending(crawl.id):
        order.append(item)
        db.set_queue_state(crawl.id, item[0], "done")
    assert order == [(1, 0), (10, 1), (20, 2), (30, 2)]
    assert db.queue_counts(crawl.id) == {"pending": 0, "done": 4, "failed": 0}


def test_new_crawl_supersedes_unfinished_one(db):
    first = db.create_crawl(1, 1, 7)
    second = db.create_crawl(1, 2, 7)
    assert db.get_crawl(first.id).status == "superseded"
    assert db.latest_crawl(("running",)).id == second.id
    assert db.next_pending(first.id) is None
