from __future__ import annotations

import csv
import re
import unicodedata
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import requests

ROOT = Path(__file__).resolve().parent
DATA_DIR = ROOT / "data"
OUT_PATH = DATA_DIR / "daily_matches.csv"
REGISTRY_PATH = DATA_DIR / "tournaments_registry.csv"

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json",
    "Referer": "https://www.sofascore.com/",
}


def norm_name(name: str) -> str:
    s = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode("ascii")
    return re.sub(r"\s+", " ", s).strip()


def load_registry() -> dict[str, dict[str, str]]:
    if not REGISTRY_PATH.exists():
        return {}
    out: dict[str, dict[str, str]] = {}
    with REGISTRY_PATH.open("r", encoding="utf-8", newline="") as f:
        for row in csv.DictReader(f):
            key = (row.get("tournament") or "").strip().lower()
            if key:
                out[key] = row
    return out


def fetch_weather_open_meteo(lat: float, lon: float) -> dict[str, Any]:
    url = "https://api.open-meteo.com/v1/forecast"
    params = {
        "latitude": lat,
        "longitude": lon,
        "current": "temperature_2m,relative_humidity_2m,wind_speed_10m,precipitation",
        "timezone": "Europe/Warsaw",
    }
    try:
        r = requests.get(url, params=params, timeout=15)
        r.raise_for_status()
        cur = r.json().get("current", {})
        return {
            "temp_c": cur.get("temperature_2m", ""),
            "humidity_pct": cur.get("relative_humidity_2m", ""),
            "wind_kmh": cur.get("wind_speed_10m", ""),
            "precip_mm": cur.get("precipitation", ""),
        }
    except Exception:
        return {"temp_c": "", "humidity_pct": "", "wind_kmh": "", "precip_mm": ""}


def fetch_today_wta_sofascore(date_str: str) -> list[dict[str, Any]]:
    url = f"https://api.sofascore.com/api/v1/sport/tennis/scheduled-events/{date_str}"
    r = requests.get(url, headers=HEADERS, timeout=25)
    r.raise_for_status()
    events = r.json().get("events", [])

    rows: list[dict[str, Any]] = []
    for ev in events:
        tournament = ev.get("tournament") or {}
        category = (tournament.get("category") or {}).get("name", "")
        unique_t = (tournament.get("uniqueTournament") or {}).get("name") or tournament.get("name") or ""
        t_name = str(unique_t).strip()

        if "wta" not in f"{category} {t_name}".lower():
            continue

        home = (ev.get("homeTeam
