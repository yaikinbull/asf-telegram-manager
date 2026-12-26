"""Store cents in USD. Use one dated reference rate for an entire view."""

import time
from decimal import Decimal
from xml.etree import ElementTree

import requests

from app.database import db, economy


def refresh():
    response = requests.get(
        "https://www.cbr.ru/scripts/XML_daily.asp", timeout=(2, 4), allow_redirects=False
    )
    if response.status_code != 200 or len(response.content) > 262144:
        raise ValueError
    root = ElementTree.fromstring(response.content)
    date = time.strftime("%d.%m.%Y", time.strptime(root.attrib["Date"], "%d.%m.%Y"))
    rates = {
        node.findtext("CharCode"): Decimal(node.findtext("Value").replace(",", "."))
        / int(node.findtext("Nominal"))
        for node in root.findall("Valute")
        if node.findtext("CharCode") in ("USD", "EUR")
    }
    if not all(Decimal("0.01") < rates[k] < 100000 for k in ("USD", "EUR")):
        raise ValueError
    with db.connection() as conn:
        conn.executemany(
            "INSERT OR REPLACE INTO metadata VALUES(?,?)",
            [
                ("fx:RUB", str(rates["USD"])),
                ("fx:EUR", str(rates["USD"] / rates["EUR"])),
                ("fx:date", date),
            ],
        )


def manual(uid, code, rate):
    if code not in ("EUR", "RUB") or not Decimal("0.001") <= rate <= 100000:
        raise ValueError
    with db.connection() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO metadata VALUES(?,?)", (f"manual:{uid}:{code}", str(rate))
        )
    economy.preference(uid, currency=code)


class Money:
    def __init__(self, uid):
        self.code, self.rent = economy.preferences(uid)
        self.rate = Decimal(1)
        self.note = ""
        if self.code != "USD":
            with db.connection() as conn:
                manual_rate = conn.execute(
                    "SELECT value FROM metadata WHERE key=?", (f"manual:{uid}:{self.code}",)
                ).fetchone()
                if manual_rate:
                    self.rate = Decimal(manual_rate[0])
                    self.note = f"Курс вручную · 1 USD = {self.rate} {self.code}"
                    return
                fx = dict(conn.execute("SELECT key,value FROM metadata WHERE key LIKE 'fx:%'"))
            if "fx:" + self.code in fx:
                self.rate = Decimal(fx["fx:" + self.code])
                self.note = "Курс ЦБ РФ · " + fx["fx:date"]
            else:
                self.code = "USD"
                self.note = "Нет курса · показано в USD"

    def __call__(self, cents, signed=False):
        amount = Decimal(cents) * self.rate / 100
        symbol = {"USD": "$", "EUR": "€", "RUB": "₽"}[self.code]
        return ("+" if signed and amount >= 0 else "") + symbol + f"{amount:.2f}"
