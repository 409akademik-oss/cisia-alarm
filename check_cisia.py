import base64
import hashlib
import json
import os
import sys
from datetime import datetime
from urllib.parse import quote
from zoneinfo import ZoneInfo

import requests
from bs4 import BeautifulSoup

URL = "https://testcisia.it/calendario.php?tolc=cents&lingua=inglese"
REPO = "409akademik-oss/cisia-alarm"
STATE_PATH = "state.json"
TOKEN = os.environ.get("TELEGRAM_TOKEN", "")
CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID", "")
GITHUB_TOKEN = os.environ.get("GITHUB_TOKEN", "")
EVENT = os.environ.get("GITHUB_EVENT_NAME", "")
HEALTH_CHECK = os.environ.get("CISIA_HEALTH_CHECK", "").lower() == "true"
API = "https://api.github.com"


def parse_calendar(html):
    soup = BeautifulSoup(html, "html.parser")
    table = soup.select_one("table#calendario") or soup.select_one("table")
    if table is None:
        raise ValueError("CISIA takvim tablosu bulunamadı")

    headers = [cell.get_text(" ", strip=True).upper() for cell in table.select("thead th")]
    expected = ["MODALITÀ", "UNIVERSITÀ", "REGIONE", "CITTÀ", "FINE ISCRIZIONI", "POSTI", "STATO", "DATA TEST"]
    if len(headers) != 8 or not all(any(label in header for header in headers) for label in expected):
        raise ValueError(f"Beklenmeyen CISIA takvim sütunları: {headers!r}")

    available = []
    for row in table.select("tbody tr"):
        cols = [cell.get_text(" ", strip=True) for cell in row.find_all("td")]
        if len(cols) != 8:
            continue
        mode, university, region, city, deadline, seats, status, test_date = cols
        if mode.strip().upper() != "CENT@CASA":
            continue
        if "DISPONIBIL" not in status.upper() and "AVAILABLE" not in status.upper():
            continue
        if not seats.strip().isdigit() or int(seats.strip()) <= 0:
            continue
        identity = "|".join(part.strip().casefold() for part in (mode, university, region, city, deadline, test_date))
        available.append({
            "id": hashlib.sha256(identity.encode("utf-8")).hexdigest(),
            "university": university.strip(),
            "region": region.strip(),
            "city": city.strip(),
            "deadline": deadline.strip(),
            "seats": seats.strip(),
            "test_date": test_date.strip(),
        })
    return available


def send_message(message):
    if not TOKEN or not CHAT_ID:
        raise RuntimeError("TELEGRAM_TOKEN veya TELEGRAM_CHAT_ID tanımlı değil")
    response = requests.post(
        f"https://api.telegram.org/bot{TOKEN}/sendMessage",
        data={"chat_id": CHAT_ID, "text": message, "disable_web_page_preview": True},
        timeout=20,
    )
    response.raise_for_status()
    if not response.json().get("ok"):
        raise RuntimeError("Telegram API mesajı kabul etmedi")


def github_headers():
    if not GITHUB_TOKEN:
        raise RuntimeError("GITHUB_TOKEN tanımlı değil; tekrar alarm önleme kaydedilemiyor")
    return {
        "Authorization": f"Bearer {GITHUB_TOKEN}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }


def load_state():
    url = f"{API}/repos/{REPO}/contents/{quote(STATE_PATH)}"
    response = requests.get(url, headers=github_headers(), timeout=20)
    if response.status_code == 404:
        return set(), None
    response.raise_for_status()
    data = response.json()
    raw = base64.b64decode(data["content"]).decode("utf-8")
    state = json.loads(raw)
    return set(state.get("available_ids", [])), data["sha"]


def save_state(available_ids, sha):
    url = f"{API}/repos/{REPO}/contents/{quote(STATE_PATH)}"
    content = json.dumps({"available_ids": sorted(available_ids)}, ensure_ascii=False, indent=2) + "\n"
    body = {"message": "Update CISIA availability state", "content": base64.b64encode(content.encode("utf-8")).decode("ascii")}
    if sha:
        body["sha"] = sha
    response = requests.put(url, headers=github_headers(), json=body, timeout=20)
    response.raise_for_status()


def main():
    response = requests.get(URL, timeout=30, headers={"User-Agent": "CISIA-CEnT-availability-tracker/1.0"})
    response.raise_for_status()
    if "text/html" not in response.headers.get("Content-Type", "").lower():
        raise ValueError("CISIA yanıtı HTML değil")
    available = parse_calendar(response.text)

    previous_ids, state_sha = load_state()
    current_ids = {item["id"] for item in available}
    newly_available = [item for item in available if item["id"] not in previous_ids]

    if newly_available:
        lines = [
            line
            for item in newly_available
            for line in (
                f"• {item['test_date']} | {item['university']} ({item['city']}, {item['region']})",
                f"  Kontenjan: {item['seats']} | Son kayıt: {item['deadline']}",
            )
        ]
        send_message("🚨 Yeni CEnT@CASA kontenjanı açıldı!\n\n" + "\n".join(lines) + f"\n\nKayıt takvimi: {URL}")

    if current_ids != previous_ids or state_sha is None:
        save_state(current_ids, state_sha)

    now_tr = datetime.now(ZoneInfo("Europe/Istanbul"))
    if HEALTH_CHECK or EVENT == "workflow_dispatch":
        if available:
            summary = "\n".join(
                f"• {item['test_date']} | {item['university']} ({item['city']}) | {item['seats']} yer"
                for item in available
            )
            status = f"Açık CEnT@CASA kontenjanı: {len(available)}\n{summary}"
        else:
            status = "Şu anda açık CEnT@CASA kontenjanı görünmüyor."
        send_message(f"✅ CISIA bot sağlık kontrolü başarılı ({now_tr:%d.%m.%Y %H:%M} Türkiye saati).\n{status}\nTakvim: {URL}")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        error = f"{type(exc).__name__}: {exc}"
        print(f"CISIA check failed: {error}", file=sys.stderr)
        try:
            send_message(f"⚠️ CISIA bot hata bildirimi\n{error}\nWorkflow: {os.environ.get('GITHUB_SERVER_URL', 'https://github.com')}/{os.environ.get('GITHUB_REPOSITORY', REPO)}/actions")
        except Exception as alert_exc:
            print(f"Telegram error alert failed: {type(alert_exc).__name__}", file=sys.stderr)
        sys.exit(1)
