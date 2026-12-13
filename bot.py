import os, json, math, asyncio, difflib, threading
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer
import requests
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.error import BadRequest
from telegram.ext import Application, CommandHandler, CallbackQueryHandler, ContextTypes

# Token'ı kodun içine yazmayın; Render'da Environment Variables kısmına BOT_TOKEN olarak ekleyin
TOKEN = os.getenv("BOT_TOKEN", "YENI_BOT_TOKENINIZI_BURAYA_YAZIN")
CACHE = "mac_cache_v5.json"
HDR = {"User-Agent": "Mozilla/5.0"}
TR_TZ = timezone(timedelta(hours=3))
ESPN_LIGLER = {"Super Lig": "tur.1", "Premier League": "eng.1"}

ESLEME = {
    "Galatasaray SK": "Galatasaray", "Fenerbahce SK": "Fenerbahce", "Besiktas JK": "Besiktas",
    "Kasimpasa SK": "Kasimpasa", "Istanbul Basaksehir": "Basaksehir", "Caykur Rizespor": "Rizespor",
    "Atakas Hatayspor": "Hatayspor", "Adana Demirspor": "Adana Demirspor",
    "Manchester United": "Man United", "Manchester City": "Man City",
    "Nottm Forest": "Nottingham Forest", "Nott'm Forest": "Nottingham Forest",
    "Wolverhampton Wanderers": "Wolves",
    "Brighton & Hove Albion": "Brighton", "Brighton and Hove Albion": "Brighton",
    "West Ham United": "West Ham", "Newcastle United": "Newcastle",
    "Tottenham Hotspur": "Tottenham", "Leicester City": "Leicester", "Ipswich Town": "Ipswich",
}

YEDEK = [
    ("Super Lig", "2026-11-22", "Galatasaray", "Kayserispor", 3, 0),
    ("Super Lig", "2026-11-22", "Fenerbahce", "Konyaspor", 3, 1),
    ("Super Lig", "2026-11-23", "Besiktas", "Antalyaspor", 2, 1),
    ("Super Lig", "2026-11-23", "Trabzonspor", "Rizespor", 2, 0),
    ("Super Lig", "2026-11-24", "Samsunspor", "Goztepe", 1, 1),
    ("Super Lig", "2026-11-24", "Basaksehir", "Eyupspor", 2, 1),
    ("Super Lig", "2026-11-25", "Kasimpasa", "Alanyaspor", 1, 0),
    ("Super Lig", "2026-11-25", "Sivasspor", "Gaziantep FK", 1, 1),
    ("Super Lig", "2026-11-25", "Hatayspor", "Bodrum FK", 2, 1),
    ("Premier League", "2026-11-22", "Arsenal", "Nottingham Forest", 3, 0),
    ("Premier League", "2026-11-22", "Man City", "Tottenham", 2, 1),
    ("Premier League", "2026-11-23", "Southampton", "Liverpool", 1, 3),
    ("Premier League", "2026-11-23", "Leicester", "Chelsea", 1, 2),
    ("Premier League", "2026-11-24", "Man United", "Everton", 2, 0),
    ("Premier League", "2026-11-24", "Newcastle", "West Ham", 2, 1),
    ("Premier League", "2026-11-24", "Aston Villa", "Crystal Palace", 2, 2),
    ("Premier League", "2026-11-25", "Bournemouth", "Brighton", 1, 2),
    ("Premier League", "2026-11-25", "Fulham", "Wolves", 2, 1),
    ("Premier League", "2026-11-25", "Brentford", "Ipswich", 3, 1),
]

TR = str.maketrans("çğıöşüÇĞİÖŞÜ", "cgiosuCGIOSU")
MACLAR, FIKSTUR = [], []

class HealthHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-type", "text/plain; charset=utf-8")
        self.end_headers()
        self.wfile.write(b"Bot aktif!")

    def do_HEAD(self):
        self.send_response(200)
        self.end_headers()

    def log_message(self, format, *args):
        pass

def web_sunucu_baslat():
    port = int(os.environ.get("PORT", 10000))
    server = HTTPServer(("0.0.0.0", port), HealthHandler)
    server.serve_forever()

def simdi_tr():
    return datetime.now(TR_TZ).replace(tzinfo=None)

def norm(s):
    return s.translate(TR).strip().lower()

def ad_duz(s):
    t = s.translate(TR).strip()
    return ESLEME.get(t, t)

def tarih_oku(s):
    try:
        return datetime.strptime(str(s).strip()[:10], "%Y-%m-%d")
    except ValueError:
        return datetime.min

def pmf(k, lam):
    return (math.exp(-lam) * (lam ** k)) / math.factorial(k)

def tau(x, y, le, ld, r):
    if x == 0 and y == 0: return 1.0 - le * ld * r
    if x == 0 and y == 1: return 1.0 + le * r
    if x == 1 and y == 0: return 1.0 + ld * r
    if x == 1 and y == 1: return 1.0 - r
    return 1.0

def kaydet(m_list, f_list):
    with open(CACHE, "w", encoding="utf-8") as f:
        json.dump(
            {"m": [{k: v for k, v in x.items() if k != "dt"} for x in m_list], "f": f_list},
            f,
            ensure_ascii=False,
        )

def yukle():
    if not os.path.exists(CACHE):
        return [], []
    try:
        with open(CACHE, "r", encoding="utf-8") as f:
            d = json.load(f)
        ml, fl = d.get("m", []), d.get("f", [])
        if len(ml) < 19:
            return [], []
        for x in ml:
            x["dt"] = tarih_oku(x["ts"])
        ml.sort(key=lambda x: x["dt"])
        return ml, fl
    except Exception:
        return [], []

def veri_cek():
    sozluk = {
        (m[0], m[1], m[2], m[3]): {
            "lig": m[0], "dt": tarih_oku(m[1]), "ts": m[1],
            "ev": m[2], "dep": m[3], "eg": float(m[4]), "dg": float(m[5]),
        }
        for m in YEDEK
    }
    yaklasan_map = {}
    bugun = simdi_tr().date()
    g_bas = (bugun - timedelta(days=28)).strftime("%Y%m%d")
    g_bit = (bugun - timedelta(days=1)).strftime("%Y%m%d")
    i_bas = bugun.strftime("%Y%m%d")
    i_bit = (bugun + timedelta(days=8)).strftime("%Y%m%d")

    with requests.Session() as session:
        session.headers.update(HDR)

        def isle(lig, url):
            try:
                r = session.get(url, timeout=15)
                if r.status_code != 200:
                    print(f"{lig} HTTP {r.status_code}: {url}")
                    return
                for ev in r.json().get("events", []):
                    comp = (ev.get("competitions") or [{}])[0]
                    comps = comp.get("competitors") or []
                    if len(comps) < 2:
                        continue
                    home = next((c for c in comps if c.get("homeAway") == "home"), comps[0])
                    away = next((c for c in comps if c.get("homeAway") == "away"), comps[1])
                    ev_ad = ad_duz(home.get("team", {}).get("shortDisplayName") or home.get("team", {}).get("displayName", ""))
                    dep_ad = ad_duz(away.get("team", {}).get("shortDisplayName") or away.get("team", {}).get("displayName", ""))
                    d_iso = str(ev.get("date", ""))
                    if len(d_iso) < 16:
                        continue
                    dt_tr = datetime.strptime(d_iso[:16], "%Y-%m-%dT%H:%M") + timedelta(hours=3)
                    ts = dt_tr.strftime("%Y-%m-%d")
                    state = comp.get("status", {}).get("type", {}).get("state", "")
                    if state == "post":
                        sh, sa = home.get("score"), away.get("score")
                        if sh not in (None, "") and sa not in (None, ""):
                            sozluk[(lig, ts, ev_ad, dep_ad)] = {
                                "lig": lig, "dt": tarih_oku(ts), "ts": ts,
                                "ev": ev_ad, "dep": dep_ad, "eg": float(sh), "dg": float(sa),
                            }
                    else:
                        gun = (dt_tr.date() - bugun).days
                        if -1 <= gun <= 7:
                            yaklasan_map[(lig, ev_ad, dep_ad)] = {
                                "lig": lig, "ev": ev_ad, "dep": dep_ad,
                                "et": dt_tr.strftime("%d.%m %H:%M"),
                                "sr": dt_tr.strftime("%Y-%m-%d %H:%M"),
                            }
            except Exception as h:
                print(f"ESPN Hatasi ({lig}): {h}")

        for lig, kod in ESPN_LIGLER.items():
            base = f"https://site.api.espn.com/apis/site/v2/sports/soccer/{kod}/scoreboard"
            isle(lig, f"{base}?dates={g_bas}-{g_bit}")
            isle(lig, f"{base}?dates={i_bas}-{i_bit}")
            if not any(x["lig"] == lig for x in yaklasan_map.values()):
                isle(lig, base)

    ml = sorted(sozluk.values(), key=lambda x: x["dt"])
    yaklasan = sorted(yaklasan_map.values(), key=lambda x: x["sr"])[:30]
    kaydet(ml, yaklasan)
    return ml, yaklasan

def takimlar(lig):
    s = set()
    for m in [x for x in MACLAR if x["lig"] == lig][-380:]:
        s.update((m["ev"], m["dep"]))
    return sorted(s)

def analiz(lig, ev_ad, dep_ad):
    lm = [x for x in MACLAR if x["lig"] == lig][-380:]
    ref = lm[-1]["dt"] if lm else simdi_tr()
    tw = te = td = 0.0
    for m in lm:
        w = math.exp(-0.0065 * max(0, (ref - m["dt"]).days))
        tw += w
        te += m["eg"] * w
        td += m["dg"] * w
    le = (te / max(tw, 1e-6)) if tw else 1.45
    ld = (td / max(tw, 1e-6)) if tw else 1.15

    def prof(tk):
        tm = [x for x in MACLAR if x["lig"] == lig and (x["ev"] == tk or x["dep"] == tk)][-24:]
        if not tm:
            return {"ts": "-", "fm": 1.2, "ea": le, "ey": ld, "da": ld, "dy": le, "bs": 50.0}
        ew = ea = ey = dw = da = dy = gw = fm = 0.0
        for m in tm:
            w = math.exp(-0.0065 * max(0, (ref - m["dt"]).days))
            evde = m["ev"] == tk
            tg, rg = (m["eg"], m["dg"]) if evde else (m["dg"], m["eg"])
            if evde:
                ew += w; ea += tg * w; ey += rg * w
            else:
                dw += w; da += tg * w; dy += rg * w
            gw += w
            fm += (3.0 if tg > rg else (1.0 if tg == rg else 0.0)) * w
        ea_v, ey_v = (ea + 2 * le) / (ew + 2), (ey + 2 * ld) / (ew + 2)
        da_v, dy_v = (da + 2 * ld) / (dw + 2), (dy + 2 * le) / (dw + 2)
        gp = ((ea_v + da_v) / 2.0) / max(((ea_v + da_v + ey_v + dy_v) / 2.0), 0.1)
        return {
            "ts": tm[-1]["ts"], "fm": round(fm / gw, 2),
            "ea": ea_v, "ey": ey_v, "da": da_v, "dy": dy_v,
            "bs": round(30.0 + gp * 40.0, 1),
        }

    ev, dep = prof(ev_ad), prof(dep_ad)
    exg = min(4.5, max(0.2, (ev["ea"] / max(le, 0.1)) * (dep["dy"] / max(le, 0.1)) * le))
    dxg = min(4.5, max(0.2, (dep["da"] / max(ld, 0.1)) * (ev["ey"] / max(ld, 0.1)) * ld))
    eg_p, dg_p = ev["bs"] + 4.0, dep["bs"]
    dng = max(0.10, 0.28 - (abs(eg_p - dg_p) / 150.0))
    ebs = (1.0 - dng) * (eg_p / (eg_p + dg_p))
    dbs = (1.0 - dng) * (dg_p / (eg_p + dg_p))

    rho = max(-0.11, -0.85 / max(exg, dxg, exg * dxg, 0.01))
    sk = {
        (i, j): max(0.0, pmf(i, exg) * pmf(j, dxg) * tau(i, j, exg, dxg, rho))
        for i in range(8) for j in range(8)
    }
    tp = sum(sk.values())
    for k in sk:
        sk[k] /= tp

    ew = sum(p for (i, j), p in sk.items() if i > j)
    dr = sum(p for (i, j), p in sk.items() if i == j)
    dw = sum(p for (i, j), p in sk.items() if i < j)
    kg = sum(p for (i, j), p in sk.items() if i >= 1 and j >= 1)
    u15 = sum(p for (i, j), p in sk.items() if i + j >= 2)
    u25 = sum(p for (i, j), p in sk.items() if i + j >= 3)
    u35 = sum(p for (i, j), p in sk.items() if i + j >= 4)
    sm, pm = max(sk.items(), key=lambda x: x[1])

    yrm = (
        f"{ev_ad} iç saha hücum gücüyle baskı kurmaya yakın."
        if ebs > 0.52
        else (f"{dep_ad} deplasmanda oyuna ortak olabilir." if dbs > 0.48 else "Dengeli bir orta saha mücadelesi bekleniyor.")
    )
    if kg >= 0.58 and u25 >= 0.58:
        yrm += "\n🔥 <b>Tempo:</b> Bol gollü ve açık bir oyun öne çıkıyor."
    elif (1.0 - u25) >= 0.58:
        yrm += "\n🛡 <b>Savunma:</b> Kontrollü ve düşük skorlu maç ihtimali yüksek."

    return (
        f"🤖 <b>MAÇ ANALİZ RAPORU ({lig})</b>\n🏟 <b>{ev_ad} vs {dep_ad}</b>\n"
        f"📅 Son Veri: {ev_ad} ({ev['ts']}) | {dep_ad} ({dep['ts']})\n━━━━━━━━━━━━━━━━━━\n"
        f"📊 <b>BASKI:</b> {ev_ad} <b>%{ebs*100:.1f}</b> | Denge <b>%{dng*100:.1f}</b> | {dep_ad} <b>%{dbs*100:.1f}</b>\n\n"
        f"🏆 <b>MAÇ SONUCU:</b>\n• {ev_ad}: <b>%{ew*100:.1f}</b> | Beraberlik: <b>%{dr*100:.1f}</b> | {dep_ad}: <b>%{dw*100:.1f}</b>\n\n"
        f"🎯 <b>GOL & KG:</b>\n• KG Var: <b>%{kg*100:.1f}</b> | KG Yok: <b>%{(1-kg)*100:.1f}</b>\n"
        f"• 1.5 Üst: <b>%{u15*100:.1f}</b> | 2.5 Üst: <b>%{u25*100:.1f}</b> | 3.5 Üst: <b>%{u35*100:.1f}</b>\n"
        f"• En Olası Skor: <b>{sm[0]}-{sm[1]}</b> (%{pm*100:.1f})\n\n"
        f"⚽ <b>Beklenen Gol (xG):</b> <code>{exg:.2f}</code> - <code>{dxg:.2f}</code>\n"
        f"📈 <b>Form:</b> {ev_ad} <code>{ev['fm']}</code> | {dep_ad} <code>{dep['fm']}</code>\n━━━━━━━━━━━━━━━━━━\n🧠 {yrm}"
    )

def menu():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton(f"📅 Yaklaşan Maçlar - 7 Gün ({len(FIKSTUR)})", callback_data="FIKSTUR")],
        [InlineKeyboardButton("🇹🇷 Süper Lig", callback_data="LIG|Super Lig"), InlineKeyboardButton("🏴󠁧󠁢󠁥󠁮󠁧󠁿 Premier League", callback_data="LIG|Premier League")],
        [InlineKeyboardButton("🔄 Verileri & Fikstürü Güncelle", callback_data="GUNCELLE")],
    ])

def fikstur_kb():
    rows = [
        [InlineKeyboardButton(f"{'🇹🇷' if m['lig']=='Super Lig' else '🏴󠁧󠁢󠁥󠁮󠁧󠁿'} {m['et']} | {m['ev']} - {m['dep']}", callback_data=f"MAC|{i}")]
        for i, m in enumerate(FIKSTUR)
    ]
    rows.append([InlineKeyboardButton("⬅️ Ana Menü", callback_data="MENU")])
    return InlineKeyboardMarkup(rows)

def takim_kb(lig, adim, ev=""):
    kod = "SL" if lig == "Super Lig" else "PL"
    rows, tmp = [], []
    for t in takimlar(lig):
        if adim == "DEP" and t == ev:
            continue
        cb = (f"{adim}|{kod}|{t}" if adim == "EV" else f"{adim}|{kod}|{ev}|{t}").encode("utf-8")[:64].decode("utf-8", errors="ignore")
        tmp.append(InlineKeyboardButton(t, callback_data=cb))
        if len(tmp) == 2:
            rows.append(tmp)
            tmp = []
    if tmp:
        rows.append(tmp)
    rows.append([InlineKeyboardButton("⬅️ Ana Menü", callback_data="MENU")])
    return InlineKeyboardMarkup(rows)

async def guvenli_duzenle(q, text, **kwargs):
    try:
        await q.edit_message_text(text, **kwargs)
    except BadRequest as e:
        if "Message is not modified" not in str(e):
            raise

async def start_cmd(u: Update, c: ContextTypes.DEFAULT_TYPE):
    await u.message.reply_text(
        "👋 <b>Maç Analiz Botuna Hoş Geldin!</b>\nYaklaşan maçları tek tıkla seçebilirsin:",
        parse_mode="HTML",
        reply_markup=menu(),
    )

async def analiz_cmd(u: Update, c: ContextTypes.DEFAULT_TYPE):
    txt = " ".join(c.args)
    if "-" not in txt:
        await u.message.reply_text("Örnek: <code>/analiz Galatasaray - Besiktas</code>", parse_mode="HTML")
        return
    eg, dg = [norm(p) for p in txt.split("-", 1)]
    for lig in ESPN_LIGLER:
        hm = {norm(t): t for t in takimlar(lig)}
        eb = difflib.get_close_matches(eg, hm.keys(), 1, 0.5)
        db = difflib.get_close_matches(dg, hm.keys(), 1, 0.5)
        if eb and db and hm[eb[0]] != hm[db[0]]:
            await u.message.reply_text(analiz(lig, hm[eb[0]], hm[db[0]]), parse_mode="HTML", reply_markup=menu())
            return
    await u.message.reply_text("⚠️ Takımlar bulunamadı.", reply_markup=menu())

async def btn(u: Update, c: ContextTypes.DEFAULT_TYPE):
    global MACLAR, FIKSTUR
    q = u.callback_query
    await q.answer()
    v = q.data
    if v == "MENU":
        await guvenli_duzenle(q, "Analiz etmek istediğin bölümü seç:", reply_markup=menu())
    elif v == "FIKSTUR":
        if not FIKSTUR:
            await guvenli_duzenle(q, "📅 Yaklaşan maç bulunamadı. Güncellemeyi deneyebilirsin.", reply_markup=menu())
        else:
            await guvenli_duzenle(
                q,
                "📅 <b>Önümüzdeki 7 Günün Maçları</b>\nİstatistiğini görmek istediğin maça dokun:",
                parse_mode="HTML",
                reply_markup=fikstur_kb(),
            )
    elif v.startswith("MAC|"):
        i = int(v.split("|")[1])
        if 0 <= i < len(FIKSTUR):
            m = FIKSTUR[i]
            kb = InlineKeyboardMarkup([
                [InlineKeyboardButton("⬅️ Yaklaşan Maçlar", callback_data="FIKSTUR")],
                [InlineKeyboardButton("🏠 Ana Menü", callback_data="MENU")],
            ])
            await guvenli_duzenle(q, analiz(m["lig"], m["ev"], m["dep"]), parse_mode="HTML", reply_markup=kb)
    elif v == "GUNCELLE":
        await guvenli_duzenle(q, "⏳ Veriler ve 7 günlük fikstür indiriliyor...")
        MACLAR, FIKSTUR = await asyncio.to_thread(veri_cek)
        saat = simdi_tr().strftime("%H:%M:%S")
        await guvenli_duzenle(
            q,
            f"✅ Güncellendi ({saat})! ({len(MACLAR)} geçmiş maç, {len(FIKSTUR)} yaklaşan maç)",
            reply_markup=menu(),
        )
    elif v.startswith("LIG|"):
        lig = v.split("|")[1]
        await guvenli_duzenle(q, f"🏟 <b>{lig}</b> — Ev Sahibi seç:", parse_mode="HTML", reply_markup=takim_kb(lig, "EV"))
    elif v.startswith("EV|"):
        _, kod, ev = v.split("|", 2)
        lig = "Super Lig" if kod == "SL" else "Premier League"
        await guvenli_duzenle(q, f"🏠 Ev: <b>{ev}</b>\n✈️ Deplasman seç:", parse_mode="HTML", reply_markup=takim_kb(lig, "DEP", ev))
    elif v.startswith("DEP|"):
        _, kod, ev, dep = v.split("|", 3)
        lig = "Super Lig" if kod == "SL" else "Premier League"
        await guvenli_duzenle(q, analiz(lig, ev, dep), parse_mode="HTML", reply_markup=menu())

if __name__ == "__main__":
    threading.Thread(target=web_sunucu_baslat, daemon=True).start()
    print("Veriler ve fikstur indiriliyor...")
    MACLAR, FIKSTUR = yukle()
    if not MACLAR:
        MACLAR, FIKSTUR = veri_cek()
    print(f"Hazir: {len(MACLAR)} gecmis mac, {len(FIKSTUR)} yaklasan mac. Bot aktif!")
    app = Application.builder().token(TOKEN).build()
    app.add_handler(CommandHandler("start", start_cmd))
    app.add_handler(CommandHandler("analiz", analiz_cmd))
    app.add_handler(CallbackQueryHandler(btn))
    app.run_polling()
