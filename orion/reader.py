"""Reads the web for Evie, from sources meant for programs, plus pages Jean names himself.

Everything here is untrusted text. No third-party package is needed: urllib,
json, html.parser and xml.etree all come with Python.
"""

import ipaddress
import json
import socket
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ElementTree
from html.parser import HTMLParser

USER_AGENT = "Evie/1.0 (personal voice assistant)"
MAX_BYTES = 2_000_000
MAX_PAGE_CHARS = 6000
MAX_HEADLINES = 5
SKIPPED_TAGS = {"script", "style", "noscript", "svg", "nav", "footer", "header", "aside", "form", "template"}

# WMO weather codes, as used by Open-Meteo.
WEATHER_CODES = {
    0: "clear sky", 1: "mainly clear", 2: "partly cloudy", 3: "overcast", 45: "fog", 48: "fog",
    51: "light drizzle", 53: "drizzle", 55: "heavy drizzle", 56: "freezing drizzle", 57: "freezing drizzle",
    61: "light rain", 63: "rain", 65: "heavy rain", 66: "freezing rain", 67: "freezing rain",
    71: "light snow", 73: "snow", 75: "heavy snow", 77: "snow grains",
    80: "rain showers", 81: "rain showers", 82: "violent rain showers", 85: "snow showers", 86: "snow showers",
    95: "thunderstorm", 96: "thunderstorm with hail", 99: "thunderstorm with hail",
}


class ReadError(Exception):
    """The web source couldn't be read. Evie says so instead of guessing."""


def is_public(url: str) -> bool:
    """False for this computer and the home network, which a web page must never reach."""
    parts = urllib.parse.urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        return False
    try:
        addresses = socket.getaddrinfo(parts.hostname, parts.port or 443)
    except OSError:
        return False
    return all(ipaddress.ip_address(address[4][0].split("%")[0]).is_global for address in addresses)


class SafeRedirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, request, fp, code, message, headers, new_url):
        # A public page could otherwise redirect to a private address.
        if not is_public(new_url):
            raise ReadError(f"Refused a redirect to {new_url}.")
        return super().redirect_request(request, fp, code, message, headers, new_url)


def fetch(url: str, timeout: float) -> tuple[bytes, str]:
    if not is_public(url):
        raise ReadError(f"{url} isn't a public web address.")
    opener = urllib.request.build_opener(SafeRedirects)
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with opener.open(request, timeout=timeout) as response:
            return response.read(MAX_BYTES), response.headers.get("Content-Type", "")
    except (OSError, ValueError) as e:  # URLError and timeouts are OSErrors
        raise ReadError(f"Could not read {url}: {e}") from e


def fetch_json(url: str, timeout: float):
    body, _ = fetch(url, timeout)
    try:
        return json.loads(body)
    except ValueError as e:
        raise ReadError(f"Unexpected answer from {url}.") from e


def wikipedia(query: str, language: str, timeout: float) -> str | None:
    base = f"https://{language}.wikipedia.org"
    search = urllib.parse.urlencode({"q": query, "limit": 1})
    pages = fetch_json(f"{base}/w/rest.php/v1/search/page?{search}", timeout).get("pages", [])
    if not pages:
        return None
    title = urllib.parse.quote(pages[0]["key"], safe="")
    summary = fetch_json(f"{base}/api/rest_v1/page/summary/{title}", timeout)
    return f"Wikipedia, {summary.get('title', '')}: {summary.get('extract', '')}"


def weather(place: str, language: str, timeout: float) -> str | None:
    geocoding = urllib.parse.urlencode({"name": place, "count": 1, "language": language})
    found = fetch_json(f"https://geocoding-api.open-meteo.com/v1/search?{geocoding}", timeout).get("results")
    if not found:
        return None
    spot = found[0]
    forecast = urllib.parse.urlencode({
        "latitude": spot["latitude"],
        "longitude": spot["longitude"],
        "current": "temperature_2m,apparent_temperature,weather_code,wind_speed_10m",
        "timezone": "auto",
    })
    current = fetch_json(f"https://api.open-meteo.com/v1/forecast?{forecast}", timeout)["current"]
    sky = WEATHER_CODES.get(current["weather_code"], "unknown conditions")
    return (
        f"Open-Meteo, {spot['name']}, {spot.get('country', '')}: {current['temperature_2m']} degrees Celsius, "
        f"feels like {current['apparent_temperature']}, {sky}, wind {current['wind_speed_10m']} km/h."
    )


def headlines(feed_url: str, timeout: float) -> str | None:
    body, _ = fetch(feed_url, timeout)
    try:
        root = ElementTree.fromstring(body)
    except ElementTree.ParseError as e:
        raise ReadError("The news feed couldn't be read.") from e
    titles = [item.findtext("title", "").strip() for item in root.iter("item")]
    titles = [title for title in titles if title][:MAX_HEADLINES]
    if not titles:
        return None
    source = root.findtext("channel/title", "news feed").strip()
    return f"{source}, latest headlines: " + " | ".join(titles)


class TextExtractor(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts: list[str] = []
        self.skipping = 0

    def handle_starttag(self, tag, attrs):
        if tag in SKIPPED_TAGS:
            self.skipping += 1

    def handle_endtag(self, tag):
        if tag in SKIPPED_TAGS and self.skipping:
            self.skipping -= 1

    def handle_data(self, data):
        if not self.skipping and data.strip():
            self.parts.append(data.strip())


def page_text(url: str, timeout: float) -> str | None:
    body, content_type = fetch(url, timeout)
    kind = content_type.split(";")[0].strip().lower()
    if kind not in ("text/html", "text/plain", "application/xhtml+xml", ""):
        raise ReadError(f"{url} is {kind}, not a page Evie can read.")
    charset = "utf-8"
    if "charset=" in content_type:
        charset = content_type.split("charset=")[1].split(";")[0].strip()
    try:
        text = body.decode(charset, errors="replace")
    except LookupError:
        text = body.decode("utf-8", errors="replace")
    extractor = TextExtractor()
    extractor.feed(text)
    return " ".join(extractor.parts)[:MAX_PAGE_CHARS] or None
