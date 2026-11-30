import os, re, json, time, random, sys
from curl_cffi import requests
from bs4 import BeautifulSoup

MAX_PRICE, MIN_PRICE = 28000, 10000          # MIN filters out accessories
QUERIES = ["تكييف 2.25", "Ac 2.25", "Air conditioner 2.25"]
STATE = "seen.json"
HP = re.compile(r"(?<![\d.,٫])(2[.,٫]25|٢[.,٫]٢٥)(?!\d)")
HEADERS = {"Accept-Language": "ar-EG,ar;q=0.9,en;q=0.8"}
# price filter is in piasters: 10,000-28,000 EGP
PARAMS = {"s": "price-asc-rank", "low-price": MIN_PRICE, "high-price": MAX_PRICE}

seen = json.load(open(STATE)) if os.path.exists(STATE) else {}


def notify(text):
    try:
        r = requests.post(
            f"https://api.telegram.org/bot{os.environ['TG_TOKEN']}/sendMessage",
            data={"chat_id": os.environ["TG_CHAT"], "text": text}, timeout=20)
        print("telegram:", r.status_code, r.text[:80])
    except Exception as e:
        print("telegram error:", e)

PROFILES = ["chrome124", "chrome120", "safari17_0", "edge101", "chrome116", "chrome110"]
def fetch(q):
    for attempt, prof in enumerate(PROFILES):
        try:
            s = requests.Session(impersonate=prof)
            s.get("https://www.amazon.eg/", headers=HEADERS, timeout=30)  # get cookies first
            time.sleep(random.uniform(2, 4))
            r = s.get("https://www.amazon.eg/s", params={"k": q, **PARAMS},
                      headers=HEADERS, timeout=30)
            if r.status_code == 200 and "captcha" not in r.text.lower():
                soup = BeautifulSoup(r.text, "html.parser")
                if soup.select('div[data-component-type="s-search-result"]'):
                    return soup
            print(f"attempt {attempt+1} ({prof}) failed: {r.status_code} len={len(r.text)}")
        except Exception as e:
            print(f"attempt {attempt+1} ({prof}) error: {e}")
        time.sleep(random.uniform(5, 10))
    return None

def run():
    ok = True
    q = QUERIES[int(time.time() // 300) % len(QUERIES)]  # one query per run, rotating
    for _ in [0]:
        soup = fetch(q)
        if soup is None:
            ok = False
            continue
        items = soup.select('div[data-component-type="s-search-result"]')
        t = soup.title.string.strip() if soup.title and soup.title.string else None
        print(f"{q}: {len(items)} results | title={t} | len={len(str(soup))}")
        matched = 0
        for it in items:
            asin = it.get("data-asin")
            h2 = it.select_one("h2")
            p = it.select_one("span.a-price span.a-offscreen")
            if not (asin and h2 and p):
                continue
            title = h2.get_text(" ", strip=True)
            if not HP.search(title):
                continue
            digits = re.sub(r"[^\d.]", "", p.get_text().replace(",", ""))
            if not digits:
                continue
            price = float(digits)
            if MIN_PRICE <= price < MAX_PRICE:
                    old = seen.get(asin)
                if isinstance(old, (int, float)):  # migrate old format
                    old = {"last": old, "low": old}
                if old is None or price < old["last"]:
                    last = old["last"] if old else price
                    low = min(old["low"], price) if old else price
                    saving = f"\n📉 SAVING: {last - price:,.0f} EGP ({(last - price) / last * 100:.1f}%)" if old else ""
                    notify(
                        "🚨 Price Update\n"
                        "━━━━━━━━━━━━━━━━━━\n"
                        f"📦 {title[:100]}\n\n"
                        f"- Last Price: {last:,.0f} EGP\n"
                        f"- Current: {price:,.0f} EGP\n"
                        f"- Lowest Recorded: {low:,.0f} EGP"
                        f"{saving}\n"
                        "━━━━━━━━━━━━━━━━━━\n"
                        f"🛒 Product Link: https://www.amazon.eg/dp/{asin}")
                seen[asin] = {"last": price, "low": min(old["low"], price) if old else price}
                notify(f"{title[:150]}\n{price:,.0f} EGP\nhttps://www.amazon.eg/dp/{asin}")
        print(f"in-range matches: {matched}, already seen: {len(seen)}")
        time.sleep(random.uniform(10, 20))
    json.dump(seen, open(STATE, "w"), ensure_ascii=False, indent=1)
    return ok


if __name__ == "__main__":
    run()
    sys.exit(0)
