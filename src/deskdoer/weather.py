"""Weather from Open-Meteo (free, no account). Only the place name you ask about is sent."""

from __future__ import annotations

import json
import urllib.parse
import urllib.request
from typing import Any

from .common import ToolError

WMO = {
    0: "clear", 1: "mainly clear", 2: "partly cloudy", 3: "overcast", 45: "fog", 48: "freezing fog",
    51: "light drizzle", 53: "drizzle", 55: "heavy drizzle", 61: "light rain", 63: "rain", 65: "heavy rain",
    66: "freezing rain", 67: "heavy freezing rain", 71: "light snow", 73: "snow", 75: "heavy snow", 77: "snow grains",
    80: "light showers", 81: "showers", 82: "violent showers", 85: "snow showers", 86: "heavy snow showers",
    95: "thunderstorm", 96: "thunderstorm with hail", 99: "severe thunderstorm with hail",
}


def _get(url: str) -> Any:
    req = urllib.request.Request(url, headers={"User-Agent": "deskdoer"})
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.loads(r.read())


def _geocode(location: str) -> dict[str, Any]:
    # A place name, nothing longer: this text goes to a website
    if len(location) > 60 or any(c.isdigit() for c in location) or not location.isprintable():
        raise ToolError("Give just a town, like 'Paris, FR'.")
    name, _, country = location.partition(",")
    q = urllib.parse.urlencode({"name": name.strip(), "count": 10, "language": "en"})
    results = _get(f"https://geocoding-api.open-meteo.com/v1/search?{q}").get("results") or []
    cc = country.strip().upper()
    if cc == "UK":
        cc = "GB"
    if cc:
        results = [r for r in results if r.get("country_code", "").upper() == cc or r.get("country", "").upper() == cc]
    if not results:
        raise ToolError(f"Could not find '{location}'. Try 'Town, CC' (for example 'Paris, FR').")
    return max(results, key=lambda r: r.get("population") or 0)


def register(mcp) -> None:
    @mcp.tool()
    def get_weather(location: str, days: int = 3) -> dict[str, Any]:
        """Current weather and a daily forecast (up to 14 days). location: 'Town' or 'Town, CC' (e.g. 'Paris, FR')."""
        place = _geocode(location)
        q = urllib.parse.urlencode({
            "latitude": place["latitude"], "longitude": place["longitude"], "timezone": "auto",
            "forecast_days": max(1, min(days, 14)),
            "current": "temperature_2m,apparent_temperature,weather_code,wind_speed_10m,relative_humidity_2m",
            "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max,precipitation_sum,sunrise,sunset",
        })
        d = _get(f"https://api.open-meteo.com/v1/forecast?{q}")
        cur = d.get("current", {})
        daily = d.get("daily", {})
        return {
            "place": f"{place['name']}, {place.get('admin1', '')}, {place.get('country', '')}".replace(", ,", ","),
            "now": {
                "temperature_c": cur.get("temperature_2m"), "feels_like_c": cur.get("apparent_temperature"),
                "conditions": WMO.get(cur.get("weather_code"), "unknown"), "wind_kmh": cur.get("wind_speed_10m"),
                "humidity_pct": cur.get("relative_humidity_2m"),
            },
            "forecast": [
                {
                    "date": daily["time"][i], "conditions": WMO.get(daily["weather_code"][i], "unknown"),
                    "min_c": daily["temperature_2m_min"][i], "max_c": daily["temperature_2m_max"][i],
                    "rain_chance_pct": daily["precipitation_probability_max"][i], "rain_mm": daily["precipitation_sum"][i],
                    "sunrise": daily["sunrise"][i][-5:], "sunset": daily["sunset"][i][-5:],
                }
                for i in range(len(daily.get("time", [])))
            ],
            "source": "Open-Meteo",
        }
