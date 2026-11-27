"""Unit tests for scripts/_celery_guard.py.

The guard is what keeps celery single-instance across start_all.py, the
watchdog and manual launcher runs. These tests use synthetic process
snapshots and a temp lock file -- nothing here touches real processes.

Windows-only by nature (msvcrt / taskkill), same as the module under test.
"""
import sys

import pytest

if sys.platform != "win32":
    # 被测模块 scripts/_celery_guard.py 是 Windows 专用 (msvcrt/taskkill)
    pytest.skip("仅 Windows", allow_module_level=True)

from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parents[2] / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import _celery_guard as guard  # noqa: E402

BEAT_CMD = (
    r"F:\proj\backend\venv\Scripts\pythonw.exe -m celery "
    r"-A app.tasks.celery_app:celery_app beat --loglevel=info "
    r"--schedule=celerybeat-schedule"
)
FETCH_CMD = (
    r"F:\proj\backend\venv\Scripts\pythonw.exe -m celery "
    r"-A app.tasks.celery_app:celery_app worker --pool=solo "
    r"--loglevel=info --queues=fetch,scoring,celery,default "
    r"--hostname=fetch@%h --without-gossip"
)


class TestMatchesRole:
    def test_cmdline_without_celery_never_matches_any_role(self):
        # Launcher command lines (launch_beat.py etc.) must not count as live
        # celery: this is what keeps the guard honest while the watchdog runs
        # the launchers synchronously.
        assert guard._matches_role(r"F:\proj\scripts\launch_beat.py", "beat") is False
        assert guard._matches_role(r"F:\proj\scripts\launch_worker.py", "fetch") is False

    def test_beat_matches_beat_cmdline_not_worker_cmdline(self):
        assert guard._matches_role(BEAT_CMD, "beat") is True
        assert guard._matches_role(FETCH_CMD, "beat") is False

    def test_worker_roles_match_by_hostname(self):
        assert guard._matches_role(FETCH_CMD, "fetch") is True
        assert guard._matches_role(FETCH_CMD, "discovery") is False


class TestFindRolePids:
    def test_parent_child_pair_collapses_to_one(self):
        # A celery role on Windows is two OS processes (pythonw parent +
        # billiard child) with identical command lines; the guard must count
        # them as one worker group.
        rows = [
            (100, 50, 2000, BEAT_CMD),
            (101, 100, 2001, BEAT_CMD),
        ]
        assert guard.find_role_pids("beat", rows) == [(100, 2000)]

    def test_independent_groups_are_both_returned_oldest_first(self):
        rows = [
            (10, 1, 100, FETCH_CMD),
            (20, 2, 200, FETCH_CMD),
        ]
        assert guard.find_role_pids("fetch", rows) == [(10, 100), (20, 200)]

    def test_child_of_unrelated_process_is_not_deduped(self):
        # Only a child whose parent is itself a matched process is deduped;
        # an unrelated ppid (e.g. the launcher, already exited) still leaves
        # the process top-level.
        rows = [
            (10, 5, 100, FETCH_CMD),
            (11, 10, 101, FETCH_CMD),
            (20, 6, 200, FETCH_CMD),
        ]
        assert guard.find_role_pids("fetch", rows) == [(10, 100), (20, 200)]


class TestLaunchLock:
    def test_busy_lock_gives_up_after_timeout(self, tmp_path, monkeypatch):
        import time as time_mod

        monkeypatch.setattr(guard, "LAUNCH_LOCK_FILE", tmp_path / "launch.lock")
        with guard.launch_lock() as first:
            assert first is True
            started = time_mod.monotonic()
            # start_all launches worker-then-beat 3s apart: the second
            # launcher must WAIT for the lock instead of skipping instantly.
            with guard.launch_lock(timeout=0.2) as second:
                assert second is False
            waited = time_mod.monotonic() - started
            assert 0.1 < waited < 5
        with guard.launch_lock(timeout=1.0) as after_release:
            assert after_release is True

    def test_abandoned_lock_is_released_by_the_kernel(self, tmp_path, monkeypatch):
        # A crashed launcher must not leave the lock stale: the byte lock
        # belongs to the file handle, so closing it (process death does the
        # same) releases it.
        import msvcrt

        monkeypatch.setattr(guard, "LAUNCH_LOCK_FILE", tmp_path / "launch.lock")
        # No context manager: closing this handle IS the lock release.
        handle = open(tmp_path / "launch.lock", "a+b")  # noqa: SIM115 - intentional
        handle.seek(0)
        msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        handle.close()  # abandoned without unlocking
        with guard.launch_lock() as acquired:
            assert acquired is True
