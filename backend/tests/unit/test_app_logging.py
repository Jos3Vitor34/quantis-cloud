"""Review fix: the app's own loggers emit INFO records (Cloud Run ships stderr to Logging)."""

import logging

from app.main import create_app


def test_app_loggers_emit_info_records_without_test_help() -> None:
    create_app()

    assert logging.getLogger("app.services.maintenance_service").isEnabledFor(logging.INFO)
    handlers = logging.getLogger("app").handlers
    assert sum(isinstance(h, logging.StreamHandler) for h in handlers) == 1


def test_building_the_app_twice_does_not_duplicate_the_handler() -> None:
    create_app()
    create_app()

    assert sum(isinstance(h, logging.StreamHandler) for h in logging.getLogger("app").handlers) == 1
