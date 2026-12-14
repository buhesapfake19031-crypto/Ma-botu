import os
import json
import math
import time
import html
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

CACHE = "mac_cache_v11.json"
BAGLAM_DOSYA = "baglam_verisi.json"
KULLANICI_DOSYA = "kullanicilar.json"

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
MACLAR, FIKSTUR, TAKIM_HAVUZU, PUAN_DURUMU, BAGLAM_VERISI, KULLANICILAR = [], [], {}, {}, {}, {}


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


def baglam_yukle():
    if not os.path.exists(BAGLAM_DOSYA):
        return {}
    try:
        with open(BAGLAM_DOSYA, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def baglam_kaydet():
    with open(BAGLAM_DOSYA, "w", encoding="utf-8") as f:
        json.dump(BAGLAM_VERISI, f, ensure_ascii=False, indent=2)


def kullanici_yukle():
    if not os.path.exists(KULLANICI_DOSYA):
        return {}
    try:
        with open(KULLANICI_DOSYA, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def kullanici_kaydet():
    with open(KULLANICI_DOSYA, "w", encoding="utf-8") as f:
        json.dump(KULLANICILAR, f, ensure_ascii=False, indent=2)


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
            sira = idx
            oynanan = 0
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

            sonuc[ad] = {
                "sira": sira,
                "toplam": toplam,
                "motivasyon": mot,
                "etiket": etiket,
            }
    except Exception:
        pass
    return sonuc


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
                        "lig": lig_ad, "dt": tarih_oku(ts), "ts": ts,
                        "ev": ev_ad, "dep": dep_ad, "eg": float(sh), "dg": float(sa),
                    }
            else:
                gun = (dt_tr.date() - bugun).days
                if 0 <= gun <= 14:
                    mac_uid = ev_id if ev_id else f"{dt_tr.strftime('%m%d%H%M')}_{len(gelecek)}"
                    gelecek[(lig_ad, ev_ad, dep_ad)] = {
                        "id": mac_uid,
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

        puan_map = puan_durumu_isle(s, slug, lig_ad)

    return lig_ad, gecmis, gelecek, sorted(takim_set), puan_map


def veri_cek():
    tum_maclar = {}
    tum_fikstur = {}
    yeni_havuz = {}
    yeni_puan = {}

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


def baglam_carpanlari_uygula(lig, ev_ad, dep_ad, exg, dxg, bugun_dt):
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

    detay = {
        "ev_val": ev_val, "dep_val": dep_val, "deger_carpan": deger_carpan,
        "ev_hucum": ev_hucum, "ev_savunma": ev_savunma,
        "dep_hucum": dep_hucum, "dep_savunma": dep_savunma,
        "ev_mot": ev_mot, "dep_mot": dep_mot,
        "ev_sira": ev_puan.get("sira"), "dep_sira": dep_puan.get("sira"),
        "ev_etiket": ev_puan.get("etiket"), "dep_etiket": dep_puan.get("etiket"),
        "ev_yeni_hoca": ev_yeni_hoca, "dep_yeni_hoca": dep_yeni_hoca,
    }
    return min(4.5, max(0.2, exg)), min(4.5, max(0.2, dxg)), detay
def tutarli_yorum_uret(ev_ad, dep_ad, ew, dr, dw, exg, dxg, kg, u15, u25, ev_fm, dep_fm, sm, detay):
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

    baglam_notlari = []
    if abs(detay["deger_carpan"]) >= 0.08:
        ustun = ev_ad if detay["deger_carpan"] > 0 else dep_ad
        baglam_notlari.append(f"{ustun} kadro kalitesi ({detay['ev_val']}M€ vs {detay['dep_val']}M€) ile fark yaratıyor")
    if detay["ev_hucum"] <= -0.08 or detay["ev_savunma"] >= 0.08:
        baglam_notlari.append(f"{ev_ad} cephesindeki eksik oyuncular xG dengesini etkiliyor")
    if detay["dep_hucum"] <= -0.08 or detay["dep_savunma"] >= 0.08:
        baglam_notlari.append(f"{dep_ad} kadrosundaki sakat/cezalılar hesaba dahil edildi")
    if detay["ev_yeni_hoca"] or detay["dep_yeni_hoca"]:
        hoca_tk = ev_ad if detay["ev_yeni_hoca"] else dep_ad
        baglam_notlari.append(f"{hoca_tk} yeni teknik direktör ivmesiyle sahaya çıkıyor")
    if baglam_notlari:
        satirlar.append(f"• <b>Kadro & Bağlam:</b> {', '.join(baglam_notlari).capitalize()}.")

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
        return {
            "ts": tm[-1]["ts"], "fm": round(fm / gw, 2),
            "ea": ea_v, "ey": ey_v, "da": da_v, "dy": dy_v,
            "bs": round(30.0 + gp * 40.0, 1),
        }

    ev, dep = prof(ev_ad), prof(dep_ad)
    ham_exg = (ev["ea"] / max(le, 0.1)) * (dep["dy"] / max(le, 0.1)) * le
    ham_dxg = (dep["da"] / max(ld, 0.1)) * (ev["ey"] / max(ld, 0.1)) * ld

    exg, dxg, detay = baglam_carpanlari_uygula(lig, ev_ad, dep_ad, ham_exg, ham_dxg, bugun_dt)

    eg_p = ev["bs"] + 4.0 + (detay["deger_carpan"] * 25.0)
    dg_p = dep["bs"] - (detay["deger_carpan"] * 25.0)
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
    yrm = tutarli_yorum_uret(ev_h, dep_h, ew, dr, dw, exg, dxg, kg, u15, u25, ev["fm"], dep["fm"], sm, detay)
    bayrak = LIG_BAYRAK.get(lig, "🇪🇺")

    baglam_satirlar = [f"💶 <b>Kadro Değeri:</b> {ev_h} <code>{detay['ev_val']}M€</code> | {dep_h} <code>{detay['dep_val']}M€</code>"]
    if detay["ev_sira"] and detay["dep_sira"]:
        baglam_satirlar.append(
            f"📋 <b>Lig Sırası:</b> {ev_h} <code>{detay['ev_sira']}.</code> ({detay['ev_etiket']}) | "
            f"{dep_h} <code>{detay['dep_sira']}.</code> ({detay['dep_etiket']})"
        )
    if any([detay["ev_hucum"], detay["ev_savunma"], detay["dep_hucum"], detay["dep_savunma"]]):
        baglam_satirlar.append(
            f"🚑 <b>Eksik Etkisi:</b> {ev_h} (H:{detay['ev_hucum']*100:+.0f}% / S:{detay['ev_savunma']*100:+.0f}%) | "
            f"{dep_h} (H:{detay['dep_hucum']*100:+.0f}% / S:{detay['dep_savunma']*100:+.0f}%)"
        )
    if detay["ev_yeni_hoca"] or detay["dep_yeni_hoca"]:
        yeniler = [ad for ad, flg in [(ev_h, detay["ev_yeni_hoca"]), (dep_h, detay["dep_yeni_hoca"])] if flg]
        baglam_satirlar.append(f"👔 <b>Yeni Teknik Direktör:</b> {', '.join(yeniler)} (Hafıza güncellendi)")

    baglam_blok = "\n".join(baglam_satirlar)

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
        f"{baglam_blok}\n"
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
    liste = [m for m in FIKSTUR if not lig_filtre or m["lig"] == lig_filtre]
    boyut = 14
    bas = sayfa * boyut
    parca = liste[bas:bas + boyut]
    rows = [
        [InlineKeyboardButton(f"{LIG_BAYRAK.get(m['lig'], '⚽')} {m['et']} | {m['ev']} - {m['dep']}", callback_data=f"MAC|{m['id']}")]
        for m in parca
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
                "🎉 <b>Teşekkürler! Artık botu kullanabilirsin.</b>\n"
                "Menüden lig seçebilir veya doğrudan <code>Galatasaray - Liverpool</code> yazabilirsin:",
                parse_mode="HTML",
                reply_markup=menu(),
            )
        else:
            await u.callback_query.answer("❌ Henüz kanala katılmadın!", show_alert=True)
        raise ApplicationHandlerStop

    if eksikler:
        mesaj = (
            "🔒 <b>Botu kullanabilmek için aşağıdaki kanala katılmalısın:</b>\n\n"
            "Kanala katıldıktan sonra <b>«✅ Katıldım, Kontrol Et»</b> butonuna dokun."
        )
        if u.callback_query:
            await u.callback_query.answer("⚠️ Önce kanala katılmalısın!", show_alert=True)
            await u.callback_query.message.reply_text(mesaj, parse_mode="HTML", reply_markup=kanal_kb(eksikler))
        elif u.message:
            await u.message.reply_text(mesaj, parse_mode="HTML", reply_markup=kanal_kb(eksikler))
        raise ApplicationHandlerStop


async def takim_bul_ve_analiz_et(u: Update, txt: str):
    parcalar = txt.split(" - ", 1) if " - " in txt else txt.split("-", 1)
    eg, dg = [norm(p) for p in parcalar]

    for info in LIGLER.values():
        lig = info["ad"]
        if lig in AVRUPA_KUPLARI:
            continue
        hm = {norm(t): t for t in takimlar(lig)}
        eb = difflib.get_close_matches(eg, hm.keys(), 1, 0.55)
        db = difflib.get_close_matches(dg, hm.keys(), 1, 0.55)
        if eb and db and hm[eb[0]] != hm[db[0]]:
            await u.message.reply_text(analiz(lig, hm[eb[0]], hm[db[0]]), parse_mode="HTML", reply_markup=menu())
            return

    ev_bulunan = takim_eslestir(eg)
    dep_bulunan = takim_eslestir(dg)
    if ev_bulunan and dep_bulunan and ev_bulunan != dep_bulunan:
        await u.message.reply_text(analiz("Avrupa Kupası", ev_bulunan, dep_bulunan), parse_mode="HTML", reply_markup=menu())
        return

    await u.message.reply_text("⚠️ Takımlar bulunamadı. Menüden lig seçebilir veya verileri güncelleyebilirsin:", reply_markup=menu())


async def start_cmd(u: Update, c: ContextTypes.DEFAULT_TYPE):
    mesaj = (
        "👋 <b>Avrupa Maç Analiz Botuna Hoş Geldin!</b>\n"
        "17 Avrupa ligi ve kupasından takımları analiz edebilir, yaklaşan fikstürü inceleyebilir veya "
        "doğrudan <code>Galatasaray - Liverpool</code> yazabilirsin:"
    )
    if u.effective_user and u.effective_user.id == ADMIN_ID:
        mesaj += (
            "\n\n🔐 <b>Yönetici Komutları:</b>\n"
            "• <code>/ayar Galatasaray eksik=-12,+8 deger=285 hoca=bugun mot=1.08</code>\n"
            "• <code>/ayar liste</code> | <code>/ayar sil Takım</code>\n"
            "• <code>/istatistik</code>"
        )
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
                parcalar.append(f"Eksik(H:{v.get('hucum', 0)*100:+.0f}% / S:{v.get('savunma', 0)*100:+.0f}%)")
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
            baglam_kaydet()
            await u.message.reply_text("🗑 Tüm özel takım ayarları sıfırlandı.")
            return
        tk = takim_eslestir(hedef)
        if tk and tk in BAGLAM_VERISI:
            del BAGLAM_VERISI[tk]
            baglam_kaydet()
            await u.message.reply_text(f"🗑 <b>{html.escape(tk)}</b> için özel ayarlar silindi.", parse_mode="HTML")
        else:
            await u.message.reply_text("ℹ️ Bu takım için kayıtlı özel ayar bulunamadı.")
        return

    takim_parcalari = []
    parametreler = []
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
        k = norm(k)
        v_temiz = v.strip()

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
    baglam_kaydet()

    ozet = []
    if "deger" in kayit:
        ozet.append(f"💶 Kadro Değeri: <code>{kayit['deger']}M€</code>")
    if kayit.get("hucum") or kayit.get("savunma"):
        ozet.append(f"🚑 Eksik Etkisi: Hücum <code>{kayit.get('hucum', 0)*100:+.0f}%</code> | Savunma <code>{kayit.get('savunma', 0)*100:+.0f}%</code>")
    if "hoca_tarih" in kayit:
        ozet.append(f"👔 Yeni Hoca Tarihi: <code>{kayit['hoca_tarih']}</code>")
    if "motivasyon" in kayit:
        ozet.append(f"🔥 Motivasyon: <code>x{kayit['motivasyon']:.2f}</code>")

    mesaj = f"✅ <b>{html.escape(tk)}</b> güncel bağlam ayarları:\n" + ("\n".join(ozet) if ozet else "• Tüm özel ayarlar temizlendi.")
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
    liste = "\n".join(
        f"• {html.escape(k['ad'])} (@{html.escape(k['k_adi'])}) — {k['islem']} işlem ({k.get('son', '-')})"
        for k in son_kisiler
    ) or "Henüz kayıt yok."

    await u.message.reply_text(
        f"📊 <b>BOT KULLANIM İSTATİSTİKLERİ</b>\n"
        f"━━━━━━━━━━━━━━━━━━\n"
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
    kayit = KULLANICILAR.setdefault(uid, {
        "ad": user.full_name,
        "k_adi": user.username or "-",
        "ilk": simdi,
        "islem": 0,
    })
    kayit["ad"] = user.full_name
    kayit["k_adi"] = user.username or "-"
    kayit["son"] = simdi
    kayit["islem"] = kayit.get("islem", 0) + 1
    kullanici_kaydet()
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
        "Aşağıdaki menüden lig veya yaklaşan maç seçebilir, ya da doğrudan <code>Takım1 - Takım2</code> yazabilirsin:",
        parse_mode="HTML",
        reply_markup=menu(),
    )


async def btn(u: Update, c: ContextTypes.DEFAULT_TYPE):
    global MACLAR, FIKSTUR, TAKIM_HAVUZU, PUAN_DURUMU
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
        mac_id = v.split("|", 1)[1]
        m = next((x for x in FIKSTUR if x.get("id") == mac_id), None)
        if m:
            kb = InlineKeyboardMarkup([
                [InlineKeyboardButton("⬅️ Yaklaşan Maçlar", callback_data="FIK|0")],
                [InlineKeyboardButton("🏠 Ana Menü", callback_data="MENU")],
            ])
            await guvenli_duzenle(q, analiz(m["lig"], m["ev"], m["dep"]), parse_mode="HTML", reply_markup=kb)
        else:
            await guvenli_duzenle(q, "⚠️ Bu maç fikstürde güncellendi. Güncel listeden tekrar seçebilirsin:", reply_markup=fikstur_kb(0))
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
    print("Tum Avrupa ligleri, puan durumlari ve baglam verileri yukleniyor...", flush=True)
    BAGLAM_VERISI = baglam_yukle()
    KULLANICILAR = kullanici_yukle()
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
