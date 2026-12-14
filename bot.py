import os, json, math, time, html, asyncio, difflib, threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer
import requests
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.error import BadRequest
from telegram.ext import Application, CommandHandler, CallbackQueryHandler, MessageHandler, filters, ContextTypes

TOKEN = os.getenv("BOT_TOKEN", "").strip()
CACHE = "mac_cache_v10.json"
HDR = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
    "Accept": "application/json",
}
TR_TZ = timezone(timedelta(hours=3))

LIGLER = {
    "SL": {"ad": "Süper Lig", "espn": "tur.1", "bayrak": "🇹🇷"},
    "PL": {"ad": "Premier League", "espn": "eng.1", "bayrak": "🏴󠁧󠁢󠁥󠁮󠁧󠁿"},
    "LL": {"ad": "La Liga", "espn": "esp.1", "bayrak": "🇪🇸"},
    "SA": {"ad": "Serie A", "espn": "ita.1", "bayrak": "🇮🇹"},
    "BL": {"ad": "Bundesliga", "espn": "ger.1", "bayrak": "🇩🇪"},
    "L1": {"ad": "Ligue 1", "espn": "fra.1", "bayrak": "🇫🇷"},
    "NL": {"ad": "Eredivisie", "espn": "ned.1", "bayrak": "🇳🇱"},
    "PT": {"ad": "Primeira Liga", "espn": "por.1", "bayrak": "🇵🇹"},
    "BE": {"ad": "Pro League", "espn": "bel.1", "bayrak": "🇧🇪"},
    "SC": {"ad": "Premiership", "espn": "sco.1", "bayrak": "🏴󠁧󠁢󠁳󠁣󠁴󠁿"},
    "CH": {"ad": "Championship", "espn": "eng.2", "bayrak": "🏴󠁧󠁢󠁥󠁮󠁧󠁿"},
    "AT": {"ad": "Avusturya Ligi", "espn": "aut.1", "bayrak": "🇦🇹"},
    "SZ": {"ad": "İsviçre Ligi", "espn": "sui.1", "bayrak": "🇨🇭"},
    "GR": {"ad": "Yunanistan Ligi", "espn": "gre.1", "bayrak": "🇬🇷"},
    "CL": {"ad": "Şampiyonlar Ligi", "espn": "uefa.champions", "bayrak": "🇪🇺"},
    "EL": {"ad": "Avrupa Ligi", "espn": "uefa.europa", "bayrak": "🟠"},
    "ECL": {"ad": "Konferans Ligi", "espn": "uefa.europa.conf", "bayrak": "🟢"},
}

LIG_BAYRAK = {v["ad"]: v["bayrak"] for v in LIGLER.values()}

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
    "Paris Saint-Germain": "PSG", "Internazionale": "Inter", "FC Internazionale Milano": "Inter",
    "Atletico Madrid": "Atletico Madrid", "Athletic Club": "Athletic Bilbao",
    "Borussia Dortmund": "Dortmund", "Bayer Leverkusen": "Leverkusen",
    "Bayern Munich": "Bayern Munih", "Olympique Lyonnais": "Lyon",
    "Olympique de Marseille": "Marsilya", "AS Monaco": "Monaco",
    "Sporting CP": "Sporting Lizbon", "SL Benfica": "Benfica", "FC Porto": "Porto",
    "PSV Eindhoven": "PSV", "AFC Ajax": "Ajax", "Feyenoord Rotterdam": "Feyenoord",
}

TR = str.maketrans("çğıöşüÇĞİÖŞÜ", "cgiosuCGIOSU")
MACLAR, FIKSTUR, TAKIM_HAVUZU = [], [], {}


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
    if x == 0 and y == 0:
        return 1.0 - le * ld * r
    if x == 0 and y == 1:
        return 1.0 + le * r
    if x == 1 and y == 0:
        return 1.0 + ld * r
    if x == 1 and y == 1:
        return 1.0 - r
    return 1.0


def kaydet(m_list, f_list, t_map):
    with open(CACHE, "w", encoding="utf-8") as f:
        json.dump(
            {
                "m": [{k: v for k, v in x.items() if k != "dt"} for x in m_list],
                "f": f_list,
                "t": t_map,
            },
            f,
            ensure_ascii=False,
        )


def yukle():
    if not os.path.exists(CACHE):
        return [], [], {}
    try:
        with open(CACHE, "r", encoding="utf-8") as f:
            d = json.load(f)
        ml, fl, tm = d.get("m", []), d.get("f", []), d.get("t", {})
        if not ml:
            return [], [], {}
        for x in ml:
            x["dt"] = tarih_oku(x["ts"])
        ml.sort(key=lambda x: x["dt"])
        return ml, fl, tm
    except Exception:
        return [], [], {}


def lig_verisi_cek(info):
    lig_ad = info["ad"]
    slug = info["espn"]
    base = f"https://site.api.espn.com/apis/site/v2/sports/soccer/{slug}"
    bugun = simdi_tr().date()
    gecmis = {}
    gelecek = {}
    takim_set = set()

    def parse_events(events):
        for ev in events:
            comp = (ev.get("competitions") or [{}])[0]
            comps = comp.get("competitors") or []
            if len(comps) < 2:
                continue
            home = next((c for c in comps if c.get("homeAway") == "home"), comps[0])
            away = next((c for c in comps if c.get("homeAway") == "away"), comps[1])
            ev_ad = ad_duz(home.get("team", {}).get("shortDisplayName") or home.get("team", {}).get("displayName", ""))
            dep_ad = ad_duz(away.get("team", {}).get("shortDisplayName") or away.get("team", {}).get("displayName", ""))
            if not ev_ad or not dep_ad:
                continue
            takim_set.update((ev_ad, dep_ad))
            d_iso = str(ev.get("date", ""))
            if len(d_iso) < 16:
                continue
            dt_tr = datetime.strptime(d_iso[:16], "%Y-%m-%dT%H:%M") + timedelta(hours=3)
            ts = dt_tr.strftime("%Y-%m-%d")
            state = comp.get("status", {}).get("type", {}).get("state", "")
            if state == "post":
                sh, sa = home.get("score"), away.get("score")
                if sh not in (None, "") and sa not in (None, ""):
                    gecmis[(lig_ad, ts, ev_ad, dep_ad)] = {
                        "lig": lig_ad, "dt": tarih_oku(ts), "ts": ts,
                        "ev": ev_ad, "dep": dep_ad, "eg": float(sh), "dg": float(sa),
                    }
            else:
                gun = (dt_tr.date() - bugun).days
                if 0 <= gun <= 14:
                    gelecek[(lig_ad, ev_ad, dep_ad)] = {
                        "lig": lig_ad, "ev": ev_ad, "dep": dep_ad,
                        "et": dt_tr.strftime("%d.%m %H:%M"),
                        "sr": dt_tr.strftime("%Y-%m-%d %H:%M"),
                    }

    with requests.Session() as s:
        s.headers.update(HDR)
        try:
            rt = s.get(f"{base}/teams?limit=100", timeout=12)
            if rt.status_code == 200:
                for lg in rt.json().get("sports", [{}])[0].get("leagues", [{}]):
                    for item in lg.get("teams", []):
                        tm = item.get("team", {})
                        ad = ad_duz(tm.get("shortDisplayName") or tm.get("displayName", ""))
                        if ad:
                            takim_set.add(ad)
        except Exception:
            pass

        cal_dates = []
        try:
            r0 = s.get(f"{base}/scoreboard", timeout=12)
            if r0.status_code == 200:
                j0 = r0.json()
                parse_events(j0.get("events", []))
                for lg in j0.get("leagues", []):
                    for c_str in lg.get("calendar", []):
                        try:
                            cal_dates.append(datetime.strptime(str(c_str)[:10], "%Y-%m-%d").date())
                        except ValueError:
                            pass
        except Exception as e:
            print(f"ESPN Hata ({lig_ad}): {e}", flush=True)

        cal_dates = sorted(set(cal_dates))
        f_dates = [d for d in cal_dates if bugun <= d <= bugun + timedelta(days=14)]
        p_dates = [d for d in cal_dates if bugun - timedelta(days=50) <= d < bugun]

        sorgular = []
        if f_dates:
            sorgular.append((f_dates[0], f_dates[-1]))
        else:
            sorgular.append((bugun, bugun + timedelta(days=7)))

        if p_dates:
            orta = len(p_dates) // 2
            if orta > 0:
                sorgular.append((p_dates[0], p_dates[orta - 1]))
            sorgular.append((p_dates[orta], p_dates[-1]))
        else:
            sorgular.append((bugun - timedelta(days=25), bugun - timedelta(days=1)))

        for d1, d2 in sorgular:
            try:
                url = f"{base}/scoreboard?dates={d1.strftime('%Y%m%d')}-{d2.strftime('%Y%m%d')}&limit=200"
                r = s.get(url, timeout=12)
                if r.status_code == 200:
                    parse_events(r.json().get("events", []))
            except Exception:
                pass

    return lig_ad, gecmis, gelecek, sorted(takim_set)


def veri_cek():
    tum_maclar = {}
    tum_fikstur = {}
    yeni_havuz = {}

    with ThreadPoolExecutor(max_workers=6) as ex:
        sonuclar = list(ex.map(lig_verisi_cek, LIGLER.values()))

    for lig_ad, gecmis, gelecek, t_list in sonuclar:
        tum_maclar.update(gecmis)
        tum_fikstur.update(gelecek)
        yeni_havuz[lig_ad] = t_list

    ml = sorted(tum_maclar.values(), key=lambda x: x["dt"])
    fl = sorted(tum_fikstur.values(), key=lambda x: x["sr"])[:120]
    kaydet(ml, fl, yeni_havuz)
    return ml, fl, yeni_havuz


def takimlar(lig):
    s = set(TAKIM_HAVUZU.get(lig, []))
    for m in MACLAR:
        if m["lig"] == lig:
            s.update((m["ev"], m["dep"]))
    for f in FIKSTUR:
        if f["lig"] == lig:
            s.update((f["ev"], f["dep"]))
    return sorted(s)


def tutarli_yorum_uret(ev_ad, dep_ad, ew, dr, dw, exg, dxg, kg, u15, u25, ev_fm, dep_fm, sm):
    satirlar = []
    toplam_xg = exg + dxg

    if ew >= 0.56 and exg > dxg + 0.35:
        satirlar.append(f"• <b>Taraf Dengesi:</b> {ev_ad}, hem %{ew*100:.0f} galibiyet olasılığı hem de {exg:.2f} xG üretimiyle maçın net favorisi konumunda.")
    elif ew > dw + 0.12:
        satirlar.append(f"• <b>Taraf Dengesi:</b> {ev_ad} iç saha avantajı ve %{ew*100:.0f} kazanma ihtimaliyle bir adım önde; ancak {dep_ad} ({dxg:.2f} xG) oyundan tamamen kopmuş değil.")
    elif dw >= 0.52 and dxg > exg + 0.30:
        satirlar.append(f"• <b>Taraf Dengesi:</b> Deplasman ekibi {dep_ad}, %{dw*100:.0f} kazanma olasılığı ve {dxg:.2f} xG beklentisiyle rakibine üstünlük kurmaya yakın.")
    elif dw > ew + 0.10:
        satirlar.append(f"• <b>Taraf Dengesi:</b> {dep_ad} deplasmanda olmasına rağmen %{dw*100:.0f} galibiyet ihtimaliyle daha dirençli taraf görüntüsü veriyor.")
    else:
        not_txt = f"Beraberlik ihtimali (%{dr*100:.0f}) göz ardı edilmemeli." if dr >= 0.27 else "Küçük detaylar skoru belirleyebilir."
        satirlar.append(f"• <b>Taraf Dengesi:</b> İki takımın güç dengesi birbirine çok yakın ({ev_ad} %{ew*100:.0f} - {dep_ad} %{dw*100:.0f}). {not_txt}")

    if ev_fm >= 2.1 and dep_fm <= 1.1:
        satirlar.append(f"• <b>Form Durumu:</b> {ev_ad} ({ev_fm} puan/maç) son haftalarda çok formda; düşüşteki {dep_ad} ({dep_fm}) karşısında momentum avantajına sahip.")
    elif dep_fm >= 2.1 and ev_fm <= 1.1:
        satirlar.append(f"• <b>Form Durumu:</b> {dep_ad} ({dep_fm} puan/maç) yakaladığı çıkışla, formsuz {ev_ad} ({ev_fm}) deplasmanında özgüvenli sahaya çıkıyor.")
    elif ev_fm >= 2.0 and dep_fm >= 2.0:
        satirlar.append(f"• <b>Form Durumu:</b> İki ekip de yüksek form grafiğiyle ({ev_fm} vs {dep_fm}) kaliteli ve tempolu bir mücadele vadediyor.")
    elif ev_fm <= 1.1 and dep_fm <= 1.1:
        satirlar.append(f"• <b>Form Durumu:</b> İki takım da son dönemdeki puan kayıplarını ({ev_fm} vs {dep_fm}) telafi etmek için hata yapmaktan kaçınabilir.")

    if u25 >= 0.60 and kg >= 0.58:
        satirlar.append(f"• <b>Gol & Tempo:</b> Toplam {toplam_xg:.2f} xG beklentisiyle açık bir oyun öne çıkıyor; hem karşılıklı gol (%{kg*100:.0f}) hem de 2.5 Üst (%{u25*100:.0f}) senaryosu güçlü.")
    elif u25 >= 0.58 and kg < 0.50:
        baskin = ev_ad if exg >= dxg else dep_ad
        satirlar.append(f"• <b>Gol & Tempo:</b> Maçta gol beklentisi yüksek (2.5 Üst %{u25*100:.0f}) ancak skor yükünü ağırlıklı olarak {baskin} tarafının çekmesi bekleniyor.")
    elif u25 <= 0.42 and kg <= 0.48:
        satirlar.append(f"• <b>Gol & Tempo:</b> Toplam {toplam_xg:.2f} xG ile savunma güvenliğinin ön planda olduğu, kontrollü ve 2.5 Alt (%{(1-u25)*100:.0f}) eğilimli bir maç görünüyor.")
    else:
        satirlar.append(f"• <b>Gol & Tempo:</b> Dengeli bir gol beklentisi ({toplam_xg:.2f} xG) mevcut; maçın 2-3 gol bandında şekillenmesi ve {sm[0]}-{sm[1]} skoru en olası senaryo.")

    adaylar = [
        (ew + dr, f"{ev_ad} yenilmezliği (1X) %{((ew+dr)*100):.0f} olasılıkla en sağlam istatistiksel eğilim."),
        (dw + dr, f"{dep_ad} puan alması (X2) %{((dw+dr)*100):.0f} olasılıkla öne çıkan istatistiksel eğilim."),
        (u15, f"Maçta en az 2 gol çıkması (1.5 Üst) %{u15*100:.0f} ile en yüksek ihtimalli senaryo."),
        (1.0 - u25, f"Karşılaşmanın 2.5 Alt bitmesi %{(1.0-u25)*100:.0f} ile en tutarlı istatistiksel eğilim."),
    ]
    satirlar.append(f"• <b>Öne Çıkan Eğilim:</b> {max(adaylar, key=lambda x: x[0])[1]}")
    return "\n".join(satirlar)


def analiz(lig, ev_ad, dep_ad):
    lm = [x for x in MACLAR if x["lig"] == lig][-380:] if lig != "Avrupa Kupası" else MACLAR[-800:]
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
        tm = [x for x in MACLAR if (lig == "Avrupa Kupası" or x["lig"] == lig) and (x["ev"] == tk or x["dep"] == tk)][-24:]
        if not tm:
            return {"ts": "Güncel", "fm": 1.35, "ea": le, "ey": ld, "da": ld, "dy": le, "bs": 50.0}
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

    ev_h, dep_h = html.escape(ev_ad), html.escape(dep_ad)
    lig_h = html.escape(lig)
    yrm = tutarli_yorum_uret(ev_h, dep_h, ew, dr, dw, exg, dxg, kg, u15, u25, ev["fm"], dep["fm"], sm)
    bayrak = LIG_BAYRAK.get(lig, "🇪🇺")

    return (
        f"🤖 <b>MAÇ ANALİZ RAPORU ({bayrak} {lig_h})</b>\n🏟 <b>{ev_h} vs {dep_h}</b>\n"
        f"📅 Son Veri: {ev_h} ({ev['ts']}) | {dep_h} ({dep['ts']})\n━━━━━━━━━━━━━━━━━━\n"
        f"📊 <b>BASKI:</b> {ev_h} <b>%{ebs*100:.1f}</b> | Denge <b>%{dng*100:.1f}</b> | {dep_h} <b>%{dbs*100:.1f}</b>\n\n"
        f"🏆 <b>MAÇ SONUCU:</b>\n• {ev_h}: <b>%{ew*100:.1f}</b> | Beraberlik: <b>%{dr*100:.1f}</b> | {dep_h}: <b>%{dw*100:.1f}</b>\n\n"
        f"🎯 <b>GOL & KG:</b>\n• KG Var: <b>%{kg*100:.1f}</b> | KG Yok: <b>%{(1-kg)*100:.1f}</b>\n"
        f"• 1.5 Üst: <b>%{u15*100:.1f}</b> | 2.5 Üst: <b>%{u25*100:.1f}</b> | 3.5 Üst: <b>%{u35*100:.1f}</b>\n"
        f"• En Olası Skor: <b>{sm[0]}-{sm[1]}</b> (%{pm*100:.1f})\n\n"
        f"⚽ <b>Beklenen Gol (xG):</b> <code>{exg:.2f}</code> - <code>{dxg:.2f}</code>\n"
        f"📈 <b>Form (Ort. Puan):</b> {ev_h} <code>{ev['fm']}</code> | {dep_h} <code>{dep['fm']}</code>\n"
        f"━━━━━━━━━━━━━━━━━━\n🧠 <b>BOT YORUMU:</b>\n{yrm}"
    )


def menu():
    rows = [[InlineKeyboardButton(f"📅 Yaklaşan Avrupa & Lig Maçları ({len(FIKSTUR)})", callback_data="FIK|0")]]
    tmp = []
    for kod, info in LIGLER.items():
        tmp.append(InlineKeyboardButton(f"{info['bayrak']} {info['ad']}", callback_data=f"LIG|{kod}"))
        if len(tmp) == 2:
            rows.append(tmp)
            tmp = []
    if tmp:
        rows.append(tmp)
    rows.append([InlineKeyboardButton("🔄 Tüm Avrupa Verilerini Güncelle", callback_data="GUNCELLE")])
    return InlineKeyboardMarkup(rows)


def fikstur_kb(sayfa=0, lig_filtre=None):
    liste = [(i, m) for i, m in enumerate(FIKSTUR) if not lig_filtre or m["lig"] == lig_filtre]
    boyut = 14
    bas = sayfa * boyut
    parca = liste[bas:bas + boyut]
    rows = [
        [InlineKeyboardButton(f"{LIG_BAYRAK.get(m['lig'], '⚽')} {m['et']} | {m['ev']} - {m['dep']}", callback_data=f"MAC|{i}")]
        for i, m in parca
    ]
    nav = []
    if sayfa > 0:
        nav.append(InlineKeyboardButton("⬅️ Önceki", callback_data=f"FIK|{sayfa-1}"))
    if bas + boyut < len(liste):
        nav.append(InlineKeyboardButton("Sonraki ➡️", callback_data=f"FIK|{sayfa+1}"))
    if nav and not lig_filtre:
        rows.append(nav)
    rows.append([InlineKeyboardButton("🏠 Ana Menü", callback_data="MENU")])
    return InlineKeyboardMarkup(rows)


def takim_kb(kod, adim, ev_idx=-1):
    lig = LIGLER[kod]["ad"]
    t_list = takimlar(lig)
    rows = []
    if adim == "EV":
        lig_mac_sayisi = sum(1 for m in FIKSTUR if m["lig"] == lig)
        if lig_mac_sayisi > 0:
            rows.append([InlineKeyboardButton(f"📅 {lig} Yaklaşan Maçları ({lig_mac_sayisi})", callback_data=f"LFIK|{kod}")])
    tmp = []
    for idx, t in enumerate(t_list):
        if adim == "DEP" and idx == ev_idx:
            continue
        cb = f"EV|{kod}|{idx}" if adim == "EV" else f"DEP|{kod}|{ev_idx}|{idx}"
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


async def takim_bul_ve_analiz_et(u: Update, txt: str):
    eg, dg = [norm(p) for p in txt.split("-", 1)]
    for info in LIGLER.values():
        lig = info["ad"]
        hm = {norm(t): t for t in takimlar(lig)}
        eb = difflib.get_close_matches(eg, hm.keys(), 1, 0.55)
        db = difflib.get_close_matches(dg, hm.keys(), 1, 0.55)
        if eb and db and hm[eb[0]] != hm[db[0]]:
            await u.message.reply_text(analiz(lig, hm[eb[0]], hm[db[0]]), parse_mode="HTML", reply_markup=menu())
            return

    tum_t = {}
    for info in LIGLER.values():
        for t in takimlar(info["ad"]):
            tum_t[norm(t)] = t
    eb = difflib.get_close_matches(eg, tum_t.keys(), 1, 0.55)
    db = difflib.get_close_matches(dg, tum_t.keys(), 1, 0.55)
    if eb and db and tum_t[eb[0]] != tum_t[db[0]]:
        await u.message.reply_text(analiz("Avrupa Kupası", tum_t[eb[0]], tum_t[db[0]]), parse_mode="HTML", reply_markup=menu())
        return

    await u.message.reply_text("⚠️ Takımlar bulunamadı. Menüden lig seçebilir veya verileri güncelleyebilirsin:", reply_markup=menu())


async def start_cmd(u: Update, c: ContextTypes.DEFAULT_TYPE):
    await u.message.reply_text(
        "👋 <b>Avrupa Maç Analiz Botuna Hoş Geldin!</b>\n"
        "17 Avrupa ligi ve kupasından tüm takımları analiz edebilir, yaklaşan fikstürü inceleyebilir veya "
        "doğrudan <code>Galatasaray - Liverpool</code> yazabilirsin:",
        parse_mode="HTML",
        reply_markup=menu(),
    )


async def analiz_cmd(u: Update, c: ContextTypes.DEFAULT_TYPE):
    txt = " ".join(c.args)
    if "-" not in txt:
        await u.message.reply_text("Örnek: <code>/analiz Real Madrid - Barcelona</code>", parse_mode="HTML", reply_markup=menu())
        return
    await takim_bul_ve_analiz_et(u, txt)


async def mesaj_yakala(u: Update, c: ContextTypes.DEFAULT_TYPE):
    if not u.message or not u.message.text:
        return
    txt = u.message.text.strip()
    print(f"[LOG] Mesaj: {txt}", flush=True)
    if "-" in txt:
        await takim_bul_ve_analiz_et(u, txt)
        return
    await u.message.reply_text(
        "👋 <b>Avrupa Maç Analiz Botu</b>\n"
        "Aşağıdaki menüden lig veya yaklaşan maç seçebilir, ya da doğrudan <code>Takım1 - Takım2</code> yazabilirsin:",
        parse_mode="HTML",
        reply_markup=menu(),
    )


async def btn(u: Update, c: ContextTypes.DEFAULT_TYPE):
    global MACLAR, FIKSTUR, TAKIM_HAVUZU
    q = u.callback_query
    await q.answer()
    v = q.data
    if v == "MENU":
        await guvenli_duzenle(q, "Analiz etmek istediğin ligi veya bölümü seç:", reply_markup=menu())
    elif v.startswith("FIK|"):
        sayfa = int(v.split("|")[1])
        if not FIKSTUR:
            await guvenli_duzenle(q, "📅 Şu an yaklaşan maç görünmüyor. Alttan verileri güncellemeyi deneyebilirsin.", reply_markup=menu())
        else:
            await guvenli_duzenle(q, f"📅 <b>Yaklaşan Avrupa & Lig Maçları ({len(FIKSTUR)} Maç)</b>\nAnalizini görmek istediğin maça dokun:", parse_mode="HTML", reply_markup=fikstur_kb(sayfa))
    elif v.startswith("LFIK|"):
        kod = v.split("|")[1]
        lig = LIGLER[kod]["ad"]
        await guvenli_duzenle(q, f"{LIGLER[kod]['bayrak']} <b>{lig} — Yaklaşan Maçlar</b>", parse_mode="HTML", reply_markup=fikstur_kb(0, lig))
    elif v.startswith("MAC|"):
        i = int(v.split("|")[1])
        if 0 <= i < len(FIKSTUR):
            m = FIKSTUR[i]
            kb = InlineKeyboardMarkup([
                [InlineKeyboardButton("⬅️ Yaklaşan Maçlar", callback_data="FIK|0")],
                [InlineKeyboardButton("🏠 Ana Menü", callback_data="MENU")],
            ])
            await guvenli_duzenle(q, analiz(m["lig"], m["ev"], m["dep"]), parse_mode="HTML", reply_markup=kb)
    elif v == "GUNCELLE":
        await guvenli_duzenle(q, "⏳ 17 Avrupa ligi ve tüm takımlar güncelleniyor (4-6 sn)...")
        MACLAR, FIKSTUR, TAKIM_HAVUZU = await asyncio.to_thread(veri_cek)
        saat = simdi_tr().strftime("%H:%M:%S")
        toplam_tk = sum(len(takimlar(x["ad"])) for x in LIGLER.values())
        await guvenli_duzenle(q, f"✅ Güncellendi ({saat})!\n• {toplam_tk} Avrupa takımı\n• {len(MACLAR)} oynanmış maç\n• {len(FIKSTUR)} yaklaşan maç", reply_markup=menu())
    elif v.startswith("LIG|"):
        kod = v.split("|")[1]
        lig = LIGLER[kod]["ad"]
        t_list = takimlar(lig)
        await guvenli_duzenle(q, f"{LIGLER[kod]['bayrak']} <b>{lig}</b> ({len(t_list)} takım) — Ev Sahibi seç:", parse_mode="HTML", reply_markup=takim_kb(kod, "EV"))
    elif v.startswith("EV|"):
        _, kod, ev_s = v.split("|")
        ev_idx = int(ev_s)
        lig = LIGLER[kod]["ad"]
        t_list = takimlar(lig)
        if 0 <= ev_idx < len(t_list):
            await guvenli_duzenle(q, f"🏠 Ev: <b>{html.escape(t_list[ev_idx])}</b>\n✈️ Deplasman seç:", parse_mode="HTML", reply_markup=takim_kb(kod, "DEP", ev_idx))
    elif v.startswith("DEP|"):
        _, kod, ev_s, dep_s = v.split("|")
        ev_idx, dep_idx = int(ev_s), int(dep_s)
        lig = LIGLER[kod]["ad"]
        t_list = takimlar(lig)
        if 0 <= ev_idx < len(t_list) and 0 <= dep_idx < len(t_list):
            await guvenli_duzenle(q, analiz(lig, t_list[ev_idx], t_list[dep_idx]), parse_mode="HTML", reply_markup=menu())


if __name__ == "__main__":
    threading.Thread(target=web_sunucu_baslat, daemon=True).start()
    if not TOKEN:
        print("HATA: BOT_TOKEN tanimli degil!", flush=True)
        time.sleep(60)
        raise SystemExit(1)
    print("Tum Avrupa ligleri ve fikstur yukleniyor...", flush=True)
    MACLAR, FIKSTUR, TAKIM_HAVUZU = yukle()
    if not MACLAR:
        MACLAR, FIKSTUR, TAKIM_HAVUZU = veri_cek()
    print(f"Hazir: {len(MACLAR)} gecmis mac, {len(FIKSTUR)} yaklasan mac. Bot aktif!", flush=True)
    app = Application.builder().token(TOKEN).build()
    app.add_handler(CommandHandler("start", start_cmd))
    app.add_handler(CommandHandler("analiz", analiz_cmd))
    app.add_handler(CallbackQueryHandler(btn))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, mesaj_yakala))
    app.run_polling(drop_pending_updates=True)
