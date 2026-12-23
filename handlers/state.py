from threading import Lock

from config import ADMIN_IDS

ADMIN_LOCKS = {uid: Lock() for uid in ADMIN_IDS}
USER_WIZARD = {}
TARGET_BOT = {}
LIST_PAGE = {}
