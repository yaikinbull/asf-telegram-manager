import html

import requests

from config import ASF_BOT_URL, ASF_CMD_URL, ASF_IPC_PASSWORD


def send_asf_command(cmd):
    try:
        r = requests.post(
            ASF_CMD_URL,
            headers={"Authentication": ASF_IPC_PASSWORD},
            json={"Command": cmd},
            timeout=15,
        )
        data = r.json()
        raw = data.get("Result") or data.get("Message") or str(data)
        return html.escape(raw.strip())
    except Exception as e:
        return f"Ошибка связи с ASF: {html.escape(str(e))}"


def fetch_bots():
    return requests.get(ASF_BOT_URL, headers={"Authentication": ASF_IPC_PASSWORD}, timeout=10)
