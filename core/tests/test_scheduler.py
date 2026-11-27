from datetime import UTC, datetime, timedelta

from openrole.scheduler import first_run_time, make_scheduler

NOW = datetime(2026, 11, 27, 12, 0, tzinfo=UTC)
THREE_HOURS = timedelta(hours=3)


def test_first_run_now_without_previous_run() -> None:
    assert first_run_time(None, THREE_HOURS, NOW) == NOW


def test_first_run_waits_for_the_interval_after_a_restart() -> None:
    last = NOW - timedelta(hours=1)
    assert first_run_time(last, THREE_HOURS, NOW) == last + THREE_HOURS


def test_first_run_now_if_last_run_is_old() -> None:
    assert first_run_time(NOW - timedelta(days=1), THREE_HOURS, NOW) == NOW


def test_job_runs_every_three_hours_with_jitter() -> None:
    scheduler = make_scheduler(
        lambda: None, interval_hours=3, jitter_minutes=10, last_started=None, now=NOW
    )
    job = scheduler.get_job("run")
    assert job.trigger.interval == THREE_HOURS
    assert job.trigger.jitter == 600
    assert job.next_run_time == NOW
