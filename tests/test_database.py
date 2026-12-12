import sqlite3

import pytest

from aarbot.db import Database, SaveResult

from .conftest import add_legacy_comment, ratings


def test_initialisation_is_repeatable_and_data_persists(tmp_path):
    path = str(tmp_path / "nested" / "aar.sqlite3")
    first = Database(path)
    first.ensure_mission(1, 100, "OP One")
    first.save_submission(1, 10, "A", ratings())
    add_legacy_comment(first, 1, 10, "ok")
    first.close()

    second = Database(path)
    assert second.get_mission(1)["title"] == "OP One"
    assert second.get_submission(1, 10)["comment"] == "ok"
    second.close()


def test_resubmitting_replaces_the_entry(db):
    db.ensure_mission(1, 100, "OP One")
    assert db.save_submission(1, 10, "A", ratings(design=3)) is SaveResult.CREATED
    add_legacy_comment(db, 1, 10, "old form")
    assert db.save_submission(1, 10, "A2", ratings(design=9)) is SaveResult.UPDATED
    rows = db.list_submissions(1)
    assert len(rows) == 1
    # A new rating replaces the old one but does not erase an older comment.
    assert (rows[0]["design"], rows[0]["comment"], rows[0]["user_name"]) == (9, "old form", "A2")


def test_unique_constraint_blocks_duplicates(db):
    db.ensure_mission(1, 100, "OP One")
    db.save_submission(1, 10, "A", ratings())
    with pytest.raises(sqlite3.IntegrityError):
        db._conn.execute(
            "INSERT INTO submissions (thread_id, user_id, user_name, design, enemies, tempo, "
            "performance, submitted_at) VALUES (1, 10, 'A', 1, 1, 1, 1, 'now')"
        )


@pytest.mark.parametrize("bad", [0, 11])
def test_out_of_range_ratings_are_rejected(db, bad):
    db.ensure_mission(1, 100, "OP One")
    with pytest.raises(sqlite3.IntegrityError):
        db.save_submission(1, 10, "A", ratings(tempo=bad))


def test_missions_are_separate(db):
    db.ensure_mission(1, 100, "OP One")
    db.ensure_mission(2, 100, "OP Two")
    db.save_submission(1, 10, "A", ratings(design=1))
    db.save_submission(2, 10, "A", ratings(design=10))
    db.save_submission(2, 11, "B", ratings())
    assert [r["design"] for r in db.list_submissions(1)] == [1]
    assert len(db.list_submissions(2)) == 2
    db.close_mission(1)
    assert db.get_mission(2)["status"] == "open"


def test_close_and_reopen_keep_submissions(db):
    db.ensure_mission(1, 100, "OP One")
    db.save_submission(1, 10, "A", ratings(design=6))
    db.close_mission(1)
    db.mark_report_posted(1)
    assert db.get_mission(1)["closed_at"]
    assert db.save_submission(1, 10, "A", ratings(design=2)) is SaveResult.CLOSED
    assert db.save_submission(1, 11, "B", ratings()) is SaveResult.CLOSED

    assert db.reopen_mission(1) is True
    assert db.reopen_mission(1) is False
    mission = db.get_mission(1)
    assert (mission["status"], mission["closed_at"], mission["report_posted_at"]) == (
        "open",
        None,
        None,
    )
    assert [r["design"] for r in db.list_submissions(1)] == [6]


def test_ensure_mission_updates_title_but_not_status(db):
    db.ensure_mission(1, 100, "Old")
    db.close_mission(1)
    mission = db.ensure_mission(1, 100, "New")
    assert (mission["title"], mission["status"]) == ("New", "closed")


def test_submission_without_a_mission_is_refused(db):
    assert db.save_submission(99, 10, "A", ratings()) is SaveResult.CLOSED


def test_list_recent_missions_orders_newest_first_and_skips_empty(db):
    db.ensure_mission(10, 100, "OP Empty")
    db.ensure_mission(20, 100, "OP First")
    db.save_submission(20, 1, "Alice", ratings())
    db.ensure_mission(30, 200, "OP Other Forum")
    db.save_submission(30, 1, "Alice", ratings())
    db.ensure_mission(40, 100, "OP Latest")
    db.save_submission(40, 2, "Bob", ratings())

    recent = db.list_recent_missions(100)
    assert [m["thread_id"] for m in recent] == [40, 20]


def test_busy_timeout_is_configured(db):
    assert db._conn.execute("PRAGMA busy_timeout").fetchone()[0] == 5000
