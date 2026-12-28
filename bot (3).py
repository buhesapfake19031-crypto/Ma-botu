#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Süper Lig İddaa Analiz Botu (bot.py)
-------------------------------------
Sadece Türkiye Süper Lig maçlarını analiz eden Telegram botu.

Temel Prensipler:
  1. Sadece Süper Lig (ESPN lig kodu: tur.1).
  2. 4 Temel Kriter ve Başlangıç Ağırlıkları (WEIGHTS sözlüğünden değiştirilebilir):
       - Puan Durumu (Baz Güç Çıpası)      : %35
       - Ev / Deplasman Performansı         : %25
       - Rakip Ağırlıklı Son 5 Maç Formu   : %25
       - Sakatlık ve Cezalılar (Otomatik)   : %15
  3. Rakip Ağırlıklı Form Kuralı:
       Alt seviyedeki bir rakibe karşı alınan galibiyet, üst seviyedeki bir
       rakiple oynanacak maçta kazanma ihtimalini yapay olarak şişirmez.
  4. Market Çıktıları:
       MS (1-X-2), Çifte Şans (1X/12/X2), KG Var/Yok, İY (1-X-2 & İY 0.5 Üst),
       1.5 / 2.5 / 3.5 Alt/Üst.
  5. Manuel sakatlık/cezalı ekleme arayüzü YOKTUR; veri otomatik çekilir.

Ortam Değişkenleri (Render -> Environment):
  - TELEGRAM_BOT_TOKEN  : Telegram BotFather token (bot modu için zorunlu)
  - API_FOOTBALL_KEY    : (Opsiyonel) Otomatik sakatlık/cezalı verisi için API-Football anahtarı
  - REQUIRED_CHANNEL    : (Opsiyonel) Zorunlu kanal kullanıcı adı, örn: @mac_analiz_tr
  - PORT                : (Opsiyonel) Render sağlık kontrol portu (varsayılan: 10000)

Çalıştırma:
  - Demo / algoritma testi (internetsiz, örnek veri):  python bot.py --demo
  - Telegram bot modu (Render / yerel):                python bot.py

Gereksinim (requirements.txt):
  requests>=2.31.0
"""

from __future__ import annotations

import html
import logging
import math
import os
import sys
import threading
import time
import unicodedata
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Any, Dict, List, Optional, Tuple

import requests


# ==============================================================================
# 1. AYARLAR, AĞIRLIKLAR VE ÖZEL ALGORİTMA PARAMETRELERİ
#    (İleride ekleyeceğimiz özel algoritma kurallarını bu bölümden güncelleyeceğiz)
# ==============================================================================

WEIGHTS: Dict[str, float] = {
    "standings": 0.35,      # Puan durumu (temel seviye / güç çıpası)
    "home_away": 0.25,      # İç saha / dış saha ayrımı
    "weighted_form": 0.25,  # Rakip ağırlıklı son 5 maç formu
    "injuries": 0.15,       # Sakatlık ve cezalılar (otomatik)
}

# Son 5 maçın güncellik katsayıları (en yeni maç -> en eski maç)
RECENCY_WEIGHTS: List[float] = [1.00, 0.90, 0.80, 0.70, 0.60]

# Sakat / cezalı oyuncular için mevki bazlı etki katsayıları
# (Doğrudan otomatik veriden okunur; manuel giriş alanı yoktur)
INJURY_ROLE_IMPACT: Dict[str, float] = {
    "goalkeeper": 0.090,  # Kaleci (savunmaya yüksek etki)
    "forward": 0.075,     # Forvet / santrfor (hücuma yüksek etki)
    "attacker": 0.075,
    "midfielder": 0.055,  # Orta saha (hem hücum hem savunma)
    "defender": 0.055,    # Defans (savunma)
    "default": 0.040,     # Pozisyon bilgisi yoksa
}
MAX_TOTAL_INJURY_PENALTY = 0.35  # Bir takımın toplam ceza üst sınırı (%35)
QUESTIONABLE_MULTIPLIER = 0.45   # Şüpheli (kesin yok değil) oyuncu çarpanı

# Rakip ağırlıklı son 5 maç form parametreleri (Kasımpaşa -> Eyüp -> GS kuralı)
SURPRISE_SCALE = 24.0            # İki takım güç farkını beklentiye çeviren ölçek
TIER_RELEVANCE_EXPONENT = 1.9    # Rakibin hedef rakibe oranla önem üssü (yüksek = alt maç şişirmesini güçlü bastırır)
RELEVANCE_MIN_POSITIVE = 0.04    # Çok zayıf rakibe galibiyetin üst düzey maça minimum pozitif katkısı
RELEVANCE_MAX_POSITIVE = 1.25    # Güçlü rakibe galibiyetin tavan katsayısı
GD_BONUS_PER_GOAL = 0.12         # Gol farkı başına ufak ek katkı
GD_BONUS_CAP = 0.36              # Gol farkı ek katkı tavanı

# Gol beklentisi (Poisson) ve İlk Yarı parametreleri
DEFAULT_LEAGUE_HOME_GOALS = 1.50
DEFAULT_LEAGUE_AWAY_GOALS = 1.18
FIRST_HALF_SHARE_DEFAULT = 0.44  # Toplam gollerin ilk yarıya düşen tipik payı
POISSON_MAX_GOALS = 8            # 0..7 gol arası matris
HOME_AWAY_SHRINKAGE_GAMES = 4.0  # Az maç oynandığında ev/deplasman verisini genel ortalamaya yaklaştırma
FORM_LAMBDA_SENSITIVITY = 0.16   # Rakip ağırlıklı formun gol beklentisine maksimum etkisi
COMPOSITE_LAMBDA_SENSITIVITY = 0.24  # 4 kriter bileşik farkının gol beklentisine denge etkisi

# Genel çalışma ayarları
LAST_N_MATCHES = 5
UPCOMING_DAYS = 14
CACHE_TTL_SECONDS = 600          # API önbellek süresi (10 dakika)
REQUEST_TIMEOUT = 15             # HTTP zaman aşımı (saniye)
ESPN_LEAGUE_SLUG = "tur.1"       # Sadece Türkiye Süper Lig
API_FOOTBALL_SUPERLIG_ID = 203   # API-Football Süper Lig ID

ISTANBUL_TZ = timezone(timedelta(hours=3))

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
)
logger = logging.getLogger("superlig_bot")


# ==============================================================================
# 2. YARDIMCI FONKSİYONLAR & VERİ MODELLERİ
# ==============================================================================

def clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def normalize_text(text: str) -> str:
    """Türkçe karakterleri güvenli biçimde sadeleştirir."""
    if not text:
        return ""
    tr_map = str.maketrans({
        "İ": "i", "I": "i", "ı": "i",
        "Ş": "s", "ş": "s",
        "Ğ": "g", "ğ": "g",
        "Ü": "u", "ü": "u",
        "Ö": "o", "ö": "o",
        "Ç": "c", "ç": "c",
    })
    cleaned = text.translate(tr_map).lower()
    cleaned = unicodedata.normalize("NFKD", cleaned)
    cleaned = "".join(ch for ch in cleaned if not unicodedata.combining(ch))
    return " ".join(cleaned.replace("-", " ").replace(".", " ").split())


def safe_float(val: Any, default: float = 0.0) -> float:
    try:
        if val is None or val == "":
            return default
        return float(val)
    except (TypeError, ValueError):
        return default


def safe_int(val: Any, default: int = 0) -> int:
    try:
        if val is None or val == "":
            return default
        return int(round(float(val)))
    except (TypeError, ValueError):
        return default


def current_superlig_season(dt: Optional[datetime] = None) -> int:
    """Süper Lig sezon başlangıç yılını döndürür (örn. Aralık 2026 -> 2026)."""
    now = dt or datetime.now(ISTANBUL_TZ)
    return now.year if now.month >= 7 else now.year - 1


def format_pct(p: float) -> str:
    return f"%{p * 100:.1f}"


def escape_html(text: Any) -> str:
    return html.escape(str(text), quote=False)


def truncate_for_telegram(text: str, limit: int = 3950) -> str:
    if len(text) <= limit:
        return text
    return text[: limit - 25].rstrip() + "\n\n... (mesaj kısaltıldı)"


def poisson_pmf(k: int, lam: float) -> float:
    if lam <= 0:
        return 1.0 if k == 0 else 0.0
    return math.exp(-lam) * (lam ** k) / math.factorial(k)


def get_position_key(position_text: str) -> str:
    norm = normalize_text(position_text)
    if any(k in norm for k in ("goal", "keeper", "gk", "kaleci")):
        return "goalkeeper"
    if any(k in norm for k in ("forward", "striker", "wing", "attack", "forvet", "santrfor", "st", "cf", "lw", "rw")):
        return "forward"
    if any(k in norm for k in ("mid", "orta", "cm", "cdm", "cam", "lm", "rm")):
        return "midfielder"
    if any(k in norm for k in ("def", "back", "cb", "lb", "rb", "defans", "stoper", "bek")):
        return "defender"
    return "default"


@dataclass
class TeamStats:
    team_id: str
    name: str
    rank: int
    played: int
    wins: int
    draws: int
    losses: int
    gf: int
    ga: int
    points: int
    home_played: int = 0
    home_wins: int = 0
    home_draws: int = 0
    home_losses: int = 0
    home_gf: int = 0
    home_ga: int = 0
    away_played: int = 0
    away_wins: int = 0
    away_draws: int = 0
    away_losses: int = 0
    away_gf: int = 0
    away_ga: int = 0
    base_strength: float = 50.0  # 0..100 puan durumu baz güç çıpası

    @property
    def gd(self) -> int:
        return self.gf - self.ga

    @property
    def ppg(self) -> float:
        return self.points / self.played if self.played > 0 else 1.2

    @property
    def gd_per_game(self) -> float:
        return self.gd / self.played if self.played > 0 else 0.0

    @property
    def gf_per_game(self) -> float:
        return self.gf / self.played if self.played > 0 else 1.25

    @property
    def ga_per_game(self) -> float:
        return self.ga / self.played if self.played > 0 else 1.25


@dataclass
class PastMatch:
    date: str                 # ISO veya YYYY-MM-DD
    opponent_id: str
    opponent_name: str
    is_home: bool
    goals_for: int
    goals_against: int
    ht_goals_for: Optional[int] = None
    ht_goals_against: Optional[int] = None

    @property
    def result_code(self) -> str:
        if self.goals_for > self.goals_against:
            return "G"
        if self.goals_for < self.goals_against:
            return "M"
        return "B"

    @property
    def score_str(self) -> str:
        return f"{self.goals_for}-{self.goals_against}"


@dataclass
class InjuryInfo:
    player_name: str
    position: str = ""
    status: str = "Out"      # Out / Suspended / Questionable
    reason: str = ""
    source: str = ""


@dataclass
class InjurySummary:
    players: List[InjuryInfo] = field(default_factory=list)
    total_penalty: float = 0.0     # 0.0 .. MAX_TOTAL_INJURY_PENALTY
    atk_mult: float = 1.0          # Hücum çarpanı (<= 1.0)
    def_mult: float = 1.0          # Savunma zaafiyet çarpanı (>= 1.0)
    score_100: float = 100.0       # 0..100 (100 = tam kadro)
    status_label: str = "Veri yok (nötr)"
    source_name: str = "none"


@dataclass
class Fixture:
    event_id: str
    date_utc: datetime
    home_id: str
    home_name: str
    away_id: str
    away_name: str
    status: str = "pre"

    @property
    def local_time_str(self) -> str:
        return self.date_utc.astimezone(ISTANBUL_TZ).strftime("%d.%m %H:%M")

    @property
    def short_btn_label(self) -> str:
        h = self.home_name.replace("SK", "").replace("FK", "").strip()
        a = self.away_name.replace("SK", "").replace("FK", "").strip()
        if len(h) > 13:
            h = h[:12] + "."
        if len(a) > 13:
            a = a[:12] + "."
        dt = self.date_utc.astimezone(ISTANBUL_TZ).strftime("%d.%m %H:%M")
        return f"{h} - {a} ({dt})"


@dataclass
class FormMatchEval:
    match: PastMatch
    opponent_rank: int
    opponent_strength: float
    target_strength: float
    expected_result: float
    actual_result: float
    surprise: float
    relevance: float
    recency_weight: float
    effective_contribution: float
    note: str


@dataclass
class FormEvaluation:
    evaluations: List[FormMatchEval]
    delta: float          # -1.0 .. +1.0 (hedef rakibe göre ağırlıklı form sapması)
    score_100: float      # 0..100
    raw_wins: int
    raw_draws: int
    raw_losses: int
    ht_share: float       # İlk yarı gol payı


@dataclass
class TeamAnalysisBreakdown:
    team: TeamStats
    standings_score: float
    home_away_score: float
    weighted_form: FormEvaluation
    injuries: InjurySummary
    composite_score: float
    is_home: bool


@dataclass
class MarketProbabilities:
    lambda_home: float
    lambda_away: float
    lambda_ht_home: float
    lambda_ht_away: float
    ms_1: float
    ms_x: float
    ms_2: float
    dc_1x: float
    dc_12: float
    dc_x2: float
    kg_var: float
    kg_yok: float
    ou_15_over: float
    ou_15_under: float
    ou_25_over: float
    ou_25_under: float
    ou_35_over: float
    ou_35_under: float
    ht_1: float
    ht_x: float
    ht_2: float
    ht_05_over: float
    ht_05_under: float
    ht_15_over: float
    ht_15_under: float
    top_scores: List[Tuple[str, float]]


@dataclass
class AnalysisResult:
    home: TeamAnalysisBreakdown
    away: TeamAnalysisBreakdown
    markets: MarketProbabilities
    highlights: List[Tuple[str, float, str]]  # (etiket, olasılık, güven notu)
    overall_confidence: str
    warnings: List[str]
    league_avg_home: float
    league_avg_away: float


# ==============================================================================
# 3. ÖZEL ALGORİTMA VE POISSON ANALİZ MOTORU
# ==============================================================================

class SuperLigAnalyzer:
    """
    Süper Lig'e özel analiz motoru.
    Ağırlıklar: Puan Durumu (%35), Ev/Deplasman (%25),
                Rakip Ağırlıklı Son 5 Maç (%25), Sakatlık/Cezalı (%15).
    """

    def __init__(self, weights: Optional[Dict[str, float]] = None):
        raw_w = weights or WEIGHTS
        total = sum(raw_w.values()) or 1.0
        self.weights = {k: v / total for k, v in raw_w.items()}

    def compute_base_strengths(self, standings: List[TeamStats]) -> Dict[str, TeamStats]:
        """Puan durumundan her takım için 15..95 arası baz güç puanı üretir."""
        if not standings:
            return {}

        def raw_power(t: TeamStats) -> float:
            win_rate = t.wins / t.played if t.played > 0 else 0.33
            # PPG ağırlıklı + averaj/maç + galibiyet oranı + hücum/savunma dengesi
            atk_def = (t.gf_per_game - t.ga_per_game)
            return (
                0.55 * (t.ppg / 3.0)
                + 0.25 * clamp((t.gd_per_game + 2.5) / 5.0, 0.0, 1.0)
                + 0.10 * win_rate
                + 0.10 * clamp((atk_def + 2.5) / 5.0, 0.0, 1.0)
            )

        raw_scores = [raw_power(t) for t in standings]
        min_raw = min(raw_scores)
        max_raw = max(raw_scores)
        span = max_raw - min_raw

        result: Dict[str, TeamStats] = {}
        for t, r in zip(standings, raw_scores):
            if span < 1e-6:
                t.base_strength = 55.0
            else:
                norm = (r - min_raw) / span
                t.base_strength = round(18.0 + norm * 76.0, 2)
            result[t.team_id] = t
        return result

    def _league_goal_averages(self, standings_map: Dict[str, TeamStats]) -> Tuple[float, float, float]:
        teams = list(standings_map.values())
        if not teams:
            return DEFAULT_LEAGUE_HOME_GOALS, DEFAULT_LEAGUE_AWAY_GOALS, (DEFAULT_LEAGUE_HOME_GOALS + DEFAULT_LEAGUE_AWAY_GOALS) / 2.0

        total_h_played = sum(t.home_played for t in teams)
        total_h_gf = sum(t.home_gf for t in teams)
        total_a_played = sum(t.away_played for t in teams)
        total_a_gf = sum(t.away_gf for t in teams)

        if total_h_played >= 10 and total_a_played >= 10:
            avg_h = clamp(total_h_gf / total_h_played, 0.85, 2.30)
            avg_a = clamp(total_a_gf / total_a_played, 0.65, 2.00)
        else:
            total_p = sum(t.played for t in teams)
            total_gf = sum(t.gf for t in teams)
            overall = clamp((total_gf / total_p) if total_p > 0 else 1.34, 0.80, 2.10)
            avg_h = overall * 1.12
            avg_a = overall * 0.88

        return avg_h, avg_a, (avg_h + avg_a) / 2.0

    def compute_home_away_score(self, team: TeamStats, is_home: bool, standings_map: Dict[str, TeamStats]) -> float:
        """
        Ev sahibi için iç saha, deplasman ekibi için dış saha performans puanı (0..100).
        Maç sayısı azsa genel ortalamaya (baz güce) doğru yumuşatılır.
        """
        if is_home:
            sp_p, sp_w, sp_d, sp_gf, sp_ga = team.home_played, team.home_wins, team.home_draws, team.home_gf, team.home_ga
            league_ppg_ref = 1.62
        else:
            sp_p, sp_w, sp_d, sp_gf, sp_ga = team.away_played, team.away_wins, team.away_draws, team.away_gf, team.away_ga
            league_ppg_ref = 1.12

        if sp_p <= 0:
            return team.base_strength

        sp_pts = sp_w * 3 + sp_d
        sp_ppg = sp_pts / sp_p
        sp_gd_pg = (sp_gf - sp_ga) / sp_p

        # Lig ortalamasına göre göreceli iç/dış saha gücü (15..95 ölçeği)
        rel_ppg = clamp(sp_ppg / 3.0, 0.0, 1.0)
        rel_gd = clamp((sp_gd_pg + 2.5) / 5.0, 0.0, 1.0)
        rel_vs_ref = clamp((sp_ppg - league_ppg_ref + 1.5) / 3.0, 0.0, 1.0)
        split_score = 18.0 + (0.45 * rel_ppg + 0.30 * rel_gd + 0.25 * rel_vs_ref) * 76.0

        # Küçük örneklem yumuşatması (Bayesian shrinkage)
        w = sp_p / (sp_p + HOME_AWAY_SHRINKAGE_GAMES)
        blended = w * split_score + (1.0 - w) * team.base_strength
        return round(clamp(blended, 10.0, 96.0), 2)

    def _estimate_ht_share(self, matches: List[PastMatch]) -> float:
        """Takımın geçmiş maçlarından ilk yarı gol payını tahmin eder."""
        total_ht = 0
        total_ft = 0
        for m in matches:
            if m.ht_goals_for is not None and m.ht_goals_against is not None:
                total_ht += m.ht_goals_for + m.ht_goals_against
                total_ft += m.goals_for + m.goals_against
        if total_ft >= 6:
            observed = clamp(total_ht / total_ft, 0.28, 0.62)
            # Küçük veri için genel Süper Lig ortalamasına (0.44) doğru yumuşat
            w = min(total_ft / 24.0, 0.65)
            return w * observed + (1.0 - w) * FIRST_HALF_SHARE_DEFAULT
        return FIRST_HALF_SHARE_DEFAULT

    def evaluate_last_5(
        self,
        team: TeamStats,
        matches: List[PastMatch],
        standings_map: Dict[str, TeamStats],
        target_opponent: TeamStats,
    ) -> FormEvaluation:
        """
        Son 5 maçı 'kime karşı oynadı?' ve 'sıradaki hedef rakibin gücü ne?'
        sorularına göre ağırlıklandırır.

        Örnek (Kasımpaşa -> Eyüpspor -> Galatasaray):
          Kasımpaşa kendi altındaki Eyüpspor'u yendiğinde bu beklenen bir
          sonuçtur ve hedef rakip (Galatasaray) çok daha güçlü olduğu için
          relevance katsayısı çok küçük kalır; yani GS maçındaki şansı şişmez.
        """
        recent = matches[:LAST_N_MATCHES]
        if not recent:
            return FormEvaluation(
                evaluations=[],
                delta=0.0,
                score_100=50.0,
                raw_wins=0,
                raw_draws=0,
                raw_losses=0,
                ht_share=FIRST_HALF_SHARE_DEFAULT,
            )

        target_s = target_opponent.base_strength
        own_s = team.base_strength

        evals: List[FormMatchEval] = []
        weighted_sum = 0.0
        weight_total = 0.0
        raw_w = raw_d = raw_l = 0

        valid_recent = [m for m in recent if str(m.opponent_id) != str(team.team_id)]
        for idx, m in enumerate(valid_recent):
            if m.goals_for > m.goals_against:
                raw_w += 1
                base_actual = 1.0
            elif m.goals_for < m.goals_against:
                raw_l += 1
                base_actual = -1.0
            else:
                raw_d += 1
                base_actual = 0.0

            gd_bonus = clamp((m.goals_for - m.goals_against) * GD_BONUS_PER_GOAL, -GD_BONUS_CAP, GD_BONUS_CAP)
            actual = clamp(base_actual + gd_bonus, -1.36, 1.36)

            opp_stats = standings_map.get(m.opponent_id)
            if opp_stats is not None:
                opp_s = opp_stats.base_strength
                opp_rank = opp_stats.rank
            else:
                opp_s = 45.0
                opp_rank = 0

            # Beklenen sonuç (ev sahibi +4 güç avantajı ile)
            venue_adj = 4.0 if m.is_home else -4.0
            expected = math.tanh(((own_s + venue_adj) - opp_s) / SURPRISE_SCALE)
            surprise = actual - expected

            ratio_vs_target = opp_s / max(target_s, 15.0)
            if surprise >= 0:
                # Pozitif sürpriz: rakip hedefe ne kadar yakınsa/güçlüyse o kadar değer görür.
                relevance = clamp(ratio_vs_target ** TIER_RELEVANCE_EXPONENT, RELEVANCE_MIN_POSITIVE, RELEVANCE_MAX_POSITIVE)
                if opp_s < target_s - 25.0:
                    note = "Düşük etki (hedef rakip çok daha güçlü)"
                elif opp_s < own_s - 12.0:
                    note = "Sınırlı etki (beklenen galibiyet)"
                elif opp_s >= own_s + 10.0:
                    note = "Yüksek etki (güçlü rakipten puan)"
                else:
                    note = "Dengeli etki (denk rakip)"
            else:
                # Negatif sürpriz: zayıf rakibe puan kaybı her zaman ciddi uyarıdır.
                if opp_s <= own_s - 10.0:
                    relevance = clamp(1.10 - 0.15 * (opp_s / 100.0), 0.90, 1.15)
                    note = "Uyarı (alt seviye rakibe puan kaybı)"
                else:
                    relevance = clamp(0.70 + 0.30 * min(ratio_vs_target, 1.2), 0.65, 1.05)
                    note = "Normal puan kaybı (güçlü/denk rakip)"

            rec_w = RECENCY_WEIGHTS[idx] if idx < len(RECENCY_WEIGHTS) else RECENCY_WEIGHTS[-1]
            eff = surprise * relevance

            weighted_sum += eff * rec_w
            weight_total += rec_w

            evals.append(
                FormMatchEval(
                    match=m,
                    opponent_rank=opp_rank,
                    opponent_strength=round(opp_s, 1),
                    target_strength=round(target_s, 1),
                    expected_result=round(expected, 2),
                    actual_result=round(actual, 2),
                    surprise=round(surprise, 2),
                    relevance=round(relevance, 2),
                    recency_weight=rec_w,
                    effective_contribution=round(eff, 3),
                    note=note,
                )
            )

        raw_delta = (weighted_sum / weight_total) if weight_total > 0 else 0.0
        # tanh ile yumuşak sınır (-1..+1): tek bir uç maç algoritmayı bozmasın
        delta = math.tanh(raw_delta * 0.72)
        score_100 = clamp(50.0 + delta * 42.0, 8.0, 92.0)

        return FormEvaluation(
            evaluations=evals,
            delta=round(delta, 4),
            score_100=round(score_100, 2),
            raw_wins=raw_w,
            raw_draws=raw_d,
            raw_losses=raw_l,
            ht_share=self._estimate_ht_share(recent),
        )

    def summarize_injuries(self, players: List[InjuryInfo], source_name: str, data_available: bool) -> InjurySummary:
        """Otomatik çekilen sakatlık ve cezalıları rol bazlı etkiye çevirir."""
        if not data_available:
            return InjurySummary(
                players=[],
                total_penalty=0.0,
                atk_mult=1.0,
                def_mult=1.0,
                score_100=100.0,
                status_label="Otomatik eksik verisi alınamadı (nötr)",
                source_name=source_name,
            )

        if not players:
            return InjurySummary(
                players=[],
                total_penalty=0.0,
                atk_mult=1.0,
                def_mult=1.0,
                score_100=100.0,
                status_label="Eksik bildirilmedi",
                source_name=source_name,
            )

        total_pen = 0.0
        atk_pen = 0.0
        def_pen = 0.0

        seen = set()
        deduped: List[InjuryInfo] = []
        for p in players:
            key = normalize_text(p.player_name)
            if not key or key in seen:
                continue
            seen.add(key)
            deduped.append(p)

            pos_key = get_position_key(p.position)
            base_imp = INJURY_ROLE_IMPACT.get(pos_key, INJURY_ROLE_IMPACT["default"])

            st_norm = normalize_text(p.status)
            if any(k in st_norm for k in ("question", "doubt", "suphe", "day to day", "dtd")):
                mult = QUESTIONABLE_MULTIPLIER
            else:
                mult = 1.0

            imp = base_imp * mult
            total_pen += imp

            if pos_key == "forward":
                atk_pen += imp * 1.15
                def_pen += imp * 0.10
            elif pos_key == "goalkeeper":
                def_pen += imp * 1.25
                atk_pen += imp * 0.05
            elif pos_key == "defender":
                def_pen += imp * 1.05
                atk_pen += imp * 0.15
            elif pos_key == "midfielder":
                atk_pen += imp * 0.60
                def_pen += imp * 0.55
            else:
                atk_pen += imp * 0.45
                def_pen += imp * 0.45

        total_pen = min(total_pen, MAX_TOTAL_INJURY_PENALTY)
        atk_pen = min(atk_pen, 0.28)
        def_pen = min(def_pen, 0.28)

        score_100 = round(clamp(100.0 * (1.0 - total_pen / MAX_TOTAL_INJURY_PENALTY * 0.70), 25.0, 100.0), 2)
        return InjurySummary(
            players=deduped,
            total_penalty=round(total_pen, 4),
            atk_mult=round(1.0 - atk_pen, 4),
            def_mult=round(1.0 + def_pen, 4),
            score_100=score_100,
            status_label=f"{len(deduped)} eksik/şüpheli",
            source_name=source_name,
        )

    def _attack_defense_ratios(
        self,
        team: TeamStats,
        is_home: bool,
        avg_home: float,
        avg_away: float,
    ) -> Tuple[float, float]:
        """Takımın lig ortalamasına göre iç/dış saha hücum ve savunma oranını hesaplar."""
        overall_avg = (avg_home + avg_away) / 2.0
        overall_atk = clamp((team.gf_per_game + 0.15) / (overall_avg + 0.15), 0.45, 2.05)
        overall_def = clamp((team.ga_per_game + 0.15) / (overall_avg + 0.15), 0.45, 2.05)

        if is_home and team.home_played > 0:
            sp_atk = clamp(((team.home_gf / team.home_played) + 0.15) / (avg_home + 0.15), 0.45, 2.10)
            sp_def = clamp(((team.home_ga / team.home_played) + 0.15) / (avg_away + 0.15), 0.45, 2.10)
            w = team.home_played / (team.home_played + HOME_AWAY_SHRINKAGE_GAMES)
        elif not is_home and team.away_played > 0:
            sp_atk = clamp(((team.away_gf / team.away_played) + 0.15) / (avg_away + 0.15), 0.45, 2.10)
            sp_def = clamp(((team.away_ga / team.away_played) + 0.15) / (avg_home + 0.15), 0.45, 2.10)
            w = team.away_played / (team.away_played + HOME_AWAY_SHRINKAGE_GAMES)
        else:
            sp_atk, sp_def, w = overall_atk, overall_def, 0.0

        # Ev/deplasman (%25) ve genel güç (%35) karışımına göre dengeli oran
        blend_w = w * 0.65
        return (
            blend_w * sp_atk + (1.0 - blend_w) * overall_atk,
            blend_w * sp_def + (1.0 - blend_w) * overall_def,
        )

    def _compute_markets(
        self,
        lam_h: float,
        lam_a: float,
        ht_share_h: float,
        ht_share_a: float,
    ) -> MarketProbabilities:
        p_h = [poisson_pmf(i, lam_h) for i in range(POISSON_MAX_GOALS)]
        p_a = [poisson_pmf(j, lam_a) for j in range(POISSON_MAX_GOALS)]

        # Kuyruk olasılıklarını normalize et (toplam her zaman %100.0)
        mat: List[List[float]] = []
        total = 0.0
        for i in range(POISSON_MAX_GOALS):
            row = []
            for j in range(POISSON_MAX_GOALS):
                val = p_h[i] * p_a[j]
                row.append(val)
                total += val
            mat.append(row)
        inv = 1.0 / total if total > 0 else 1.0

        ms_1 = ms_x = ms_2 = 0.0
        kg_var = 0.0
        over_15 = over_25 = over_35 = 0.0
        score_list: List[Tuple[str, float]] = []

        for i in range(POISSON_MAX_GOALS):
            for j in range(POISSON_MAX_GOALS):
                p = mat[i][j] * inv
                if i > j:
                    ms_1 += p
                elif i == j:
                    ms_x += p
                else:
                    ms_2 += p
                if i >= 1 and j >= 1:
                    kg_var += p
                tot_g = i + j
                if tot_g >= 2:
                    over_15 += p
                if tot_g >= 3:
                    over_25 += p
                if tot_g >= 4:
                    over_35 += p
                score_list.append((f"{i}-{j}", p))

        score_list.sort(key=lambda x: x[1], reverse=True)

        # İlk Yarı (İY) Poisson matrisi
        lam_ht_h = clamp(lam_h * ht_share_h, 0.08, 2.20)
        lam_ht_a = clamp(lam_a * ht_share_a, 0.08, 2.20)
        ht_max = 6
        ht_ph = [poisson_pmf(i, lam_ht_h) for i in range(ht_max)]
        ht_pa = [poisson_pmf(j, lam_ht_a) for j in range(ht_max)]
        ht_tot = sum(ht_ph[i] * ht_pa[j] for i in range(ht_max) for j in range(ht_max)) or 1.0

        ht_1 = ht_x = ht_2 = 0.0
        ht_05_over = ht_15_over = 0.0
        for i in range(ht_max):
            for j in range(ht_max):
                p = (ht_ph[i] * ht_pa[j]) / ht_tot
                if i > j:
                    ht_1 += p
                elif i == j:
                    ht_x += p
                else:
                    ht_2 += p
                if i + j >= 1:
                    ht_05_over += p
                if i + j >= 2:
                    ht_15_over += p

        return MarketProbabilities(
            lambda_home=round(lam_h, 2),
            lambda_away=round(lam_a, 2),
            lambda_ht_home=round(lam_ht_h, 2),
            lambda_ht_away=round(lam_ht_a, 2),
            ms_1=ms_1,
            ms_x=ms_x,
            ms_2=ms_2,
            dc_1x=ms_1 + ms_x,
            dc_12=ms_1 + ms_2,
            dc_x2=ms_x + ms_2,
            kg_var=kg_var,
            kg_yok=1.0 - kg_var,
            ou_15_over=over_15,
            ou_15_under=1.0 - over_15,
            ou_25_over=over_25,
            ou_25_under=1.0 - over_25,
            ou_35_over=over_35,
            ou_35_under=1.0 - over_35,
            ht_1=ht_1,
            ht_x=ht_x,
            ht_2=ht_2,
            ht_05_over=ht_05_over,
            ht_05_under=1.0 - ht_05_over,
            ht_15_over=ht_15_over,
            ht_15_under=1.0 - ht_15_over,
            top_scores=score_list[:4],
        )

    def _build_highlights(
        self,
        home_name: str,
        away_name: str,
        m: MarketProbabilities,
    ) -> Tuple[List[Tuple[str, float, str]], str]:
        candidates: List[Tuple[str, float, str]] = [
            (f"MS 1 ({home_name})", m.ms_1, "Taraf"),
            ("MS X (Beraberlik)", m.ms_x, "Taraf"),
            (f"MS 2 ({away_name})", m.ms_2, "Taraf"),
            ("Çifte Şans 1X", m.dc_1x, "Çifte Şans"),
            ("Çifte Şans X2", m.dc_x2, "Çifte Şans"),
            ("KG Var", m.kg_var, "Gol"),
            ("KG Yok", m.kg_yok, "Gol"),
            ("2.5 Üst", m.ou_25_over, "Gol"),
            ("2.5 Alt", m.ou_25_under, "Gol"),
            ("İY 0.5 Üst", m.ht_05_over, "İlk Yarı"),
            ("İY 1.5 Alt", m.ht_15_under, "İlk Yarı"),
        ]
        # Yüksek olasılıklı ancak anlamlı (farklı marketlerden) ilk 3 eğilimi seç
        ranked = sorted(candidates, key=lambda x: x[1], reverse=True)
        chosen: List[Tuple[str, float, str]] = []
        used_groups = set()
        for label, prob, grp in ranked:
            if grp == "Çifte Şans" and any(c[2] == "Taraf" and c[1] >= 0.65 for c in chosen):
                continue
            if grp in used_groups:
                continue
            chosen.append((label, prob, grp))
            used_groups.add(grp)
            if len(chosen) == 3:
                break

        best_ms = max(m.ms_1, m.ms_x, m.ms_2)
        if best_ms >= 0.60:
            conf = "Yüksek Eğilim"
        elif best_ms >= 0.46:
            conf = "Orta Eğilim"
        else:
            conf = "Dengeli / Sürprize Açık"
        return chosen, conf

    def analyze_match(
        self,
        home_team: TeamStats,
        away_team: TeamStats,
        standings_map: Dict[str, TeamStats],
        home_last_5: List[PastMatch],
        away_last_5: List[PastMatch],
        home_injuries: InjurySummary,
        away_injuries: InjurySummary,
    ) -> AnalysisResult:
        avg_h, avg_a, _ = self._league_goal_averages(standings_map)

        # 1) Puan durumu (baz çıpa)
        h_st = home_team.base_strength
        a_st = away_team.base_strength

        # 2) Ev / Deplasman ayrımı
        h_ha = self.compute_home_away_score(home_team, True, standings_map)
        a_ha = self.compute_home_away_score(away_team, False, standings_map)

        # 3) Rakip ağırlıklı son 5 maç formu (hedef rakibe göre filtrelenmiş)
        h_form = self.evaluate_last_5(home_team, home_last_5, standings_map, away_team)
        a_form = self.evaluate_last_5(away_team, away_last_5, standings_map, home_team)

        # 4) Bileşik skor (0..100)
        h_comp = (
            self.weights["standings"] * h_st
            + self.weights["home_away"] * h_ha
            + self.weights["weighted_form"] * h_form.score_100
            + self.weights["injuries"] * home_injuries.score_100
        )
        a_comp = (
            self.weights["standings"] * a_st
            + self.weights["home_away"] * a_ha
            + self.weights["weighted_form"] * a_form.score_100
            + self.weights["injuries"] * away_injuries.score_100
        )

        # Poisson beklenen gol hesapları
        h_atk, h_def = self._attack_defense_ratios(home_team, True, avg_h, avg_a)
        a_atk, a_def = self._attack_defense_ratios(away_team, False, avg_h, avg_a)

        comp_diff = clamp((h_comp - a_comp) / 100.0, -0.75, 0.75)

        lam_h = (
            avg_h
            * h_atk
            * a_def
            * math.exp((h_form.delta - a_form.delta * 0.4) * FORM_LAMBDA_SENSITIVITY)
            * math.exp(comp_diff * COMPOSITE_LAMBDA_SENSITIVITY)
            * home_injuries.atk_mult
            * away_injuries.def_mult
        )
        lam_a = (
            avg_a
            * a_atk
            * h_def
            * math.exp((a_form.delta - h_form.delta * 0.4) * FORM_LAMBDA_SENSITIVITY)
            * math.exp(-comp_diff * COMPOSITE_LAMBDA_SENSITIVITY)
            * away_injuries.atk_mult
            * home_injuries.def_mult
        )

        lam_h = clamp(lam_h, 0.25, 4.20)
        lam_a = clamp(lam_a, 0.20, 3.80)

        markets = self._compute_markets(lam_h, lam_a, h_form.ht_share, a_form.ht_share)
        highlights, conf = self._build_highlights(home_team.name, away_team.name, markets)

        warnings: List[str] = []
        if home_team.played < 5 or away_team.played < 5:
            warnings.append("Sezon maç sayısı az (<5); puan durumu çıpası erken dönem verisine dayanıyor.")
        if len(home_last_5) < LAST_N_MATCHES or len(away_last_5) < LAST_N_MATCHES:
            warnings.append("Takımlardan birinde son 5 Süper Lig maçı tam bulunamadı.")
        if home_injuries.source_name == "unavailable" or away_injuries.source_name == "unavailable":
            warnings.append("Otomatik sakatlık/cezalı verisi alınamadığı için eksikler nötr sayıldı.")
        if abs(h_comp - a_comp) < 6.0:
            warnings.append("İki takımın bileşik gücü birbirine çok yakın (sürpriz riski yüksek).")

        return AnalysisResult(
            home=TeamAnalysisBreakdown(
                team=home_team,
                standings_score=round(h_st, 1),
                home_away_score=round(h_ha, 1),
                weighted_form=h_form,
                injuries=home_injuries,
                composite_score=round(h_comp, 1),
                is_home=True,
            ),
            away=TeamAnalysisBreakdown(
                team=away_team,
                standings_score=round(a_st, 1),
                home_away_score=round(a_ha, 1),
                weighted_form=a_form,
                injuries=away_injuries,
                composite_score=round(a_comp, 1),
                is_home=False,
            ),
            markets=markets,
            highlights=highlights,
            overall_confidence=conf,
            warnings=warnings,
            league_avg_home=round(avg_h, 2),
            league_avg_away=round(avg_a, 2),
        )


# ==============================================================================
# 4. OTOMATİK VERİ ÇEKME KATMANI (SADECE SÜPER LİG - ESPN + OPSİYONEL API-FOOTBALL)
# ==============================================================================

class SuperLigDataClient:
    """
    Süper Lig fikstür, puan durumu, son 5 maç ve otomatik sakatlık/cezalı verilerini çeker.
    - Ana kaynak (anahtarsız): ESPN Soccer public API (tur.1)
    - Ek kaynak (opsiyonel API_FOOTBALL_KEY env var): API-Football v3 (lig ID: 203)
    """

    ESPN_BASE = "https://site.api.espn.com/apis/site/v2/sports/soccer"
    ESPN_V2_BASE = "https://site.api.espn.com/apis/v2/sports/soccer"
    APIFB_BASE = "https://v3.football.api-sports.io"

    def __init__(self, api_football_key: str = ""):
        self.api_football_key = api_football_key.strip()
        self.session = requests.Session()
        self.session.headers.update({
            "User-Agent": "Mozilla/5.0 (compatible; SuperLigAnalizBot/1.0)",
            "Accept": "application/json",
        })
        self._cache: Dict[str, Tuple[float, Any]] = {}
        self._lock = threading.Lock()
        self._analyzer = SuperLigAnalyzer()

    def _get_cached(self, key: str) -> Optional[Any]:
        with self._lock:
            entry = self._cache.get(key)
            if entry and (time.time() - entry[0]) < CACHE_TTL_SECONDS:
                return entry[1]
            return None

    def _set_cached(self, key: str, value: Any) -> None:
        with self._lock:
            self._cache[key] = (time.time(), value)

    def clear_cache(self) -> None:
        with self._lock:
            self._cache.clear()

    def _fetch_json(self, url: str, params: Optional[Dict[str, Any]] = None, headers: Optional[Dict[str, str]] = None) -> Dict[str, Any]:
        resp = self.session.get(url, params=params, headers=headers, timeout=REQUEST_TIMEOUT)
        resp.raise_for_status()
        return resp.json()

    @staticmethod
    def _parse_stat_map(entry: Dict[str, Any]) -> Dict[str, Any]:
        out: Dict[str, Any] = {}
        for st in entry.get("stats", []) or []:
            name = st.get("name")
            if name:
                out[name] = st.get("value") if st.get("value") is not None else st.get("displayValue")
                if st.get("displayValue") is not None:
                    out[f"{name}__display"] = st.get("displayValue")
        return out

    @staticmethod
    def _parse_wl_summary(summary: str) -> Tuple[int, int, int]:
        """'5-2-1' gibi W-D-L metnini ayrıştırır."""
        parts = [p.strip() for p in str(summary).split("-") if p.strip().isdigit()]
        if len(parts) == 3:
            return int(parts[0]), int(parts[1]), int(parts[2])
        return 0, 0, 0

    def get_standings_map(self, force_refresh: bool = False) -> Dict[str, TeamStats]:
        if not force_refresh:
            cached = self._get_cached("standings_map")
            if cached:
                return cached

        url = f"{self.ESPN_V2_BASE}/{ESPN_LEAGUE_SLUG}/standings"
        data = self._fetch_json(url)

        entries: List[Dict[str, Any]] = []
        if data.get("children"):
            entries = (data["children"][0].get("standings") or {}).get("entries") or []
        elif data.get("standings"):
            entries = data["standings"].get("entries") or []

        standings: List[TeamStats] = []
        for idx, entry in enumerate(entries, start=1):
            team_obj = entry.get("team") or {}
            tid = str(team_obj.get("id", "")).strip()
            tname = team_obj.get("displayName") or team_obj.get("name") or tid
            if not tid:
                continue

            st = self._parse_stat_map(entry)
            rank = safe_int(st.get("rank"), idx)
            played = safe_int(st.get("gamesPlayed"))
            wins = safe_int(st.get("wins"))
            draws = safe_int(st.get("ties"))
            losses = safe_int(st.get("losses"))
            gf = safe_int(st.get("pointsFor"))
            ga = safe_int(st.get("pointsAgainst"))
            points = safe_int(st.get("points"), wins * 3 + draws)

            h_w, h_d, h_l = self._parse_wl_summary(st.get("Home__display") or st.get("Home") or "")
            a_w, a_d, a_l = self._parse_wl_summary(st.get("Away__display") or st.get("Away") or "")

            standings.append(
                TeamStats(
                    team_id=tid,
                    name=tname,
                    rank=rank,
                    played=played,
                    wins=wins,
                    draws=draws,
                    losses=losses,
                    gf=gf,
                    ga=ga,
                    points=points,
                    home_played=h_w + h_d + h_l,
                    home_wins=h_w,
                    home_draws=h_d,
                    home_losses=h_l,
                    away_played=a_w + a_d + a_l,
                    away_wins=a_w,
                    away_draws=a_d,
                    away_losses=a_l,
                )
            )

        standings.sort(key=lambda t: (t.rank, -t.points, -t.gd))
        standings_map = self._analyzer.compute_base_strengths(standings)
        self._set_cached("standings_map", standings_map)
        return standings_map

    def get_upcoming_fixtures(self, days: int = UPCOMING_DAYS, force_refresh: bool = False) -> List[Fixture]:
        cache_key = f"fixtures_{days}"
        if not force_refresh:
            cached = self._get_cached(cache_key)
            if cached is not None:
                return cached

        now_utc = datetime.now(timezone.utc)
        start_str = (now_utc - timedelta(hours=3)).strftime("%Y%m%d")
        end_str = (now_utc + timedelta(days=days)).strftime("%Y%m%d")
        url = f"{self.ESPN_BASE}/{ESPN_LEAGUE_SLUG}/scoreboard"
        data = self._fetch_json(url, params={"dates": f"{start_str}-{end_str}"})

        fixtures: List[Fixture] = []
        for ev in data.get("events", []) or []:
            comps = ev.get("competitions") or []
            if not comps:
                continue
            comp = comps[0]
            status_type = ((comp.get("status") or {}).get("type") or {})
            state = str(status_type.get("state", "pre")).lower()
            if state == "post":
                continue

            competitors = comp.get("competitors") or []
            home = next((c for c in competitors if c.get("homeAway") == "home"), None)
            away = next((c for c in competitors if c.get("homeAway") == "away"), None)
            if not home or not away:
                continue

            date_raw = ev.get("date") or comp.get("date") or ""
            try:
                dt_utc = datetime.fromisoformat(date_raw.replace("Z", "+00:00"))
            except ValueError:
                dt_utc = now_utc

            h_team = home.get("team") or {}
            a_team = away.get("team") or {}
            fixtures.append(
                Fixture(
                    event_id=str(ev.get("id", "")),
                    date_utc=dt_utc,
                    home_id=str(h_team.get("id", "")),
                    home_name=h_team.get("displayName") or h_team.get("name") or "Ev",
                    away_id=str(a_team.get("id", "")),
                    away_name=a_team.get("displayName") or a_team.get("name") or "Dep",
                    status=state,
                )
            )

        fixtures.sort(key=lambda f: f.date_utc)
        self._set_cached(cache_key, fixtures)
        return fixtures

    def _is_superlig_event(self, ev: Dict[str, Any]) -> bool:
        league_obj = ev.get("league") or {}
        slug = str(league_obj.get("slug", "")).lower()
        name = normalize_text(str(league_obj.get("name", "")))
        if slug:
            return slug == ESPN_LEAGUE_SLUG
        if name:
            return "super lig" in name or "turkish super" in name
        # schedule?league=tur.1 zaten filtrelenmişse True kabul et
        return True

    def _get_team_schedule_matches(self, team_id: str, force_refresh: bool = False) -> Tuple[List[PastMatch], Dict[str, int]]:
        """
        Takımın mevcut sezon Süper Lig maçlarını çeker; hem son 5 maç listesini
        hem de iç/dış saha gol ve galibiyet/beraberlik/mağlubiyet kırılımını döner.
        """
        cache_key = f"sched_{team_id}"
        if not force_refresh:
            cached = self._get_cached(cache_key)
            if cached is not None:
                return cached

        url = f"{self.ESPN_BASE}/{ESPN_LEAGUE_SLUG}/teams/{team_id}/schedule"
        data = self._fetch_json(url)
        events = data.get("events") or []

        completed: List[Tuple[datetime, PastMatch]] = []
        splits = {
            "h_p": 0, "h_w": 0, "h_d": 0, "h_l": 0, "h_gf": 0, "h_ga": 0,
            "a_p": 0, "a_w": 0, "a_d": 0, "a_l": 0, "a_gf": 0, "a_ga": 0,
        }

        for ev in events:
            if not self._is_superlig_event(ev):
                continue
            comps = ev.get("competitions") or []
            if not comps:
                continue
            comp = comps[0]
            st_type = ((comp.get("status") or {}).get("type") or {})
            if not st_type.get("completed", False):
                continue

            competitors = comp.get("competitors") or []
            me = next((c for c in competitors if str((c.get("team") or {}).get("id", "")) == str(team_id)), None)
            opp = next((c for c in competitors if str((c.get("team") or {}).get("id", "")) != str(team_id)), None)
            if not me or not opp:
                continue

            def read_score(comp_entry: Dict[str, Any]) -> int:
                sc = comp_entry.get("score")
                if isinstance(sc, dict):
                    return safe_int(sc.get("value", sc.get("displayValue")))
                return safe_int(sc)

            def read_ht(comp_entry: Dict[str, Any]) -> Optional[int]:
                ls = comp_entry.get("linescores") or []
                if ls and isinstance(ls[0], dict):
                    val = ls[0].get("value", ls[0].get("displayValue"))
                    if val is not None and val != "":
                        return safe_int(val)
                return None

            gf = read_score(me)
            ga = read_score(opp)
            ht_gf = read_ht(me)
            ht_ga = read_ht(opp)
            is_home = (me.get("homeAway") == "home")

            date_raw = str(ev.get("date") or comp.get("date") or "")
            try:
                dt = datetime.fromisoformat(date_raw.replace("Z", "+00:00"))
            except ValueError:
                dt = datetime.now(timezone.utc)

            opp_team = opp.get("team") or {}
            pm = PastMatch(
                date=dt.astimezone(ISTANBUL_TZ).strftime("%d.%m.%Y"),
                opponent_id=str(opp_team.get("id", "")),
                opponent_name=opp_team.get("displayName") or opp_team.get("name") or "Rakip",
                is_home=is_home,
                goals_for=gf,
                goals_against=ga,
                ht_goals_for=ht_gf,
                ht_goals_against=ht_ga,
            )
            completed.append((dt, pm))

            prefix = "h" if is_home else "a"
            splits[f"{prefix}_p"] += 1
            splits[f"{prefix}_gf"] += gf
            splits[f"{prefix}_ga"] += ga
            if gf > ga:
                splits[f"{prefix}_w"] += 1
            elif gf < ga:
                splits[f"{prefix}_l"] += 1
            else:
                splits[f"{prefix}_d"] += 1

        completed.sort(key=lambda x: x[0], reverse=True)
        matches = [m for _, m in completed]
        self._set_cached(cache_key, (matches, splits))
        return matches, splits

    def _enrich_team_splits(self, team: TeamStats, splits: Dict[str, int]) -> None:
        if splits.get("h_p", 0) > 0:
            team.home_played = splits["h_p"]
            team.home_wins = splits["h_w"]
            team.home_draws = splits["h_d"]
            team.home_losses = splits["h_l"]
            team.home_gf = splits["h_gf"]
            team.home_ga = splits["h_ga"]
        if splits.get("a_p", 0) > 0:
            team.away_played = splits["a_p"]
            team.away_wins = splits["a_w"]
            team.away_draws = splits["a_d"]
            team.away_losses = splits["a_l"]
            team.away_gf = splits["a_gf"]
            team.away_ga = splits["a_ga"]

    def _fetch_apifootball_injuries_for_league(self) -> Dict[str, List[InjuryInfo]]:
        """API_FOOTBALL_KEY tanımlıysa Süper Lig sakatlık/cezalı listesini toplu çeker."""
        if not self.api_football_key:
            return {}
        cached = self._get_cached("apifb_injuries")
        if cached is not None:
            return cached

        season = current_superlig_season()
        headers = {"x-apisports-key": self.api_football_key}
        url = f"{self.APIFB_BASE}/injuries"
        data = self._fetch_json(url, params={"league": API_FOOTBALL_SUPERLIG_ID, "season": season}, headers=headers)

        by_team: Dict[str, List[InjuryInfo]] = {}
        cutoff = datetime.now(timezone.utc) - timedelta(days=10)
        for item in data.get("response") or []:
            fix = item.get("fixture") or {}
            fix_date = str(fix.get("date") or "")
            if fix_date:
                try:
                    dt = datetime.fromisoformat(fix_date.replace("Z", "+00:00"))
                    if dt < cutoff:
                        continue
                except ValueError:
                    pass

            team_name = normalize_text((item.get("team") or {}).get("name", ""))
            player = item.get("player") or {}
            pname = str(player.get("name", "")).strip()
            if not team_name or not pname:
                continue

            info = InjuryInfo(
                player_name=pname,
                position="",
                status=str(player.get("type") or "Out"),
                reason=str(player.get("reason") or ""),
                source="API-Football",
            )
            by_team.setdefault(team_name, []).append(info)

        self._set_cached("apifb_injuries", by_team)
        return by_team

    def _fetch_espn_team_injuries(self, team_id: str) -> Tuple[List[InjuryInfo], bool]:
        """ESPN takım ucunda sakatlık alanı varsa otomatik okur."""
        try:
            url = f"{self.ESPN_BASE}/{ESPN_LEAGUE_SLUG}/teams/{team_id}"
            data = self._fetch_json(url, params={"enable": "roster"})
            team_obj = data.get("team") or {}
            raw_inj = team_obj.get("injuries")
            if raw_inj is None:
                return [], False
            out: List[InjuryInfo] = []
            for item in raw_inj:
                ath = item.get("athlete") or {}
                pname = ath.get("displayName") or ath.get("fullName") or ""
                if not pname:
                    continue
                pos = (ath.get("position") or {}).get("name", "")
                status = item.get("status") or "Out"
                details = (item.get("details") or {}).get("type", "") or item.get("shortComment", "")
                out.append(InjuryInfo(player_name=pname, position=pos, status=status, reason=details, source="ESPN"))
            return out, True
        except Exception as exc:
            logger.debug("ESPN eksik kontrolü atlandı (%s): %s", team_id, exc)
            return [], False

    def get_team_injuries(self, team_id: str, team_name: str) -> InjurySummary:
        """Manuel giriş olmadan sadece otomatik kaynaklardan sakatlık/cezalı verisi alır."""
        if self.api_football_key:
            try:
                league_map = self._fetch_apifootball_injuries_for_league()
                t_norm = normalize_text(team_name)
                matched: List[InjuryInfo] = []
                for k, plist in league_map.items():
                    if k == t_norm or (k and (k in t_norm or t_norm in k)):
                        matched.extend(plist)
                return self._analyzer.summarize_injuries(matched, source_name="API-Football", data_available=True)
            except Exception as exc:
                logger.warning("API-Football eksik verisi alınamadı: %s", exc)

        espn_list, available = self._fetch_espn_team_injuries(team_id)
        if available:
            return self._analyzer.summarize_injuries(espn_list, source_name="ESPN", data_available=True)

        return self._analyzer.summarize_injuries([], source_name="unavailable", data_available=False)

    def run_match_analysis(self, home_id: str, away_id: str, force_refresh: bool = False) -> AnalysisResult:
        standings_map = self.get_standings_map(force_refresh=force_refresh)
        if home_id not in standings_map or away_id not in standings_map:
            raise ValueError("Takımlardan biri Süper Lig puan durumunda bulunamadı.")

        home_team = standings_map[home_id]
        away_team = standings_map[away_id]

        home_matches, home_splits = self._get_team_schedule_matches(home_id, force_refresh=force_refresh)
        away_matches, away_splits = self._get_team_schedule_matches(away_id, force_refresh=force_refresh)

        self._enrich_team_splits(home_team, home_splits)
        self._enrich_team_splits(away_team, away_splits)

        home_inj = self.get_team_injuries(home_id, home_team.name)
        away_inj = self.get_team_injuries(away_id, away_team.name)

        return self._analyzer.analyze_match(
            home_team=home_team,
            away_team=away_team,
            standings_map=standings_map,
            home_last_5=home_matches[:LAST_N_MATCHES],
            away_last_5=away_matches[:LAST_N_MATCHES],
            home_injuries=home_inj,
            away_injuries=away_inj,
        )


# ==============================================================================
# 5. MESAJ BİÇİMLENDİRME (TELEGRAM HTML)
# ==============================================================================

def format_analysis_message(res: AnalysisResult) -> str:
    h = res.home
    a = res.away
    m = res.markets

    lines: List[str] = [
        f"⚽ <b>{escape_html(h.team.name)} vs {escape_html(a.team.name)}</b>",
        f"<i>Süper Lig Özel Analiz • Eğilim: {escape_html(res.overall_confidence)}</i>",
        "",
        "📊 <b>4 Kriter Puanı (0–100)</b>",
        f"• Puan Durumu (%{round(WEIGHTS['standings']*100)}): <b>{h.standings_score:.1f}</b> - <b>{a.standings_score:.1f}</b> ({h.team.rank}. / {a.team.rank}. sıra)",
        f"• Ev / Deplasman (%{round(WEIGHTS['home_away']*100)}): <b>{h.home_away_score:.1f}</b> - <b>{a.home_away_score:.1f}</b>",
        f"• Rakip Ağırlıklı Son 5 (%{round(WEIGHTS['weighted_form']*100)}): <b>{h.weighted_form.score_100:.1f}</b> - <b>{a.weighted_form.score_100:.1f}</b>",
        f"• Sakatlık/Cezalı (%{round(WEIGHTS['injuries']*100)}): <b>{h.injuries.score_100:.1f}</b> - <b>{a.injuries.score_100:.1f}</b>",
        f"➡️ Bileşik Güç: <b>{h.composite_score:.1f}</b> - <b>{a.composite_score:.1f}</b>",
        "",
        f"🎯 <b>Beklenen Gol:</b> {m.lambda_home:.2f} - {m.lambda_away:.2f}  <i>(İY: {m.lambda_ht_home:.2f} - {m.lambda_ht_away:.2f})</i>",
        "",
        "📌 <b>Market Olasılıkları</b>",
        f"• <b>MS:</b>  1 {format_pct(m.ms_1)} | X {format_pct(m.ms_x)} | 2 {format_pct(m.ms_2)}",
        f"• <b>Çifte Şans:</b>  1X {format_pct(m.dc_1x)} | 12 {format_pct(m.dc_12)} | X2 {format_pct(m.dc_x2)}",
        f"• <b>KG:</b>  Var {format_pct(m.kg_var)} | Yok {format_pct(m.kg_yok)}",
        f"• <b>2.5 Gol:</b>  Üst {format_pct(m.ou_25_over)} | Alt {format_pct(m.ou_25_under)}",
        f"• <b>1.5 / 3.5 Üst:</b>  {format_pct(m.ou_15_over)} / {format_pct(m.ou_35_over)}",
        f"• <b>İY Sonucu:</b>  1 {format_pct(m.ht_1)} | X {format_pct(m.ht_x)} | 2 {format_pct(m.ht_2)}",
        f"• <b>İY Gol:</b>  0.5 Üst {format_pct(m.ht_05_over)} | 1.5 Alt {format_pct(m.ht_15_under)}",
        "",
        "🔢 <b>Olası Skorlar:</b> " + ", ".join(f"{sc} ({format_pct(pr)})" for sc, pr in m.top_scores),
        "",
        "⭐ <b>Öne Çıkan Eğilimler</b>",
    ]
    for label, prob, grp in res.highlights:
        lines.append(f"• {escape_html(label)} — <b>{format_pct(prob)}</b> <i>({grp})</i>")

    lines.append("")
    lines.append(f"🩺 <b>Eksikler (Otomatik)</b>")
    lines.append(f"• {escape_html(h.team.name)}: {escape_html(h.injuries.status_label)}")
    if h.injuries.players:
        names = ", ".join(escape_html(p.player_name) for p in h.injuries.players[:6])
        lines.append(f"  <i>{names}</i>")
    lines.append(f"• {escape_html(a.team.name)}: {escape_html(a.injuries.status_label)}")
    if a.injuries.players:
        names = ", ".join(escape_html(p.player_name) for p in a.injuries.players[:6])
        lines.append(f"  <i>{names}</i>")

    if res.warnings:
        lines.append("")
        lines.append("⚠️ <b>Notlar</b>")
        for w in res.warnings:
            lines.append(f"• {escape_html(w)}")

    lines.append("")
    lines.append("<i>Bu analiz istatistiksel model çıktısıdır; sonuç garantisi içermez.</i>")
    return truncate_for_telegram("\n".join(lines))


def format_last5_message(res: AnalysisResult) -> str:
    def render_team_block(tb: TeamAnalysisBreakdown, target_name: str) -> List[str]:
        wf = tb.weighted_form
        block = [
            f"<b>{escape_html(tb.team.name)}</b> (Ham: {wf.raw_wins}G {wf.raw_draws}B {wf.raw_losses}M | Hedef: {escape_html(target_name)})",
            f"<i>Rakip ağırlıklı form puanı: {wf.score_100:.1f} / 100 (sapma: {wf.delta:+.3f})</i>",
        ]
        if not wf.evaluations:
            block.append("• Tamamlanmış son 5 Süper Lig maçı bulunamadı.")
            return block

        for ev in wf.evaluations:
            pm = ev.match
            loc = "İç" if pm.is_home else "Dış"
            rk_str = f"{ev.opponent_rank}. sıra" if ev.opponent_rank else "Sıra yok"
            block.append(
                f"• [{pm.result_code}] {escape_html(pm.opponent_name)} ({loc}) <b>{pm.score_str}</b>\n"
                f"  Rakip: {rk_str} (güç {ev.opponent_strength:.0f}) | Önem kats.: <b>x{ev.relevance:.2f}</b> | Etki: <b>{ev.effective_contribution:+.2f}</b>\n"
                f"  <i>{escape_html(ev.note)}</i>"
            )
        return block

    lines = [
        f"📈 <b>Son 5 Maç — Rakip Ağırlıklı İnceleme</b>",
        f"<i>{escape_html(res.home.team.name)} vs {escape_html(res.away.team.name)}</i>",
        "",
    ]
    lines.extend(render_team_block(res.home, res.away.team.name))
    lines.append("")
    lines.extend(render_team_block(res.away, res.home.team.name))
    return truncate_for_telegram("\n".join(lines))


def format_standings_message(standings_map: Dict[str, TeamStats]) -> str:
    teams = sorted(standings_map.values(), key=lambda t: (t.rank, -t.points, -t.gd))
    lines = ["📊 <b>Süper Lig Puan Durumu &amp; Baz Güç</b>", ""]
    lines.append("<pre>")
    lines.append(f"{'#':>2} {'Takım':<15} {'O':>2} {'P':>2} {'Av':>3} {'Güç':>4}")
    lines.append("-" * 34)
    for t in teams:
        short = t.name[:15]
        lines.append(f"{t.rank:>2} {short:<15} {t.played:>2} {t.points:>2} {t.gd:>+3} {t.base_strength:>4.0f}")
    lines.append("</pre>")
    lines.append("<i>Baz güç: sadece puan durumundan üretilen 18–94 çıpası.</i>")
    return truncate_for_telegram("\n".join(lines))


def format_settings_message(has_apifb: bool, required_channel: str) -> str:
    lines = [
        "⚙️ <b>Aktif Algoritma ve Ağırlıklar</b>",
        "",
        f"• Lig kapsamı: <b>Sadece Süper Lig</b>",
        f"• Puan durumu (baz güç): <b>%{round(WEIGHTS['standings']*100)}</b>",
        f"• Ev / deplasman performansı: <b>%{round(WEIGHTS['home_away']*100)}</b>",
        f"• Rakip ağırlıklı son 5 maç: <b>%{round(WEIGHTS['weighted_form']*100)}</b>",
        f"• Sakatlık / cezalılar (otomatik): <b>%{round(WEIGHTS['injuries']*100)}</b>",
        "",
        f"• Rakip önem üssü: <b>{TIER_RELEVANCE_EXPONENT}</b>",
        f"• Güncellik katsayıları: <code>{RECENCY_WEIGHTS}</code>",
        f"• API-Football anahtarı: <b>{'Aktif' if has_apifb else 'Tanımlı değil (ESPN denenir)'}</b>",
        f"• Zorunlu kanal: <b>{escape_html(required_channel) if required_channel else 'Kapalı'}</b>",
        "",
        "<i>Manuel sakatlık ekleme kapalıdır; tüm veriler otomatik çekilir.</i>",
    ]
    return "\n".join(lines)


# ==============================================================================
# 6. TELEGRAM BOT İSTEMCİSİ (REQUESTS TABANLI, RENDER UYUMLU)
# ==============================================================================

class TelegramBot:
    def __init__(self, token: str, data_client: SuperLigDataClient, required_channel: str = ""):
        self.token = token.strip()
        self.api_base = f"https://api.telegram.org/bot{self.token}"
        self.data_client = data_client
        self.required_channel = required_channel.strip()
        self.session = requests.Session()
        self.offset = 0

    def _call(self, method: str, payload: Optional[Dict[str, Any]] = None, timeout: int = 35) -> Dict[str, Any]:
        resp = self.session.post(f"{self.api_base}/{method}", json=payload or {}, timeout=timeout)
        return resp.json()

    def send_message(self, chat_id: int, text: str, reply_markup: Optional[Dict[str, Any]] = None) -> None:
        payload: Dict[str, Any] = {
            "chat_id": chat_id,
            "text": text,
            "parse_mode": "HTML",
            "disable_web_page_preview": True,
        }
        if reply_markup:
            payload["reply_markup"] = reply_markup
        self._call("sendMessage", payload, timeout=15)

    def edit_or_send(self, chat_id: int, message_id: int, text: str, reply_markup: Optional[Dict[str, Any]] = None) -> None:
        payload: Dict[str, Any] = {
            "chat_id": chat_id,
            "message_id": message_id,
            "text": text,
            "parse_mode": "HTML",
            "disable_web_page_preview": True,
        }
        if reply_markup:
            payload["reply_markup"] = reply_markup
        res = self._call("editMessageText", payload, timeout=15)
        if not res.get("ok"):
            desc = str(res.get("description", "")).lower()
            if "message is not modified" not in desc:
                self.send_message(chat_id, text, reply_markup)

    def answer_callback(self, callback_id: str, text: str = "") -> None:
        self._call("answerCallbackQuery", {"callback_query_id": callback_id, "text": text}, timeout=10)

    def _is_member_of_channel(self, user_id: int) -> bool:
        if not self.required_channel:
            return True
        try:
            res = self._call(
                "getChatMember",
                {"chat_id": self.required_channel, "user_id": user_id},
                timeout=10,
            )
            if not res.get("ok"):
                return True  # Bot kanalda admin değilse kullanıcıyı kilitleme
            status = (res.get("result") or {}).get("status", "")
            return status in ("creator", "administrator", "member", "restricted")
        except Exception as exc:
            logger.warning("Kanal üyelik kontrol hatası: %s", exc)
            return True

    def _main_menu_kb(self) -> Dict[str, Any]:
        return {
            "inline_keyboard": [
                [{"text": "📅 Yaklaşan Süper Lig Maçları", "callback_data": "fixtures"}],
                [
                    {"text": "📊 Puan Durumu", "callback_data": "standings"},
                    {"text": "⚙️ Ağırlıklar", "callback_data": "settings"},
                ],
            ]
        }

    def _fixtures_kb(self, fixtures: List[Fixture]) -> Dict[str, Any]:
        rows: List[List[Dict[str, str]]] = []
        for fx in fixtures[:14]:
            cb = f"m:{fx.home_id}:{fx.away_id}:{fx.event_id}"
            rows.append([{"text": fx.short_btn_label, "callback_data": cb[:64]}])
        rows.append([
            {"text": "🔄 Yenile", "callback_data": "fixtures_refresh"},
            {"text": "🏠 Menü", "callback_data": "menu"},
        ])
        return {"inline_keyboard": rows}

    def _match_kb(self, home_id: str, away_id: str, event_id: str) -> Dict[str, Any]:
        return {
            "inline_keyboard": [
                [{"text": "📈 Son 5 Maç (Rakip Ağırlıklı)", "callback_data": f"f:{home_id}:{away_id}:{event_id}"[:64]}],
                [
                    {"text": "🔄 Yenile", "callback_data": f"mr:{home_id}:{away_id}:{event_id}"[:64]},
                    {"text": "⬅️ Maçlar", "callback_data": "fixtures"},
                ],
            ]
        }

    def _last5_kb(self, home_id: str, away_id: str, event_id: str) -> Dict[str, Any]:
        return {
            "inline_keyboard": [
                [{"text": "⬅️ Analiz Özetine Dön", "callback_data": f"m:{home_id}:{away_id}:{event_id}"[:64]}],
                [{"text": "📅 Tüm Maçlar", "callback_data": "fixtures"}],
            ]
        }

    def _channel_gate_message(self) -> Tuple[str, Dict[str, Any]]:
        ch = self.required_channel.lstrip("@")
        text = (
            "🔒 Devam etmek için lütfen duyuru kanalına katıl ve ardından tekrar dene:\n"
            f"https://t.me/{escape_html(ch)}"
        )
        kb = {
            "inline_keyboard": [
                [{"text": "📣 Kanala Katıl", "url": f"https://t.me/{ch}"}],
                [{"text": "✅ Katıldım, Devam Et", "callback_data": "menu"}],
            ]
        }
        return text, kb

    def _handle_view(self, chat_id: int, action: str, message_id: Optional[int] = None) -> None:
        def reply(txt: str, kb: Dict[str, Any]) -> None:
            if message_id is not None:
                self.edit_or_send(chat_id, message_id, txt, kb)
            else:
                self.send_message(chat_id, txt, kb)

        try:
            if action == "menu":
                txt = (
                    "⚽ <b>Süper Lig Özel İddaa Analiz Botu</b>\n\n"
                    "Sadece Süper Lig maçları için:\n"
                    "• Puan durumu (%35)\n"
                    "• Ev / deplasman (%25)\n"
                    "• Rakip ağırlıklı son 5 maç (%25)\n"
                    "• Otomatik sakatlık / cezalı (%15)\n\n"
                    "Bir işlem seç:"
                )
                reply(txt, self._main_menu_kb())
                return

            if action in ("fixtures", "fixtures_refresh"):
                force = (action == "fixtures_refresh")
                fixtures = self.data_client.get_upcoming_fixtures(force_refresh=force)
                if not fixtures:
                    reply(
                        f"Önümüzdeki {UPCOMING_DAYS} gün içinde yaklaşan Süper Lig maçı bulunamadı.",
                        self._main_menu_kb(),
                    )
                    return
                txt = f"📅 <b>Yaklaşan Süper Lig Maçları</b> ({len(fixtures)} maç)\nAnaliz etmek istediğin maçı seç:"
                reply(txt, self._fixtures_kb(fixtures))
                return

            if action == "standings":
                st_map = self.data_client.get_standings_map()
                reply(format_standings_message(st_map), self._main_menu_kb())
                return

            if action == "settings":
                txt = format_settings_message(bool(self.data_client.api_football_key), self.required_channel)
                reply(txt, self._main_menu_kb())
                return

            if action.startswith(("m:", "mr:", "f:")):
                parts = action.split(":")
                if len(parts) < 4:
                    return
                mode, home_id, away_id, event_id = parts[0], parts[1], parts[2], parts[3]
                force = (mode == "mr")
                res = self.data_client.run_match_analysis(home_id, away_id, force_refresh=force)
                if mode == "f":
                    reply(format_last5_message(res), self._last5_kb(home_id, away_id, event_id))
                else:
                    reply(format_analysis_message(res), self._match_kb(home_id, away_id, event_id))
                return

        except Exception as exc:
            logger.exception("İşlem hatası (%s): %s", action, exc)
            reply(
                f"⚠️ Veri çekilirken veya analiz sırasında hata oluştu:\n<code>{escape_html(str(exc)[:250])}</code>",
                self._main_menu_kb(),
            )

    def _process_update(self, upd: Dict[str, Any]) -> None:
        if "message" in upd:
            msg = upd["message"]
            chat_id = (msg.get("chat") or {}).get("id")
            user_id = (msg.get("from") or {}).get("id")
            text = str(msg.get("text") or "").strip().lower()
            if not chat_id or not user_id:
                return

            if not self._is_member_of_channel(user_id):
                t, kb = self._channel_gate_message()
                self.send_message(chat_id, t, kb)
                return

            if text.startswith("/maclar"):
                self._handle_view(chat_id, "fixtures")
            elif text.startswith("/puan"):
                self._handle_view(chat_id, "standings")
            elif text.startswith("/ayarlar"):
                self._handle_view(chat_id, "settings")
            else:
                self._handle_view(chat_id, "menu")

        elif "callback_query" in upd:
            cq = upd["callback_query"]
            cq_id = cq.get("id", "")
            user_id = (cq.get("from") or {}).get("id")
            msg = cq.get("message") or {}
            chat_id = (msg.get("chat") or {}).get("id")
            message_id = msg.get("message_id")
            data = str(cq.get("data") or "")
            if not chat_id or not user_id:
                return

            self.answer_callback(cq_id)
            if not self._is_member_of_channel(user_id):
                t, kb = self._channel_gate_message()
                self.edit_or_send(chat_id, message_id, t, kb)
                return

            self._handle_view(chat_id, data, message_id=message_id)

    def run_forever(self) -> None:
        logger.info("Telegram bot polling başlatıldı...")
        while True:
            try:
                res = self._call(
                    "getUpdates",
                    {"offset": self.offset, "timeout": 25, "allowed_updates": ["message", "callback_query"]},
                    timeout=35,
                )
                if not res.get("ok"):
                    logger.warning("getUpdates uyarısı: %s", res)
                    time.sleep(3)
                    continue
                for upd in res.get("result") or []:
                    self.offset = max(self.offset, upd.get("update_id", 0) + 1)
                    try:
                        self._process_update(upd)
                    except Exception as inner_exc:
                        logger.exception("Update işleme hatası: %s", inner_exc)
            except requests.RequestException as net_exc:
                logger.warning("Ağ hatası, tekrar deneniyor: %s", net_exc)
                time.sleep(4)
            except Exception as exc:
                logger.exception("Beklenmeyen döngü hatası: %s", exc)
                time.sleep(5)


# ==============================================================================
# 7. RENDER / UPTIMEROBOT SAĞLIK SUNUCUSU
# ==============================================================================

class _HealthHandler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        body = b"Super Lig Analiz Botu Aktif"
        self.send_response(200)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: Any) -> None:
        return  # Konsolu gereksiz ping loglarıyla doldurma


def start_health_server() -> None:
    port = safe_int(os.getenv("PORT", "10000"), 10000)
    server = HTTPServer(("0.0.0.0", port), _HealthHandler)
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    logger.info("Sağlık sunucusu %d portunda dinliyor.", port)


# ==============================================================================
# 8. ÖRNEK SİMÜLASYON TESTİ (--demo) — GERÇEK SKOR DEĞİLDİR!
# ==============================================================================

def run_demo() -> None:
    print("=== ÖRNEK SİMÜLASYON VERİSİ (gerçek maç skorları değildir) ===")
    print("Amaç: Kasımpaşa'nın alt sıradaki rakipleri yenmesinin Galatasaray")
    print("      karşısındaki şansını yapay şişirmediğini doğrulamak.\n")

    sample_teams = [
        TeamStats("1", "Galatasaray", 1, 16, 13, 2, 1, 41, 13, 41, 8, 7, 1, 0, 23, 5, 8, 6, 1, 1, 18, 8),
        TeamStats("2", "Fenerbahçe", 2, 16, 12, 3, 1, 38, 14, 39, 8, 7, 1, 0, 22, 6, 8, 5, 2, 1, 16, 8),
        TeamStats("3", "Beşiktaş", 4, 16, 9, 4, 3, 28, 18, 31, 8, 5, 2, 1, 16, 8, 8, 4, 2, 2, 12, 10),
        TeamStats("4", "Kasımpaşa", 10, 16, 6, 4, 6, 22, 24, 22, 8, 4, 1, 3, 13, 11, 8, 2, 3, 3, 9, 13),
        TeamStats("5", "Eyüpspor", 16, 16, 3, 4, 9, 14, 28, 13, 8, 2, 2, 4, 8, 12, 8, 1, 2, 5, 6, 16),
        TeamStats("6", "Alt Sıra A", 17, 16, 2, 4, 10, 12, 30, 10, 8, 1, 2, 5, 7, 14, 8, 1, 2, 5, 5, 16),
        TeamStats("7", "Alt Sıra B", 18, 16, 2, 3, 11, 10, 32, 9, 8, 1, 2, 5, 6, 15, 8, 1, 1, 6, 4, 17),
    ]
    analyzer = SuperLigAnalyzer()
    smap = analyzer.compute_base_strengths(sample_teams)

    # Kasımpaşa son 5 maçta alt sıradaki takımlara 5'te 5 yaptı varsayımı:
    kasimpasa_last5 = [
        PastMatch("20.12.2026", "5", "Eyüpspor", True, 2, 0, 1, 0),
        PastMatch("13.12.2026", "6", "Alt Sıra A", False, 1, 0, 0, 0),
        PastMatch("06.12.2026", "7", "Alt Sıra B", True, 3, 1, 1, 0),
        PastMatch("29.11.2026", "5", "Eyüpspor", False, 2, 1, 1, 1),
        PastMatch("22.11.2026", "6", "Alt Sıra A", True, 1, 0, 0, 0),
    ]
    gs_last5 = [
        PastMatch("20.12.2026", "2", "Fenerbahçe", True, 2, 1, 1, 0),
        PastMatch("13.12.2026", "3", "Beşiktaş", False, 1, 1, 0, 1),
        PastMatch("06.12.2026", "4", "Kasımpaşa", True, 3, 1, 2, 0),
        PastMatch("29.11.2026", "5", "Eyüpspor", False, 2, 0, 1, 0),
        PastMatch("22.11.2026", "3", "Beşiktaş", True, 2, 0, 1, 0),
    ]

    neutral_inj = analyzer.summarize_injuries([], source_name="demo", data_available=False)

    # Karşılaştırma 1: Kasımpaşa vs Galatasaray (GS ev sahibi)
    res_vs_gs = analyzer.analyze_match(
        smap["1"], smap["4"], smap, gs_last5, kasimpasa_last5, neutral_inj, neutral_inj
    )
    print(f"[Senaryo 1] Galatasaray vs Kasımpaşa (Kasımpaşa alt takımlara 5'te 5!)")
    print(f"  Baz güç: GS {res_vs_gs.home.standings_score} | Kasımpaşa {res_vs_gs.away.standings_score}")
    print(f"  Rakip ağırlıklı son 5 (GS'ye karşı): Kasımpaşa = {res_vs_gs.away.weighted_form.score_100:.1f} (sapma {res_vs_gs.away.weighted_form.delta:+.3f})")
    print(f"  Eyüp maçı önem katsayısı: x{res_vs_gs.away.weighted_form.evaluations[0].relevance:.2f} | Etki: {res_vs_gs.away.weighted_form.evaluations[0].effective_contribution:+.3f}")
    print(f"  MS -> 1: {format_pct(res_vs_gs.markets.ms_1)} | X: {format_pct(res_vs_gs.markets.ms_x)} | 2: {format_pct(res_vs_gs.markets.ms_2)}")
    print(f"  KG Var: {format_pct(res_vs_gs.markets.kg_var)} | 2.5 Üst: {format_pct(res_vs_gs.markets.ou_25_over)} | İY 0.5 Üst: {format_pct(res_vs_gs.markets.ht_05_over)}\n")

    # Karşılaştırma 2: Aynı Kasımpaşa 5'te 5'i güçlü rakipleri yenerek yapmış olsaydı!
    kasimpasa_strong_last5 = [
        PastMatch("20.12.2026", "2", "Fenerbahçe", True, 2, 1, 1, 0),
        PastMatch("13.12.2026", "3", "Beşiktaş", False, 2, 0, 1, 0),
        PastMatch("06.12.2026", "2", "Fenerbahçe", False, 1, 0, 0, 0),
        PastMatch("29.11.2026", "3", "Beşiktaş", True, 3, 1, 1, 0),
        PastMatch("22.11.2026", "2", "Fenerbahçe", True, 1, 0, 0, 0),
    ]
    res_strong = analyzer.analyze_match(
        smap["1"], smap["4"], smap, gs_last5, kasimpasa_strong_last5, neutral_inj, neutral_inj
    )
    print(f"[Senaryo 2] Aynı 5'te 5 FB/BJK'ye karşı yapılsaydı:")
    print(f"  Rakip ağırlıklı son 5 (GS'ye karşı): Kasımpaşa = {res_strong.away.weighted_form.score_100:.1f} (sapma {res_strong.away.weighted_form.delta:+.3f})")
    print(f"  FB maçı önem katsayısı: x{res_strong.away.weighted_form.evaluations[0].relevance:.2f} | Etki: {res_strong.away.weighted_form.evaluations[0].effective_contribution:+.3f}")
    print(f"  MS -> 1: {format_pct(res_strong.markets.ms_1)} | X: {format_pct(res_strong.markets.ms_x)} | 2: {format_pct(res_strong.markets.ms_2)}")

    # Karşılaştırma 3: Kasımpaşa evinde Eyüpspor'u konuk etse (aynı 5'te 5 ile)
    eyup_last5 = [
        PastMatch("20.12.2026", "4", "Kasımpaşa", False, 0, 2, 0, 1),
        PastMatch("13.12.2026", "1", "Galatasaray", True, 1, 3, 0, 2),
        PastMatch("06.12.2026", "6", "Alt Sıra A", True, 1, 1, 0, 0),
        PastMatch("29.11.2026", "7", "Alt Sıra B", False, 0, 1, 0, 0),
        PastMatch("22.11.2026", "3", "Beşiktaş", True, 0, 2, 0, 1),
    ]
    res_vs_eyup = analyzer.analyze_match(
        smap["4"], smap["5"], smap, kasimpasa_last5, eyup_last5, neutral_inj, neutral_inj
    )
    print(f"\n[Senaryo 3] Kasımpaşa vs Eyüpspor (aynı Kasımpaşa formu):")
    print(f"  Rakip ağırlıklı son 5 (Eyüp'e karşı): Kasımpaşa = {res_vs_eyup.home.weighted_form.score_100:.1f} (sapma {res_vs_eyup.home.weighted_form.delta:+.3f})")
    print(f"  MS -> 1: {format_pct(res_vs_eyup.markets.ms_1)} | X: {format_pct(res_vs_eyup.markets.ms_x)} | 2: {format_pct(res_vs_eyup.markets.ms_2)}")


def main() -> None:
    if "--demo" in sys.argv:
        run_demo()
        return

    token = (os.getenv("TELEGRAM_BOT_TOKEN") or os.getenv("BOT_TOKEN") or "").strip()
    if not token:
        print("HATA: TELEGRAM_BOT_TOKEN (veya BOT_TOKEN) ortam değişkeni tanımlı değil.")
        print("Örnek simülasyon testi için: python bot.py --demo")
        sys.exit(1)

    api_football_key = os.getenv("API_FOOTBALL_KEY", "").strip()
    required_channel = os.getenv("REQUIRED_CHANNEL", "").strip()

    start_health_server()
    data_client = SuperLigDataClient(api_football_key=api_football_key)
    bot = TelegramBot(token=token, data_client=data_client, required_channel=required_channel)
    bot.run_forever()


if __name__ == "__main__":
    main()
