import os
import requests
from bs4 import BeautifulSoup

URL = "https://testcisia.it/calendario.php?tolc=cents&lingua=inglese"
TOKEN = os.environ["TELEGRAM_TOKEN"]
CHAT_ID = os.environ["TELEGRAM_CHAT_ID"]
EVENT = os.environ.get("GITHUB_EVENT_NAME", "")

resp = requests.get(URL, timeout=20)
soup = BeautifulSoup(resp.text, "html.parser")

found = []
for row in soup.select("table tr"):
    cols = [c.get_text(" ", strip=True) for c in row.find_all("td")]
    if len(cols) >= 7:
        mode, uni, region, city, deadline, seats, status, date = (cols + [""])[:8]
        if ("CASA" in mode.upper() or "HOME" in mode.upper()) and (
            "DISPONIBIL" in status.upper() or "AVAILABLE" in status.upper()
        ):
            found.append(f"• {date} | {uni} ({city}) | Kontenjan: {seats}")

def send_msg(text):
    requests.post(
        f"https://api.telegram.org/bot{TOKEN}/sendMessage",
        data={"chat_id": CHAT_ID, "text": text},
        timeout=15,
    )

if found:
    send_msg("🚨 CEnT@CASA YER AÇILDI!\n\n" + "\n".join(found) + f"\n\nHemen kayıt ol: {URL}")
elif EVENT == "workflow_dispatch":
    send_msg("✅ Bot aktif ve CISIA sayfasını kontrol etti. Şu an boş CENT@CASA yeri yok, açıldığı an haber vereceğim.")
