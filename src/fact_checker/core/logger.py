import logging
from functools import lru_cache

DEFAULT_LOG_FORMAT = "%(asctime)s | %(levelname)s | %(name)s | %(message)s"
APPLICATION_LOGGER_NAME = "fact_checker"
THIRD_PARTY_LOGGERS = (
    "httpx",
    "httpcore",
    "urllib3",
    "langsmith",
    "gigachat",
)


def setup_logger(level: int = logging.INFO) -> None:
    logging.basicConfig(
        level=level,
        format=DEFAULT_LOG_FORMAT,
    )

    logging.getLogger(APPLICATION_LOGGER_NAME).setLevel(level)

    for logger_name in THIRD_PARTY_LOGGERS:
        logging.getLogger(logger_name).setLevel(logging.WARNING)

@lru_cache
def get_logger(name: str) -> logging.Logger:
    return logging.getLogger(name)