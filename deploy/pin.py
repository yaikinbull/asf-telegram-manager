"""Generate a salted verifier without passing the PIN on the command line."""

import getpass
import hashlib
import re
import secrets


def verifier(pin):
    if not re.fullmatch("[0-9]{6}", pin):
        raise ValueError("Нужно ровно 6 цифр.")
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", pin.encode(), salt, 600000)
    return salt.hex() + ":" + digest.hex()


if __name__ == "__main__":
    first = getpass.getpass("Новый PIN (6 цифр) ")
    if first != getpass.getpass("Повторите PIN "):
        raise SystemExit("Ввод не совпадает.")
    try:
        print("PANEL_PIN_HASH=" + verifier(first))
    except ValueError as exc:
        raise SystemExit(str(exc))
