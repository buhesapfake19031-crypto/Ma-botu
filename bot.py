#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Süper Lig İddaa Analiz & Türkiye Kupon Kontrol Botu (bot.py)
------------------------------------------------------------
1) Maç Analizi (Sadece Türkiye Süper Lig - ESPN tur.1):
     - Puan Durumu (Baz Güç Çıpası)      : %35
     - Ev / Deplasman Performansı         : %25
     - Rakip Ağırlıklı Son 5 Maç Formu   : %25
     - Sakatlık ve Cezalılar (Otomatik)   : %15
     - Marketler: MS, Çifte Şans, KG, İY, 1.5 / 2.5 / 3.5 Alt/Üst.

2) Kupon Kontrolü (API Anahtarsız / Ücretsiz):
     - İddaa kupon fotoğrafını yerel Tesseract OCR (tur+eng) ile okur.
     - Yedek olarak metin mesajıyla kupon kontrolünü de destekler.
     - Kapsam: Süper Lig, 1. Lig, 2. Lig ve Ziraat Türkiye Kupası.
       (3. Lig ve Avrupa / yabancı ligler kapsam dışıdır.)
     - Kaynaklar: ESPN public API (Süper Lig skor + varsa korner/kart) ve
       TFF herkese açık maç/sonuç sayfaları (Süper Lig yedek, 1. Lig, 2. Lig,
       Ziraat Türkiye Kupası + gol dakikalarından İY + kartlar).
     - Desteklenen tercihler: MS, Çifte Şans, KG, Alt/Üst (toplam/ev/dep),
       İY, İY Çifte Şans, İY Alt/Üst, İY KG, İY/MS, Handikap (HMS),
       Korner, Kart (sarı/kırmızı/toplam), Tek/Çift, Maç Skoru.
     - Ücretsiz kaynakta korner/kart verisi bulunamayan maçlar yanlış "yattı"
       olarak işaretlenmez; "Veri bulunamadı" olarak raporlanır.

Ortam Değişkenleri (Render -> Environment):
  - TELEGRAM_BOT_TOKEN  : Telegram BotFather token (bot modu için zorunlu)
  - API_FOOTBALL_KEY    : (Opsiyonel) Süper Lig sakatlık/cezalı verisi için API-Football anahtarı
  - REQUIRED_CHANNEL    : (Opsiyonel) Zorunlu kanal kullanıcı adı, örn: @mac_analiz_tr
  - PORT                : (Opsiyonel) Render sağlık kontrol portu (varsayılan: 10000)

Çalıştırma:
  - Analiz demo testi (internetsiz):       python bot.py --demo
  - Kupon kontrol demo testi (internetsiz): python bot.py --coupon-demo
  - Telegram bot modu (Render / yerel):    python bot.py
"""

from __future__ import annotations

import difflib
import gc
import html
import io
import logging
import math
import os
import re
import sys
import threading
import time
import unicodedata
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urljoin

import requests

# Opsiyonel ama kupon kontrolü için önerilen ücretsiz kütüphaneler
try:
    from bs4 import BeautifulSoup
    HAS_BS4 = True
except ImportError:
    BeautifulSoup = None  # type: ignore
    HAS_BS4 = False

try:
    from PIL import Image, ImageFilter, ImageOps, ImageStat
    HAS_PIL = True
except ImportError:
    Image = None  # type: ignore
    ImageFilter = None  # type: ignore
    ImageOps = None  # type: ignore
    ImageStat = None  # type: ignore
    HAS_PIL = False

try:
    import pytesseract
    HAS_PYTESSERACT = True
except ImportError:
    pytesseract = None  # type: ignore
    HAS_PYTESSERACT = False


# ==============================================================================
# 1. AYARLAR, AĞIRLIKLAR VE ÖZEL ALGORİTMA PARAMETRELERİ
# ==============================================================================

WEIGHTS: Dict[str, float] = {
    "standings": 0.35,      # Puan durumu (temel seviye / güç çıpası)
    "home_away": 0.25,      # İç saha / dış saha ayrımı
    "weighted_form": 0.25,  # Rakip ağırlıklı son 5 maç formu
    "injuries": 0.15,       # Sakatlık ve cezalılar (otomatik)
}

RECENCY_WEIGHTS: List[float] = [1.00, 0.90, 0.80, 0.70, 0.60]

INJURY_ROLE_IMPACT: Dict[str, float] = {
    "goalkeeper": 0.090,
    "forward": 0.075,
    "attacker": 0.075,
    "midfielder": 0.055,
    "defender": 0.055,
    "default": 0.040,
}
MAX_TOTAL_INJURY_PENALTY = 0.35
QUESTIONABLE_MULTIPLIER = 0.45

SURPRISE_SCALE = 24.0
TIER_RELEVANCE_EXPONENT = 1.9
RELEVANCE_MIN_POSITIVE = 0.04
RELEVANCE_MAX_POSITIVE = 1.25
GD_BONUS_PER_GOAL = 0.12
GD_BONUS_CAP = 0.36

DEFAULT_LEAGUE_HOME_GOALS = 1.50
DEFAULT_LEAGUE_AWAY_GOALS = 1.18
FIRST_HALF_SHARE_DEFAULT = 0.44
POISSON_MAX_GOALS = 8
HOME_AWAY_SHRINKAGE_GAMES = 4.0
FORM_LAMBDA_SENSITIVITY = 0.16
COMPOSITE_LAMBDA_SENSITIVITY = 0.24

LAST_N_MATCHES = 5
UPCOMING_DAYS = 14
CACHE_TTL_SECONDS = 600
COUPON_CACHE_TTL_SECONDS = 120   # Canlı skorlar taze kalsın (2 dk)
REQUEST_TIMEOUT = 15
MAX_IMAGE_BYTES = 12 * 1024 * 1024
ESPN_LEAGUE_SLUG = "tur.1"
API_FOOTBALL_SUPERLIG_ID = 203

# İzin verilen Türkiye turnuvaları (TFF varsayılan sayfa ID'leri)
TFF_BASE_URL = "https://www.tff.org"
TFF_COMPETITION_PAGES: Dict[str, str] = {
    "Süper Lig": "https://www.tff.org/default.aspx?pageID=198",
    "1. Lig": "https://www.tff.org/default.aspx?pageID=142",
    "2. Lig": "https://www.tff.org/default.aspx?pageID=976",
    "Ziraat Türkiye Kupası": "https://www.tff.org/default.aspx?pageID=288",
}

ISTANBUL_TZ = timezone(timedelta(hours=3))

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
)
logger = logging.getLogger("superlig_bot")


# ==============================================================================
# 2. YARDIMCI FONKSİYONLAR & ANALİZ VERİ MODELLERİ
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
        if isinstance(val, str):
            val = val.replace(",", ".").strip()
        return float(val)
    except (TypeError, ValueError):
        return default


def safe_int(val: Any, default: int = 0) -> int:
    try:
        if val is None or val == "":
            return default
        if isinstance(val, str):
            val = val.replace(",", ".").strip()
        return int(round(float(val)))
    except (TypeError, ValueError):
        return default


def current_superlig_season(dt: Optional[datetime] = None) -> int:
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


def check_ocr_runtime() -> Tuple[bool, str]:
    """Tesseract OCR ve Türkçe dil paketi kullanılabilirliğini kontrol eder."""
    if not HAS_PIL:
        return False, "Pillow yüklü değil"
    if not HAS_PYTESSERACT:
        return False, "pytesseract yüklü değil"
    try:
        langs = pytesseract.get_languages(config="")
        if "tur" in langs:
            return True, "tur+eng" if "eng" in langs else "tur"
        if "eng" in langs:
            return True, "eng"
        return False, "Tesseract dil paketi bulunamadı"
    except Exception as exc:
        return False, f"Tesseract erişilemedi ({exc.__class__.__name__})"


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
    base_strength: float = 50.0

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
    date: str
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
    status: str = "Out"
    reason: str = ""
    source: str = ""


@dataclass
class InjurySummary:
    players: List[InjuryInfo] = field(default_factory=list)
    total_penalty: float = 0.0
    atk_mult: float = 1.0
    def_mult: float = 1.0
    score_100: float = 100.0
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
    delta: float
    score_100: float
    raw_wins: int
    raw_draws: int
    raw_losses: int
    ht_share: float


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
    highlights: List[Tuple[str, float, str]]
    overall_confidence: str
    warnings: List[str]
    league_avg_home: float
    league_avg_away: float


# ==============================================================================
# 3. ÖZEL ALGORİTMA VE POISSON ANALİZ MOTORU (MEVCUT BOT)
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
        if not standings:
            return {}

        def raw_power(t: TeamStats) -> float:
            win_rate = t.wins / t.played if t.played > 0 else 0.33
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

        rel_ppg = clamp(sp_ppg / 3.0, 0.0, 1.0)
        rel_gd = clamp((sp_gd_pg + 2.5) / 5.0, 0.0, 1.0)
        rel_vs_ref = clamp((sp_ppg - league_ppg_ref + 1.5) / 3.0, 0.0, 1.0)
        split_score = 18.0 + (0.45 * rel_ppg + 0.30 * rel_gd + 0.25 * rel_vs_ref) * 76.0

        w = sp_p / (sp_p + HOME_AWAY_SHRINKAGE_GAMES)
        blended = w * split_score + (1.0 - w) * team.base_strength
        return round(clamp(blended, 10.0, 96.0), 2)

    def _estimate_ht_share(self, matches: List[PastMatch]) -> float:
        total_ht = 0
        total_ft = 0
        for m in matches:
            if m.ht_goals_for is not None and m.ht_goals_against is not None:
                total_ht += m.ht_goals_for + m.ht_goals_against
                total_ft += m.goals_for + m.goals_against
        if total_ft >= 6:
            observed = clamp(total_ht / total_ft, 0.28, 0.62)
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

            venue_adj = 4.0 if m.is_home else -4.0
            expected = math.tanh(((own_s + venue_adj) - opp_s) / SURPRISE_SCALE)
            surprise = actual - expected

            ratio_vs_target = opp_s / max(target_s, 15.0)
            if surprise >= 0:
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

        h_st = home_team.base_strength
        a_st = away_team.base_strength

        h_ha = self.compute_home_away_score(home_team, True, standings_map)
        a_ha = self.compute_home_away_score(away_team, False, standings_map)

        h_form = self.evaluate_last_5(home_team, home_last_5, standings_map, away_team)
        a_form = self.evaluate_last_5(away_team, away_last_5, standings_map, home_team)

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
# 4. OTOMATİK VERİ ÇEKME KATMANI (SÜPER LİG ANALİZİ)
# ==============================================================================

class SuperLigDataClient:
    ESPN_BASE = "https://site.api.espn.com/apis/site/v2/sports/soccer"
    ESPN_V2_BASE = "https://site.api.espn.com/apis/v2/sports/soccer"
    APIFB_BASE = "https://v3.football.api-sports.io"

    def __init__(self, api_football_key: str = ""):
        self.api_football_key = api_football_key.strip()
        self._local = threading.local()
        self._cache: Dict[str, Tuple[float, Any]] = {}
        self._lock = threading.Lock()
        self._analyzer = SuperLigAnalyzer()

    def _get_session(self) -> requests.Session:
        sess = getattr(self._local, "session", None)
        if sess is None:
            sess = requests.Session()
            sess.headers.update({
                "User-Agent": "Mozilla/5.0 (compatible; SuperLigAnalizBot/2.0)",
                "Accept": "application/json",
            })
            self._local.session = sess
        return sess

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
        resp = self._get_session().get(url, params=params, headers=headers, timeout=REQUEST_TIMEOUT)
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
        return True

    def _get_team_schedule_matches(self, team_id: str, force_refresh: bool = False) -> Tuple[List[PastMatch], Dict[str, int]]:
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
# 5. KUPON KONTROL MODÜLÜ (ÜCRETSİZ TESSERACT OCR + ESPN + TFF)
#    Kapsam: Süper Lig, 1. Lig, 2. Lig, Ziraat Türkiye Kupası
#    Dışarıda: 3. Lig, Avrupa ve diğer yabancı ligler
# ==============================================================================

# Takım kısaltmaları ve İddaa/TFF yazım farkları
TEAM_ALIASES: Dict[str, str] = {
    "gs": "galatasaray",
    "g saray": "galatasaray",
    "gsaray": "galatasaray",
    "fb": "fenerbahce",
    "f bahce": "fenerbahce",
    "fbahce": "fenerbahce",
    "bjk": "besiktas",
    "ts": "trabzonspor",
    "t spor": "trabzonspor",
    "ibfk": "basaksehir",
    "bfk": "basaksehir",
    "basaksehir": "istanbul basaksehir",
    "rams basaksehir": "istanbul basaksehir",
    "gzt": "goztepe",
    "ksp": "kasimpasa",
    "ksm": "kasimpasa",
    "eyp": "eyupspor",
    "eyup": "eyupspor",
    "ikas eyupspor": "eyupspor",
    "ads": "adana demirspor",
    "a demirspor": "adana demirspor",
    "gfk": "gaziantep",
    "g antep": "gaziantep",
    "gantep": "gaziantep",
    "svs": "sivasspor",
    "sivas": "sivasspor",
    "kys": "kayserispor",
    "kayseri": "kayserispor",
    "kon": "konyaspor",
    "t konya": "konyaspor",
    "konya": "konyaspor",
    "ant": "antalyaspor",
    "antalya": "antalyaspor",
    "aly": "alanyaspor",
    "alanya": "alanyaspor",
    "rize": "rizespor",
    "c rizespor": "rizespor",
    "rzs": "rizespor",
    "hat": "hatayspor",
    "hatay": "hatayspor",
    "sam": "samsunspor",
    "samsun": "samsunspor",
    "bod": "bodrum",
    "bodrum fk": "bodrum",
    "bodrumspor": "bodrum",
    "koc": "kocaelispor",
    "kocaeli": "kocaelispor",
    "skr": "sakaryaspor",
    "sakarya": "sakaryaspor",
    "g birligi": "genclerbirligi",
    "gbirligi": "genclerbirligi",
    "gb": "genclerbirligi",
    "ank": "ankaragucu",
    "mke ankaragucu": "ankaragucu",
    "erz": "erzurumspor",
    "erzurum": "erzurumspor",
    "amed": "amed sportif",
    "amed sk": "amed sportif",
    "amed sf": "amed sportif",
    "f karagumruk": "fatih karagumruk",
    "karagumruk": "fatih karagumruk",
    "ist spor": "istanbulspor",
    "umraniye": "umraniyespor",
    "pendik": "pendikspor",
    "bandirma": "bandirmaspor",
    "bolu": "boluspor",
    "corum": "corum",
    "corum fk": "corum",
    "manisa": "manisa",
    "manisa fk": "manisa",
    "igdir": "igdir",
    "sanliurfa": "sanliurfaspor",
    "urfa": "sanliurfaspor",
    "esenler erok": "esenler erokspor",
    "erokspor": "esenler erokspor",
    "bursa": "bursaspor",
    "altay": "altay",
    "bucaspor": "bucaspor 1928",
    "menemen": "menemen",
    "kecioren": "ankara keciorengucu",
    "keciorengucu": "ankara keciorengucu",
    "y malatya": "yeni malatyaspor",
    "adanaspor": "adanaspor",
    "van spor": "vanspor",
    "vanspor": "vanspor",
    "elazig": "elazigspor",
    "68 aksaray": "68 aksaray",
    "aksaray": "68 aksaray",
}

# Temizlenecek şirket/sponsor/kulüp ekleri (sadece karşılaştırma için)
TEAM_NOISE_TOKENS = {
    "a", "s", "as", "sk", "fk", "jk", "fs", "sf", "fc", "spor", "kulubu",
    "futbol", "yatirim", "ortakligi", "faaliyetler", "faaliyetleri",
    "belediye", "ticaret", "ve", "rams", "trendyol", "nesine", "ikas",
    "tumosan", "corendon", "onvo", "bellona", "reeder", "atakas", "caykur",
    "net", "global", "emre", "gokdemir", "insaat", "alagoz", "holding",
    "siltaş", "siltas", "yapi", "geosis", "teksut", "ahlatci", "solwie",
    "energy", "u", "fit", "mke", "sipay", "ugur", "okullari", "kizilkaya",
    "tarim", "sms", "grup", "central", "hospital", "fit", "es", "en",
    "col", "se", "merkezefendi", "akdas", "motiwe", "birebim",
}

# Kesinlikle kapsam dışı bırakılacak başlık kelimeleri
OUT_OF_SCOPE_KEYWORDS = (
    "3. lig", "3 lig", "tff 3", "nesine 3",
    "premier lig", "premier league", "ingiltere", "championship", "league one",
    "la liga", "ispanya", "serie a", "serie b", "italya", "bundesliga", "almanya",
    "ligue 1", "ligue 2", "fransa", "eredivisie", "hollanda", "portekiz",
    "belcika", "iskocya", "avusturya", "isvicre", "yunanistan", "norvec",
    "isvec", "danimarka", "rusya", "ukrayna", "suudi", "mls", "brezilya",
    "arjantin", "meksika", "japonya", "uefa", "sampiyonlar ligi", "champions",
    "avrupa ligi", "europa league", "konferans ligi", "conference",
    "bal ligi", "bolgesel amator", "u19", "u21", "kadin", "kadinlar",
    "basketbol", "voleybol", "tenis", "hentbol",
)

ALLOWED_LEAGUE_KEYWORDS = (
    "super lig", "süper lig", "turkiye super", "trendyol super",
    "1. lig", "1 lig", "tff 1", "trendyol 1",
    "2. lig", "2 lig", "tff 2", "nesine 2",
    "turkiye kupasi", "ziraat", "ztk",
)

# OCR gürültüsü olarak atlanacak kupon üst/alt bilgi satırları
IGNORE_LINE_PATTERNS = re.compile(
    r"^(?:iddaa|kupon(?:um)?|kupon\s+detay|kupon\s+bedeli|toplam\s+oran|"
    r"maks(?:imum)?\.?\s*kazan|misli|kolon|mbs|sistem|tek\s+ma[cç]|"
    r"oynanan|kazand[iı]n|kaybetti|bekliyor|sonu[cç]land[iı]|durum|"
    r"tarih|saat|payla[sş]|tekrar\s+oyna|canl[iı]\s+takip|iptal|iade|"
    r"etkinlik|m[uü]sabaka|se[cç]im|tahmin|oranlar|vergiler|kazan[cç]|"
    r"barkod|seri\s*no|bayi\s*kodu|kupon\s*no|tutar|adet|bakiye|kupon\s*tuttu|"
    r"kupon\s*yatt[iı]|\d{8,}|₺\s*[\d.,]+|[\d.,]+\s*tl)\b",
    re.IGNORECASE,
)

# Market belirten anahtar kelimeler (satırın takım mı yoksa tercih mi olduğunu ayırt eder)
MARKET_HINT_RE = re.compile(
    r"(?:\bms\s*[102x]\b|\bi\.?y\.?\s*/?\s*m\.?s\.?\s*(?:[102x]/[102x])?|\bi\.?y\.?\s*[102x]\b|\b[1l]y\s*[102x]\b|"
    r"ma[cç]\s*sonucu|ilk\s*yar[iı]|[cç]ifte\s*[sş]ans|\b[cç][sş]\b|"
    r"kar[sş][iı]l[iı]kl[iı]\s*gol|\bkg\s*(?:var|yok)\b|alt\s*/?\s*[uü]st|"
    r"\b(?:alt|[uü]st)\b|handikap|\bhms\b|\bh[102x]\b|korner|"
    r"sar[iı]\s*kart|k[iı]rm[iı]z[iı]\s*kart|\bkart\b|"
    r"tek\s*/?\s*[cç]ift|ma[cç]\s*skoru|\bdnb\b|beraberlikte\s*iade|"
    r"ev\s*sahibi\s*\d|deplasman\s*\d|\b1x\b|\bx2\b|\b12\b|\b1-x\b|\bx-2\b)",
    re.IGNORECASE,
)

DATE_TOKEN_RE = re.compile(r"\b(\d{1,2})[./-](\d{1,2})(?:[./-](\d{2,4}))?\b")
TIME_TOKEN_RE = re.compile(r"\b([01]?\d|2[0-3]):([0-5]\d)\b")
ODD_TRAILING_RE = re.compile(r"(?:\s*(?:@|oran\s*[:=]?\s*)\d+[.,]\d{1,2}|\s+\d+[.,]\d{2})\s*$", re.IGNORECASE)
LEADING_CODE_RE = re.compile(r"^\s*(?:[#*•▪▸>-]\s*|\d{3,6}\s+|\d{1,2}[.)]\s+)")


def clean_team_for_match(name: str) -> Tuple[str, List[str]]:
    """Takım adını eşleştirme için normalize eder; alias ve gürültü temizliği uygular."""
    if not name:
        return "", []
    n = normalize_text(name)
    # Parantez içi (k) / (d) / lig / oran kalıntılarını at
    n = re.sub(r"\([^)]*\)", " ", n)
    n = re.sub(r"[^a-z0-9\s]", " ", n)
    n = " ".join(n.split())
    if not n:
        return "", []

    # Doğrudan alias eşleşmesi
    if n in TEAM_ALIASES:
        n = normalize_text(TEAM_ALIASES[n])

    tokens = n.split()
    filtered = [t for t in tokens if t not in TEAM_NOISE_TOKENS and not (len(t) == 1 and t.isalpha())]
    if not filtered:
        filtered = tokens

    joined = " ".join(filtered)
    if joined in TEAM_ALIASES:
        joined = normalize_text(TEAM_ALIASES[joined])
        filtered = joined.split()

    # Spor/1903/1905 vb. yaygın kuruluş yıllarını sadece başka token varsa temizle
    non_year = [t for t in filtered if not (t.isdigit() and 1880 <= int(t) <= 2015 and t not in ("1461", "1928", "1922", "1959", "68"))]
    if non_year:
        filtered = non_year
        joined = " ".join(filtered)

    return joined, filtered


def team_similarity(query_name: str, candidate_name: str) -> float:
    """İki Türk futbol takımı ismi arasında 0..1 arası benzerlik skoru."""
    q_str, q_toks = clean_team_for_match(query_name)
    c_str, c_toks = clean_team_for_match(candidate_name)
    if not q_str or not c_str:
        return 0.0
    if q_str == c_str:
        return 1.0

    # Kritik ayırt edici önlem: "1461 trabzon" ile "trabzonspor" karışmasın
    q_has_1461 = "1461" in q_toks
    c_has_1461 = "1461" in c_toks
    if q_has_1461 != c_has_1461:
        return 0.15

    # "adanaspor" ile "adana demirspor" karışmasın
    if ("demirspor" in q_toks) != ("demirspor" in c_toks) and ("adana" in q_str and "adana" in c_str):
        return 0.25

    # "bursaspor" ile "nilüfer bursa" vb. veya "beşiktaş" ile "başakşehir" ayrımı
    ratio = difflib.SequenceMatcher(None, q_str, c_str).ratio()

    # Kök karşılaştırması ("konyaspor" vs "konya")
    q_stem = re.sub(r"(?:spor|gucu|idman|yurdu)$", "", q_str.replace(" ", ""))
    c_stem = re.sub(r"(?:spor|gucu|idman|yurdu)$", "", c_str.replace(" ", ""))
    stem_ratio = difflib.SequenceMatcher(None, q_stem, c_stem).ratio() if q_stem and c_stem else 0.0

    # Token kapsama skoru (sponsor ön ekleri yüzünden)
    q_set, c_set = set(q_toks), set(c_toks)
    inter = len(q_set & c_set)
    overlap = inter / min(len(q_set), len(c_set)) if q_set and c_set else 0.0

    if len(q_stem) >= 4 and len(c_stem) >= 4 and (q_stem == c_stem):
        return 0.96

    if q_str in c_str or c_str in q_str:
        sub_bonus = 0.88 if min(len(q_str), len(c_str)) >= 4 else 0.55
    else:
        sub_bonus = 0.0

    # Aynı kök tokenı paylaşma bonusu ("konyaspor" in ["tumosan", "konyaspor"])
    tok_bonus = 0.0
    if overlap >= 1.0 and min(len(q_str), len(c_str)) >= 4:
        tok_bonus = 0.92
    elif inter >= 1 and overlap >= 0.5:
        tok_bonus = 0.72 * overlap

    return max(ratio, stem_ratio * 0.94, sub_bonus, tok_bonus)


@dataclass
class ParsedMarket:
    kind: str                   # ms, dc, btts, ou_goals, team_ou_goals, ht_ms, ht_dc, ht_ou_goals, ht_btts, ht_ft, handicap, ou_corners, team_ou_corners, ht_ou_corners, ou_cards, team_ou_cards, ou_yellow, red_card, odd_even, correct_score, dnb, unknown
    pick: str                   # '1', 'X', '2', '1X', 'X2', '12', 'var', 'yok', 'over', 'under', '1/1', 'tek', 'cift', '2-1', etc.
    line: Optional[float] = None
    handicap_home: Optional[float] = None  # HMS için ev sahibine uygulanan gol farkı (ör: 0:1 -> -1, 1:0 -> +1)
    side: Optional[str] = None  # 'home', 'away', 'total'
    raw_text: str = ""
    display_label: str = ""


@dataclass
class CouponSelection:
    home_raw: str
    away_raw: str
    market: ParsedMarket
    match_date_hint: Optional[datetime] = None
    league_hint: str = ""
    out_of_scope_reason: str = ""
    raw_block: str = ""


@dataclass
class CouponMatchData:
    source: str                 # 'ESPN', 'TFF'
    competition: str            # 'Süper Lig', '1. Lig', '2. Lig', 'Ziraat Türkiye Kupası'
    home_name: str
    away_name: str
    status: str                 # 'pre', 'in', 'post', 'postponed'
    status_detail: str = ""
    kickoff_utc: Optional[datetime] = None
    home_score: Optional[int] = None
    away_score: Optional[int] = None
    ht_home_score: Optional[int] = None
    ht_away_score: Optional[int] = None
    period: Optional[int] = None           # ESPN period (1=1Y, 2=2Y)
    corners_home: Optional[int] = None
    corners_away: Optional[int] = None
    yellow_home: Optional[int] = None
    yellow_away: Optional[int] = None
    red_home: Optional[int] = None
    red_away: Optional[int] = None
    event_id: str = ""
    detail_url: str = ""
    detail_loaded: bool = False

    @property
    def total_corners(self) -> Optional[int]:
        if self.corners_home is not None and self.corners_away is not None:
            return self.corners_home + self.corners_away
        return None

    @property
    def total_yellow(self) -> Optional[int]:
        if self.yellow_home is not None and self.yellow_away is not None:
            return self.yellow_home + self.yellow_away
        return None

    @property
    def total_red(self) -> Optional[int]:
        if self.red_home is not None and self.red_away is not None:
            return self.red_home + self.red_away
        return None

    @property
    def total_cards(self) -> Optional[int]:
        if self.yellow_home is not None and self.yellow_away is not None:
            rh = self.red_home or 0
            ra = self.red_away or 0
            return self.yellow_home + self.yellow_away + rh + ra
        return None

    @property
    def score_text(self) -> str:
        if self.home_score is None or self.away_score is None:
            return "- : -"
        base = f"{self.home_score}-{self.away_score}"
        if self.ht_home_score is not None and self.ht_away_score is not None:
            base += f" (İY: {self.ht_home_score}-{self.ht_away_score})"
        return base


@dataclass
class EvaluatedSelection:
    selection: CouponSelection
    match: Optional[CouponMatchData]
    outcome: str                # 'WON', 'LOST', 'LIVE', 'UPCOMING', 'UNKNOWN', 'OUT_OF_SCOPE', 'NOT_FOUND', 'POSTPONED'
    reason: str
    stat_note: str = ""


def _fix_ocr_market_typos(text: str) -> str:
    """Tesseract'ın İddaa kuponlarında sık yaptığı Türkçe karakter ve rakam hatalarını düzeltir."""
    t = text.replace("—", "-").replace("–", "-").replace("−", "-").replace("_", " ")
    t = t.replace("|", " | ")
    # Virgüllü ondalıkları noktaya çevir (oran ve alt/üst ayrımı öncesi)
    t = re.sub(r"(\d),(\d)", r"\1.\2", t)
    # Bitişik İY/MS, MS1, İY0, KGVAR, 2.5ÜST gibi yazımları ayır
    t = re.sub(r"\b[lIİi1][Yy]\s*/\s*[Mm][S5](?=[102xX\s:/-]|$)", "İY/MS ", t)
    t = re.sub(r"\b[lIİi1][Yy](?=\s*[102xX](?:\b|$))", "İY ", t)
    t = re.sub(r"\b[lIİi][Yy]\b", "İY", t)
    t = re.sub(r"\b1[Yy]\b", "İY", t)
    t = re.sub(r"\b[Mm][S5](?=[102xX](?:\b|$))", "MS ", t)
    t = re.sub(r"\b[Mm][S5]\b", "MS", t)
    t = re.sub(r"\b[Kk][G6](?=(?:var|yok)\b)", "KG ", t, flags=re.IGNORECASE)
    t = re.sub(r"\bK6\b", "KG", t)
    t = re.sub(r"(\d(?:\.5)?)\s*([uüo0][s5]t|alt|a1t)\b", r"\1 \2", t, flags=re.IGNORECASE)
    t = re.sub(r"\b[UÜO0]5T\b", "ÜST", t, flags=re.IGNORECASE)
    t = re.sub(r"\bOST\b", "ÜST", t)
    t = re.sub(r"\bA1T\b", "ALT", t)
    return " ".join(t.split())


def _normalize_side_code(tok: str) -> Optional[str]:
    """İddaa'nın '0' = beraberlik kuralını da destekleyerek taraf kodu döndürür."""
    c = tok.strip().upper()
    if c == "1":
        return "1"
    if c in ("0", "X"):
        return "X"
    if c == "2":
        return "2"
    return None


def _parse_dc_code(raw: str) -> Optional[str]:
    c = re.sub(r"[\s\-_/]+", "", raw.upper())
    c = c.replace("0", "X")
    if set(c) == {"1", "X"} and len(c) == 2:
        return "1X"
    if set(c) == {"X", "2"} and len(c) == 2:
        return "X2"
    if set(c) == {"1", "2"} and len(c) == 2:
        return "12"
    return None


def parse_market_text(raw_market: str) -> ParsedMarket:
    """İddaa ve kısa metin formatındaki bahis tercihlerini yapısal ParsedMarket nesnesine çevirir."""
    fixed = _fix_ocr_market_typos(raw_market)
    # Sondaki bahis oranını temizle (ör: "MS 1 1.85" veya "KG Var @ 1.72")
    cleaned = ODD_TRAILING_RE.sub("", fixed).strip()
    # Eğer iki nokta varsa etiket ve seçim kısmını ayır (örn: "2.5 Alt/Üst : Üst")
    label_part = cleaned
    pick_part = ""
    if ":" in cleaned:
        left, right = cleaned.rsplit(":", 1)
        # "0:1" gibi handikap skoru içinde ":" olabilir, onu bölme
        if not (re.search(r"\d$", left.strip()) and re.match(r"^\d", right.strip())):
            label_part = left.strip()
            pick_part = ODD_TRAILING_RE.sub("", right.strip()).strip()
        else:
            pick_part = ""

    norm_full = normalize_text(cleaned)
    norm_label = normalize_text(label_part)
    norm_pick = normalize_text(pick_part) if pick_part else ""

    # Seçimde Alt/Üst ya da Var/Yok aranırken önce ":" sonrasına, yoksa son geçen token'a bak
    def pick_over_under() -> Optional[str]:
        if norm_pick:
            if re.search(r"\b(ust|over)\b", norm_pick):
                return "over"
            if re.search(r"\b(alt|under)\b", norm_pick):
                return "under"
        hits = list(re.finditer(r"\b(ust|over|alt|under)\b", norm_full))
        if hits:
            last = hits[-1].group(1)
            return "over" if last in ("ust", "over") else "under"
        return None

    def pick_var_yok() -> Optional[str]:
        if norm_pick:
            if re.search(r"\b(var|evet|olur)\b", norm_pick):
                return "var"
            if re.search(r"\b(yok|hayir|olmaz)\b", norm_pick):
                return "yok"
        hits = list(re.finditer(r"\b(var|yok|evet|hayir)\b", norm_full))
        if hits:
            last = hits[-1].group(1)
            return "var" if last in ("var", "evet") else "yok"
        return None

    def extract_line(default_line: Optional[float] = None) -> Optional[float]:
        # Önce X.5 formatındaki çizgiyi ara (gol/korner/kart çizgileri)
        m_half = re.search(r"\b(\d{1,2}\.5)\b", label_part) or re.search(r"\b(\d{1,2}\.5)\b", cleaned)
        if m_half:
            return float(m_half.group(1))
        m_int = re.search(r"\b([0-9]|1[0-5])\s*(?:alt|ust|over|under)", norm_full)
        if m_int:
            return float(m_int.group(1)) + 0.5
        return default_line

    is_ht = bool(re.search(r"\b(iy|ilk yari|1\.?\s*yari|1y)\b", norm_label))
    is_home_side = bool(re.search(r"\b(ev|ev sahibi|1\.?\s*takim)\b", norm_label))
    is_away_side = bool(re.search(r"\b(dep|deplasman|misafir|2\.?\s*takim)\b", norm_label))
    side = "home" if is_home_side else ("away" if is_away_side else "total")

    # 1) İY/MS (ör. "İY/MS 1/1", "İlk Yarı / Maç Sonucu: 0/2")
    if re.search(r"(iy\s*/\s*ms|ilk yari\s*/?\s*mac sonucu)", norm_full):
        source = pick_part if pick_part else cleaned
        m_hf = re.search(r"\b([102xX])\s*/\s*([102xX])\b", source)
        if m_hf:
            p1 = _normalize_side_code(m_hf.group(1))
            p2 = _normalize_side_code(m_hf.group(2))
            if p1 and p2:
                code = f"{p1}/{p2}"
                return ParsedMarket("ht_ft", code, raw_text=cleaned, display_label=f"İY/MS {code}")

    # Doğrudan "1/1", "0/2", "X/1" gibi kısa İY/MS formatı
    m_bare_hf = re.search(r"^\s*([102xX])\s*/\s*([102xX])\s*$", cleaned)
    if m_bare_hf:
        p1 = _normalize_side_code(m_bare_hf.group(1))
        p2 = _normalize_side_code(m_bare_hf.group(2))
        if p1 and p2:
            code = f"{p1}/{p2}"
            return ParsedMarket("ht_ft", code, raw_text=cleaned, display_label=f"İY/MS {code}")

    # 2) Handikaplı Maç Sonucu (İddaa HMS: "(0:1) : 1" veya "H1 (-1)" veya "HMS 1 (-1)")
    if re.search(r"(handikap|\bhms\b|\bh[102x]\b)", norm_full):
        h_home: Optional[float] = None
        # (a:b) skoru: İddaa'da (0:1) -> ev sahibi -1 ile başlar, (1:0) -> ev sahibi +1
        m_hscore = re.search(r"\(?\s*(\d)\s*:\s*(\d)\s*\)?", cleaned)
        m_hsigned = re.search(r"\(?\s*([+-]\s*\d(?:\.5)?)\s*\)?", cleaned)
        if m_hscore and "handikap" in norm_full or (m_hscore and "hms" in norm_full):
            ha, hb = int(m_hscore.group(1)), int(m_hscore.group(2))
            h_home = float(ha - hb)
        elif m_hsigned:
            h_home = float(m_hsigned.group(1).replace(" ", ""))
        else:
            h_home = -1.0  # varsayılan verilmemişse -1 (kullanıcıya gösterilir)

        pick_tok: Optional[str] = None
        if norm_pick:
            m_pk = re.search(r"\b([102x])\b", norm_pick)
            if m_pk:
                pick_tok = _normalize_side_code(m_pk.group(1))
        if not pick_tok:
            m_hshort = re.search(r"\bh([102x])\b", norm_full)
            if m_hshort:
                pick_tok = _normalize_side_code(m_hshort.group(1))
                # "H2 (-1)" genelde deplasman -1 olarak yazılır; ama "(a:b)" yoksa işaret kontrolü
                if pick_tok == "2" and m_hsigned and h_home is not None and h_home < 0 and "hms" not in norm_full and "handikap" not in norm_full:
                    # "H2 (-1)" => deplasman -1 yani ev sahibine +1
                    h_home = -h_home
            else:
                m_end = re.search(r"(?:^|\s)([102xX])\s*$", cleaned)
                if m_end:
                    pick_tok = _normalize_side_code(m_end.group(1))
        if pick_tok and h_home is not None:
            sign = f"{h_home:+g}"
            return ParsedMarket(
                kind="handicap",
                pick=pick_tok,
                handicap_home=h_home,
                side="home",
                raw_text=cleaned,
                display_label=f"Handikap ({sign}) {pick_tok}",
            )

    # 3) Kırmızı Kart Var/Yok veya Alt/Üst
    if "kirmizi" in norm_full and "kart" in norm_full:
        vy = pick_var_yok()
        if vy:
            lbl = "Var" if vy == "var" else "Yok"
            return ParsedMarket("red_card", vy, line=0.5, side="total", raw_text=cleaned, display_label=f"Kırmızı Kart {lbl}")
        ou = pick_over_under()
        line = extract_line(0.5)
        if ou and line is not None:
            lbl = "Üst" if ou == "over" else "Alt"
            return ParsedMarket("red_card", ou, line=line, side="total", raw_text=cleaned, display_label=f"Kırmızı Kart {line:g} {lbl}")

    # 4) Sarı Kart Alt/Üst
    if "sari" in norm_full and "kart" in norm_full:
        ou = pick_over_under()
        line = extract_line()
        if ou and line is not None:
            lbl = "Üst" if ou == "over" else "Alt"
            s_lbl = "Ev " if side == "home" else ("Dep " if side == "away" else "")
            return ParsedMarket("ou_yellow", ou, line=line, side=side, raw_text=cleaned, display_label=f"{s_lbl}Sarı Kart {line:g} {lbl}")

    # 5) Toplam / Ev / Dep Kart Alt/Üst
    if "kart" in norm_full:
        ou = pick_over_under()
        line = extract_line()
        if ou and line is not None:
            lbl = "Üst" if ou == "over" else "Alt"
            if side == "home":
                return ParsedMarket("team_ou_cards", ou, line=line, side="home", raw_text=cleaned, display_label=f"Ev Kart {line:g} {lbl}")
            if side == "away":
                return ParsedMarket("team_ou_cards", ou, line=line, side="away", raw_text=cleaned, display_label=f"Dep Kart {line:g} {lbl}")
            return ParsedMarket("ou_cards", ou, line=line, side="total", raw_text=cleaned, display_label=f"Kart {line:g} {lbl}")

    # 6) Korner Alt/Üst
    if "korner" in norm_full:
        ou = pick_over_under()
        line = extract_line()
        if ou and line is not None:
            lbl = "Üst" if ou == "over" else "Alt"
            if is_ht:
                return ParsedMarket("ht_ou_corners", ou, line=line, side=side, raw_text=cleaned, display_label=f"İY Korner {line:g} {lbl}")
            if side == "home":
                return ParsedMarket("team_ou_corners", ou, line=line, side="home", raw_text=cleaned, display_label=f"Ev Korner {line:g} {lbl}")
            if side == "away":
                return ParsedMarket("team_ou_corners", ou, line=line, side="away", raw_text=cleaned, display_label=f"Dep Korner {line:g} {lbl}")
            return ParsedMarket("ou_corners", ou, line=line, side="total", raw_text=cleaned, display_label=f"Korner {line:g} {lbl}")

    # 7) Karşılıklı Gol (KG / İY KG)
    if re.search(r"(\bkg\b|karsilikli gol|karsilikli)", norm_full):
        vy = pick_var_yok()
        if vy:
            lbl = "Var" if vy == "var" else "Yok"
            if is_ht:
                return ParsedMarket("ht_btts", vy, raw_text=cleaned, display_label=f"İY KG {lbl}")
            return ParsedMarket("btts", vy, raw_text=cleaned, display_label=f"KG {lbl}")

    # 8) Çifte Şans (İY veya MS)
    if re.search(r"(cifte sans|\bcs\b)", norm_full):
        src = pick_part if pick_part else cleaned
        m_dc = re.search(r"\b(1\s*[-/]?\s*[xX0]|[xX0]\s*[-/]?\s*2|1\s*[-/]?\s*2)\b", src)
        if m_dc:
            dc_code = _parse_dc_code(m_dc.group(1))
            if dc_code:
                prefix = "İY ÇŞ" if is_ht else "Çifte Şans"
                kind = "ht_dc" if is_ht else "dc"
                return ParsedMarket(kind, dc_code, raw_text=cleaned, display_label=f"{prefix} {dc_code}")

    # Kısa doğrudan Çifte Şans ("1X", "X2", "12", "İY 1X")
    m_short_dc = re.search(r"(?:^|\s)(1x|x2|12|1-x|x-2|1-2)(?:\s|$)", norm_full)
    if m_short_dc:
        dc_code = _parse_dc_code(m_short_dc.group(1))
        if dc_code:
            prefix = "İY ÇŞ" if is_ht else "Çifte Şans"
            kind = "ht_dc" if is_ht else "dc"
            return ParsedMarket(kind, dc_code, raw_text=cleaned, display_label=f"{prefix} {dc_code}")

    # 9) Beraberlikte İade (DNB)
    if re.search(r"(beraberlikte iade|\bdnb\b)", norm_full):
        src = norm_pick or norm_full
        m_p = re.search(r"\b([12])\b", src)
        if m_p:
            return ParsedMarket("dnb", m_p.group(1), raw_text=cleaned, display_label=f"Beraberlikte İade {m_p.group(1)}")

    # 10) Maç Skoru (ör. "Maç Skoru: 2-1", "Skor 1-0")
    if "skor" in norm_full:
        src = pick_part or cleaned
        m_sc = re.search(r"\b(\d)\s*[-:]\s*(\d)\b", src)
        if m_sc:
            sc_str = f"{m_sc.group(1)}-{m_sc.group(2)}"
            return ParsedMarket("correct_score", sc_str, raw_text=cleaned, display_label=f"Skor {sc_str}")

    # 11) Alt / Üst Gol (İY / Ev / Dep / Toplam)
    ou = pick_over_under()
    if ou:
        line = extract_line()
        if line is not None:
            lbl = "Üst" if ou == "over" else "Alt"
            if is_ht:
                return ParsedMarket("ht_ou_goals", ou, line=line, side=side, raw_text=cleaned, display_label=f"İY {line:g} {lbl}")
            if side == "home":
                return ParsedMarket("team_ou_goals", ou, line=line, side="home", raw_text=cleaned, display_label=f"Ev {line:g} {lbl}")
            if side == "away":
                return ParsedMarket("team_ou_goals", ou, line=line, side="away", raw_text=cleaned, display_label=f"Dep {line:g} {lbl}")
            return ParsedMarket("ou_goals", ou, line=line, side="total", raw_text=cleaned, display_label=f"{line:g} {lbl}")

    # 12) Tek / Çift
    if re.search(r"(tek\s*/?\s*cift|\btek\b|\bcift\b)", norm_full) and "cifte" not in norm_full:
        src = norm_pick or norm_full
        hits = list(re.finditer(r"\b(tek|cift)\b", src))
        if hits:
            last = hits[-1].group(1)
            return ParsedMarket("odd_even", last, raw_text=cleaned, display_label=f"Toplam Gol {'Tek' if last == 'tek' else 'Çift'}")

    # 13) İlk Yarı Sonucu (İY 1 / İY X / İY 0 / İY 2)
    if is_ht:
        src = pick_part if pick_part else cleaned
        m_ht = re.search(r"(?:iy|yari)\s*[:=]?\s*([102xX])\b", src, re.IGNORECASE) or re.search(r"(?:^|\s)([102xX])\s*$", src)
        if m_ht:
            pk = _normalize_side_code(m_ht.group(1))
            if pk:
                return ParsedMarket("ht_ms", pk, raw_text=cleaned, display_label=f"İY {pk}")

    # 14) Maç Sonucu (MS 1 / MS X / MS 0 / MS 2)
    if re.search(r"(\bms\b|mac sonucu)", norm_full):
        src = pick_part if pick_part else cleaned
        m_ms = re.search(r"(?:ms|sonucu)\s*[:=]?\s*([102xX])\b", src, re.IGNORECASE) or re.search(r"(?:^|\s)([102xX])\s*$", src)
        if m_ms:
            pk = _normalize_side_code(m_ms.group(1))
            if pk:
                return ParsedMarket("ms", pk, raw_text=cleaned, display_label=f"MS {pk}")

    # 15) Tek başına "1", "0", "X", "2" (eğer başka etiket yoksa)
    if cleaned.strip().upper() in ("1", "0", "X", "2"):
        pk = _normalize_side_code(cleaned.strip())
        if pk:
            return ParsedMarket("ms", pk, raw_text=cleaned, display_label=f"MS {pk}")

    return ParsedMarket("unknown", "", raw_text=cleaned, display_label=cleaned[:40] or "Okunamadı")


def detect_league_scope(line: str) -> Tuple[str, str]:
    """(status, label) -> status in ('allowed', 'excluded', '')."""
    norm = normalize_text(line)
    if not norm:
        return "", ""
    for kw in OUT_OF_SCOPE_KEYWORDS:
        kw_n = normalize_text(kw)
        if kw_n and kw_n in norm:
            return "excluded", line.strip()[:45]
    for kw in ALLOWED_LEAGUE_KEYWORDS:
        kw_n = normalize_text(kw)
        if kw_n and kw_n in norm:
            return "allowed", line.strip()[:45]
    return "", ""


def _parse_date_from_text(text: str, ref_dt: Optional[datetime] = None) -> Optional[datetime]:
    now = ref_dt or datetime.now(ISTANBUL_TZ)
    low = normalize_text(text)
    if "dun" in low.split():
        return (now - timedelta(days=1)).replace(hour=12, minute=0, second=0, microsecond=0)
    if "bugun" in low.split():
        return now.replace(hour=12, minute=0, second=0, microsecond=0)
    m = DATE_TOKEN_RE.search(text)
    if not m:
        return None
    day, month = int(m.group(1)), int(m.group(2))
    year_raw = m.group(3)
    if not (1 <= day <= 31 and 1 <= month <= 12):
        return None
    if year_raw:
        year = int(year_raw)
        if year < 100:
            year += 2000
    else:
        year = now.year
        # Aralık sonunda Ocak tarihi veya Ocak başında Aralık tarihi geçişi
        if month == 12 and now.month == 1:
            year -= 1
        elif month == 1 and now.month == 12:
            year += 1
    try:
        return datetime(year, month, day, 12, 0, tzinfo=ISTANBUL_TZ)
    except ValueError:
        return None


def _split_inline_team_and_market(line: str) -> Optional[Tuple[str, str, str]]:
    """
    'Galatasaray - Fenerbahçe | MS 1' veya 'GS - FB KG Var' veya 'Bursaspor - Adana Demirspor 2.5 Üst'
    satırlarını (home, away, market_str) olarak böler.
    """
    work = LEADING_CODE_RE.sub("", line).strip()
    work = re.sub(r"^\d{1,2}[./-]\d{1,2}(?:[./-]\d{2,4})?\s+", "", work)
    work = re.sub(r"^\d{1,2}:\d{2}\s+", "", work)

    # Açık ayraç: '|'
    if "|" in work:
        parts = [p.strip() for p in work.split("|") if p.strip()]
        if len(parts) >= 2:
            team_part = parts[0]
            market_part = " ".join(parts[1:])
            m_vs = re.split(r"\s+(?:[-–—]|vs\.?|v)\s+|\s*[-–—]\s*", team_part, maxsplit=1, flags=re.IGNORECASE)
            if len(m_vs) == 2 and len(m_vs[0].strip()) >= 2 and len(m_vs[1].strip()) >= 2:
                return m_vs[0].strip(), m_vs[1].strip(), market_part
            return None

    # Takım ayırıcısını bul (' - ', ' – ', ' vs ', ' v ')
    m_sep = re.search(r"(.{2,35}?)(?:\s+[-–—]\s+|\s+vs\.?\s+|\s+v\s+|(?<=[A-Za-zÇĞİÖŞÜçğıöşü])[-–—](?=[A-Za-zÇĞİÖŞÜçğıöşü]))(.{2,80})", work, re.IGNORECASE)
    if not m_sep:
        return None

    home_cand = m_sep.group(1).strip(" :-–—|")
    right = m_sep.group(2).strip(" :-–—|")

    # Home tarafı sadece tarih/saat/sayıysa maç satırı değildir
    if not re.search(r"[A-Za-zÇĞİÖŞÜçğıöşü]", home_cand):
        return None
    if re.search(r"\b(alt|ust|oran|ms|kg|cifte|handikap|korner|kart|iy)\b", normalize_text(home_cand)):
        return None

    # Sağ tarafta market kelimesi nerede başlıyor?
    m_mkt = re.search(
        r"\s+(?=(?:ms\s*[102x]|m\.?s\.?\s*[102x]|i\.?y\.?|ilk\s*yar[iı]|kg\b|kar[sş][iı]l[iı]kl[iı]|"
        r"[cç]ifte|[cç][sş]\b|handikap|hms\b|h[102x]\b|korner|kart|sar[iı]\s*kart|k[iı]rm[iı]z[iı]\s*kart|"
        r"dnb\b|beraberlikte|skor\b|tek\b|ma[cç]\s*sonucu|ev\s*\d|dep\s*\d|"
        r"\d[.,]5\s*(?:alt|[uü]st)|1x\b|x2\b|12\b|1-x\b|x-2\b|[102xX]/[102xX]\b))",
        right,
        re.IGNORECASE,
    )
    if m_mkt:
        away_cand = right[: m_mkt.start()].strip(" :-–—|,")
        market_part = right[m_mkt.start():].strip()
    else:
        away_cand = ODD_TRAILING_RE.sub("", right).strip(" :-–—|,")
        market_part = ""

    # İkinci takımın sonunda sadece skor/saat/kısaltma kaldıysa temizle
    away_cand = re.sub(r"\s+\d{1,2}:\d{2}\s*$", "", away_cand).strip()
    if len(away_cand) < 2 or not re.search(r"[A-Za-zÇĞİÖŞÜçğıöşü]", away_cand):
        return None

    return home_cand, away_cand, market_part


def parse_coupon_text(text: str, default_date_hint: Optional[datetime] = None) -> List[CouponSelection]:
    """
    İddaa kupon OCR çıktısını veya kullanıcı metin kuponunu CouponSelection listesine çevirir.
    Hem tek satırlı ('GS - FB MS 1') hem çok satırlı İddaa mobil/fiş düzenini destekler.
    """
    if not text or not text.strip():
        return []

    raw_lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    selections: List[CouponSelection] = []

    current_date: Optional[datetime] = default_date_hint
    current_league_status = ""
    current_league_label = ""
    pending_home = ""
    pending_away = ""
    pending_block: List[str] = []
    pending_date: Optional[datetime] = default_date_hint
    pending_league_status = ""
    pending_league_label = ""

    def flush_pending(market_str: str) -> None:
        nonlocal pending_home, pending_away, pending_block
        if not pending_home or not pending_away:
            return
        pm = parse_market_text(market_str)
        out_reason = f"Kapsam dışı lig ({pending_league_label})" if pending_league_status == "excluded" else ""
        selections.append(
            CouponSelection(
                home_raw=pending_home,
                away_raw=pending_away,
                market=pm,
                match_date_hint=pending_date,
                league_hint=pending_league_label,
                out_of_scope_reason=out_reason,
                raw_block=" | ".join(pending_block + ([market_str] if market_str else [])),
            )
        )
        pending_home = ""
        pending_away = ""
        pending_block = []

    for raw_line in raw_lines:
        line = _fix_ocr_market_typos(raw_line)
        if not line:
            continue
        if len(line) < 2 and not (pending_home and pending_away and line.upper() in ("1", "0", "X", "2")):
            continue

        # Lig bilgisi satırı kontrolü
        l_status, l_label = detect_league_scope(line)
        if l_status in ("allowed", "excluded") and not _split_inline_team_and_market(line):
            current_league_status = l_status
            current_league_label = l_label
            # Eğer önceki takım çifti pazar bekliyorsa ona dokunma; yoksa bir sonraki maça uygula
            continue

        # Kupon üst/alt bilgi gürültüsünü at (ama pazar anahtar kelimesi yoksa)
        if IGNORE_LINE_PATTERNS.match(line) and not MARKET_HINT_RE.search(line):
            d_tmp = _parse_date_from_text(line)
            if d_tmp:
                current_date = d_tmp
            continue

        # Yalnızca tarih/saat içeren satır
        d_only = _parse_date_from_text(line)
        stripped_dt = DATE_TOKEN_RE.sub("", TIME_TOKEN_RE.sub("", line)).strip(" -|/:,.")
        if d_only and len(stripped_dt) <= 10 and not MARKET_HINT_RE.search(line):
            current_date = d_only
            continue

        # 1) Aynı satırda 'Ev - Dep' (ve varsa market)
        inline = _split_inline_team_and_market(line)
        if inline:
            h_name, a_name, mkt_part = inline
            # Önceki bekleyen maç pazar bulamadan kaldıysa eklemeden yenisine geçme — market yoksa da sakla
            if pending_home and pending_away:
                flush_pending("")
            pending_home = h_name
            pending_away = a_name
            pending_date = d_only or current_date
            pending_league_status = current_league_status
            pending_league_label = current_league_label
            pending_block = [line]
            # Yeni maça geçerken eski lig bilgisini koru ama aşırı yapışmaması için sadece o satırda lig varsa güncelle
            if mkt_part:
                pm_check = parse_market_text(mkt_part)
                if pm_check.kind != "unknown":
                    flush_pending(mkt_part)
                else:
                    # Belki market bir sonraki satırda geliyor (İddaa mobil görünümünde sağ sütun kopuk olabilir)
                    pending_block.append(mkt_part)
            continue

        # 2) Bekleyen bir maç varsa bu satır onun market/tercih satırı olabilir
        if pending_home and pending_away:
            if MARKET_HINT_RE.search(line) or re.match(r"^(?:1|0|X|2|1X|X2|12|1-X|X-2|1-0|0-2|VAR|YOK|ALT|ÜST|[102xX]/[102xX])(?:\s|$)", line, re.IGNORECASE):
                # Önce bir önceki yarım market başlığıyla birleştir (ör. "İlk Yarı Sonucu" + "0" -> İY X)
                if len(pending_block) > 1:
                    joined_mkt = " : ".join(p for p in pending_block[1:] + [line] if p)
                    pm_joined = parse_market_text(joined_mkt)
                    if pm_joined.kind != "unknown":
                        flush_pending(joined_mkt)
                        continue
                pm_try = parse_market_text(line)
                if pm_try.kind != "unknown":
                    flush_pending(line)
                    continue
                pending_block.append(line)
            continue

    if pending_home and pending_away:
        # Kalan tek blokta market satırı varsa dene
        tail_mkt = " : ".join(pending_block[1:]) if len(pending_block) > 1 else ""
        flush_pending(tail_mkt)

    return selections


def preprocess_image_variants(image_bytes: bytes) -> List[Any]:
    """
    İddaa kupon görselinden (açık/koyu tema veya fiş fotoğrafı)
    Tesseract OCR doğruluğunu artıran hafif Pillow ön işleme varyantları üretir.
    """
    if not HAS_PIL:
        return []
    img = Image.open(io.BytesIO(image_bytes))
    img = ImageOps.exif_transpose(img)
    rgb = img.convert("RGB")

    # Küçük ekran görüntülerini büyüt, çok büyük fotoları RAM dostu küçült
    w, h = rgb.size
    if w < 1400:
        scale = min(2.2, 1600.0 / max(w, 1))
        rgb = rgb.resize((int(w * scale), int(h * scale)), Image.Resampling.LANCZOS)
    elif w > 2400:
        scale = 2400.0 / w
        rgb = rgb.resize((2400, int(h * scale)), Image.Resampling.LANCZOS)

    gray = ImageOps.grayscale(rgb)
    mean_lum = ImageStat.Stat(gray).mean[0]

    # İddaa mobil uygulaması koyu tema kullanıyorsa renkleri ters çevir
    base_gray = ImageOps.invert(gray) if mean_lum < 115 else gray
    contrast = ImageOps.autocontrast(base_gray, cutoff=1)
    sharp = contrast.filter(ImageFilter.SHARPEN)

    # İkili eşikleme (fiş / kağıt kuponlardaki gölgeyi bastırır)
    thr_val = int(clamp(ImageStat.Stat(contrast).mean[0] * 0.88, 110, 195))
    bw = contrast.point(lambda px: 255 if px > thr_val else 0)

    return [sharp, bw]


def extract_coupon_from_image(image_bytes: bytes, default_date_hint: Optional[datetime] = None) -> Tuple[List[CouponSelection], str, str]:
    """
    Fotoğraftan (selections, ocr_preview, error_msg) döndürür.
    En çok geçerli tercih çıkaran OCR geçidini seçer.
    """
    ok, lang_or_err = check_ocr_runtime()
    if not ok:
        return [], "", f"OCR motoru bu ortamda hazır değil: {lang_or_err}"

    try:
        variants = preprocess_image_variants(image_bytes)
    except Exception as exc:
        return [], "", f"Görsel işlenemedi: {exc}"

    best_sels: List[CouponSelection] = []
    best_text = ""
    best_score = -1

    configs = ["--oem 3 --psm 6", "--oem 3 --psm 4", "--oem 3 --psm 11"]
    try:
        for v_idx, img_var in enumerate(variants):
            # İkinci varyant (siyah-beyaz) için ilk iki psm yeterli; hızı koru
            use_configs = configs if v_idx == 0 else configs[:2]
            for cfg in use_configs:
                txt = pytesseract.image_to_string(img_var, lang=lang_or_err, config=cfg)
                sels = parse_coupon_text(txt, default_date_hint=default_date_hint)
                # Skor: okunan geçerli marketli maç sayısına yüksek ağırlık ver
                valid_cnt = sum(1 for s in sels if s.market.kind != "unknown")
                score = valid_cnt * 10 + len(sels) * 3
                if score > best_score:
                    best_score = score
                    best_sels = sels
                    best_text = txt
                # İlk geçitte 2+ sağlam maç okunduysa ek ağır tarama yapmaya gerek kalmaz
                if valid_cnt >= 2 and v_idx == 0 and cfg == configs[0] and len(sels) == valid_cnt:
                    break
            else:
                continue
            break
    finally:
        variants.clear()
        gc.collect()

    return best_sels, best_text.strip(), ""


class TurkeyCouponDataClient:
    """
    Tamamen ücretsiz Türkiye futbol sonuç istemcisi:
      - Süper Lig: ESPN tur.1 scoreboard + ESPN event summary (korner & kart istatistiği)
      - Süper Lig yedek, 1. Lig, 2. Lig, Ziraat Türkiye Kupası: TFF resmi sayfaları
    3. Lig ve Avrupa / yabancı ligler bilerek çekilmez.
    """

    ESPN_BASE = "https://site.api.espn.com/apis/site/v2/sports/soccer"

    def __init__(self) -> None:
        self._local = threading.local()
        self._cache: Dict[str, Tuple[float, Any]] = {}
        self._lock = threading.Lock()

    def _get_session(self) -> requests.Session:
        sess = getattr(self._local, "session", None)
        if sess is None:
            sess = requests.Session()
            sess.headers.update({
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
                "Accept-Language": "tr-TR,tr;q=0.9,en;q=0.8",
            })
            self._local.session = sess
        return sess

    def _get_cached(self, key: str) -> Optional[Any]:
        with self._lock:
            item = self._cache.get(key)
            if item and (time.time() - item[0]) < COUPON_CACHE_TTL_SECONDS:
                return item[1]
            return None

    def _set_cached(self, key: str, value: Any) -> None:
        with self._lock:
            self._cache[key] = (time.time(), value)

    def _fetch_text(self, url: str) -> str:
        resp = self._get_session().get(url, timeout=REQUEST_TIMEOUT)
        resp.raise_for_status()
        # TFF sayfaları sıklıkla windows-1254 veya iso-8859-9 döndürür
        ctype = (resp.headers.get("Content-Type") or "").lower()
        if "utf-8" in ctype:
            resp.encoding = "utf-8"
        elif "1254" in ctype or "8859-9" in ctype:
            resp.encoding = "windows-1254"
        else:
            raw_head = resp.content[:1500].lower()
            if b"1254" in raw_head or b"8859-9" in raw_head:
                resp.encoding = "windows-1254"
            elif b"utf-8" in raw_head:
                resp.encoding = "utf-8"
            else:
                resp.encoding = resp.apparent_encoding or "utf-8"
        return resp.text

    def get_espn_superlig_matches(self, days_back: int = 12, days_forward: int = 3, force_refresh: bool = False) -> List[CouponMatchData]:
        cache_key = f"coupon_espn_{days_back}_{days_forward}"
        if not force_refresh:
            cached = self._get_cached(cache_key)
            if cached is not None:
                return cached

        now_utc = datetime.now(timezone.utc)
        start_str = (now_utc - timedelta(days=days_back)).strftime("%Y%m%d")
        end_str = (now_utc + timedelta(days=days_forward)).strftime("%Y%m%d")
        url = f"{self.ESPN_BASE}/{ESPN_LEAGUE_SLUG}/scoreboard"

        matches: List[CouponMatchData] = []
        try:
            resp = self._get_session().get(url, params={"dates": f"{start_str}-{end_str}"}, timeout=REQUEST_TIMEOUT)
            resp.raise_for_status()
            data = resp.json()
        except Exception as exc:
            logger.warning("ESPN kupon skorları alınamadı: %s", exc)
            return []

        for ev in data.get("events", []) or []:
            comps = ev.get("competitions") or []
            if not comps:
                continue
            comp = comps[0]
            st_type = ((comp.get("status") or {}).get("type") or {})
            state = str(st_type.get("state", "pre")).lower()
            detail = str(st_type.get("shortDetail") or st_type.get("description") or "")
            if any(k in normalize_text(detail) for k in ("postpon", "cancel", "abandon")):
                norm_state = "postponed"
            elif state in ("pre", "in", "post"):
                norm_state = state
            else:
                norm_state = "pre"

            period = safe_int((comp.get("status") or {}).get("period"), 0) or None

            competitors = comp.get("competitors") or []
            home = next((c for c in competitors if c.get("homeAway") == "home"), None)
            away = next((c for c in competitors if c.get("homeAway") == "away"), None)
            if not home or not away:
                continue

            def read_sc(entry: Dict[str, Any]) -> Optional[int]:
                if norm_state == "pre":
                    return None
                sc = entry.get("score")
                if isinstance(sc, dict):
                    val = sc.get("value", sc.get("displayValue"))
                else:
                    val = sc
                if val is None or val == "":
                    return None
                return safe_int(val)

            def read_ht(entry: Dict[str, Any]) -> Optional[int]:
                ls = entry.get("linescores") or []
                if ls and isinstance(ls[0], dict):
                    val = ls[0].get("value", ls[0].get("displayValue"))
                    if val is not None and val != "":
                        return safe_int(val)
                return None

            dt_utc: Optional[datetime] = None
            raw_date = ev.get("date") or comp.get("date") or ""
            if raw_date:
                try:
                    dt_utc = datetime.fromisoformat(raw_date.replace("Z", "+00:00"))
                except ValueError:
                    dt_utc = None

            h_team = home.get("team") or {}
            a_team = away.get("team") or {}
            h_sc = read_sc(home)
            a_sc = read_sc(away)
            ht_h = read_ht(home)
            ht_a = read_ht(away)

            # Maç bittiyse ve linescore tek periyotsa İY tahmin etme; >= 2 veya 'post' ve linescores varsa al
            if norm_state == "in" and (period or 1) == 1 and ht_h is None and h_sc is not None:
                ht_h, ht_a = h_sc, a_sc

            matches.append(
                CouponMatchData(
                    source="ESPN",
                    competition="Süper Lig",
                    home_name=h_team.get("displayName") or h_team.get("name") or "",
                    away_name=a_team.get("displayName") or a_team.get("name") or "",
                    status=norm_state,
                    status_detail=detail,
                    kickoff_utc=dt_utc,
                    home_score=h_sc,
                    away_score=a_sc,
                    ht_home_score=ht_h,
                    ht_away_score=ht_a,
                    period=period,
                    event_id=str(ev.get("id", "")),
                )
            )

        self._set_cached(cache_key, matches)
        return matches

    def enrich_espn_match_details(self, match: CouponMatchData) -> None:
        """ESPN maç özetinden korner ve sarı/kırmızı kart sayılarını çeker."""
        if match.source != "ESPN" or not match.event_id or match.detail_loaded:
            return
        cache_key = f"espn_sum_{match.event_id}"
        cached = self._get_cached(cache_key)
        if cached:
            self._apply_espn_summary(match, cached)
            match.detail_loaded = True
            return

        url = f"{self.ESPN_BASE}/{ESPN_LEAGUE_SLUG}/summary"
        try:
            resp = self._get_session().get(url, params={"event": match.event_id}, timeout=REQUEST_TIMEOUT)
            resp.raise_for_status()
            data = resp.json()
            self._set_cached(cache_key, data)
            self._apply_espn_summary(match, data)
            match.detail_loaded = True
        except Exception as exc:
            logger.debug("ESPN özet istatistiği alınamadı (%s): %s", match.event_id, exc)
            match.detail_loaded = True

    @staticmethod
    def _apply_espn_summary(match: CouponMatchData, data: Dict[str, Any]) -> None:
        box_teams = ((data.get("boxscore") or {}).get("teams") or [])
        for idx, t_entry in enumerate(box_teams):
            t_name = ((t_entry.get("team") or {}).get("displayName") or (t_entry.get("team") or {}).get("name") or "")
            is_home = team_similarity(t_name, match.home_name) >= team_similarity(t_name, match.away_name) if t_name else (idx == 0)
            stats_list = t_entry.get("statistics") or []
            for st in stats_list:
                sname = str(st.get("name") or "").lower()
                slabel = normalize_text(str(st.get("label") or ""))
                val_raw = st.get("displayValue")
                if val_raw is None or str(val_raw).strip() == "":
                    continue
                val = safe_int(val_raw, -1)
                if val < 0:
                    continue
                if sname in ("woncorners", "corners", "cornerkicks") or "corner" in sname or "korner" in slabel:
                    if is_home:
                        match.corners_home = val
                    else:
                        match.corners_away = val
                elif sname in ("yellowcards",) or "yellow card" in slabel:
                    if is_home:
                        match.yellow_home = val
                    else:
                        match.yellow_away = val
                elif sname in ("redcards",) or "red card" in slabel:
                    if is_home:
                        match.red_home = val
                    else:
                        match.red_away = val

    def _parse_tff_league_html(self, html_text: str, competition: str) -> Tuple[List[CouponMatchData], List[str]]:
        """
        TFF lig/kupa HTML sayfasından maç satırlarını (ev, skor, dep, tarih, macId linki)
        ve varsa grup / önceki hafta bağlantılarını ayrıştırır.
        """
        if not HAS_BS4:
            return [], []

        soup = BeautifulSoup(html_text, "html.parser")
        found: List[CouponMatchData] = []
        extra_links: List[str] = []
        seen_ids = set()

        # Varsa TFF 2. Lig grup linkleri veya geçmiş hafta linkleri
        for a in soup.find_all("a", href=True):
            href = a["href"]
            txt = normalize_text(a.get_text(" ", strip=True))
            if "pageid=976" in href.lower() and ("beyaz" in txt or "kirmizi" in txt):
                full = urljoin(TFF_BASE_URL, href)
                if full not in extra_links:
                    extra_links.append(full)

        # Maç linki (macId=...) içeren tablo satırlarını tara
        for a in soup.find_all("a", href=re.compile(r"macId=\d+", re.IGNORECASE)):
            href = a["href"]
            m_id = re.search(r"macId=(\d+)", href, re.IGNORECASE)
            if not m_id:
                continue
            mac_id = m_id.group(1)
            if mac_id in seen_ids:
                continue

            tr = a.find_parent("tr")
            if tr is None:
                continue
            row_cells = [td.get_text(" ", strip=True) for td in tr.find_all("td")]
            row_cells = [c for c in row_cells if c]
            if len(row_cells) < 3:
                continue

            row_text = " | ".join(row_cells)
            # Ev - Skor - Dep örüntüsünü bul
            home_name = ""
            away_name = ""
            score_str = ""
            date_obj: Optional[datetime] = None

            # Tarih/saat çıkar
            d_match = DATE_TOKEN_RE.search(row_text)
            if d_match:
                date_obj = _parse_date_from_text(d_match.group(0))
                t_match = TIME_TOKEN_RE.search(row_text)
                if date_obj and t_match:
                    date_obj = date_obj.replace(hour=int(t_match.group(1)), minute=int(t_match.group(2)))

            # Skor hücresini bul (genelde '2 - 1' veya '-')
            score_idx = -1
            for i, c in enumerate(row_cells):
                c_clean = c.replace("–", "-").replace("—", "-").strip()
                if re.fullmatch(r"\d{1,2}\s*-\s*\d{1,2}", c_clean) or c_clean in ("-", "v", "VS", "ERT", "İPT"):
                    score_idx = i
                    score_str = c_clean
                    break

            if score_idx >= 1 and score_idx + 1 < len(row_cells):
                home_name = row_cells[score_idx - 1].strip()
                away_name = row_cells[score_idx + 1].strip()
            else:
                # Yedek: skor bağlantısının kendisinden oku
                a_txt = a.get_text(" ", strip=True).replace("–", "-").replace("—", "-")
                if re.fullmatch(r"\d{1,2}\s*-\s*\d{1,2}", a_txt):
                    score_str = a_txt
                    # Takım linklerini al
                    team_links = [
                        tl.get_text(" ", strip=True)
                        for tl in tr.find_all("a", href=re.compile(r"kulupId=", re.IGNORECASE))
                        if tl.get_text(" ", strip=True)
                    ]
                    if len(team_links) >= 2:
                        home_name, away_name = team_links[0], team_links[1]

            if not home_name or not away_name:
                continue
            if not re.search(r"[A-Za-zÇĞİÖŞÜçğıöşü]", home_name) or not re.search(r"[A-Za-zÇĞİÖŞÜçğıöşü]", away_name):
                continue

            status = "pre"
            h_sc: Optional[int] = None
            a_sc: Optional[int] = None
            m_sc = re.fullmatch(r"(\d{1,2})\s*-\s*(\d{1,2})", score_str)
            if m_sc:
                h_sc, a_sc = int(m_sc.group(1)), int(m_sc.group(2))
                status = "post"
            elif score_str in ("ERT", "İPT"):
                status = "postponed"

            seen_ids.add(mac_id)
            found.append(
                CouponMatchData(
                    source="TFF",
                    competition=competition,
                    home_name=home_name,
                    away_name=away_name,
                    status=status,
                    status_detail="MS" if status == "post" else ("Ertelendi" if status == "postponed" else "Başlamadı"),
                    kickoff_utc=date_obj.astimezone(timezone.utc) if date_obj else None,
                    home_score=h_sc,
                    away_score=a_sc,
                    event_id=mac_id,
                    detail_url=urljoin(TFF_BASE_URL, href),
                )
            )

        return found, extra_links

    def get_tff_matches_for_competition(self, competition: str, url: str, force_refresh: bool = False) -> List[CouponMatchData]:
        cache_key = f"tff_comp_{competition}"
        if not force_refresh:
            cached = self._get_cached(cache_key)
            if cached is not None:
                return cached
        if not HAS_BS4:
            return []

        results: List[CouponMatchData] = []
        seen_ev = set()
        try:
            html_text = self._fetch_text(url)
            main_matches, extra_links = self._parse_tff_league_html(html_text, competition)
            for m in main_matches:
                if m.event_id not in seen_ev:
                    seen_ev.add(m.event_id)
                    results.append(m)

            # TFF 2. Lig Beyaz / Kırmızı alt grup linkleri varsa onları da çek
            for sub_url in extra_links[:2]:
                try:
                    sub_html = self._fetch_text(sub_url)
                    sub_matches, _ = self._parse_tff_league_html(sub_html, competition)
                    for m in sub_matches:
                        if m.event_id not in seen_ev:
                            seen_ev.add(m.event_id)
                            results.append(m)
                except Exception as sub_exc:
                    logger.debug("TFF alt grup alınamadı (%s): %s", sub_url, sub_exc)
        except Exception as exc:
            logger.warning("TFF sayfası alınamadı (%s): %s", competition, exc)

        self._set_cached(cache_key, results)
        return results

    def enrich_tff_match_details(self, match: CouponMatchData) -> None:
        """
        TFF maç detay sayfasından (pageID=29&macId=...):
          - Gol dakikalarından (<= 45) İlk Yarı (İY) skoru
          - Sarı ve Kırmızı kart sayıları (ev/deplasman)
          - Varsa hakiki maç durumu
        Korner verisi TFF'de genelde bulunmadığı için None kalır (yanlış 'yattı' demez).
        """
        if match.source != "TFF" or not match.detail_url or match.detail_loaded or not HAS_BS4:
            return

        cache_key = f"tff_det_{match.event_id}"
        cached = self._get_cached(cache_key)
        if cached:
            for k, v in cached.items():
                setattr(match, k, v)
            match.detail_loaded = True
            return

        try:
            html_text = self._fetch_text(match.detail_url)
            soup = BeautifulSoup(html_text, "html.parser")
            updates: Dict[str, Any] = {}

            # 1) Turnuva adı doğrulaması (güvenlik: 3. Lig gelirse dışarı at)
            page_txt = normalize_text(soup.get_text(" ", strip=True)[:2500])
            if "3 lig" in page_txt and "super lig" not in page_txt and "1 lig" not in page_txt and "2 lig" not in page_txt:
                updates["competition"] = "3. Lig"

            # 2) Ev / Deplasman gol ve kart bloklarını TFF detail tablosundan ayrıştır
            # TFF sayfasında sol taraf ev sahibi, sağ taraf deplasman sütunudur
            ht_h: Optional[int] = None
            ht_a: Optional[int] = None
            yh = ya = rh = ra = 0
            saw_card_section = False

            for tbl in soup.find_all("table"):
                t_norm = normalize_text(tbl.get_text(" ", strip=True))
                if "goller" in t_norm and ("dk" in t_norm or re.search(r"\b\d{1,3}\.?\s*dk", t_norm)):
                    rows = tbl.find_all("tr")
                    h_g_tmp = 0
                    a_g_tmp = 0
                    found_any_min = False
                    for tr in rows:
                        tds = tr.find_all("td")
                        if len(tds) >= 2:
                            left_t = tds[0].get_text(" ", strip=True)
                            right_t = tds[-1].get_text(" ", strip=True)
                            for m_min in re.finditer(r"(\d{1,2})\s*(?:\+\d)?\.?\s*dk", left_t, re.IGNORECASE):
                                found_any_min = True
                                if int(m_min.group(1)) <= 45:
                                    h_g_tmp += 1
                            for m_min in re.finditer(r"(\d{1,2})\s*(?:\+\d)?\.?\s*dk", right_t, re.IGNORECASE):
                                found_any_min = True
                                if int(m_min.group(1)) <= 45:
                                    a_g_tmp += 1
                    if found_any_min:
                        ht_h, ht_a = h_g_tmp, a_g_tmp

                if "kart" in t_norm or "sari kart" in t_norm or "kirmizi kart" in t_norm:
                    saw_card_section = True
                    for tr in tbl.find_all("tr"):
                        tds = tr.find_all("td")
                        if len(tds) < 2:
                            continue
                        left_html = str(tds[0]).lower()
                        right_html = str(tds[-1]).lower()
                        # İkon veya metinden sarı / kırmızı kart sayımı
                        if "sarikart" in left_html or "sarı kart" in tds[0].get_text(" ").lower():
                            yh += 1
                        if "kirmizikart" in left_html or "ciftsari" in left_html or "kırmızı kart" in tds[0].get_text(" ").lower():
                            rh += 1
                        if "sarikart" in right_html or "sarı kart" in tds[-1].get_text(" ").lower():
                            ya += 1
                        if "kirmizikart" in right_html or "ciftsari" in right_html or "kırmızı kart" in tds[-1].get_text(" ").lower():
                            ra += 1

            # Ayrıca doğrudan metin olarak "0 - 0" İY skoru geçiyorsa kontrol et
            m_iy = re.search(r"(?:ilk yari|iy)\s*[:\-]?\s*(\d{1,2})\s*[-:]\s*(\d{1,2})", page_txt)
            if m_iy:
                ht_h, ht_a = int(m_iy.group(1)), int(m_iy.group(2))

            # Golü 0-0 biten maçta İY skoru da kesinlikle 0-0'dır
            if ht_h is None and match.status == "post" and match.home_score == 0 and match.away_score == 0:
                ht_h, ht_a = 0, 0

            if ht_h is not None and ht_a is not None:
                updates["ht_home_score"] = ht_h
                updates["ht_away_score"] = ht_a
            if saw_card_section:
                updates["yellow_home"] = yh
                updates["yellow_away"] = ya
                updates["red_home"] = rh
                updates["red_away"] = ra

            self._set_cached(cache_key, updates)
            for k, v in updates.items():
                setattr(match, k, v)
        except Exception as exc:
            logger.debug("TFF maç detayı alınamadı (%s): %s", match.event_id, exc)
        finally:
            match.detail_loaded = True

    def get_all_allowed_matches(self, force_refresh: bool = False) -> List[CouponMatchData]:
        """İzin verilen 4 turnuvanın (Süper Lig, 1. Lig, 2. Lig, ZTK) maçlarını toplar."""
        pool: List[CouponMatchData] = []
        pool.extend(self.get_espn_superlig_matches(force_refresh=force_refresh))
        for comp, url in TFF_COMPETITION_PAGES.items():
            pool.extend(self.get_tff_matches_for_competition(comp, url, force_refresh=force_refresh))
        return pool

    def find_match(self, selection: CouponSelection, pool: List[CouponMatchData]) -> Optional[CouponMatchData]:
        """Seçimdeki takım çiftini sadece izin verilen Türkiye havuzunda eşleştirir."""
        best_match: Optional[CouponMatchData] = None
        best_score = 0.0

        for m in pool:
            # Aynı yönde ve ters yönde (ev/dep kuponda ters okunmuşsa) kontrol et
            s_hh = team_similarity(selection.home_raw, m.home_name)
            s_aa = team_similarity(selection.away_raw, m.away_name)
            direct_score = (s_hh + s_aa) / 2.0
            direct_ok = (s_hh >= 0.66 and s_aa >= 0.66 and direct_score >= 0.72)

            if not direct_ok:
                continue

            total_score = direct_score
            # ESPN Süper Lig kaydını TFF'ye göre önceliklendir (canlı skor + korner/kart avantajı)
            if m.source == "ESPN":
                total_score += 0.04
            # Tarih ipucu uyuşuyorsa ufak bonus
            if selection.match_date_hint and m.kickoff_utc:
                diff_days = abs((m.kickoff_utc.astimezone(ISTANBUL_TZ).date() - selection.match_date_hint.date()).days)
                if diff_days == 0:
                    total_score += 0.06
                elif diff_days == 1:
                    total_score += 0.03
                elif diff_days > 5:
                    total_score -= 0.08

            if total_score > best_score:
                best_score = total_score
                best_match = m

        return best_match


def _eval_ou(val: Optional[int], line: Optional[float], pick: str, is_final: bool, label: str) -> Tuple[str, str]:
    if line is None:
        return "UNKNOWN", f"{label} çizgisi okunamadı"
    if val is None:
        return "UNKNOWN", f"Ücretsiz kaynakta {label} verisi bulunamadı"
    if pick == "over":
        if val > line:
            return "WON", f"{label}: {val} (> {line:g})"
        if is_final:
            return "LOST", f"{label}: {val} (<= {line:g})"
        return "LIVE", f"Anlık {label}: {val} (gerekli: > {line:g})"
    if pick == "under":
        if val > line:
            return "LOST", f"{label}: {val} (> {line:g})"
        if is_final:
            return "WON", f"{label}: {val} (< {line:g})"
        return "LIVE", f"Anlık {label}: {val} (sınır: < {line:g})"
    return "UNKNOWN", f"{label} tercihi anlaşılamadı"


def _outcome_1x2(g_home: int, g_away: int) -> str:
    if g_home > g_away:
        return "1"
    if g_home < g_away:
        return "2"
    return "X"


def evaluate_selection(sel: CouponSelection, match: Optional[CouponMatchData]) -> EvaluatedSelection:
    """Tek bir kupon tercihini maç skoru / istatistiklerine göre değerlendirir."""
    if sel.out_of_scope_reason:
        return EvaluatedSelection(sel, None, "OUT_OF_SCOPE", sel.out_of_scope_reason)

    if sel.market.kind == "unknown":
        return EvaluatedSelection(sel, match, "UNKNOWN", "Tercih/market metni tam okunamadı")

    if match is None:
        return EvaluatedSelection(
            sel,
            None,
            "NOT_FOUND",
            "Süper Lig, 1. Lig, 2. Lig ve ZTK içinde maç bulunamadı (3. Lig/Avrupa olabilir veya tarih/isim uyuşmadı)",
        )

    if match.competition == "3. Lig":
        return EvaluatedSelection(sel, match, "OUT_OF_SCOPE", "Kapsam dışı lig (3. Lig)")

    if match.status == "postponed":
        return EvaluatedSelection(sel, match, "POSTPONED", "Maç ertelendi / iptal edildi")

    if match.status == "pre":
        t_str = match.kickoff_utc.astimezone(ISTANBUL_TZ).strftime("%d.%m %H:%M") if match.kickoff_utc else "tarih belirsiz"
        return EvaluatedSelection(sel, match, "UPCOMING", f"Henüz başlamadı ({t_str})")

    if match.home_score is None or match.away_score is None:
        return EvaluatedSelection(sel, match, "UNKNOWN", "Maç skoru ücretsiz kaynaktan alınamadı")

    mk = sel.market
    is_final = (match.status == "post")
    hg, ag = match.home_score, match.away_score
    total_g = hg + ag
    ft_res = _outcome_1x2(hg, ag)
    ht_known = (match.ht_home_score is not None and match.ht_away_score is not None)
    ht_finished = is_final or (match.period is not None and match.period >= 2) or ("ht" in normalize_text(match.status_detail))

    stat_note = ""
    if match.total_corners is not None or match.total_cards is not None:
        parts = []
        if match.total_corners is not None:
            parts.append(f"Korner: {match.corners_home}-{match.corners_away} (Top: {match.total_corners})")
        if match.yellow_home is not None and match.yellow_away is not None:
            rh = match.red_home or 0
            ra = match.red_away or 0
            parts.append(f"Sarı: {match.yellow_home}-{match.yellow_away}, Kırmızı: {rh}-{ra}")
        stat_note = " | ".join(parts)

    # --- MS ---
    if mk.kind == "ms":
        if not is_final:
            return EvaluatedSelection(sel, match, "LIVE", f"Canlı skor: {hg}-{ag}", stat_note)
        return EvaluatedSelection(
            sel, match,
            "WON" if ft_res == mk.pick else "LOST",
            f"MS sonucu: {ft_res} (skor {hg}-{ag})",
            stat_note,
        )

    # --- Çifte Şans ---
    if mk.kind == "dc":
        if not is_final:
            return EvaluatedSelection(sel, match, "LIVE", f"Canlı skor: {hg}-{ag}", stat_note)
        ok = (ft_res in mk.pick)
        return EvaluatedSelection(sel, match, "WON" if ok else "LOST", f"MS sonucu: {ft_res} (skor {hg}-{ag})", stat_note)

    # --- Beraberlikte İade ---
    if mk.kind == "dnb":
        if not is_final:
            return EvaluatedSelection(sel, match, "LIVE", f"Canlı skor: {hg}-{ag}", stat_note)
        if ft_res == "X":
            return EvaluatedSelection(sel, match, "POSTPONED", f"Berabere bitti ({hg}-{ag}) — İade (oran 1.00)", stat_note)
        return EvaluatedSelection(sel, match, "WON" if ft_res == mk.pick else "LOST", f"MS sonucu: {ft_res} ({hg}-{ag})", stat_note)

    # --- KG Var / Yok ---
    if mk.kind == "btts":
        both = (hg >= 1 and ag >= 1)
        if mk.pick == "var":
            if both:
                return EvaluatedSelection(sel, match, "WON", f"İki takım da gol attı ({hg}-{ag})", stat_note)
            if is_final:
                return EvaluatedSelection(sel, match, "LOST", f"Karşılıklı gol olmadı ({hg}-{ag})", stat_note)
            return EvaluatedSelection(sel, match, "LIVE", f"Canlı skor: {hg}-{ag} (KG bekleniyor)", stat_note)
        else:
            if both:
                return EvaluatedSelection(sel, match, "LOST", f"İki takım da gol attı ({hg}-{ag})", stat_note)
            if is_final:
                return EvaluatedSelection(sel, match, "WON", f"Karşılıklı gol olmadı ({hg}-{ag})", stat_note)
            return EvaluatedSelection(sel, match, "LIVE", f"Canlı skor: {hg}-{ag} (KG Yok devam ediyor)", stat_note)

    # --- Toplam Gol Alt/Üst ---
    if mk.kind == "ou_goals":
        out, rsn = _eval_ou(total_g, mk.line, mk.pick, is_final, "Toplam gol")
        return EvaluatedSelection(sel, match, out, rsn, stat_note)

    # --- Ev / Dep Gol Alt/Üst ---
    if mk.kind == "team_ou_goals":
        val = hg if mk.side == "home" else ag
        lbl = "Ev gol" if mk.side == "home" else "Dep gol"
        out, rsn = _eval_ou(val, mk.line, mk.pick, is_final, lbl)
        return EvaluatedSelection(sel, match, out, rsn, stat_note)

    # --- Handikaplı Maç Sonucu ---
    if mk.kind == "handicap":
        if not is_final:
            return EvaluatedSelection(sel, match, "LIVE", f"Canlı skor: {hg}-{ag}", stat_note)
        adj_h = hg + (mk.handicap_home or 0.0)
        h_res = "1" if adj_h > ag else ("2" if adj_h < ag else "X")
        ok = (h_res == mk.pick)
        return EvaluatedSelection(
            sel, match,
            "WON" if ok else "LOST",
            f"Handikaplı skor: {adj_h:g}-{ag} -> {h_res} (gerçek {hg}-{ag})",
            stat_note,
        )

    # --- Tek / Çift ---
    if mk.kind == "odd_even":
        if not is_final:
            return EvaluatedSelection(sel, match, "LIVE", f"Canlı skor: {hg}-{ag}", stat_note)
        is_odd = (total_g % 2 == 1)
        ok = is_odd if mk.pick == "tek" else (not is_odd)
        return EvaluatedSelection(
            sel, match, "WON" if ok else "LOST",
            f"Toplam gol {total_g} ({'Tek' if is_odd else 'Çift'})",
            stat_note,
        )

    # --- Maç Skoru ---
    if mk.kind == "correct_score":
        if not is_final:
            return EvaluatedSelection(sel, match, "LIVE", f"Canlı skor: {hg}-{ag}", stat_note)
        actual = f"{hg}-{ag}"
        return EvaluatedSelection(sel, match, "WON" if actual == mk.pick else "LOST", f"Gerçek skor: {actual}", stat_note)

    # --- İlk Yarı (İY) Marketleri ---
    if mk.kind in ("ht_ms", "ht_dc", "ht_ou_goals", "ht_btts", "ht_ft"):
        if not ht_known:
            return EvaluatedSelection(sel, match, "UNKNOWN", "Ücretsiz kaynakta ilk yarı (İY) skoru bulunamadı", stat_note)
        ht_h, ht_a = match.ht_home_score, match.ht_away_score
        assert ht_h is not None and ht_a is not None
        ht_res = _outcome_1x2(ht_h, ht_a)

        if mk.kind == "ht_ms":
            if not ht_finished:
                return EvaluatedSelection(sel, match, "LIVE", f"1. yarı oynanıyor ({ht_h}-{ht_a})", stat_note)
            return EvaluatedSelection(sel, match, "WON" if ht_res == mk.pick else "LOST", f"İY sonucu: {ht_res} ({ht_h}-{ht_a})", stat_note)

        if mk.kind == "ht_dc":
            if not ht_finished:
                return EvaluatedSelection(sel, match, "LIVE", f"1. yarı oynanıyor ({ht_h}-{ht_a})", stat_note)
            return EvaluatedSelection(sel, match, "WON" if ht_res in mk.pick else "LOST", f"İY sonucu: {ht_res} ({ht_h}-{ht_a})", stat_note)

        if mk.kind == "ht_ou_goals":
            out, rsn = _eval_ou(ht_h + ht_a, mk.line, mk.pick, ht_finished, "İY gol")
            return EvaluatedSelection(sel, match, out, rsn, stat_note)

        if mk.kind == "ht_btts":
            both_ht = (ht_h >= 1 and ht_a >= 1)
            if mk.pick == "var":
                if both_ht:
                    return EvaluatedSelection(sel, match, "WON", f"İY karşılıklı gol oldu ({ht_h}-{ht_a})", stat_note)
                return EvaluatedSelection(sel, match, "LOST" if ht_finished else "LIVE", f"İY skor: {ht_h}-{ht_a}", stat_note)
            else:
                if both_ht:
                    return EvaluatedSelection(sel, match, "LOST", f"İY karşılıklı gol oldu ({ht_h}-{ht_a})", stat_note)
                return EvaluatedSelection(sel, match, "WON" if ht_finished else "LIVE", f"İY skor: {ht_h}-{ht_a}", stat_note)

        if mk.kind == "ht_ft":
            if not ht_finished:
                return EvaluatedSelection(sel, match, "LIVE", f"1. yarı oynanıyor ({ht_h}-{ht_a})", stat_note)
            p_ht, p_ft = mk.pick.split("/")
            if ht_res != p_ht:
                return EvaluatedSelection(sel, match, "LOST", f"İY tutmadı: İY {ht_res} ({ht_h}-{ht_a})", stat_note)
            if not is_final:
                return EvaluatedSelection(sel, match, "LIVE", f"İY tuttu ({ht_res}), maç sürüyor ({hg}-{ag})", stat_note)
            actual = f"{ht_res}/{ft_res}"
            return EvaluatedSelection(sel, match, "WON" if actual == mk.pick else "LOST", f"İY/MS: {actual} (İY {ht_h}-{ht_a}, MS {hg}-{ag})", stat_note)

    # --- Korner Marketleri ---
    if mk.kind == "ou_corners":
        out, rsn = _eval_ou(match.total_corners, mk.line, mk.pick, is_final, "Toplam korner")
        return EvaluatedSelection(sel, match, out, rsn, stat_note)
    if mk.kind == "team_ou_corners":
        val = match.corners_home if mk.side == "home" else match.corners_away
        lbl = "Ev korner" if mk.side == "home" else "Dep korner"
        out, rsn = _eval_ou(val, mk.line, mk.pick, is_final, lbl)
        return EvaluatedSelection(sel, match, out, rsn, stat_note)
    if mk.kind == "ht_ou_corners":
        return EvaluatedSelection(sel, match, "UNKNOWN", "Ücretsiz kaynakta İY korner sayısı bulunmuyor", stat_note)

    # --- Kart Marketleri ---
    if mk.kind == "ou_yellow":
        val = match.total_yellow if mk.side == "total" else (match.yellow_home if mk.side == "home" else match.yellow_away)
        lbl = "Sarı kart" if mk.side == "total" else ("Ev sarı kart" if mk.side == "home" else "Dep sarı kart")
        out, rsn = _eval_ou(val, mk.line, mk.pick, is_final, lbl)
        return EvaluatedSelection(sel, match, out, rsn, stat_note)

    if mk.kind == "red_card":
        val = match.total_red
        if val is None:
            return EvaluatedSelection(sel, match, "UNKNOWN", "Ücretsiz kaynakta kırmızı kart verisi bulunamadı", stat_note)
        if mk.pick in ("var", "yok"):
            has_red = (val >= 1)
            if mk.pick == "var":
                if has_red:
                    return EvaluatedSelection(sel, match, "WON", f"Kırmızı kart çıktı ({val} adet)", stat_note)
                return EvaluatedSelection(sel, match, "LOST" if is_final else "LIVE", f"Kırmızı kart: {val}", stat_note)
            else:
                if has_red:
                    return EvaluatedSelection(sel, match, "LOST", f"Kırmızı kart çıktı ({val} adet)", stat_note)
                return EvaluatedSelection(sel, match, "WON" if is_final else "LIVE", f"Kırmızı kart: {val}", stat_note)
        out, rsn = _eval_ou(val, mk.line, mk.pick, is_final, "Kırmızı kart")
        return EvaluatedSelection(sel, match, out, rsn, stat_note)

    if mk.kind in ("ou_cards", "team_ou_cards"):
        if mk.side == "home":
            val = (match.yellow_home + (match.red_home or 0)) if match.yellow_home is not None else None
            lbl = "Ev kart (sarı+kırmızı)"
        elif mk.side == "away":
            val = (match.yellow_away + (match.red_away or 0)) if match.yellow_away is not None else None
            lbl = "Dep kart (sarı+kırmızı)"
        else:
            val = match.total_cards
            lbl = "Toplam kart (sarı+kırmızı)"
        out, rsn = _eval_ou(val, mk.line, mk.pick, is_final, lbl)
        return EvaluatedSelection(sel, match, out, rsn, stat_note)

    return EvaluatedSelection(sel, match, "UNKNOWN", "Bu market tipi henüz otomatik değerlendirilemiyor", stat_note)


def check_coupon_selections(
    selections: List[CouponSelection],
    coupon_client: TurkeyCouponDataClient,
    force_refresh: bool = False,
) -> List[EvaluatedSelection]:
    """Seçim listesini ücretsiz ESPN + TFF havuzundan sorgulayıp değerlendirir."""
    if not selections:
        return []

    need_pool = any(not s.out_of_scope_reason for s in selections)
    pool = coupon_client.get_all_allowed_matches(force_refresh=force_refresh) if need_pool else []

    results: List[EvaluatedSelection] = []
    for sel in selections:
        if sel.out_of_scope_reason:
            results.append(evaluate_selection(sel, None))
            continue

        matched = coupon_client.find_match(sel, pool)
        if matched is not None and matched.status in ("in", "post"):
            needs_detail = sel.market.kind in (
                "ou_corners", "team_ou_corners", "ht_ou_corners",
                "ou_cards", "team_ou_cards", "ou_yellow", "red_card",
                "ht_ms", "ht_dc", "ht_ou_goals", "ht_btts", "ht_ft",
            )
            if needs_detail or matched.source == "ESPN":
                if matched.source == "ESPN":
                    coupon_client.enrich_espn_match_details(matched)
                elif matched.source == "TFF":
                    coupon_client.enrich_tff_match_details(matched)

        results.append(evaluate_selection(sel, matched))

    return results


# ==============================================================================
# 6. MESAJ BİÇİMLENDİRME (TELEGRAM HTML)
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
    lines.append("🩺 <b>Eksikler (Otomatik)</b>")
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
        "📈 <b>Son 5 Maç — Rakip Ağırlıklı İnceleme</b>",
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


def format_coupon_help_message() -> str:
    ocr_ok, ocr_info = check_ocr_runtime()
    ocr_line = f"Aktif ({ocr_info})" if ocr_ok else f"Pasif ({ocr_info})"
    return (
        "🎫 <b>Kupon Kontrol (API Anahtarsız)</b>\n\n"
        "<b>Kapsam:</b> Süper Lig, 1. Lig, 2. Lig ve Ziraat Türkiye Kupası\n"
        "<i>(3. Lig ve Avrupa / yabancı ligler kapsam dışıdır.)</i>\n\n"
        f"• <b>Fotoğraf OCR durumu:</b> {escape_html(ocr_line)}\n"
        "• Doğrudan <b>İddaa kupon ekran görüntüsünü</b> (veya fotoğrafını) gönder.\n"
        "• Eski tarihli kuponlarda fotoğraf açıklamasında tarih yazabilirsin: <code>29.12.2026</code> veya <code>dün</code>\n\n"
        "<b>Yedek Metin Modu:</b>\n"
        "OCR bulanık okursa maçları doğrudan mesajla yaz:\n"
        "<pre>Galatasaray - Fenerbahçe | MS 1\n"
        "Eyüpspor - Kasımpaşa | KG Var\n"
        "Kocaelispor - Sakaryaspor | 2.5 Üst\n"
        "Bursaspor - Altay | İY/MS 1/1\n"
        "Göztepe - Trabzonspor | Handikap (-1) 1\n"
        "Beşiktaş - Alanyaspor | Korner 9.5 Üst\n"
        "Gaziantep - Konyaspor | Kart 4.5 Üst</pre>\n"
        "<i>Not: Ücretsiz kaynakta korner/kart verisi bulunmayan maçlar yanlış 'yattı' sayılmaz, ❓ ile belirtilir.</i>"
    )


def format_coupon_results(evals: List[EvaluatedSelection], source_label: str = "Kupon") -> str:
    icon_map = {
        "WON": "✅",
        "LOST": "❌",
        "LIVE": "⏳",
        "UPCOMING": "🕒",
        "POSTPONED": "⚪",
        "UNKNOWN": "❓",
        "OUT_OF_SCOPE": "🚫",
        "NOT_FOUND": "❓",
    }
    status_tr = {
        "WON": "TUTTU",
        "LOST": "YATTI",
        "LIVE": "OYNANIYOR",
        "UPCOMING": "BAŞLAMADI",
        "POSTPONED": "ERTELENDİ/İADE",
        "UNKNOWN": "VERİ YOK",
        "OUT_OF_SCOPE": "KAPSAM DIŞI",
        "NOT_FOUND": "BULUNAMADI",
    }

    cnt = {k: 0 for k in icon_map}
    for e in evals:
        cnt[e.outcome] = cnt.get(e.outcome, 0) + 1

    if cnt["LOST"] > 0:
        header_verdict = "❌ <b>KUPON YATTI</b>"
    elif cnt["WON"] > 0 and cnt["WON"] == len(evals):
        header_verdict = "✅ <b>KUPON TUTTU!</b>"
    elif cnt["UNKNOWN"] > 0 or cnt["NOT_FOUND"] > 0 or cnt["OUT_OF_SCOPE"] > 0:
        header_verdict = "❓ <b>KISMEN KONTROL EDİLDİ</b>"
    elif cnt["LIVE"] > 0:
        header_verdict = "⏳ <b>KUPON DEVAM EDİYOR (CANLI)</b>"
    elif cnt["UPCOMING"] > 0:
        header_verdict = "🕒 <b>MAÇLAR HENÜZ SONUÇLANMADI</b>"
    else:
        header_verdict = "ℹ️ <b>KUPON DURUMU</b>"

    lines: List[str] = [
        f"🎫 <b>{escape_html(source_label)} Kontrol Raporu</b>",
        header_verdict,
        f"<i>Tuttu: {cnt['WON']} | Yattı: {cnt['LOST']} | Canlı: {cnt['LIVE']} | Başlamadı: {cnt['UPCOMING']} | Kontrol edilemedi: {cnt['UNKNOWN'] + cnt['NOT_FOUND'] + cnt['OUT_OF_SCOPE']}</i>",
        "",
    ]

    for idx, e in enumerate(evals, start=1):
        ic = icon_map.get(e.outcome, "❓")
        st_lbl = status_tr.get(e.outcome, e.outcome)
        s = e.selection
        m = e.match
        if m:
            title = f"{escape_html(m.home_name)} - {escape_html(m.away_name)}"
            meta = f"{escape_html(m.competition)} • {escape_html(m.source)}"
            if m.home_score is not None and m.away_score is not None:
                meta += f" • Skor: <b>{escape_html(m.score_text)}</b>"
        else:
            title = f"{escape_html(s.home_raw)} - {escape_html(s.away_raw)}"
            meta = "Eşleşen Türkiye ligi maçı yok"

        lines.append(
            f"{idx}. {ic} <b>{title}</b> — <b>{st_lbl}</b>\n"
            f"   Tercih: <b>{escape_html(s.market.display_label)}</b> <i>(okunan: {escape_html(s.home_raw)} - {escape_html(s.away_raw)})</i>\n"
            f"   {meta}\n"
            f"   <i>{escape_html(e.reason)}</i>"
        )
        if e.stat_note:
            lines.append(f"   📊 <i>{escape_html(e.stat_note)}</i>")

    lines.append("")
    lines.append("<i>Not: İddaa kart tercihlerinde platforma göre sarı=1/kırmızı=2 kuralı farklılık gösterebilir; yukarıdaki kart sayısı ham sarı+kırmızı adedidir.</i>")
    return truncate_for_telegram("\n".join(lines))


def format_settings_message(has_apifb: bool, required_channel: str) -> str:
    ocr_ok, ocr_info = check_ocr_runtime()
    lines = [
        "⚙️ <b>Aktif Algoritma ve Kupon Ayarları</b>",
        "",
        "• Analiz kapsamı: <b>Sadece Süper Lig</b>",
        f"• Puan durumu (baz güç): <b>%{round(WEIGHTS['standings']*100)}</b>",
        f"• Ev / deplasman performansı: <b>%{round(WEIGHTS['home_away']*100)}</b>",
        f"• Rakip ağırlıklı son 5 maç: <b>%{round(WEIGHTS['weighted_form']*100)}</b>",
        f"• Sakatlık / cezalılar (otomatik): <b>%{round(WEIGHTS['injuries']*100)}</b>",
        f"• Rakip önem üssü: <b>{TIER_RELEVANCE_EXPONENT}</b>",
        f"• Güncellik katsayıları: <code>{RECENCY_WEIGHTS}</code>",
        f"• API-Football anahtarı: <b>{'Aktif' if has_apifb else 'Tanımlı değil (ESPN denenir)'}</b>",
        "",
        "• Kupon kontrol kapsamı: <b>Süper Lig, 1. Lig, 2. Lig, ZTK</b>",
        f"• Kupon OCR (API anahtarsız): <b>{'Aktif (' + escape_html(ocr_info) + ')' if ocr_ok else 'Pasif (' + escape_html(ocr_info) + ')'}</b>",
        f"• TFF HTML ayrıştırıcı (bs4): <b>{'Aktif' if HAS_BS4 else 'Pasif'}</b>",
        f"• Zorunlu kanal: <b>{escape_html(required_channel) if required_channel else 'Kapalı'}</b>",
    ]
    return "\n".join(lines)


# ==============================================================================
# 7. TELEGRAM BOT İSTEMCİSİ (REQUESTS TABANLI, RENDER UYUMLU)
# ==============================================================================

class TelegramBot:
    def __init__(
        self,
        token: str,
        data_client: SuperLigDataClient,
        coupon_client: TurkeyCouponDataClient,
        required_channel: str = "",
    ):
        self.token = token.strip()
        self.api_base = f"https://api.telegram.org/bot{self.token}"
        self.file_base = f"https://api.telegram.org/file/bot{self.token}"
        self.data_client = data_client
        self.coupon_client = coupon_client
        self.required_channel = required_channel.strip()
        self._local = threading.local()
        self._coupon_store: Dict[str, Tuple[float, List[CouponSelection], str]] = {}
        self._store_lock = threading.Lock()
        self._executor = ThreadPoolExecutor(max_workers=2)
        self.offset = 0

    def _get_session(self) -> requests.Session:
        sess = getattr(self._local, "session", None)
        if sess is None:
            sess = requests.Session()
            self._local.session = sess
        return sess

    def _call(self, method: str, payload: Optional[Dict[str, Any]] = None, timeout: int = 35) -> Dict[str, Any]:
        resp = self._get_session().post(f"{self.api_base}/{method}", json=payload or {}, timeout=timeout)
        try:
            return resp.json()
        except ValueError:
            return {"ok": False, "description": f"HTTP {resp.status_code}"}

    def send_message(self, chat_id: int, text: str, reply_markup: Optional[Dict[str, Any]] = None) -> Optional[int]:
        payload: Dict[str, Any] = {
            "chat_id": chat_id,
            "text": text,
            "parse_mode": "HTML",
            "disable_web_page_preview": True,
        }
        if reply_markup:
            payload["reply_markup"] = reply_markup
        res = self._call("sendMessage", payload, timeout=15)
        if res.get("ok"):
            return (res.get("result") or {}).get("message_id")
        return None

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

    def _download_telegram_file(self, file_id: str) -> bytes:
        res = self._call("getFile", {"file_id": file_id}, timeout=15)
        if not res.get("ok"):
            raise RuntimeError(f"Telegram dosyası alınamadı: {res.get('description', 'bilinmeyen hata')}")
        result = res.get("result") or {}
        f_size = safe_int(result.get("file_size"), 0)
        if f_size > MAX_IMAGE_BYTES:
            raise ValueError("Görsel dosyası çok büyük (üst sınır 12 MB).")
        f_path = result.get("file_path")
        if not f_path:
            raise RuntimeError("Telegram dosya yolu boş döndü.")
        resp = self._get_session().get(f"{self.file_base}/{f_path}", timeout=25)
        resp.raise_for_status()
        if len(resp.content) > MAX_IMAGE_BYTES:
            raise ValueError("Görsel dosyası çok büyük (üst sınır 12 MB).")
        return resp.content

    def _save_coupon(self, selections: List[CouponSelection], label: str) -> str:
        key = uuid.uuid4().hex[:10]
        with self._store_lock:
            if len(self._coupon_store) > 100:
                oldest = sorted(self._coupon_store.items(), key=lambda kv: kv[1][0])[:25]
                for ok_key, _ in oldest:
                    self._coupon_store.pop(ok_key, None)
            self._coupon_store[key] = (time.time(), selections, label)
        return key

    def _load_coupon(self, key: str) -> Optional[Tuple[List[CouponSelection], str]]:
        with self._store_lock:
            entry = self._coupon_store.get(key)
            if entry:
                return entry[1], entry[2]
            return None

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
                return True
            status = (res.get("result") or {}).get("status", "")
            return status in ("creator", "administrator", "member", "restricted")
        except Exception as exc:
            logger.warning("Kanal üyelik kontrol hatası: %s", exc)
            return True

    def _main_menu_kb(self) -> Dict[str, Any]:
        return {
            "inline_keyboard": [
                [{"text": "📅 Yaklaşan Süper Lig Maçları", "callback_data": "fixtures"}],
                [{"text": "🎫 Kupon Kontrol (Fotoğraf / Metin)", "callback_data": "coupon_help"}],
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

    def _coupon_kb(self, coupon_key: str) -> Dict[str, Any]:
        return {
            "inline_keyboard": [
                [
                    {"text": "🔄 Skorları Yenile", "callback_data": f"cr:{coupon_key}"[:64]},
                    {"text": "🎫 Yeni Kupon", "callback_data": "coupon_help"},
                ],
                [{"text": "🏠 Menü", "callback_data": "menu"}],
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

    def _looks_like_text_coupon(self, text: str) -> bool:
        if not text or text.startswith("/"):
            return False
        sels = parse_coupon_text(text)
        return any(s.market.kind != "unknown" for s in sels)

    def _handle_coupon_photo_job(self, chat_id: int, file_id: str, caption: str) -> None:
        prog_id = self.send_message(
            chat_id,
            "📸 Kupon fotoğrafı okunuyor (OCR) ve Türkiye liglerinde kontrol ediliyor, lütfen biraz bekle...",
        )
        try:
            date_hint = _parse_date_from_text(caption) if caption else None
            img_bytes = self._download_telegram_file(file_id)
            sels, ocr_text, err = extract_coupon_from_image(img_bytes, default_date_hint=date_hint)

            if err:
                msg = (
                    f"⚠️ <b>{escape_html(err)}</b>\n\n"
                    "Kuponunu şimdilik metin olarak da yapıştırabilirsin:\n"
                    "<code>Galatasaray - Fenerbahçe | MS 1</code>"
                )
                if prog_id:
                    self.edit_or_send(chat_id, prog_id, msg, self._main_menu_kb())
                else:
                    self.send_message(chat_id, msg, self._main_menu_kb())
                return

            if not sels:
                preview = escape_html(ocr_text[:650]) if ocr_text else "(yazı algılanamadı)"
                msg = (
                    "❓ Fotoğraftan İddaa maç satırı ayrıştırılamadı.\n"
                    "Fotoğraf bulanık, eğik veya çok kırpılmış olabilir.\n\n"
                    f"<b>OCR'ın okuduğu önizleme:</b>\n<pre>{preview}</pre>\n"
                    "Doğrudan metin olarak da gönderebilirsin (örnek: <code>GS - FB MS 1</code>)."
                )
                if prog_id:
                    self.edit_or_send(chat_id, prog_id, msg, self._main_menu_kb())
                else:
                    self.send_message(chat_id, msg, self._main_menu_kb())
                return

            evals = check_coupon_selections(sels, self.coupon_client, force_refresh=False)
            c_key = self._save_coupon(sels, "İddaa Kupon")
            report = format_coupon_results(evals, source_label="İddaa Kupon")
            if prog_id:
                self.edit_or_send(chat_id, prog_id, report, self._coupon_kb(c_key))
            else:
                self.send_message(chat_id, report, self._coupon_kb(c_key))
        except Exception as exc:
            logger.exception("Kupon fotoğraf kontrol hatası: %s", exc)
            err_txt = f"⚠️ Kupon kontrolü sırasında hata oluştu:\n<code>{escape_html(str(exc)[:250])}</code>"
            if prog_id:
                self.edit_or_send(chat_id, prog_id, err_txt, self._main_menu_kb())
            else:
                self.send_message(chat_id, err_txt, self._main_menu_kb())

    def _handle_coupon_text_job(self, chat_id: int, raw_text: str) -> None:
        prog_id = self.send_message(chat_id, "🔍 Kupon maçları Türkiye liglerinde kontrol ediliyor...")
        try:
            date_hint = _parse_date_from_text(raw_text)
            sels = parse_coupon_text(raw_text, default_date_hint=date_hint)
            if not sels:
                msg = format_coupon_help_message()
                if prog_id:
                    self.edit_or_send(chat_id, prog_id, msg, self._main_menu_kb())
                else:
                    self.send_message(chat_id, msg, self._main_menu_kb())
                return

            evals = check_coupon_selections(sels, self.coupon_client, force_refresh=False)
            c_key = self._save_coupon(sels, "Metin Kupon")
            report = format_coupon_results(evals, source_label="Metin Kupon")
            if prog_id:
                self.edit_or_send(chat_id, prog_id, report, self._coupon_kb(c_key))
            else:
                self.send_message(chat_id, report, self._coupon_kb(c_key))
        except Exception as exc:
            logger.exception("Metin kupon kontrol hatası: %s", exc)
            err_txt = f"⚠️ Kupon kontrolü sırasında hata oluştu:\n<code>{escape_html(str(exc)[:250])}</code>"
            if prog_id:
                self.edit_or_send(chat_id, prog_id, err_txt, self._main_menu_kb())
            else:
                self.send_message(chat_id, err_txt, self._main_menu_kb())

    def _handle_view(self, chat_id: int, action: str, message_id: Optional[int] = None) -> None:
        def reply(txt: str, kb: Dict[str, Any]) -> None:
            if message_id is not None:
                self.edit_or_send(chat_id, message_id, txt, kb)
            else:
                self.send_message(chat_id, txt, kb)

        try:
            if action == "menu":
                txt = (
                    "⚽ <b>Süper Lig Analiz &amp; Kupon Kontrol Botu</b>\n\n"
                    "• <b>Süper Lig Analiz:</b> Puan (%35), Ev/Dep (%25), Rakip ağırlıklı son 5 (%25), Eksikler (%15)\n"
                    "• <b>Kupon Kontrol (Ücretsiz):</b> İddaa kupon fotoğrafını doğrudan gönder (Süper Lig, 1. Lig, 2. Lig, ZTK)\n\n"
                    "Bir işlem seç veya doğrudan kupon fotoğrafı at:"
                )
                reply(txt, self._main_menu_kb())
                return

            if action == "coupon_help":
                reply(format_coupon_help_message(), self._main_menu_kb())
                return

            if action.startswith("cr:"):
                c_key = action.split(":", 1)[1]
                loaded = self._load_coupon(c_key)
                if not loaded:
                    reply("Bu kupon önbellekte bulunamadı; fotoğrafı veya metni tekrar gönderebilirsin.", self._main_menu_kb())
                    return
                sels, label = loaded
                evals = check_coupon_selections(sels, self.coupon_client, force_refresh=True)
                reply(format_coupon_results(evals, source_label=label), self._coupon_kb(c_key))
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
            if not chat_id or not user_id:
                return

            if not self._is_member_of_channel(user_id):
                t, kb = self._channel_gate_message()
                self.send_message(chat_id, t, kb)
                return

            # 1) Fotoğraf mesajı (Telegram'da sıkıştırılmış galeri / ekran görüntüsü)
            photos = msg.get("photo")
            if photos and isinstance(photos, list):
                best_photo = max(photos, key=lambda p: safe_int(p.get("file_size"), 0) or safe_int(p.get("width"), 0))
                file_id = best_photo.get("file_id")
                caption = str(msg.get("caption") or "").strip()
                if file_id:
                    self._executor.submit(self._handle_coupon_photo_job, chat_id, file_id, caption)
                return

            # 2) Belge olarak gönderilen görsel (ör. sıkıştırılmamış PNG/JPG ekran görüntüsü)
            doc = msg.get("document")
            if isinstance(doc, dict):
                mime = str(doc.get("mime_type") or "").lower()
                fname = str(doc.get("file_name") or "").lower()
                if mime.startswith("image/") or fname.endswith((".jpg", ".jpeg", ".png", ".webp")):
                    file_id = doc.get("file_id")
                    caption = str(msg.get("caption") or "").strip()
                    if file_id:
                        self._executor.submit(self._handle_coupon_photo_job, chat_id, file_id, caption)
                    return

            text = str(msg.get("text") or "").strip()
            low = text.lower()

            if low.startswith("/maclar"):
                self._handle_view(chat_id, "fixtures")
            elif low.startswith("/puan"):
                self._handle_view(chat_id, "standings")
            elif low.startswith("/ayarlar"):
                self._handle_view(chat_id, "settings")
            elif low.startswith("/kupon"):
                body = text[6:].strip()
                if body:
                    self._executor.submit(self._handle_coupon_text_job, chat_id, body)
                else:
                    self._handle_view(chat_id, "coupon_help")
            elif self._looks_like_text_coupon(text):
                self._executor.submit(self._handle_coupon_text_job, chat_id, text)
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

            if data.startswith("cr:"):
                self._executor.submit(self._handle_view, chat_id, data, message_id)
            else:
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
# 8. RENDER / UPTIMEROBOT SAĞLIK SUNUCUSU
# ==============================================================================

class _HealthHandler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        body = b"Super Lig Analiz & Kupon Kontrol Botu Aktif"
        self.send_response(200)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: Any) -> None:
        return


def start_health_server() -> None:
    port = safe_int(os.getenv("PORT", "10000"), 10000)
    server = HTTPServer(("0.0.0.0", port), _HealthHandler)
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    logger.info("Sağlık sunucusu %d portunda dinliyor.", port)


# ==============================================================================
# 9. ÖRNEK SİMÜLASYON TESTLERİ (--demo / --coupon-demo)
# ==============================================================================

def run_demo() -> None:
    print("=== ÖRNEK SİMÜLASYON VERİSİ (gerçek maç skorları değildir) ===")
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
    res_vs_gs = analyzer.analyze_match(smap["1"], smap["4"], smap, gs_last5, kasimpasa_last5, neutral_inj, neutral_inj)
    print(f"[Senaryo 1] GS vs Kasımpaşa -> MS1 {format_pct(res_vs_gs.markets.ms_1)} | X {format_pct(res_vs_gs.markets.ms_x)} | MS2 {format_pct(res_vs_gs.markets.ms_2)}")


def run_coupon_demo() -> None:
    print("=== İDDAA KUPON SİMÜLASYON TESTİ (gerçek skor değildir) ===\n")
    sample_ocr = """
    İDDAA
    Türkiye Süper Lig
    30.12.2026 20:00
    Galatasaray - Fenerbahçe
    Maç Sonucu : 1 1,85
    Beşiktaş - Eyüpspor
    Toplam Korner 9,5 Alt/Üst : Üst 1,72
    Göztepe - Trabzonspor
    Handikaplı Maç Sonucu (0:1) : 1 2,60
    Trendyol 1. Lig
    Kocaelispor - Sakaryaspor
    İlk Yarı / Maç Sonucu : 0/1 4,10
    TFF 2. Lig
    Bursaspor - Menemen FK
    Toplam Kart 4,5 Alt/Üst : Üst 1,65
    Nesine 3. Lig
    Karşıyaka - Muşspor
    Maç Sonucu : 1 1,40
    """
    sample_pool = [
        CouponMatchData(
            source="ESPN", competition="Süper Lig",
            home_name="Galatasaray A.Ş.", away_name="Fenerbahçe A.Ş.",
            status="post", status_detail="FT", home_score=2, away_score=1, ht_home_score=1, ht_away_score=0,
            corners_home=6, corners_away=4, yellow_home=3, yellow_away=3, red_home=0, red_away=0,
        ),
        CouponMatchData(
            source="ESPN", competition="Süper Lig",
            home_name="Beşiktaş JK", away_name="Eyüpspor",
            status="post", status_detail="FT", home_score=3, away_score=0, ht_home_score=1, ht_away_score=0,
            corners_home=7, corners_away=4, yellow_home=1, yellow_away=2, red_home=0, red_away=0,
        ),
        CouponMatchData(
            source="ESPN", competition="Süper Lig",
            home_name="Göztepe A.Ş.", away_name="Trabzonspor",
            status="post", status_detail="FT", home_score=2, away_score=1, ht_home_score=1, ht_away_score=1,
            corners_home=5, corners_away=5, yellow_home=2, yellow_away=2, red_home=0, red_away=0,
        ),
        CouponMatchData(
            source="TFF", competition="1. Lig",
            home_name="KOCAELİSPOR", away_name="SAKARYASPOR A.Ş.",
            status="post", status_detail="MS", home_score=2, away_score=0, ht_home_score=0, ht_away_score=0,
        ),
        CouponMatchData(
            source="TFF", competition="2. Lig",
            home_name="BURSASPOR", away_name="MENEMEN FK",
            status="post", status_detail="MS", home_score=1, away_score=1, ht_home_score=0, ht_away_score=1,
            yellow_home=3, yellow_away=2, red_home=1, red_away=0,
        ),
    ]
    client = TurkeyCouponDataClient()
    sels = parse_coupon_text(sample_ocr)
    evals = []
    for s in sels:
        matched = None if s.out_of_scope_reason else client.find_match(s, sample_pool)
        evals.append(evaluate_selection(s, matched))

    for e in evals:
        print(f"- [{e.outcome}] {e.selection.home_raw} vs {e.selection.away_raw} | {e.selection.market.display_label} -> {e.reason}")


def main() -> None:
    if "--demo" in sys.argv:
        run_demo()
        return
    if "--coupon-demo" in sys.argv:
        run_coupon_demo()
        return

    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    if not token:
        print("HATA: TELEGRAM_BOT_TOKEN ortam değişkeni tanımlı değil.")
        print("Testler için: python bot.py --demo  veya  python bot.py --coupon-demo")
        sys.exit(1)

    api_football_key = os.getenv("API_FOOTBALL_KEY", "").strip()
    required_channel = os.getenv("REQUIRED_CHANNEL", "").strip()

    start_health_server()
    data_client = SuperLigDataClient(api_football_key=api_football_key)
    coupon_client = TurkeyCouponDataClient()
    bot = TelegramBot(
        token=token,
        data_client=data_client,
        coupon_client=coupon_client,
        required_channel=required_channel,
    )
    bot.run_forever()


if __name__ == "__main__":
    main()
