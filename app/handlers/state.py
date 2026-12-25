from threading import Lock

from app.config import ADMIN_IDS

ADMIN_LOCKS = {uid: Lock() for uid in ADMIN_IDS}
USER_WIZARD = {}
TARGET_BOT = {}
LIST_PAGE = {}

# Both selections belong to a particular interactive message.
SEARCH = {}


def move_panel(uid, old, new, *, reset=False):
    for selections in (TARGET_BOT, SEARCH):
        value = selections.pop((uid, old), None)
        if value is not None and not reset:
            selections[uid, new] = value
