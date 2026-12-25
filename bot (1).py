import os
import json
import math
import time
import html
import uuid
import asyncio
import difflib
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer
import requests
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.error import BadRequest
from telegram.ext import (
    Application,
    CommandHandler,
    CallbackQueryHandler,
    MessageHandler,
    TypeHandler,
    ApplicationHandlerStop,
    filters,
    ContextTypes,
)

TOKEN = os.getenv("BOT_TOKEN", "").strip()
ADMIN_ID = 7917078449

ZORUNLU_KANALLAR = [
    {"id": "@mac_analiz_tr", "link": "https://t.me/mac_analiz_tr", "ad": "📢 Kanalımıza Katıl"},
]

CACHE = "mac_cache_v12.json"
BAGLAM_DOSYA = "baglam_verisi.json"
KULLANICI_DOSYA = "kullanicilar.json"
OZET_DOSYA = "ozet_cache.json"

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

LIG_KATEGORILER = {
    "BUYUK": {"baslik": "⭐ Büyük Ligler", "kodlar": ["SL", "PL", "LL", "SA", "BL", "L1"]},
    "DIGER": {"baslik": "🌍 Diğer Ligler", "kodlar": ["NL", "PT", "BE", "SC", "CH", "AT", "SZ", "GR"]},
    "AVRUPA": {"baslik": "🇪🇺 Avrupa Kupaları", "kodlar": ["CL", "EL", "ECL"]},
}
KOD_TO_KAT = {
    kod: kat
    for kat, info in LIG_KATEGORILER.items()
    for kod in info["kodlar"]
}

AVRUPA_KUPLARI = {"Şampiyonlar Ligi", "Avrupa Ligi", "Konferans Ligi", "Avrupa Kupası"}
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

VARSAYILAN_KADRO_DEGERI = {
    "Real Madrid": 1350, "Man City": 1250, "Arsenal": 1150, "Chelsea": 980,
    "Liverpool": 960, "Barcelona": 950, "Bayern Munih": 940, "PSG": 890,
    "Man United": 820, "Tottenham": 780, "Inter": 670, "Newcastle": 650,
    "Leverkusen": 630, "Aston Villa": 620, "Juventus": 600, "AC Milan": 560,
    "Atletico Madrid": 510, "Napoli": 450, "Dortmund": 470, "RB Leipzig": 510,
    "Atalanta": 440, "Sporting Lizbon": 440, "Benfica": 350, "Porto": 340,
    "AS Roma": 330, "Lazio": 280, "Fiorentina": 270, "Galatasaray": 265,
    "Fenerbahce": 240, "PSV": 330, "Feyenoord": 310, "Ajax": 240,
    "Monaco": 360, "Lyon": 270, "Marsilya": 300, "Lille": 260,
    "Athletic Bilbao": 330, "Real Sociedad": 420, "Villarreal": 230,
    "Besiktas": 140, "Trabzonspor": 105, "Basaksehir": 55, "Samsunspor": 35,
    "Goztepe": 32, "Eyupspor": 28, "Rizespor": 27, "Antalyaspor": 26,
    "Konyaspor": 25, "Alanyaspor": 25, "Kasimpasa": 24, "Kayserispor": 22,
    "Gaziantep FK": 21, "Sivasspor": 20, "Hatayspor": 18, "Bodrum FK": 17,
}

TR = str.maketrans("çğıöşüÇĞİÖŞÜ", "cgiosuCGIOSU")
MACLAR, FIKSTUR, TAKIM_HAVUZU, PUAN_DURUMU, BAGLAM_VERISI, KULLANICILAR, OZET_VERISI = [], [], {}, {}, {}, {}, {}
RAPOR_CACHE = {}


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


def json_yukle(yol):
    if not os.path.exists(yol):
        return {}
    try:
        with open(yol, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def json_kaydet(yol, veri):
    with open(yol, "w", encoding="utf-8") as f:
        json.dump(veri, f, ensure_ascii=False, indent=2)


def kaydet(m_list, f_list, t_map, p_map):
    with open(CACHE, "w", encoding="utf-8") as f:
        json.dump(
            {
                "m": [{k: v for k, v in x.items() if k != "dt"} for x in m_list],
                "f": f_list,
                "t": t_map,
                "p": p_map,
            },
            f,
            ensure_ascii=False,
        )


def yukle():
    if not os.path.exists(CACHE):
        return [], [], {}, {}
    try:
        with open(CACHE, "r", encoding="utf-8") as f:
            d = json.load(f)
        ml, fl, tm, pm = d.get("m", []), d.get("f", []), d.get("t", {}), d.get("p", {})
        if not ml:
            return [], [], {}, {}
        for x in ml:
            x["dt"] = tarih_oku(x["ts"])
        ml.sort(key=lambda x: x["dt"])
        return ml, fl, tm, pm
    except Exception:
        return [], [], {}, {}


def puan_durumu_isle(s, slug, lig_ad):
    sonuc = {}
    if lig_ad in AVRUPA_KUPLARI:
        return sonuc
    try:
        url = f"https://site.api.espn.com/apis/v2/sports/soccer/{slug}/standings"
        r = s.get(url, timeout=10)
        if r.status_code != 200:
            return sonuc
        data = r.json()
        entries = []
        if "children" in data and data["children"]:
            for ch in data["children"]:
                entries.extend(ch.get("standings", {}).get("entries", []))
        elif "standings" in data:
            entries = data["standings"].get("entries", [])
        toplam = len(entries)
        if toplam < 4:
            return sonuc
        for idx, ent in enumerate(entries, 1):
            tm = ent.get("team", {})
            ad = ad_duz(tm.get("shortDisplayName") or tm.get("displayName", ""))
            if not ad:
                continue
            sira, oynanan = idx, 0
            for st in ent.get("stats", []):
                if st.get("name") == "rank" and st.get("value"):
                    sira = int(st["value"])
                elif st.get("name") == "gamesPlayed" and st.get("value"):
                    oynanan = int(st["value"])
            oran = sira / toplam
            if oynanan < 6:
                mot, etiket = 1.0, "Sezon Başı"
            elif oran <= 0.25:
                mot, etiket = 1.06, "Zirve / Avrupa Yarışı"
            elif oran >= 0.80:
                mot, etiket = 1.07, "Küme Düşme Hattı"
            elif 0.42 <= oran <= 0.72 and oynanan >= 20:
                mot, etiket = 0.96, "Orta Sıra (Düşük Baskı)"
            else:
                mot, etiket = 1.0, "Standart Hedef"
            sonuc[ad] = {"sira": sira, "toplam": toplam, "motivasyon": mot, "etiket": etiket}
    except Exception:
        pass
    return sonuc


def lig_verisi_cek(info):
    lig_ad = info["ad"]
    slug = info["espn"]
    base = f"https://site.api.espn.com/apis/site/v2/sports/soccer/{slug}"
    bugun = simdi_tr().date()
    gecmis, gelecek, takim_set = {}, {}, set()

    def parse_events(events):
        for ev in events:
            ev_id = str(ev.get("id", ""))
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
                        "id": ev_id, "slug": slug,
                        "lig": lig_ad, "dt": tarih_oku(ts), "ts": ts,
                        "ev": ev_ad, "dep": dep_ad, "eg": float(sh), "dg": float(sa),
                    }
            else:
                gun = (dt_tr.date() - bugun).days
                if 0 <= gun <= 14:
                    mac_uid = ev_id if ev_id else f"{dt_tr.strftime('%m%d%H%M')}_{len(gelecek)}"
                    gelecek[(lig_ad, ev_ad, dep_ad)] = {
                        "id": mac_uid, "lig": lig_ad, "ev": ev_ad, "dep": dep_ad,
                        "et": dt_tr.strftime("%d.%m %H:%M"), "sr": dt_tr.strftime("%Y-%m-%d %H:%M"),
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

        sorgular = [(f_dates[0], f_dates[-1])] if f_dates else [(bugun, bugun + timedelta(days=7))]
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

        puan_map = puan_durumu_isle(s, slug, lig_ad)

    return lig_ad, gecmis, gelecek, sorted(takim_set), puan_map


def veri_cek():
    tum_maclar, tum_fikstur, yeni_havuz, yeni_puan = {}, {}, {}, {}
    with ThreadPoolExecutor(max_workers=6) as ex:
        sonuclar = list(ex.map(lig_verisi_cek, LIGLER.values()))
    for lig_ad, gecmis, gelecek, t_list, p_map in sonuclar:
        tum_maclar.update(gecmis)
        tum_fikstur.update(gelecek)
        yeni_havuz[lig_ad] = t_list
        yeni_puan[lig_ad] = p_map
    ml = sorted(tum_maclar.values(), key=lambda x: x["dt"])
    fl = sorted(tum_fikstur.values(), key=lambda x: x["sr"])[:120]
    kaydet(ml, fl, yeni_havuz, yeni_puan)
    return ml, fl, yeni_havuz, yeni_puan


def takimlar(lig):
    s = set(TAKIM_HAVUZU.get(lig, []))
    for m in MACLAR:
        if m["lig"] == lig:
            s.update((m["ev"], m["dep"]))
    for f in FIKSTUR:
        if f["lig"] == lig:
            s.update((f["ev"], f["dep"]))
    return sorted(s)


def takim_eslestir(ham_ad):
    aranan = norm(ham_ad)
    tum_t = {}
    for info in LIGLER.values():
        for t in takimlar(info["ad"]):
            tum_t[norm(t)] = t
    for t in VARSAYILAN_KADRO_DEGERI:
        tum_t.setdefault(norm(t), t)
    if aranan in tum_t:
        return tum_t[aranan]
    eslesme = difflib.get_close_matches(aranan, tum_t.keys(), 1, 0.55)
    return tum_t[eslesme[0]] if eslesme else None
def tek_ozet_cek(mac_bilgi):
    mid = mac_bilgi.get("id")
    slug = mac_bilgi.get("slug")
    if not mid or not slug:
        return mid, None
    try:
        url = f"https://site.api.espn.com/apis/site/v2/sports/soccer/{slug}/summary?event={mid}"
        r = requests.get(url, headers=HDR, timeout=6)
        if r.status_code != 200:
            return mid, {}
        data = r.json()
        takim_stats = {}
        for tb in data.get("boxscore", {}).get("teams", []):
            tm = tb.get("team", {})
            ad = ad_duz(tm.get("shortDisplayName") or tm.get("displayName", ""))
            st_map = {}
            for st in tb.get("statistics", []):
                try:
                    st_map[st.get("name", "")] = float(str(st.get("displayValue", "0")).replace("%", ""))
                except ValueError:
                    pass
            if ad:
                takim_stats[ad] = st_map
        return mid, takim_stats
    except Exception:
        return mid, {}


def hat_etiketi(puan):
    if puan >= 72:
        return "🔥 Çok İyi"
    if puan >= 55:
        return "✅ İyi"
    if puan >= 41:
        return "⚖️ Orta"
    return "⚠️ Zayıf"


def son5_hat_analizi(tk):
    son5 = [x for x in MACLAR if x["ev"] == tk or x["dep"] == tk][-5:]
    if not son5:
        return {
            "form": "-", "def_puan": 52.0, "orta_puan": 52.0, "for_puan": 52.0,
            "def_txt": "⚖️ Veri Yok", "orta_txt": "⚖️ Veri Yok", "for_txt": "⚖️ Veri Yok",
        }

    eksik_ozetler = [m for m in son5 if m.get("id") and m["id"] not in OZET_VERISI]
    if eksik_ozetler:
        with ThreadPoolExecutor(max_workers=5) as ex:
            for mid, veri in ex.map(tek_ozet_cek, eksik_ozetler):
                if mid and veri is not None:
                    OZET_VERISI[mid] = veri
        if len(OZET_VERISI) > 600:
            for eski_k in list(OZET_VERISI.keys())[:-500]:
                OZET_VERISI.pop(eski_k, None)
        json_kaydet(OZET_DOSYA, OZET_VERISI)

    form_list = []
    atilan_top = yenilen_top = clean_sheet = 0.0
    top_list, sut_list, isabet_list, rakip_isabet_list, korner_list = [], [], [], [], []

    for m in son5:
        evde = m["ev"] == tk
        rakip_ad = m["dep"] if evde else m["ev"]
        tg, rg = (m["eg"], m["dg"]) if evde else (m["dg"], m["eg"])
        atilan_top += tg
        yenilen_top += rg
        if rg == 0:
            clean_sheet += 1
        form_list.append("G" if tg > rg else ("B" if tg == rg else "M"))

        ozet = OZET_VERISI.get(m.get("id", ""), {})
        biz_st = ozet.get(tk, {})
        rak_st = ozet.get(rakip_ad, {})
        if biz_st:
            if "possessionPct" in biz_st:
                top_list.append(biz_st["possessionPct"])
            if "totalShots" in biz_st:
                sut_list.append(biz_st["totalShots"])
            if "shotsOnTarget" in biz_st:
                isabet_list.append(biz_st["shotsOnTarget"])
            if "wonCorners" in biz_st:
                korner_list.append(biz_st["wonCorners"])
        if rak_st and "shotsOnTarget" in rak_st:
            rakip_isabet_list.append(rak_st["shotsOnTarget"])

    n = len(son5)
    atilan_ort = atilan_top / n
    yenilen_ort = yenilen_top / n
    top_ort = (sum(top_list) / len(top_list)) if top_list else 50.0
    sut_ort = (sum(sut_list) / len(sut_list)) if sut_list else (atilan_ort * 7.2 + 3.5)
    isabet_ort = (sum(isabet_list) / len(isabet_list)) if isabet_list else (atilan_ort * 2.6 + 1.2)
    rakip_isabet_ort = (sum(rakip_isabet_list) / len(rakip_isabet_list)) if rakip_isabet_list else (yenilen_ort * 2.6 + 1.2)
    korner_ort = (sum(korner_list) / len(korner_list)) if korner_list else (sut_ort * 0.42)

    def_puan = max(15.0, min(98.0, 96.0 - (yenilen_ort * 25.0) - (max(0.0, rakip_isabet_ort - 2.5) * 4.2) + (clean_sheet * 3.5)))
    orta_puan = max(15.0, min(98.0, (top_ort * 0.72) + (sut_ort * 1.65) + (korner_ort * 1.35)))
    donusum = (atilan_ort / max(sut_ort, 1.0)) * 100.0
    for_puan = max(15.0, min(98.0, 30.0 + (atilan_ort * 22.0) + min(18.0, donusum * 0.85)))

    def_not = f"{yenilen_ort:.1f} gol | {rakip_isabet_ort:.1f} rakip iş." if rakip_isabet_list else f"{yenilen_ort:.1f} gol/maç"
    orta_not = f"%{top_ort:.0f} top | {sut_ort:.1f} şut" if top_list else f"{sut_ort:.1f} şut/maç"
    for_not = f"{atilan_ort:.1f} gol | {isabet_ort:.1f} isabet" if isabet_list else f"{atilan_ort:.1f} gol/maç"

    return {
        "form": "-".join(form_list),
        "def_puan": round(def_puan, 1),
        "orta_puan": round(orta_puan, 1),
        "for_puan": round(for_puan, 1),
        "def_txt": f"{hat_etiketi(def_puan)} <i>({def_not})</i>",
        "orta_txt": f"{hat_etiketi(orta_puan)} <i>({orta_not})</i>",
        "for_txt": f"{hat_etiketi(for_puan)} <i>({for_not})</i>",
    }


def baglam_carpanlari_uygula(lig, ev_ad, dep_ad, exg, dxg, bugun_dt, ev_hat, dep_hat):
    ev_b = BAGLAM_VERISI.get(ev_ad, {})
    dep_b = BAGLAM_VERISI.get(dep_ad, {})

    ev_val = ev_b.get("deger") or VARSAYILAN_KADRO_DEGERI.get(ev_ad, 140)
    dep_val = dep_b.get("deger") or VARSAYILAN_KADRO_DEGERI.get(dep_ad, 140)
    deger_farki = math.log((ev_val + 30) / (dep_val + 30))
    deger_carpan = max(-0.18, min(0.18, deger_farki * 0.12))
    exg *= (1.0 + deger_carpan)
    dxg *= (1.0 - deger_carpan)

    ev_hucum = float(ev_b.get("hucum", 0.0))
    ev_savunma = float(ev_b.get("savunma", 0.0))
    dep_hucum = float(dep_b.get("hucum", 0.0))
    dep_savunma = float(dep_b.get("savunma", 0.0))

    exg *= max(0.50, 1.0 + ev_hucum + dep_savunma)
    dxg *= max(0.50, 1.0 + dep_hucum + ev_savunma)

    ev_puan = PUAN_DURUMU.get(lig, {}).get(ev_ad, {})
    dep_puan = PUAN_DURUMU.get(lig, {}).get(dep_ad, {})

    ev_mot = float(ev_b.get("motivasyon") or ev_puan.get("motivasyon", 1.0))
    dep_mot = float(dep_b.get("motivasyon") or dep_puan.get("motivasyon", 1.0))
    exg *= ev_mot
    dxg *= dep_mot

    ev_yeni_hoca = False
    dep_yeni_hoca = False
    if ev_b.get("hoca_tarih"):
        ht = tarih_oku(ev_b["hoca_tarih"])
        if ht != datetime.min and 0 <= (bugun_dt - ht).days <= 21:
            exg *= 1.05
            ev_yeni_hoca = True
    if dep_b.get("hoca_tarih"):
        ht = tarih_oku(dep_b["hoca_tarih"])
        if ht != datetime.min and 0 <= (bugun_dt - ht).days <= 21:
            dxg *= 1.05
            dep_yeni_hoca = True

    ev_hat_etki = ((ev_hat["for_puan"] - 55.0) * 0.0018) + ((55.0 - dep_hat["def_puan"]) * 0.0018) + ((ev_hat["orta_puan"] - dep_hat["orta_puan"]) * 0.0008)
    dep_hat_etki = ((dep_hat["for_puan"] - 55.0) * 0.0018) + ((55.0 - ev_hat["def_puan"]) * 0.0018) + ((dep_hat["orta_puan"] - ev_hat["orta_puan"]) * 0.0008)
    exg *= (1.0 + max(-0.12, min(0.12, ev_hat_etki)))
    dxg *= (1.0 + max(-0.12, min(0.12, dep_hat_etki)))

    detay = {
        "ev_val": ev_val, "dep_val": dep_val, "deger_carpan": deger_carpan,
        "ev_hucum": ev_hucum, "ev_savunma": ev_savunma,
        "dep_hucum": dep_hucum, "dep_savunma": dep_savunma,
        "ev_sira": ev_puan.get("sira"), "dep_sira": dep_puan.get("sira"),
        "ev_etiket": ev_puan.get("etiket"), "dep_etiket": dep_puan.get("etiket"),
        "ev_yeni_hoca": ev_yeni_hoca, "dep_yeni_hoca": dep_yeni_hoca,
    }
    return min(4.5, max(0.2, exg)), min(4.5, max(0.2, dxg)), detay


def en_yuksek_secenekler(ev_ad, dep_ad, sk, ew, dr, dw, kg, u15, u25, u35):
    ev_05 = sum(p for (i, j), p in sk.items() if i >= 1)
    dep_05 = sum(p for (i, j), p in sk.items() if j >= 1)
    ev_15 = sum(p for (i, j), p in sk.items() if i >= 2)
    dep_15 = sum(p for (i, j), p in sk.items() if j >= 2)

    adaylar = [
        ("Taraf", f"MS 1 ({ev_ad} Kazanır)", ew),
        ("Taraf", "MS X (Beraberlik)", dr),
        ("Taraf", f"MS 2 ({dep_ad} Kazanır)", dw),
        ("Çifte Şans", f"1X ({ev_ad} Yenilmez)", ew + dr),
        ("Çifte Şans", f"X2 ({dep_ad} Yenilmez)", dw + dr),
        ("Gol", "1.5 Üst", u15),
        ("Gol", "2.5 Üst", u25),
        ("Gol", "2.5 Alt", 1.0 - u25),
        ("Gol", "3.5 Alt", 1.0 - u35),
        ("KG", "KG Var (Karşılıklı Gol)", kg),
        ("KG", "KG Yok", 1.0 - kg),
        ("Takım Gol", f"{ev_ad} 0.5 Üst", ev_05),
        ("Takım Gol", f"{dep_ad} 0.5 Üst", dep_05),
        ("Takım Gol", f"{ev_ad} 1.5 Üst", ev_15),
        ("Takım Gol", f"{dep_ad} 1.5 Üst", dep_15),
    ]

    filtreli = [x for x in adaylar if 0.54 <= x[2] <= 0.91]
    if len(filtreli) < 4:
        filtreli = [x for x in adaylar if x[2] <= 0.94]
    filtreli.sort(key=lambda x: x[2], reverse=True)

    secilenler, kullanilan_grup = [], set()
    for grp, etiket, oran in filtreli:
        if grp not in kullanilan_grup:
            secilenler.append((etiket, oran))
            kullanilan_grup.add(grp)
        if len(secilenler) == 4:
            break
    if len(secilenler) < 4:
        for _, etiket, oran in filtreli:
            if (etiket, oran) not in secilenler:
                secilenler.append((etiket, oran))
            if len(secilenler) == 4:
                break
    return secilenler


def tahmini_sonuc_ve_skor(ev_ad, dep_ad, sk, ew, dr, dw, exg, dxg):
    if ew >= dw + 0.08 and ew >= dr:
        sonuc_kod = f"MS 1 <i>({ev_ad} Galibiyeti)</i>"
        uygun_skorlar = {k: v for k, v in sk.items() if k[0] > k[1]}
    elif dw >= ew + 0.08 and dw >= dr:
        sonuc_kod = f"MS 2 <i>({dep_ad} Galibiyeti)</i>"
        uygun_skorlar = {k: v for k, v in sk.items() if k[1] > k[0]}
    else:
        sonuc_kod = "MS X <i>(Dengeli / Beraberlik)</i>"
        uygun_skorlar = {k: v for k, v in sk.items() if k[0] == k[1]}

    if uygun_skorlar:
        hedef_skor, _ = max(
            uygun_skorlar.items(),
            key=lambda kv: kv[1] * math.exp(-0.18 * (abs(kv[0][0] - exg) + abs(kv[0][1] - dxg))),
        )
    else:
        hedef_skor, _ = max(sk.items(), key=lambda x: x[1])

    sirali = sorted(sk.items(), key=lambda x: x[1], reverse=True)
    diger_skorlar = [k for k, _ in sirali if k != hedef_skor][:2]
    diger_txt = ", ".join(f"{i}-{j}" for i, j in diger_skorlar)
    skor_listesi = ", ".join(f"<b>{i}-{j}</b> (%{p*100:.1f})" for (i, j), p in sirali[:3])
    return sonuc_kod, hedef_skor, diger_txt, skor_listesi


def tutarli_yorum_uret(ev_ad, dep_ad, ew, dr, dw, exg, dxg, kg, u15, u25, hedef_skor, detay, ev_hat, dep_hat):
    satirlar = []
    toplam_xg = exg + dxg

    if ew >= 0.56 and exg > dxg + 0.35:
        satirlar.append(f"• <b>Taraf:</b> {ev_ad}, %{ew*100:.0f} olasılık ve {exg:.2f} xG ile net favori.")
    elif ew > dw + 0.12:
        satirlar.append(f"• <b>Taraf:</b> {ev_ad} (%{ew*100:.0f}) bir adım önde; {dep_ad} ({dxg:.2f} xG) oyunda kalabilir.")
    elif dw >= 0.52 and dxg > exg + 0.30:
        satirlar.append(f"• <b>Taraf:</b> Deplasmanda {dep_ad}, %{dw*100:.0f} ihtimal ve {dxg:.2f} xG ile üstün görünüyor.")
    elif dw > ew + 0.10:
        satirlar.append(f"• <b>Taraf:</b> {dep_ad} deplasmanda da %{dw*100:.0f} ihtimalle daha dirençli.")
    else:
        not_txt = f"Beraberlik (%{dr*100:.0f}) yakın." if dr >= 0.27 else "Küçük detaylar belirleyici olabilir."
        satirlar.append(f"• <b>Taraf:</b> Güçler dengeli ({ev_ad} %{ew*100:.0f} - {dep_ad} %{dw*100:.0f}). {not_txt}")

    hat_notlari = []
    if ev_hat["for_puan"] >= 65 and dep_hat["def_puan"] <= 48:
        hat_notlari.append(f"{ev_ad} forveti {dep_ad} savunmasını zorlayabilir")
    elif dep_hat["for_puan"] >= 65 and ev_hat["def_puan"] <= 48:
        hat_notlari.append(f"{dep_ad} hücumu {ev_ad} defansına karşı avantajlı")
    if ev_hat["orta_puan"] >= dep_hat["orta_puan"] + 14:
        hat_notlari.append(f"orta saha kontrolü {ev_ad} tarafında")
    elif dep_hat["orta_puan"] >= ev_hat["orta_puan"] + 14:
        hat_notlari.append(f"orta saha üstünlüğü {dep_ad} lehine")
    if hat_notlari:
        hat_cumle = ", ".join(hat_notlari)
        satirlar.append(f"• <b>Hatlar:</b> {hat_cumle[0].upper() + hat_cumle[1:]}.")

    baglam_notlari = []
    if abs(detay["deger_carpan"]) >= 0.08:
        ustun = ev_ad if detay["deger_carpan"] > 0 else dep_ad
        baglam_notlari.append(f"{ustun} kadro değeriyle ({detay['ev_val']}M€ vs {detay['dep_val']}M€) öne çıkıyor")
    if detay["ev_hucum"] <= -0.08 or detay["ev_savunma"] >= 0.08:
        baglam_notlari.append(f"{ev_ad} eksikleri xG dengesini etkiliyor")
    if detay["dep_hucum"] <= -0.08 or detay["dep_savunma"] >= 0.08:
        baglam_notlari.append(f"{dep_ad} eksikleri hesaba katıldı")
    if detay["ev_yeni_hoca"] or detay["dep_yeni_hoca"]:
        hoca_tk = ev_ad if detay["ev_yeni_hoca"] else dep_ad
        baglam_notlari.append(f"{hoca_tk} yeni hoca ivmesiyle çıkıyor")
    if baglam_notlari:
        bag_cumle = ", ".join(baglam_notlari)
        satirlar.append(f"• <b>Kadro:</b> {bag_cumle[0].upper() + bag_cumle[1:]}.")

    if u25 >= 0.60 and kg >= 0.58:
        satirlar.append(f"• <b>Tempo:</b> {toplam_xg:.2f} toplam xG ile KG Var (%{kg*100:.0f}) ve 2.5 Üst (%{u25*100:.0f}) güçlü.")
    elif u25 >= 0.58 and kg < 0.50:
        baskin = ev_ad if exg >= dxg else dep_ad
        satirlar.append(f"• <b>Tempo:</b> 2.5 Üst eğilimi yüksek (%{u25*100:.0f}); skor yükü daha çok {baskin} tarafında.")
    elif u25 <= 0.42 and kg <= 0.48:
        satirlar.append(f"• <b>Tempo:</b> {toplam_xg:.2f} toplam xG ile kontrollü ve 2.5 Alt (%{(1-u25)*100:.0f}) eğilimli.")
    else:
        satirlar.append(f"• <b>Tempo:</b> Dengeli gol beklentisi ({toplam_xg:.2f} xG); {hedef_skor[0]}-{hedef_skor[1]} bandı öne çıkıyor.")

    return "\n".join(satirlar)


def analiz_paket(lig, ev_ad, dep_ad):
    avrupa_mi = lig in AVRUPA_KUPLARI
    lm = MACLAR[-800:] if avrupa_mi else [x for x in MACLAR if x["lig"] == lig][-380:]
    bugun_dt = simdi_tr()
    ref = lm[-1]["dt"] if lm else bugun_dt

    tw = te = td = 0.0
    for m in lm:
        w = math.exp(-0.0065 * max(0, (ref - m["dt"]).days))
        tw += w
        te += m["eg"] * w
        td += m["dg"] * w
    le = (te / max(tw, 1e-6)) if tw else 1.45
    ld = (td / max(tw, 1e-6)) if tw else 1.15

    def prof(tk):
        tm = [x for x in MACLAR if (avrupa_mi or x["lig"] == lig) and (x["ev"] == tk or x["dep"] == tk)][-24:]
        if not tm:
            return {"ts": "Güncel", "fm": 1.35, "ea": le, "ey": ld, "da": ld, "dy": le, "bs": 50.0}
        hoca_str = BAGLAM_VERISI.get(tk, {}).get("hoca_tarih")
        hoca_dt = tarih_oku(hoca_str) if hoca_str else datetime.min
        ew = ea = ey = dw = da = dy = gw = fm = 0.0
        for m in tm:
            decay = 0.045 if (hoca_dt != datetime.min and m["dt"] < hoca_dt) else 0.0065
            w = math.exp(-decay * max(0, (ref - m["dt"]).days))
            evde = m["ev"] == tk
            tg, rg = (m["eg"], m["dg"]) if evde else (m["dg"], m["eg"])
            if evde:
                ew += w
                ea += tg * w
                ey += rg * w
            else:
                dw += w
                da += tg * w
                dy += rg * w
            gw += w
            fm += (3.0 if tg > rg else (1.0 if tg == rg else 0.0)) * w
        ea_v, ey_v = (ea + 2 * le) / (ew + 2), (ey + 2 * ld) / (ew + 2)
        da_v, dy_v = (da + 2 * ld) / (dw + 2), (dy + 2 * le) / (dw + 2)
        gp = ((ea_v + da_v) / 2.0) / max(((ea_v + da_v + ey_v + dy_v) / 2.0), 0.1)
        return {"ts": tm[-1]["ts"], "fm": round(fm / gw, 2), "ea": ea_v, "ey": ey_v, "da": da_v, "dy": dy_v, "bs": round(30.0 + gp * 40.0, 1)}

    ev, dep = prof(ev_ad), prof(dep_ad)
    ev_hat, dep_hat = son5_hat_analizi(ev_ad), son5_hat_analizi(dep_ad)
    ham_exg = (ev["ea"] / max(le, 0.1)) * (dep["dy"] / max(le, 0.1)) * le
    ham_dxg = (dep["da"] / max(ld, 0.1)) * (ev["ey"] / max(ld, 0.1)) * ld
    exg, dxg, detay = baglam_carpanlari_uygula(lig, ev_ad, dep_ad, ham_exg, ham_dxg, bugun_dt, ev_hat, dep_hat)

    eg_p = ev["bs"] + 4.0 + (detay["deger_carpan"] * 25.0)
    dg_p = dep["bs"] - (detay["deger_carpan"] * 25.0)
    dng = max(0.10, 0.28 - (abs(eg_p - dg_p) / 150.0))
    ebs = (1.0 - dng) * (eg_p / (eg_p + dg_p))
    dbs = (1.0 - dng) * (dg_p / (eg_p + dg_p))

    rho = max(-0.11, -0.85 / max(exg, dxg, exg * dxg, 0.01))
    sk = {(i, j): max(0.0, pmf(i, exg) * pmf(j, dxg) * tau(i, j, exg, dxg, rho)) for i in range(8) for j in range(8)}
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

    ev_h, dep_h, lig_h = html.escape(ev_ad), html.escape(dep_ad), html.escape(lig)
    sonuc_kod, hedef_skor, diger_txt, skor_listesi = tahmini_sonuc_ve_skor(ev_h, dep_h, sk, ew, dr, dw, exg, dxg)
    en_iyiler = en_yuksek_secenekler(ev_h, dep_h, sk, ew, dr, dw, kg, u15, u25, u35)
    en_iyi_blok = "\n".join(f"• {etiket}: <b>%{oran*100:.0f}</b>" for etiket, oran in en_iyiler)
    yrm = tutarli_yorum_uret(ev_h, dep_h, ew, dr, dw, exg, dxg, kg, u15, u25, hedef_skor, detay, ev_hat, dep_hat)
    bayrak = LIG_BAYRAK.get(lig, "🇪🇺")

    baglam_satirlar = [f"💶 <b>Kadro Değeri:</b> <code>{detay['ev_val']}M€</code> - <code>{detay['dep_val']}M€</code>"]
    if detay["ev_sira"] and detay["dep_sira"]:
        ev_et = html.escape(str(detay["ev_etiket"] or ""))
        dep_et = html.escape(str(detay["dep_etiket"] or ""))
        baglam_satirlar.append(f"📋 <b>Lig Sırası:</b> {ev_h} <code>{detay['ev_sira']}.</code> ({ev_et}) | {dep_h} <code>{detay['dep_sira']}.</code> ({dep_et})")
    if any([detay["ev_hucum"], detay["ev_savunma"], detay["dep_hucum"], detay["dep_savunma"]]):
        baglam_satirlar.append(
            f"🚑 <b>Eksik Etkisi:</b> {ev_h} (H:{detay['ev_hucum']*100:+.0f}% / S:{detay['ev_savunma']*100:+.0f}%) | "
            f"{dep_h} (H:{detay['dep_hucum']*100:+.0f}% / S:{detay['dep_savunma']*100:+.0f}%)"
        )
    if detay["ev_yeni_hoca"] or detay["dep_yeni_hoca"]:
        yeniler = [ad for ad, flg in [(ev_h, detay["ev_yeni_hoca"]), (dep_h, detay["dep_yeni_hoca"])] if flg]
        baglam_satirlar.append(f"👔 <b>Yeni Hoca:</b> {', '.join(yeniler)}")
    baglam_blok = "\n".join(baglam_satirlar)

    ozet = (
        f"{bayrak} <b>{ev_h} vs {dep_h}</b>\n"
        f"<i>{lig_h}</i>\n\n"
        f"🏁 <b>Tahmin:</b> {sonuc_kod}\n"
        f"🎯 <b>Skor:</b> <b>{hedef_skor[0]}-{hedef_skor[1]}</b> <i>(Diğer: {diger_txt})</i>\n\n"
        f"💎 <b>En Güçlü 4 Tercih</b>\n{en_iyi_blok}\n\n"
        f"📊 <b>1-X-2:</b> %{ew*100:.0f} | %{dr*100:.0f} | %{dw*100:.0f}\n"
        f"📈 <b>xG:</b> <code>{exg:.2f} - {dxg:.2f}</code>"
    )

    son5 = (
        f"🧩 <b>Son 5 Maç Formu & Hatlar</b>\n"
        f"<i>{ev_h} vs {dep_h}</i>\n\n"
        f"🏠 <b>{ev_h}</b> (<code>{ev_hat['form']}</code>)\n"
        f"🛡️ Defans: {ev_hat['def_txt']}\n"
        f"⚙️ Orta Saha: {ev_hat['orta_txt']}\n"
        f"⚔️ Forvet: {ev_hat['for_txt']}\n\n"
        f"✈️ <b>{dep_h}</b> (<code>{dep_hat['form']}</code>)\n"
        f"🛡️ Defans: {dep_hat['def_txt']}\n"
        f"⚙️ Orta Saha: {dep_hat['orta_txt']}\n"
        f"⚔️ Forvet: {dep_hat['for_txt']}"
    )

    detay_metin = (
        f"📊 <b>Detaylı İstatistik & Kadro</b>\n"
        f"<i>{ev_h} vs {dep_h}</i>\n\n"
        f"🎯 <b>En Olası 3 Skor:</b> {skor_listesi}\n"
        f"⚽ <b>Gol:</b> 1.5 Üst <b>%{u15*100:.0f}</b> | 2.5 Üst <b>%{u25*100:.0f}</b> | 3.5 Üst <b>%{u35*100:.0f}</b>\n"
        f"🔄 <b>KG:</b> Var <b>%{kg*100:.0f}</b> | Yok <b>%{(1-kg)*100:.0f}</b>\n"
        f"🔥 <b>Baskı:</b> {ev_h} <b>%{ebs*100:.0f}</b> | Denge <b>%{dng*100:.0f}</b> | {dep_h} <b>%{dbs*100:.0f}</b>\n"
        f"📈 <b>Puan Ort.:</b> <code>{ev['fm']:.2f}</code> - <code>{dep['fm']:.2f}</code>\n"
        f"📅 <b>Son Veri:</b> {ev['ts']} | {dep['ts']}\n"
        f"{baglam_blok}"
    )

    yorum_metin = (
        f"🧠 <b>Kısa Maç Yorumu</b>\n"
        f"<i>{ev_h} vs {dep_h}</i>\n\n"
        f"{yrm}"
    )

    return {"ozet": ozet, "son5": son5, "detay": detay_metin, "yorum": yorum_metin}


def rapor_kaydet(paket, geri_cb="MENU"):
    rid = uuid.uuid4().hex[:8]
    RAPOR_CACHE[rid] = {"paket": paket, "geri": geri_cb}
    while len(RAPOR_CACHE) > 200:
        RAPOR_CACHE.pop(next(iter(RAPOR_CACHE)))
    return rid


def rapor_kb(rid, aktif="ozet", geri_cb="MENU"):
    if aktif == "ozet":
        rows = [
            [
                InlineKeyboardButton("🧩 Son 5 Maç", callback_data=f"TAB|{rid}|son5"),
                InlineKeyboardButton("📊 Detaylar", callback_data=f"TAB|{rid}|detay"),
            ],
            [InlineKeyboardButton("🧠 Yorum", callback_data=f"TAB|{rid}|yorum")],
        ]
        alt = []
        if geri_cb != "MENU":
            alt.append(InlineKeyboardButton("⬅️ Maçlar", callback_data=geri_cb))
        alt.append(InlineKeyboardButton("🏠 Ana Menü", callback_data="MENU"))
        rows.append(alt)
        return InlineKeyboardMarkup(rows)

    diger_sekmeler = [
        ("son5", "🧩 Son 5 Maç"),
        ("detay", "📊 Detaylar"),
        ("yorum", "🧠 Yorum"),
    ]
    rows = [
        [InlineKeyboardButton("↩️ Özete Dön", callback_data=f"TAB|{rid}|ozet")],
        [InlineKeyboardButton(etiket, callback_data=f"TAB|{rid}|{kod}") for kod, etiket in diger_sekmeler if kod != aktif],
        [InlineKeyboardButton("🏠 Ana Menü", callback_data="MENU")],
    ]
    return InlineKeyboardMarkup(rows)


def analiz(lig, ev_ad, dep_ad):
    return analiz_paket(lig, ev_ad, dep_ad)["ozet"]
def menu():
    rows = [
        [InlineKeyboardButton(f"📅 Yaklaşan Maçlar ({len(FIKSTUR)})", callback_data="FIK|0")],
        [
            InlineKeyboardButton("⭐ Büyük Ligler", callback_data="KAT|BUYUK"),
            InlineKeyboardButton("🌍 Diğer Ligler", callback_data="KAT|DIGER"),
        ],
        [InlineKeyboardButton("🇪🇺 Avrupa Kupaları", callback_data="KAT|AVRUPA")],
        [InlineKeyboardButton("🔄 Verileri Güncelle", callback_data="GUNCELLE")],
    ]
    return InlineKeyboardMarkup(rows)


def kategori_kb(kat):
    bilgi = LIG_KATEGORILER[kat]
    rows, tmp = [], []
    for kod in bilgi["kodlar"]:
        info = LIGLER[kod]
        tmp.append(InlineKeyboardButton(f"{info['bayrak']} {info['ad']}", callback_data=f"LIG|{kod}"))
        if len(tmp) == 2:
            rows.append(tmp)
            tmp = []
    if tmp:
        rows.append(tmp)
    rows.append([InlineKeyboardButton("🏠 Ana Menü", callback_data="MENU")])
    return InlineKeyboardMarkup(rows)


def fikstur_kb(sayfa=0, lig_kod=None):
    lig_filtre = LIGLER[lig_kod]["ad"] if lig_kod else None
    liste = [m for m in FIKSTUR if not lig_filtre or m["lig"] == lig_filtre]
    boyut = 8
    bas = sayfa * boyut
    parca = liste[bas:bas + boyut]
    rows = [[InlineKeyboardButton(f"{LIG_BAYRAK.get(m['lig'], '⚽')} {m['et']} | {m['ev']} - {m['dep']}", callback_data=f"MAC|{m['id']}")] for m in parca]
    nav = []
    prefix = f"LFIK|{lig_kod}" if lig_kod else "FIK"
    if sayfa > 0:
        nav.append(InlineKeyboardButton("⬅️ Önceki", callback_data=f"{prefix}|{sayfa-1}"))
    if bas + boyut < len(liste):
        nav.append(InlineKeyboardButton("Sonraki ➡️", callback_data=f"{prefix}|{sayfa+1}"))
    if nav:
        rows.append(nav)
    if lig_kod:
        rows.append([InlineKeyboardButton("⬅️ Takımlar", callback_data=f"LIG|{lig_kod}"), InlineKeyboardButton("🏠 Ana Menü", callback_data="MENU")])
    else:
        rows.append([InlineKeyboardButton("🏠 Ana Menü", callback_data="MENU")])
    return InlineKeyboardMarkup(rows)


def takim_kb(kod, adim, ev_idx=-1):
    lig = LIGLER[kod]["ad"]
    t_list = takimlar(lig)
    rows = []
    if adim == "EV":
        lig_mac_sayisi = sum(1 for m in FIKSTUR if m["lig"] == lig)
        if lig_mac_sayisi > 0:
            rows.append([InlineKeyboardButton(f"📅 Yaklaşan Maçlar ({lig_mac_sayisi})", callback_data=f"LFIK|{kod}|0")])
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
    kat = KOD_TO_KAT.get(kod)
    alt = []
    if kat:
        alt.append(InlineKeyboardButton("⬅️ Ligler", callback_data=f"KAT|{kat}"))
    alt.append(InlineKeyboardButton("🏠 Ana Menü", callback_data="MENU"))
    rows.append(alt)
    return InlineKeyboardMarkup(rows)


async def guvenli_duzenle(q, text, **kwargs):
    try:
        await q.edit_message_text(text, **kwargs)
    except BadRequest as e:
        if "Message is not modified" not in str(e):
            raise


async def eksik_kanallar(bot, user_id):
    if user_id == ADMIN_ID:
        return []
    eksikler = []
    for k in ZORUNLU_KANALLAR:
        try:
            uye = await bot.get_chat_member(chat_id=k["id"], user_id=user_id)
            if uye.status in ("left", "kicked"):
                eksikler.append(k)
        except Exception as e:
            print(f"[KANAL KONTROL HATA] {k['id']}: {e}", flush=True)
    return eksikler


def kanal_kb(eksikler):
    rows = [[InlineKeyboardButton(k["ad"], url=k["link"])] for k in eksikler]
    rows.append([InlineKeyboardButton("✅ Katıldım, Kontrol Et", callback_data="KANAL_KONTROL")])
    return InlineKeyboardMarkup(rows)


async def kanal_kilidi(u: Update, c: ContextTypes.DEFAULT_TYPE):
    user = u.effective_user
    if not user or user.is_bot or not ZORUNLU_KANALLAR:
        return
    eksikler = await eksik_kanallar(c.bot, user.id)
    if u.callback_query and u.callback_query.data == "KANAL_KONTROL":
        if not eksikler:
            await u.callback_query.answer("✅ Üyeliğiniz onaylandı!")
            await guvenli_duzenle(
                u.callback_query,
                "🎉 <b>Teşekkürler! Artık botu kullanabilirsin.</b>\nMenüden lig seçebilir veya doğrudan <code>Galatasaray - Liverpool</code> yazabilirsin:",
                parse_mode="HTML",
                reply_markup=menu(),
            )
        else:
            await u.callback_query.answer("❌ Henüz kanala katılmadın!", show_alert=True)
        raise ApplicationHandlerStop
    if eksikler:
        mesaj = "🔒 <b>Botu kullanabilmek için aşağıdaki kanala katılmalısın:</b>\n\nKanala katıldıktan sonra <b>«✅ Katıldım, Kontrol Et»</b> butonuna dokun."
        if u.callback_query:
            await u.callback_query.answer("⚠️ Önce kanala katılmalısın!", show_alert=True)
            await u.callback_query.message.reply_text(mesaj, parse_mode="HTML", reply_markup=kanal_kb(eksikler))
        elif u.message:
            await u.message.reply_text(mesaj, parse_mode="HTML", reply_markup=kanal_kb(eksikler))
        raise ApplicationHandlerStop


async def takim_bul_ve_analiz_et(u: Update, txt: str):
    parcalar = txt.split(" - ", 1) if " - " in txt else txt.split("-", 1)
    if len(parcalar) < 2:
        await u.message.reply_text("Örnek: <code>Galatasaray - Liverpool</code>", parse_mode="HTML", reply_markup=menu())
        return
    eg, dg = [norm(p) for p in parcalar]
    if not eg or not dg:
        await u.message.reply_text("Örnek: <code>Galatasaray - Liverpool</code>", parse_mode="HTML", reply_markup=menu())
        return
    for info in LIGLER.values():
        lig = info["ad"]
        if lig in AVRUPA_KUPLARI:
            continue
        hm = {norm(t): t for t in takimlar(lig)}
        eb = difflib.get_close_matches(eg, hm.keys(), 1, 0.55)
        db = difflib.get_close_matches(dg, hm.keys(), 1, 0.55)
        if eb and db and hm[eb[0]] != hm[db[0]]:
            paket = await asyncio.to_thread(analiz_paket, lig, hm[eb[0]], hm[db[0]])
            rid = rapor_kaydet(paket, "MENU")
            await u.message.reply_text(paket["ozet"], parse_mode="HTML", reply_markup=rapor_kb(rid, "ozet", "MENU"))
            return
    ev_bulunan, dep_bulunan = takim_eslestir(eg), takim_eslestir(dg)
    if ev_bulunan and dep_bulunan and ev_bulunan != dep_bulunan:
        paket = await asyncio.to_thread(analiz_paket, "Avrupa Kupası", ev_bulunan, dep_bulunan)
        rid = rapor_kaydet(paket, "MENU")
        await u.message.reply_text(paket["ozet"], parse_mode="HTML", reply_markup=rapor_kb(rid, "ozet", "MENU"))
        return
    await u.message.reply_text("⚠️ Takımlar bulunamadı. Menüden seçim yapabilirsin:", reply_markup=menu())


async def start_cmd(u: Update, c: ContextTypes.DEFAULT_TYPE):
    mesaj = (
        "👋 <b>Avrupa Maç Analiz Botu</b>\n"
        "Menüden seçim yap ya da direkt <code>Takım1 - Takım2</code> yaz."
    )
    if u.effective_user and u.effective_user.id == ADMIN_ID:
        mesaj += "\n\n🔐 <b>Admin:</b> <code>/ayar</code> • <code>/istatistik</code>"
    await u.message.reply_text(mesaj, parse_mode="HTML", reply_markup=menu())


async def analiz_cmd(u: Update, c: ContextTypes.DEFAULT_TYPE):
    txt = " ".join(c.args)
    if "-" not in txt:
        await u.message.reply_text("Örnek: <code>/analiz Real Madrid - Barcelona</code>", parse_mode="HTML", reply_markup=menu())
        return
    await takim_bul_ve_analiz_et(u, txt)


async def ayar_cmd(u: Update, c: ContextTypes.DEFAULT_TYPE):
    if not u.effective_user or u.effective_user.id != ADMIN_ID:
        return
    if not c.args:
        await u.message.reply_text(
            "⚙️ <b>/ayar Kullanımı:</b>\n"
            "• <code>/ayar Galatasaray eksik=-12,+8 deger=285 hoca=bugun mot=1.08</code>\n"
            "• <code>/ayar Real Madrid eksik=-10</code>\n"
            "• <code>/ayar Fenerbahce hoca=2026-12-14</code>\n"
            "• <code>/ayar liste</code> — Kayıtlı ayarları listeler\n"
            "• <code>/ayar sil Galatasaray</code> veya <code>/ayar sil hepsi</code>",
            parse_mode="HTML",
        )
        return

    ilk = norm(c.args[0])
    if ilk == "liste":
        if not BAGLAM_VERISI:
            await u.message.reply_text("ℹ️ Şu an kayıtlı özel takım ayarı yok.")
            return
        satirlar = ["📋 <b>AKTİF TAKIM BAĞLAM KAYITLARI:</b>"]
        for tk, v in sorted(BAGLAM_VERISI.items()):
            parcalar = []
            if "deger" in v:
                parcalar.append(f"Değer: {v['deger']}M€")
            if v.get("hucum") or v.get("savunma"):
                h_yuzde, s_yuzde = v.get("hucum", 0) * 100, v.get("savunma", 0) * 100
                parcalar.append(f"Eksik(H:{h_yuzde:+.0f}% / S:{s_yuzde:+.0f}%)")
            if v.get("hoca_tarih"):
                parcalar.append(f"Hoca: {v['hoca_tarih']}")
            if v.get("motivasyon"):
                parcalar.append(f"Mot: x{v['motivasyon']}")
            if parcalar:
                satirlar.append(f"• <b>{html.escape(tk)}:</b> {', '.join(parcalar)}")
        await u.message.reply_text("\n".join(satirlar), parse_mode="HTML")
        return

    if ilk in ("sil", "sifirla"):
        if len(c.args) < 2:
            await u.message.reply_text("Kullanım: <code>/ayar sil Galatasaray</code> veya <code>/ayar sil hepsi</code>", parse_mode="HTML")
            return
        hedef = " ".join(c.args[1:]).strip()
        if norm(hedef) == "hepsi":
            BAGLAM_VERISI.clear()
            json_kaydet(BAGLAM_DOSYA, BAGLAM_VERISI)
            await u.message.reply_text("🗑 Tüm özel takım ayarları sıfırlandı.")
            return
        tk = takim_eslestir(hedef)
        if tk and tk in BAGLAM_VERISI:
            del BAGLAM_VERISI[tk]
            json_kaydet(BAGLAM_DOSYA, BAGLAM_VERISI)
            await u.message.reply_text(f"🗑 <b>{html.escape(tk)}</b> için özel ayarlar silindi.", parse_mode="HTML")
        else:
            await u.message.reply_text("ℹ️ Bu takım için kayıtlı özel ayar bulunamadı.")
        return

    takim_parcalari, parametreler = [], []
    for arg in c.args:
        if "=" in arg:
            parametreler.append(arg)
        elif not parametreler:
            takim_parcalari.append(arg)

    if not takim_parcalari or not parametreler:
        await u.message.reply_text("⚠️ Takım adı ve parametre girin. Örn: <code>/ayar Galatasaray eksik=-12,+8</code>", parse_mode="HTML")
        return

    tk = takim_eslestir(" ".join(takim_parcalari))
    if not tk:
        await u.message.reply_text("⚠️ Takım bulunamadı.")
        return

    kayit = BAGLAM_VERISI.setdefault(tk, {})
    hatalar = []
    for p in parametreler:
        k, v = p.split("=", 1)
        k, v_temiz = norm(k), v.strip()
        if k in ("eksik", "sakat", "ceza"):
            if norm(v_temiz) == "sil":
                kayit.pop("hucum", None)
                kayit.pop("savunma", None)
                continue
            bolum = v_temiz.replace("/", ",").split(",")
            try:
                h_val = float(bolum[0].replace("%", ""))
                s_val = float(bolum[1].replace("%", "")) if len(bolum) > 1 and bolum[1] != "" else 0.0
                kayit["hucum"] = round(max(-45.0, min(25.0, h_val)) / 100.0, 3)
                kayit["savunma"] = round(max(-25.0, min(45.0, s_val)) / 100.0, 3)
            except ValueError:
                hatalar.append("eksik")
        elif k in ("hoca", "td"):
            if norm(v_temiz) == "sil":
                kayit.pop("hoca_tarih", None)
                continue
            t_str = simdi_tr().strftime("%Y-%m-%d") if norm(v_temiz) == "bugun" else v_temiz
            if tarih_oku(t_str) == datetime.min:
                hatalar.append("hoca")
            else:
                kayit["hoca_tarih"] = t_str
        elif k in ("deger", "kadro"):
            if norm(v_temiz) == "sil":
                kayit.pop("deger", None)
                continue
            try:
                kayit["deger"] = int(float(v_temiz))
            except ValueError:
                hatalar.append("deger")
        elif k in ("mot", "motivasyon"):
            if norm(v_temiz) == "sil":
                kayit.pop("motivasyon", None)
                continue
            try:
                kayit["motivasyon"] = round(max(0.85, min(1.15, float(v_temiz))), 3)
            except ValueError:
                hatalar.append("mot")
        else:
            hatalar.append(k)

    if not kayit:
        BAGLAM_VERISI.pop(tk, None)
    json_kaydet(BAGLAM_DOSYA, BAGLAM_VERISI)

    ozet = []
    if "deger" in kayit:
        ozet.append(f"💶 Kadro Değeri: <code>{kayit['deger']}M€</code>")
    if kayit.get("hucum") or kayit.get("savunma"):
        h_yuzde, s_yuzde = kayit.get("hucum", 0) * 100, kayit.get("savunma", 0) * 100
        ozet.append(f"🚑 Eksik Etkisi: Hücum <code>{h_yuzde:+.0f}%</code> | Savunma <code>{s_yuzde:+.0f}%</code>")
    if "hoca_tarih" in kayit:
        ozet.append(f"👔 Yeni Hoca Tarihi: <code>{kayit['hoca_tarih']}</code>")
    if "motivasyon" in kayit:
        ozet.append(f"🔥 Motivasyon: <code>x{kayit['motivasyon']:.2f}</code>")

    ozet_metin = "\n".join(ozet) if ozet else "• Tüm özel ayarlar temizlendi."
    mesaj = f"✅ <b>{html.escape(tk)}</b> güncel bağlam ayarları:\n{ozet_metin}"
    if hatalar:
        mesaj += f"\n\n⚠️ Hatalı format: {', '.join(hatalar)}"
    await u.message.reply_text(mesaj, parse_mode="HTML")


async def istatistik_cmd(u: Update, c: ContextTypes.DEFAULT_TYPE):
    if not u.effective_user or u.effective_user.id != ADMIN_ID:
        return
    bugun = simdi_tr().strftime("%Y-%m-%d")
    toplam_kisi = len(KULLANICILAR)
    bugun_aktif = sum(1 for v in KULLANICILAR.values() if v.get("son", "").startswith(bugun))
    toplam_islem = sum(v.get("islem", 0) for v in KULLANICILAR.values())
    son_kisiler = sorted(KULLANICILAR.values(), key=lambda x: x.get("son", ""), reverse=True)[:15]
    satir_list = [f"• {html.escape(k.get('ad', '-'))} (@{html.escape(k.get('k_adi', '-'))}) — {k.get('islem', 0)} işlem ({k.get('son', '-')})" for k in son_kisiler]
    liste = "\n".join(satir_list) or "Henüz kayıt yok."
    await u.message.reply_text(
        f"📊 <b>BOT KULLANIM İSTATİSTİKLERİ</b>\n━━━━━━━━━━━━━━━━━━\n"
        f"👥 <b>Toplam Kullanıcı:</b> <code>{toplam_kisi}</code> kişi\n"
        f"🟢 <b>Bugün Aktif:</b> <code>{bugun_aktif}</code> kişi\n"
        f"⚡ <b>Toplam Etkileşim:</b> <code>{toplam_islem}</code>\n\n"
        f"🕒 <b>Son Aktif Kullanıcılar:</b>\n{liste}",
        parse_mode="HTML",
    )


async def kullanici_izle(u: Update, c: ContextTypes.DEFAULT_TYPE):
    user = u.effective_user
    if not user or user.is_bot:
        return
    uid = str(user.id)
    simdi = simdi_tr().strftime("%Y-%m-%d %H:%M")
    yeni = uid not in KULLANICILAR
    kayit = KULLANICILAR.setdefault(uid, {"ad": user.full_name, "k_adi": user.username or "-", "ilk": simdi, "islem": 0})
    kayit["ad"] = user.full_name
    kayit["k_adi"] = user.username or "-"
    kayit["son"] = simdi
    kayit["islem"] = kayit.get("islem", 0) + 1
    json_kaydet(KULLANICI_DOSYA, KULLANICILAR)
    if yeni:
        print(f"[YENİ KULLANICI] {user.full_name} (@{user.username}) | Toplam: {len(KULLANICILAR)}", flush=True)


async def mesaj_yakala(u: Update, c: ContextTypes.DEFAULT_TYPE):
    if not u.message or not u.message.text:
        return
    txt = u.message.text.strip()
    if "-" in txt:
        await takim_bul_ve_analiz_et(u, txt)
        return
    await u.message.reply_text(
        "👋 <b>Avrupa Maç Analiz Botu</b>\n"
        "Menüden seçim yap ya da direkt <code>Takım1 - Takım2</code> yaz.",
        parse_mode="HTML",
        reply_markup=menu(),
    )


async def btn(u: Update, c: ContextTypes.DEFAULT_TYPE):
    global MACLAR, FIKSTUR, TAKIM_HAVUZU, PUAN_DURUMU
    q = u.callback_query
    await q.answer()
    v = q.data
    if v == "MENU":
        await guvenli_duzenle(
            q,
            "👋 <b>Avrupa Maç Analiz Botu</b>\nMenüden seçim yap ya da direkt <code>Takım1 - Takım2</code> yaz.",
            parse_mode="HTML",
            reply_markup=menu(),
        )
    elif v.startswith("KAT|"):
        kat = v.split("|", 1)[1]
        if kat in LIG_KATEGORILER:
            await guvenli_duzenle(q, f"<b>{LIG_KATEGORILER[kat]['baslik']}</b> — Lig seç:", parse_mode="HTML", reply_markup=kategori_kb(kat))
    elif v.startswith("TAB|"):
        _, rid, sekme = v.split("|", 2)
        veri = RAPOR_CACHE.get(rid)
        if veri and sekme in veri["paket"]:
            await guvenli_duzenle(q, veri["paket"][sekme], parse_mode="HTML", reply_markup=rapor_kb(rid, sekme, veri["geri"]))
        else:
            await guvenli_duzenle(q, "⚠️ Bu analiz eskidi. Menüden maçı tekrar seçebilirsin:", reply_markup=menu())
    elif v.startswith("FIK|"):
        sayfa = int(v.split("|")[1])
        if not FIKSTUR:
            await guvenli_duzenle(q, "📅 Şu an yaklaşan maç görünmüyor. Verileri güncellemeyi deneyebilirsin.", reply_markup=menu())
        else:
            await guvenli_duzenle(q, f"📅 <b>Yaklaşan Maçlar ({len(FIKSTUR)})</b>\nAnaliz için bir maça dokun:", parse_mode="HTML", reply_markup=fikstur_kb(sayfa))
    elif v.startswith("LFIK|"):
        parcalar = v.split("|")
        kod = parcalar[1]
        sayfa = int(parcalar[2]) if len(parcalar) > 2 else 0
        lig = LIGLER[kod]["ad"]
        await guvenli_duzenle(q, f"{LIGLER[kod]['bayrak']} <b>{lig} — Yaklaşan Maçlar</b>", parse_mode="HTML", reply_markup=fikstur_kb(sayfa, kod))
    elif v.startswith("MAC|"):
        mac_id = v.split("|", 1)[1]
        m = next((x for x in FIKSTUR if x.get("id") == mac_id), None)
        if m:
            paket = await asyncio.to_thread(analiz_paket, m["lig"], m["ev"], m["dep"])
            rid = rapor_kaydet(paket, "FIK|0")
            await guvenli_duzenle(q, paket["ozet"], parse_mode="HTML", reply_markup=rapor_kb(rid, "ozet", "FIK|0"))
        else:
            await guvenli_duzenle(q, "⚠️ Bu maç fikstürde güncellendi. Listeden tekrar seçebilirsin:", reply_markup=fikstur_kb(0))
    elif v == "GUNCELLE":
        await guvenli_duzenle(q, "⏳ 17 Avrupa ligi, puan durumları ve takımlar güncelleniyor (5-8 sn)...")
        MACLAR, FIKSTUR, TAKIM_HAVUZU, PUAN_DURUMU = await asyncio.to_thread(veri_cek)
        saat = simdi_tr().strftime("%H:%M:%S")
        toplam_tk = sum(len(takimlar(x["ad"])) for x in LIGLER.values())
        await guvenli_duzenle(q, f"✅ Güncellendi ({saat})!\n• {toplam_tk} Avrupa takımı\n• {len(MACLAR)} oynanmış maç\n• {len(FIKSTUR)} yaklaşan maç", reply_markup=menu())
    elif v.startswith("LIG|"):
        kod = v.split("|")[1]
        lig = LIGLER[kod]["ad"]
        t_list = takimlar(lig)
        await guvenli_duzenle(q, f"{LIGLER[kod]['bayrak']} <b>{lig}</b> ({len(t_list)} takım) — Ev sahibi seç:", parse_mode="HTML", reply_markup=takim_kb(kod, "EV"))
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
            paket = await asyncio.to_thread(analiz_paket, lig, t_list[ev_idx], t_list[dep_idx])
            rid = rapor_kaydet(paket, "MENU")
            await guvenli_duzenle(q, paket["ozet"], parse_mode="HTML", reply_markup=rapor_kb(rid, "ozet", "MENU"))


if __name__ == "__main__":
    threading.Thread(target=web_sunucu_baslat, daemon=True).start()
    if not TOKEN:
        print("HATA: BOT_TOKEN tanimli degil!", flush=True)
        time.sleep(60)
        raise SystemExit(1)
    print("Tum Avrupa ligleri, puan durumlari ve baglam verileri yukleniyor...", flush=True)
    BAGLAM_VERISI = json_yukle(BAGLAM_DOSYA)
    KULLANICILAR = json_yukle(KULLANICI_DOSYA)
    OZET_VERISI = json_yukle(OZET_DOSYA)
    MACLAR, FIKSTUR, TAKIM_HAVUZU, PUAN_DURUMU = yukle()
    if not MACLAR:
        MACLAR, FIKSTUR, TAKIM_HAVUZU, PUAN_DURUMU = veri_cek()
    print(f"Hazir: {len(MACLAR)} gecmis mac, {len(FIKSTUR)} yaklasan mac. Bot aktif!", flush=True)
    app = Application.builder().token(TOKEN).build()
    app.add_handler(TypeHandler(Update, kullanici_izle), group=-2)
    app.add_handler(TypeHandler(Update, kanal_kilidi), group=-1)
    app.add_handler(CommandHandler("start", start_cmd))
    app.add_handler(CommandHandler("analiz", analiz_cmd))
    app.add_handler(CommandHandler("ayar", ayar_cmd))
    app.add_handler(CommandHandler("istatistik", istatistik_cmd))
    app.add_handler(CallbackQueryHandler(btn))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, mesaj_yakala))
    app.run_polling(drop_pending_updates=True)
