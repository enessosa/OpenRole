import logging

from openrole.logs import SkipHealthChecks, setup_logging


def access_record(path: str) -> logging.LogRecord:
    """A record shaped like uvicorn's access log: client, method, path, HTTP version, status."""
    return logging.LogRecord(
        "uvicorn.access",
        logging.INFO,
        __file__,
        0,
        '%s - "%s %s HTTP/%s" %d',
        ("127.0.0.1:43710", "GET", path, "1.1", 200),
        None,
    )


def test_health_check_lines_are_dropped() -> None:
    assert not SkipHealthChecks().filter(access_record("/health"))


def test_other_requests_are_kept() -> None:
    assert SkipHealthChecks().filter(access_record("/companies"))
    assert SkipHealthChecks().filter(access_record("/health/other"))


def test_records_without_access_args_are_kept() -> None:
    record = logging.LogRecord("uvicorn.access", logging.INFO, __file__, 0, "started", None, None)
    assert SkipHealthChecks().filter(record)


def test_setup_adds_the_filter_once() -> None:
    setup_logging()
    setup_logging()
    filters = logging.getLogger("uvicorn.access").filters
    assert sum(isinstance(f, SkipHealthChecks) for f in filters) == 1


def test_logger_drops_health_checks_after_setup() -> None:
    setup_logging()
    access = logging.getLogger("uvicorn.access")
    seen: list[str] = []
    handler = logging.Handler()
    handler.emit = lambda record: seen.append(record.getMessage())  # type: ignore[method-assign]
    access.addHandler(handler)
    try:
        access.handle(access_record("/health"))
        access.handle(access_record("/companies"))
    finally:
        access.removeHandler(handler)
    assert seen == ['127.0.0.1:43710 - "GET /companies HTTP/1.1" 200']
