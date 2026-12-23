from threading import Lock

from app.config import ADMIN_IDS

ADMIN_LOCKS = {uid: Lock() for uid in ADMIN_IDS}
USER_WIZARD = {}
TARGET_BOT = {}
LIST_PAGE = {}
