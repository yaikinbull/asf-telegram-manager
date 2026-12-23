import logging
import sys
from logging.handlers import RotatingFileHandler

from app.config import LOG_DIR


def setup_logging():
    logger = logging.getLogger("asf_manager")
    LOG_DIR.mkdir(mode=0o700, parents=True, exist_ok=True)
    logger.setLevel(logging.INFO)
    logger.propagate = False
    for handler in list(logger.handlers):
        logger.removeHandler(handler)
        handler.close()
    for handler in (
        RotatingFileHandler(
            LOG_DIR / "bot.log", maxBytes=5 * 1024 * 1024, backupCount=3, encoding="utf-8"
        ),
        logging.StreamHandler(sys.stdout),
    ):
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
        logger.addHandler(handler)
    return logger
