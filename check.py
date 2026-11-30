import os, re, json, csv, time, random
from urllib.parse import urljoin
from curl_cffi import requests
from bs4 import BeautifulSoup

CFG, SEEN, STATE, HIST = "config.json", "seen.json", "state.json", "history.csv"
TOKEN, CHAT = os.environ["TG_TOKEN"], str(os.environ["TG_CHAT"])
API = f"https://api.telegram.org/bot{TOKEN}"
HEADERS = {"Accept-Language": "ar-EG,ar;q=0.9,en;q=0.8"}
PROFILES = ["chrome124", "chrome120", "safari17_0", "edge101", "chrome116", "chrome110"]
AR = str.maketrans("٠١٢٣٤٥٦٧٨٩٫", "0123456789.")
DEFAULTS = {"offset": 0, "min_drop_pct": 1, "min_drop_egp": 100, "block_alert_min": 60, "watches": []}
HELP = ("/add keyword | max price | must-contain | exclude1,exclude2\n"
        "/list\n/remove N\n/setprice N price\n/pause N\n/resume N\n"
        "/mindrop PCT EGP\n/history ASIN")


def load(path, default):
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    return default


def save(path, obj):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)


cfg, seen, state = load(CFG, {}), load(SEEN, {}), load(STATE, {})
for k, v in DEFAULTS.items():
    cfg.setdefault(k, v)


# ---------- Telegram ----------
def tg(text):
    try:
        r = requests.post(f"{API}/sendMessage", timeout=20,
                          data={"chat_id": CHAT, "text": text[:4000], "disable_web_page_preview": "true"})
        print("telegram:", r.status_code, "" if r.status_code == 200 else r.text[:80])
    except Exception as e:
        print("telegram error:", e)


def fmt(i, x):
    st = "⏸" if x.get("paused") else "▶️"
    mu = f" | must: {x['must']}" if x.get("must") else ""
    ex = f" | exclude: {', '.join(x['exclude'])}" if x.get("exclude") else ""
    return f"{st} {i}. {x['q']} ≤ {x['max']:,.0f}{mu}{ex}"


def idx(s):
    n = int(s)
    if not 1 <= n <= len(cfg["watches"]):
        raise ValueError
    return n - 1


def handle(text):
    cmd, _, arg = text.partition(" ")
    cmd, arg, w = cmd.split("@")[0].lower(), arg.strip(), cfg["watches"]
    try:
        if cmd == "/add":
            p = [x.strip() for x in arg.split("|")]
            item = {"q": p[0], "max": float(p[1]), "min": 0,
                    "must": p[2] if len(p) > 2 else "",
                    "exclude": [x.strip().lower() for x in p[3].split(",") if x.strip()] if len(p) > 3 else [],
                    "paused": False}
            if not item["q"] or item["max"] <= 0:
                raise ValueError
            if any(x["q"].strip().lower() == item["q"].lower() for x in w):
                return "⚠️ Already watching that query."
            w.append(item)
            return "✅ Added\n" + fmt(len(w), item)
        if cmd == "/list":
            body = "\n".join(fmt(i, x) for i, x in enumerate(w, 1)) or "No watches yet."
            return f"{body}\n\nMin drop: {cfg['min_drop_pct']:g}% and {cfg['min_drop_egp']:g} EGP"
        if cmd == "/remove":
            return f"🗑 Removed: {w.pop(idx(arg))['q']}"
        if cmd == "/setprice":
            n, price = arg.split()
            i = idx(n)
            w[i]["max"] = float(price)
            return "✅ Updated\n" + fmt(i + 1, w[i])
        if cmd in ("/pause", "/resume"):
            i = idx(arg)
            w[i]["paused"] = cmd == "/pause"
            return "✅ Updated\n" + fmt(i + 1, w[i])
        if cmd == "/mindrop":
            pct, egp = arg.split()
            cfg["min_drop_pct"], cfg["min_drop_egp"] = float(pct), float(egp)
            return f"✅ Alert only if drop ≥ {pct}% and ≥ {egp} EGP"
        if cmd == "/history":
            with open(HIST, encoding="utf-8") as f:
                rows = [r for r in csv.reader(f) if len(r) > 3 and r[1] == arg.upper()]
            if not rows:
                return "No history for that ASIN."
            lines = "\n".join(f"{r[0]}  {float(r[2]):,.0f} EGP" for r in rows[-10:])
            return f"📈 {rows[-1][3][:60]}\n{lines}\n(UTC)"
    except (ValueError, IndexError, FileNotFoundError):
        return "❌ Invalid input.\n\n" + HELP
    return HELP


def commands():
    try:
        r = requests.get(f"{API}/getUpdates", params={"offset": cfg["offset"] + 1, "timeout": 0}, timeout=20).json()
    except Exception as e:
        print("getUpdates error:", e)
        return
    for u in r.get("result", []):
        cfg["offset"] = u["update_id"]
        m = u.get("message") or {}
        if str(m.get("chat", {}).get("id")) == CHAT and m.get("text", "").startswith("/"):
            tg(handle(m["text"].strip()))


# ---------- Amazon ----------
def results_soup(r):
    if r.status_code != 200 or "captcha" in r.text.lower():
        return None
    soup = BeautifulSoup(r.text, "html.parser")
    return soup if soup.select('div[data-component-type="s-search-result"]') else None


def solve_verify(s, r, params):
    # Akamai bm-verify interstitial: a meta-refresh to the same URL with a token
    try:
        m = re.search(r"URL='([^']*bm-verify[^']*)'", r.text)
        if not m:
            return None
        time.sleep(5)
        url = urljoin("https://www.amazon.eg", m.group(1).replace("&amp;", "&"))
        soup = results_soup(s.get(url, headers=HEADERS, timeout=20))
        if soup:
            return soup
        time.sleep(random.uniform(1, 2))
        return results_soup(s.get("https://www.amazon.eg/s", params=params, headers=HEADERS, timeout=20))
    except Exception as e:
        print("verify solve error:", e)
        return None


def backoff(n, r):
    if r is not None and r.status_code == 503:
        ra = r.headers.get("Retry-After", "")
        try:
            return min(int(ra), 60) + random.uniform(0, 5)
        except (ValueError, TypeError):
            return min(10 * 2 ** (n - 1), 60) + random.uniform(0, 5)
    return random.uniform(5, 10)


def fetch(w):
    deadline = time.time() + 240  # stay well under the 8-min job timeout
    n503 = 0
    params = {"k": w["q"], "s": "price-asc-rank", "high-price": int(w["max"])}
    if w.get("min"):
        params["low-price"] = int(w["min"])
    for n, prof in enumerate(PROFILES, 1):
        if time.time() > deadline:
            print("deadline reached, giving up")
            break
        r = None
        try:
            s = requests.Session(impersonate=prof)
            s.get("https://www.amazon.eg/", headers=HEADERS, timeout=20)  # cookies first
            time.sleep(random.uniform(1.5, 3))
            s.get("https://www.amazon.eg/gp/bestsellers", headers=HEADERS, timeout=20)  # warm-up page
            time.sleep(random.uniform(1.5, 3))
            r = s.get("https://www.amazon.eg/s", params=params, headers=HEADERS, timeout=20)
            soup = results_soup(r)
            if soup is None and "bm-verify" in r.text:
                soup = solve_verify(s, r, params)
                print("bm-verify solved" if soup is not None else "bm-verify not solved")
            if soup is not None:
                return soup
            print(f"attempt {n} ({prof}) failed: {r.status_code} len={len(r.text)}")
            n503 = n503 + 1 if r.status_code == 503 else 0
            if n503 >= 3:  # same IP is throttled; more fingerprints won't help
                print("3 consecutive 503s, giving up")
                break
        except Exception as e:
            print(f"attempt {n} ({prof}) error: {e}")
        if n < len(PROFILES):
            time.sleep(backoff(n, r))
    return None


def norm(t):
    return re.sub(r"(?<=\d),(?=\d)", ".", t.translate(AR)).lower()


def matches(title, w):
    t = norm(title)
    if w.get("must") and not re.search(r"(?<![\d.])" + re.escape(norm(w["must"])) + r"(?!\d)", t):
        return False
    return not any(x in t for x in w.get("exclude", []))


def log_hist(asin, price, title):
    new = not os.path.exists(HIST)
    with open(HIST, "a", newline="", encoding="utf-8") as f:
        wr = csv.writer(f)
        if new:
            wr.writerow(["time_utc", "asin", "price", "title"])
        wr.writerow([time.strftime("%Y-%m-%d %H:%M", time.gmtime()), asin,
                     int(price) if price % 1 == 0 else price, title[:120]])


def process(asin, title, price):
    now = int(time.time())
    old = seen.get(asin)
    if isinstance(old, (int, float)):  # migrate old format
        old = {"last": old, "low": old}
    seen_t = old.get("t", now) if old else now  # entries without t default to now: no flood
    fresh = old is None or now - seen_t > 7 * 86400
    last = price if fresh else old["last"]
    low = min(old["low"], price) if old else price
    alert, new_last = fresh, last
    if not fresh and price < last:
        drop = last - price
        if drop >= cfg["min_drop_egp"] and drop / last * 100 >= cfg["min_drop_pct"]:
            alert, new_last = True, price
        # smaller drops keep the baseline, so repeated small drops add up
    # rises and holds keep the baseline, so drops are measured from it
    if alert:
        saving = (f"\n📉 SAVING: {last - price:,.0f} EGP ({(last - price) / last * 100:.1f}%)"
                  if price < last else "")
        tg("🚨 Price Update\n"
           "━━━━━━━━━━━━━━━━━━\n"
           f"📦 {title[:100]}\n\n"
           f"- Last Price: {last:,.0f} EGP\n"
           f"- Current: {price:,.0f} EGP\n"
           f"- Lowest Recorded: {low:,.0f} EGP"
           f"{saving}\n"
           "━━━━━━━━━━━━━━━━━━\n"
           f"🛒 Product Link: https://www.amazon.eg/dp/{asin}")
    if old is None or old.get("p") != price or not old.get("logged"):
        log_hist(asin, price, title)
    t = seen_t if now - seen_t <= 3600 else now  # refresh at most hourly
    seen[asin] = {"last": new_last, "low": low, "p": price, "logged": True, "t": t}


def block(now, failed):
    if failed:
        if state.get("since") is None:
            state["since"] = now
        mins = (now - state["since"]) // 60
        if mins >= cfg["block_alert_min"] and not state.get("alerted"):
            tg(f"⚠️ Amazon has been blocking requests for {mins} minutes. No prices are being checked.")
            state["alerted"] = True
    else:
        if state.get("alerted"):
            tg("✅ Amazon checks are working again.")
        state["since"], state["alerted"] = None, False


def run():
    now = int(time.time())
    for k in [k for k, v in seen.items() if isinstance(v, dict) and now - v.get("t", now) > 90 * 86400]:
        del seen[k]
    commands()
    active = [w for w in cfg["watches"] if not w.get("paused")]
    if not active:
        print("no active watches")
        return
    # one query per run, rotating; earlier watches get higher weight
    cycle = [i for i in range(len(active)) for _ in range(len(active) - i)]
    rot = now // 120  # time-derived: no per-run state write, advances each run at ~2-min cadence
    w = active[cycle[rot % len(cycle)]]
    soup = fetch(w)
    block(now, soup is None)
    if soup is None:
        return
    items = soup.select('div[data-component-type="s-search-result"]')
    print(f"{w['q']}: {len(items)} results")
    for it in items:
        asin, h2 = it.get("data-asin"), it.select_one("h2")
        p = it.select_one("span.a-price span.a-offscreen")
        if not (asin and h2 and p):
            continue
        m = re.search(r"\d[\d.]*", p.get_text().translate(AR).replace(",", "").replace("٬", ""))
        if not m:
            continue
        try:
            price = float(m.group())
        except ValueError:
            continue
        title = h2.get_text(" ", strip=True)
        if w.get("min", 0) <= price < w["max"] and matches(title, w):
            process(asin, title, price)


if __name__ == "__main__":
    try:
        run()
    except Exception as e:
        print("error:", repr(e))
    finally:
        save(CFG, cfg)
        save(SEEN, seen)
        save(STATE, state)
