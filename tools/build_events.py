#!/usr/bin/env python3
"""Build the DJ Zuko events calendar from events.json.

Python standard library only. Run from anywhere:

    python tools/build_events.py              # refresh dates + rebuild pages
    python tools/build_events.py --today 2026-12-15   # pretend "today" is this date

What it does:
  1. Rolls the residency dates in events.json forward (next `window_days` days of
     Friday and Saturday nights). Tickets, notes and status you typed on a date are
     kept. Past dates are dropped.
  2. Writes the "Upcoming Dates" block into index.html (between UPCOMING markers)
     and a shorter block into any page with UPCOMING markers.
  3. Writes events/index.html (full calendar + schema.org MusicEvent JSON-LD).
  4. Writes events/dj-zuko-afrobeats-after-dark.ics (recurring) and one .ics per
     date in events/ics/.
  5. Writes the "Find DJ Zuko" footer into every page that has FIND markers.
  6. Writes one page per night, events/<YYYY-MM-DD>/index.html, each with its own
     single MusicEvent markup (Google only supports one event per page), and
     sitemap.xml. Pages for past nights are removed.

Timezone note: "Friday night 11PM to 4AM" starts at 23:00 on Friday, Las Vegas
time, and ends the next day. The recurring calendar rule is BYDAY=FR,SA.
"""
from __future__ import annotations

import argparse
import datetime as dt
import html
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "events.json"
EVENTS_DIR = ROOT / "events"
ICS_DIR = EVENTS_DIR / "ics"
RECURRING_ICS = EVENTS_DIR / "dj-zuko-afrobeats-after-dark.ics"

# Pages that get the footer (and UPCOMING blocks if they have the markers).
# value = relative prefix from that page back to the site root
PAGES = {
    "index.html": "",
    "events/index.html": "../",
    "afrobeats-las-vegas/index.html": "../",
    "amapiano-las-vegas/index.html": "../",
    "dancehall-las-vegas/index.html": "../",
    "afrobeats-dj-las-vegas/index.html": "../",
}

WEEKDAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
MONTHS_SHORT = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
MONTHS_LONG = ["January", "February", "March", "April", "May", "June", "July",
               "August", "September", "October", "November", "December"]

HASHTAGS = ["afrobeatslasvegas", "lasvegasafrobeats", "vegasafrobeats", "amapianolasvegas",
            "afrobeats", "amapiano", "lasvegasnightlife", "vegasnightlife", "lasvegasdj", "djzuko_"]

ICON = {
    "ig": '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 2.2c3.2 0 3.6 0 4.8.1 3.2.1 4.8 1.7 4.9 4.9.1 1.3.1 1.6.1 4.8s0 3.6-.1 4.8c-.1 3.2-1.7 4.8-4.9 4.9-1.3.1-1.6.1-4.8.1s-3.6 0-4.8-.1c-3.3-.1-4.8-1.7-4.9-4.9C2.2 15.6 2.2 15.2 2.2 12s0-3.6.1-4.8C2.4 3.9 3.9 2.4 7.2 2.3 8.4 2.2 8.8 2.2 12 2.2zm0 4.6a5.2 5.2 0 1 0 0 10.4 5.2 5.2 0 0 0 0-10.4zm0 8.6a3.4 3.4 0 1 1 0-6.8 3.4 3.4 0 0 1 0 6.8zm5.4-9.9a1.2 1.2 0 1 0 0 2.4 1.2 1.2 0 0 0 0-2.4z"/></svg>',
    "tt": '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M16.6 2h-3.4v13.4a2.9 2.9 0 1 1-2.9-2.9c.3 0 .6 0 .9.1V9.1a6.4 6.4 0 1 0 5.4 6.3V8.6a8 8 0 0 0 4.6 1.5V6.7a4.7 4.7 0 0 1-4.6-4.7z"/></svg>',
    "yt": '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M23 7.2a3 3 0 0 0-2.1-2.1C19 4.6 12 4.6 12 4.6s-7 0-8.9.5A3 3 0 0 0 1 7.2 31 31 0 0 0 .5 12 31 31 0 0 0 1 16.8a3 3 0 0 0 2.1 2.1c1.9.5 8.9.5 8.9.5s7 0 8.9-.5a3 3 0 0 0 2.1-2.1 31 31 0 0 0 .5-4.8 31 31 0 0 0-.5-4.8zM9.7 15.1V8.9l5.8 3.1-5.8 3.1z"/></svg>',
    "mail": '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M2 5h20v14H2V5zm2 2v.5l8 5 8-5V7H4zm16 2.8-8 5-8-5V17h16V9.8z"/></svg>',
    "cal": '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M7 2h2v2h6V2h2v2h4v18H3V4h4V2zm12 8H5v10h14V10z"/></svg>',
}

e = html.escape


# ---------------------------------------------------------------- time helpers
def nth_sunday(year: int, month: int, n: int) -> dt.date:
    d = dt.date(year, month, 1)
    d += dt.timedelta(days=(6 - d.weekday()) % 7)
    return d + dt.timedelta(weeks=n - 1)


def pt_offset_hours(local: dt.datetime) -> int:
    """UTC offset for America/Los_Angeles (US rules since 2007), local wall time."""
    start = dt.datetime.combine(nth_sunday(local.year, 3, 2), dt.time(2, 0))
    end = dt.datetime.combine(nth_sunday(local.year, 11, 1), dt.time(2, 0))
    return -7 if start <= local < end else -8


def iso_pt(local: dt.datetime) -> str:
    off = pt_offset_hours(local)
    return local.strftime("%Y-%m-%dT%H:%M") + f"{'-' if off < 0 else '+'}{abs(off):02d}:00"


def parse_iso(s: str) -> dt.datetime:
    return dt.datetime.fromisoformat(s)


def today_pt() -> dt.date:
    utc = dt.datetime.now(dt.timezone.utc).replace(tzinfo=None)
    guess = utc - dt.timedelta(hours=8)
    return (utc + dt.timedelta(hours=pt_offset_hours(guess))).date()


def hour_label(t: dt.datetime) -> str:
    h = t.hour % 12 or 12
    ampm = "AM" if t.hour < 12 else "PM"
    return f"{h}{ampm}" if t.minute == 0 else f"{h}:{t.minute:02d}{ampm}"


def night_label(night: dt.date) -> str:
    return f"{WEEKDAYS[night.weekday()]} Night, {MONTHS_SHORT[night.month - 1]} {night.day}"


# ---------------------------------------------------------------- data
def load() -> dict:
    with DATA.open(encoding="utf-8") as f:
        return json.load(f)


def save(data: dict) -> None:
    with DATA.open("w", encoding="utf-8", newline="\n") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
        f.write("\n")


def roll_dates(data: dict, today: dt.date) -> None:
    r = data["residency"]
    first = dt.date.fromisoformat(r["first_night"])
    start = max(first, today)
    stop = start + dt.timedelta(days=int(r["window_days"]))
    nights = {WEEKDAYS.index(n) for n in r["nights"]}
    sh, sm = map(int, r["start_time"].split(":"))
    eh, em = map(int, r["end_time"].split(":"))
    old = {d["night"]: d for d in data.get("dates", [])}

    out = []
    d = start
    while d < stop:
        if d.weekday() in nights:
            key = d.isoformat()
            clock_day = d + dt.timedelta(days=1) if r.get("starts_after_midnight") else d
            s = dt.datetime.combine(clock_day, dt.time(sh, sm))
            en = dt.datetime.combine(clock_day, dt.time(eh, em))
            if en <= s:
                en += dt.timedelta(days=1)
            prev = old.get(key, {})
            out.append({
                "id": f"aad-{key}",
                "night": key,
                "title": prev.get("title") or r["title"],
                "date_label": night_label(d),
                "start": iso_pt(s),
                "end": iso_pt(en),
                "city": r["city"],
                "venue": r["venue_name"],
                "tickets": prev.get("tickets", ""),
                "price": prev.get("price") or r.get("price", ""),
                "rsvp_phone": prev.get("rsvp_phone") or r["rsvp_phone"],
                "status": prev.get("status", "scheduled"),
                "note": prev.get("note", ""),
                **({"cover": prev["cover"]} if prev.get("cover") else {}),
                **({"description": prev["description"]} if prev.get("description") else {}),
            })
        d += dt.timedelta(days=1)
    data["dates"] = out


def all_upcoming(data: dict, today: dt.date) -> list[dict]:
    items = []
    for ev in data.get("dates", []) + data.get("one_off", []):
        end = parse_iso(ev["end"])
        if end.date() >= today:
            items.append(ev)
    items.sort(key=lambda x: parse_iso(x["start"]))
    return items


def validate(data: dict) -> None:
    need = ["id", "title", "date_label", "start", "end", "city", "venue", "rsvp_phone"]
    for ev in data.get("one_off", []):
        missing = [k for k in need if not ev.get(k)]
        if missing:
            sys.exit(f"one_off event {ev.get('id', '?')} is missing: {', '.join(missing)}")
        parse_iso(ev["start"]), parse_iso(ev["end"])
    for ev in data.get("dates", []) + data.get("one_off", []):
        if ev.get("status", "scheduled") not in ("scheduled", "cancelled"):
            sys.exit(f"{ev['id']}: status must be scheduled or cancelled")


# ---------------------------------------------------------------- html bits
def tel(phone: str) -> str:
    digits = re.sub(r"\D", "", phone)
    if len(digits) == 10:
        digits = "1" + digits
    return "tel:+" + digits


def loc_of(ev: dict, data: dict) -> dict:
    """Venue name, address and map link for an event (residency nights use the residency venue)."""
    r = data["residency"]
    if ev["id"].startswith("aad-") or not ev.get("address"):
        return {"place": r["venue_place"], "address": r["address_full"], "maps": r["maps_url"]}
    q = (ev["venue"] + " " + ev["address"]).replace(" ", "+")
    return {"place": ev["venue"], "address": ev["address"],
            "maps": "https://www.google.com/maps/search/?api=1&query=" + q}


def where_block(data: dict) -> str:
    r = data["residency"]
    return (
        f'<div class="where" id="where">\n'
        f'<h3>Where it is</h3>\n'
        f'<p class="where-addr"><strong>{e(r["venue_place"])}</strong><br>{e(r["address_full"])}</p>\n'
        f'<p>{e(r["landmark"])} Doors at 11PM Friday and Saturday night. 21+.</p>\n'
        f'<p><a class="btn gold map" href="{e(r["maps_url"])}" target="_blank" rel="noopener">Open in Google Maps</a></p>\n'
        f'<div class="map" style="position:relative;aspect-ratio:16/9;border-radius:12px;overflow:hidden;margin:10px 0">'
        f'<iframe src="{e(r["maps_embed"])}" title="Map to {e(r["venue_place"])}, {e(r["address_full"])}" loading="lazy" '
        f'referrerpolicy="no-referrer-when-downgrade" style="position:absolute;inset:0;width:100%;height:100%;border:0"></iframe></div>\n'
        f'</div>'
    )


def event_li(ev: dict, data: dict, prefix: str, ics_prefix: str) -> str:
    s, en = parse_iso(ev["start"]), parse_iso(ev["end"])
    cancelled = ev.get("status") == "cancelled"
    links = []
    if not cancelled:
        links.append(f'<a class="rsvp" href="{tel(ev["rsvp_phone"])}">RSVP {e(ev["rsvp_phone"])}</a>')
        links.append(f'<a href="{ics_prefix}ics/{e(ev["id"])}.ics">Add to calendar</a>')
        if ev.get("tickets"):
            links.append(f'<a class="tix" href="{e(ev["tickets"])}" target="_blank" rel="noopener">Tickets</a>')
    loc = loc_of(ev, data)
    if not cancelled:
        links.append(f'<a class="map" href="{e(loc["maps"])}" target="_blank" rel="noopener">Directions</a>')
    links.append(f'<a href="{e(data["links"]["tiktok"])}" target="_blank" rel="noopener">TikTok</a>')
    age = data["residency"].get("age", "")
    what = f'<strong><a href="{ics_prefix}{event_slug(ev)}/">{e(ev["title"])}</a></strong><br>{e(loc["place"])}, {e(loc["address"])}'
    if age and ev["id"].startswith("aad-"):
        what += f" &bull; {e(age)}"
    status = '<span class="ev-cancel">Cancelled.</span> ' if cancelled else ""
    note = f'<p class="ev-note">{status}{e(ev.get("note", ""))}</p>' if (ev.get("note") or cancelled) else ""
    return (
        f'<li class="ev" id="{e(ev["id"])}">'
        f'<div class="ev-when"><span class="ev-day">{e(ev["date_label"])}</span>'
        f'<span class="ev-time">{hour_label(s)} {e(ev["end_label"]) if ev.get("end_label") else "to " + hour_label(en)}</span></div>'
        f'<div class="ev-what">{what}</div>'
        f'<div class="ev-act">{"".join(links)}</div>{note}</li>'
    )


def upcoming_block(items: list[dict], data: dict, prefix: str, count: int) -> str:
    lis = "\n".join(event_li(ev, data, prefix, prefix + "events/") for ev in items[:count])
    return (
        f'<section class="seo upcoming panel" id="upcoming">\n'
        f'<h2>Upcoming <span class="red">Dates</span></h2>\n'
        f'<p>Afrobeats After Dark, every Friday and Saturday night, 11PM to 4AM at {e(data["residency"]["venue_place"])}, '
        f'{e(data["residency"]["address_full"])}. 21+. '
        f'RSVP and VIP tables: <a href="{tel(data["residency"]["rsvp_phone"])}">{e(data["residency"]["rsvp_phone"])}</a>.</p>\n'
        f'{where_block(data)}\n'
        f'<ul class="evlist">\n{lis}\n</ul>\n'
        f'<p class="more"><a href="{prefix}events/">See the full calendar</a></p>\n'
        f'</section>'
    )


def find_footer(data: dict, prefix: str) -> str:
    L = data["links"]
    r = data["residency"]
    chips = "".join(
        f'<li><a href="https://www.tiktok.com/tag/{t}" target="_blank" rel="noopener">#{t}</a></li>'
        for t in HASHTAGS
    )
    return (
        '<footer class="find" id="find-dj-zuko">\n'
        '<h2>Find <span class="gold">DJ Zuko</span></h2>\n'
        f'<p class="find-sub">Afrobeats DJ in Las Vegas, NV. Every Friday and Saturday night, 11PM to 4AM, at Afrobeats After Dark, '
        f'{e(r["venue_place"])}, {e(r["address_full"])}. <a href="{e(r["maps_url"])}" target="_blank" rel="noopener">Get directions</a>.</p>\n'
        '<div class="socials">'
        f'<a href="{e(L["tiktok"])}" target="_blank" rel="noopener">{ICON["tt"]}TikTok @djzuko_</a>'
        f'<a href="{e(L["youtube"])}" target="_blank" rel="noopener">{ICON["yt"]}YouTube</a>'
        f'<a href="{e(L["booking_mailto"])}">{ICON["mail"]}Book DJ Zuko</a>'
        f'<a href="{prefix}events/">{ICON["cal"]}Events calendar</a>'
        f'<a href="{e(r["maps_url"])}" target="_blank" rel="noopener">{ICON["cal"]}Directions</a>'
        '</div>\n'
        f'<ul class="chips">{chips}</ul>\n'
        '<nav class="sitelinks" aria-label="Site">'
        f'<a href="{prefix or "./"}">Home</a>'
        f'<a href="{prefix}events/">Upcoming events</a>'
        f'<a href="{prefix}afrobeats-las-vegas/">Afrobeats in Las Vegas</a>'
        f'<a href="{prefix}amapiano-las-vegas/">Amapiano in Las Vegas</a>'
        f'<a href="{prefix}dancehall-las-vegas/">Dancehall in Las Vegas</a>'
        f'<a href="{prefix}afrobeats-dj-las-vegas/">Book an Afrobeats DJ</a>'
        '</nav>\n'
        f'<p class="find-contact">Booking: <a href="{e(L["booking_mailto"])}">{e(L["booking_email"])}</a> &bull; '
        f'<a href="{tel(L["booking_phone"])}">{e(L["booking_phone"])}</a></p>\n'
        '</footer>'
    )


def replace_between(text: str, name: str, fn) -> str:
    pat = re.compile(r"(<!-- %s:START(?P<args>[^>]*)-->)(.*?)(<!-- %s:END -->)" % (name, name), re.S)

    def sub(m):
        return m.group(1) + "\n" + fn(m.group("args")) + "\n" + m.group(4)

    return pat.sub(sub, text)


def event_slug(ev: dict) -> str:
    return ev["night"] if ev.get("night") else ev["id"]


def event_url(ev: dict, data: dict) -> str:
    return f"{data['site_url']}events/{event_slug(ev)}/"


# ---------------------------------------------------------------- JSON-LD
def event_jsonld(ev: dict, data: dict) -> dict:
    base = data["site_url"]
    r = data["residency"]
    obj = {
        "@type": "MusicEvent",
        "@id": event_url(ev, data) + "#event",
        "name": ev["title"],
        "description": ev.get("description") or r["description"],
        "startDate": ev["start"],
        "endDate": ev["end"],
        "eventStatus": "https://schema.org/EventCancelled" if ev.get("status") == "cancelled"
        else "https://schema.org/EventScheduled",
        "eventAttendanceMode": "https://schema.org/OfflineEventAttendanceMode",
        "location": {
            "@type": "Place",
            "name": loc_of(ev, data)["place"],
            "address": {
                "@type": "PostalAddress",
                "streetAddress": r["street"] if ev["id"].startswith("aad-") else ev.get("street") or ev.get("address", ""),
                "addressLocality": "Las Vegas",
                "addressRegion": "NV",
                "postalCode": r["postal_code"] if ev["id"].startswith("aad-") else ev.get("postal_code", ""),
                "addressCountry": "US",
            },
            "hasMap": loc_of(ev, data)["maps"],
        },
        "image": [base + "assets/" + ev["cover"]] if ev.get("cover") else [base + "assets/afrobeats-after-dark-11pm-cover.jpg", base + "assets/afrobeats-after-dark-11pm-flyer.jpg"]
        if ev["id"].startswith("aad-") else [base + "og-v2.jpg"],
        "url": event_url(ev, data),
        "performer": {"@type": "Person", "@id": base + "#person", "name": "DJ Zuko", "url": base},
        "organizer": {"@type": "Organization", "name": ev["organizer"]} if ev.get("organizer")
        else {"@type": "Organization", "name": r["series_name"], "url": r["promoter_instagram"]},
    }
    if ev["id"].startswith("aad-") and r.get("age") == "21+":
        obj["typicalAgeRange"] = "21-"
    if ev.get("tickets"):
        offer = {"@type": "Offer", "url": ev["tickets"], "availability": "https://schema.org/InStock"}
        if str(ev.get("price", "")).strip():
            offer["price"] = str(ev["price"]).strip()
            offer["priceCurrency"] = "USD"
        obj["offers"] = offer
    return obj


# ---------------------------------------------------------------- ICS
def ics_escape(s: str) -> str:
    return s.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")


def ics_fold(line: str) -> str:
    out, cur = [], b""
    for ch in line:
        b = ch.encode("utf-8")
        limit = 75 if not out else 74
        if len(cur) + len(b) > limit:
            out.append(cur.decode("utf-8"))
            cur = b""
        cur += b
    out.append(cur.decode("utf-8"))
    return "\r\n ".join(out)


def ics_write(path: Path, lines: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(("\r\n".join(ics_fold(l) for l in lines) + "\r\n").encode("utf-8"))


VTIMEZONE = [
    "BEGIN:VTIMEZONE", "TZID:America/Los_Angeles",
    "BEGIN:DAYLIGHT", "TZOFFSETFROM:-0800", "TZOFFSETTO:-0700", "TZNAME:PDT",
    "DTSTART:20070311T020000", "RRULE:FREQ=YEARLY;BYMONTH=3;BYDAY=2SU", "END:DAYLIGHT",
    "BEGIN:STANDARD", "TZOFFSETFROM:-0700", "TZOFFSETTO:-0800", "TZNAME:PST",
    "DTSTART:20071104T020000", "RRULE:FREQ=YEARLY;BYMONTH=11;BYDAY=1SU", "END:STANDARD",
    "END:VTIMEZONE",
]


def to_utc_stamp(s: str) -> str:
    return parse_iso(s).astimezone(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def ics_description(data: dict, ev: dict | None = None) -> str:
    r = data["residency"]
    parts = [(ev or {}).get("description") or r["description"]]
    if ev and ev.get("note"):
        parts.append(ev["note"])
    if ev and ev.get("tickets"):
        parts.append("Tickets: " + ev["tickets"])
    parts.append("Calendar: " + data["site_url"] + "events/")
    return " ".join(parts)


def build_ics(data: dict, stamp: str) -> None:
    r = data["residency"]
    first_night = dt.date.fromisoformat(r["first_night"])
    clock_day = first_night + dt.timedelta(days=1) if r.get("starts_after_midnight") else first_night
    sh, sm = map(int, r["start_time"].split(":"))
    eh, em = map(int, r["end_time"].split(":"))
    # If a night starts after midnight its clock weekday is one day later.
    shift = 1 if r.get("starts_after_midnight") else 0
    end_day = clock_day + dt.timedelta(days=1) if (eh, em) <= (sh, sm) else clock_day
    byday = ",".join(["MO", "TU", "WE", "TH", "FR", "SA", "SU"][(WEEKDAYS.index(n) + shift) % 7] for n in r["nights"])
    loc = f'{r["venue_place"]}, {r["address_full"]}'
    lines = [
        "BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//DJ Zuko//Events//EN", "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH", "X-WR-CALNAME:DJ Zuko at Afrobeats After Dark", "X-WR-TIMEZONE:America/Los_Angeles",
        *VTIMEZONE,
        "BEGIN:VEVENT",
        "UID:afrobeats-after-dark-weekly@striker9000.github.io",
        f"DTSTAMP:{stamp}",
        f"DTSTART;TZID=America/Los_Angeles:{clock_day:%Y%m%d}T{sh:02d}{sm:02d}00",
        f"DTEND;TZID=America/Los_Angeles:{end_day:%Y%m%d}T{eh:02d}{em:02d}00",
        f"RRULE:FREQ=WEEKLY;BYDAY={byday}",
        *[f"EXDATE;TZID=America/Los_Angeles:{parse_iso(d['start']):%Y%m%dT%H%M%S}"
          for d in data.get("dates", []) if d.get("status") == "cancelled"],
        f"SUMMARY:{ics_escape(r['title'])}",
        f"LOCATION:{ics_escape(loc)}",
        f"DESCRIPTION:{ics_escape(ics_description(data))}",
        f"URL:{data['site_url']}events/",
        "END:VEVENT", "END:VCALENDAR",
    ]
    ics_write(RECURRING_ICS, lines)

    if ICS_DIR.exists():
        for old in ICS_DIR.glob("*.ics"):
            old.unlink()
    for ev in data.get("dates", []) + data.get("one_off", []):
        status = "CANCELLED" if ev.get("status") == "cancelled" else "CONFIRMED"
        ics_write(ICS_DIR / f"{ev['id']}.ics", [
            "BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//DJ Zuko//Events//EN", "METHOD:PUBLISH",
            "BEGIN:VEVENT",
            f"UID:{ev['id']}@striker9000.github.io",
            f"DTSTAMP:{stamp}",
            f"DTSTART:{to_utc_stamp(ev['start'])}",
            f"DTEND:{to_utc_stamp(ev['end'])}",
            f"STATUS:{status}",
            f"SUMMARY:{ics_escape(ev['title'])}",
            f"LOCATION:{ics_escape(loc_of(ev, data)['place'] + ', ' + loc_of(ev, data)['address'])}",
            f"DESCRIPTION:{ics_escape(ics_description(data, ev))}",
            f"URL:{event_url(ev, data)}",
            "END:VEVENT", "END:VCALENDAR",
        ])


# ---------------------------------------------------------------- events page
EVENTS_PAGE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Afrobeats This Weekend in Las Vegas | DJ Zuko Events Calendar</title>
<meta name="description" content="Afrobeats this weekend in Las Vegas: DJ Zuko plays Afrobeats, amapiano and dancehall every Friday and Saturday night, 11PM to 4AM, at Afrobeats After Dark. 21+. RSVP 702-769-7264.">
<meta name="theme-color" content="#0a0a0b">
<link rel="canonical" href="{base}events/">
<meta property="og:type" content="website">
<meta property="og:title" content="Afrobeats This Weekend in Las Vegas | DJ Zuko Events">
<meta property="og:description" content="Every Friday and Saturday night, 11PM to 4AM, Afrobeats After Dark in Las Vegas. Full calendar, RSVP and add to calendar.">
<meta property="og:url" content="{base}events/">
<meta property="og:site_name" content="DJ Zuko">
<meta property="og:image" content="{base}og-v2.jpg">
<meta name="twitter:card" content="summary_large_image">
<link rel="stylesheet" href="../assets/site.css">
<script type="application/ld+json">
{events_ld}
</script>
<script type="application/ld+json">
{crumbs_ld}
</script>
</head>
<body>
<div class="wrap page">
<header class="top">
<a class="brand" href="../">DJ <span class="z">ZUKO</span></a>
<nav class="topnav" aria-label="Main"><a href="../">Home</a><a href="./" aria-current="page">Events</a><a href="../afrobeats-las-vegas/">Afrobeats LV</a><a href="../amapiano-las-vegas/">Amapiano LV</a><a href="../dancehall-las-vegas/">Dancehall LV</a><a href="../afrobeats-dj-las-vegas/">Book a DJ</a></nav>
</header>
<p class="crumbs"><a href="../">Home</a> / Events</p>
<h1>Afrobeats This Weekend in <span class="red">Las Vegas</span></h1>
<p class="lede">{this_weekend}</p>
<p>DJ Zuko holds down Afrobeats After Dark every Friday and Saturday night from 11PM to 4AM at {venue_place}, {address_full}. Expect Afrobeats, amapiano, dancehall, house, hip hop and R&amp;B, with premium hookah, bottle service and suya. It's 21+ with no cover. For RSVP and VIP tables call <a href="{rsvp_tel}">{rsvp}</a>, and follow the promoter at <a href="{promoter_ig}" target="_blank" rel="noopener">@afterdark_lasvegas</a> for flyers.</p>
<div class="btnrow">
<a class="btn gold" href="{maps}" target="_blank" rel="noopener">Directions: {address_full}</a>
<a class="btn book" href="{rsvp_tel}">RSVP {rsvp}</a>
<a class="btn gold" href="dj-zuko-afrobeats-after-dark.ics">Add every weekend to your calendar</a>
<a class="btn" href="{tiktok}" target="_blank" rel="noopener">TikTok @djzuko_</a>
</div>
{where}
<p>Times are Las Vegas time. "Friday Night" starts at 11PM Friday and runs until 4AM Saturday. Tickets links show up here once they go live.</p>
{months}
<!-- FIND:START -->
<!-- FIND:END -->
</div>
</body>
</html>
"""


def this_weekend_text(items: list[dict]) -> str:
    res = [ev for ev in items if ev["id"].startswith("aad-") and ev.get("status") != "cancelled"][:2]
    if not res:
        return "Check back soon for the next dates."
    labels = " and ".join(ev["date_label"] for ev in res)
    return f"Next up: {labels}, 11PM to 4AM at Afrobeats After Dark, Royal Hookah Lounge, 1405 E Sunset Rd Ste 200, Las Vegas, NV 89119."


def build_events_page(data: dict, items: list[dict]) -> str:
    base = data["site_url"]
    r = data["residency"]
    months, order = {}, []
    for ev in items:
        s = parse_iso(ev["start"])
        night = dt.date.fromisoformat(ev["night"]) if ev.get("night") else s.date()
        key = (night.year, night.month)
        if key not in months:
            months[key] = []
            order.append(key)
        months[key].append(ev)
    blocks = []
    for (y, m) in order:
        lis = "\n".join(event_li(ev, data, "../", "") for ev in months[(y, m)])
        blocks.append(f'<h2 class="month">{MONTHS_LONG[m - 1]} {y}</h2>\n<ul class="evlist">\n{lis}\n</ul>')
    events_ld = {"@context": "https://schema.org", "@graph": [event_jsonld(ev, data) for ev in items]}
    crumbs_ld = {
        "@context": "https://schema.org", "@type": "BreadcrumbList",
        "itemListElement": [
            {"@type": "ListItem", "position": 1, "name": "DJ Zuko", "item": base},
            {"@type": "ListItem", "position": 2, "name": "Events", "item": base + "events/"},
        ],
    }
    page = EVENTS_PAGE
    for k, v in {
        "{base}": base,
        "{events_ld}": json.dumps(events_ld, indent=1, ensure_ascii=False),
        "{crumbs_ld}": json.dumps(crumbs_ld, indent=1, ensure_ascii=False),
        "{this_weekend}": e(this_weekend_text(items)),
        "{rsvp_tel}": tel(r["rsvp_phone"]),
        "{rsvp}": e(r["rsvp_phone"]),
        "{promoter_ig}": e(r["promoter_instagram"]),
        "{tiktok}": e(data["links"]["tiktok"]),
        "{months}": "\n".join(blocks),
        "{venue_place}": e(r["venue_place"]),
        "{address_full}": e(r["address_full"]),
        "{maps}": e(r["maps_url"]),
        "{where}": where_block(data),
    }.items():
        page = page.replace(k, v)
    return page


# ---------------------------------------------------------------- one page per night
NIGHT_PAGE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title}</title>
<meta name="description" content="{desc}">
<meta name="theme-color" content="#0a0a0b">
<link rel="canonical" href="{url}">
<meta property="og:type" content="website">
<meta property="og:title" content="{title}">
<meta property="og:description" content="{desc}">
<meta property="og:url" content="{url}">
<meta property="og:site_name" content="DJ Zuko">
<meta property="og:image" content="{base}assets/{cover}">
<meta name="twitter:card" content="summary_large_image">
<link rel="stylesheet" href="../../assets/site.css">
<script type="application/ld+json">
{ld}
</script>
<script type="application/ld+json">
{crumbs}
</script>
</head>
<body>
<div class="wrap page">
<header class="top">
<a class="brand" href="../../">DJ <span class="z">ZUKO</span></a>
<nav class="topnav" aria-label="Main"><a href="../../">Home</a><a href="../">Events</a><a href="../../afrobeats-las-vegas/">Afrobeats LV</a><a href="../../amapiano-las-vegas/">Amapiano LV</a><a href="../../dancehall-las-vegas/">Dancehall LV</a><a href="../../afrobeats-dj-las-vegas/">Book a DJ</a></nav>
</header>
<p class="crumbs"><a href="../../">Home</a> / <a href="../">Events</a> / {label}</p>
<h1>{ny}Afrobeats in <span class="red">Las Vegas</span>, {long_date}</h1>
<p class="lede">{status}DJ Zuko plays Afrobeats After Dark on {long_date}, {t0} to {t1}, at {place}, {address}. 21+. No cover.</p>
<div class="btnrow">
{buttons}
</div>
<p><img src="../../assets/{cover}" alt="{ny}Afrobeats After Dark with DJ Zuko, 11PM to 4AM at Royal Hookah Lounge, Las Vegas" width="2160" height="1080" style="width:100%;height:auto;border-radius:12px"></p>
<h2>The details</h2>
<ul>
<li><strong>When:</strong> {long_date}, {t0} to {t1} ({end_day} morning), Las Vegas time</li>
<li><strong>Where:</strong> {place}, {address}</li>
<li><strong>Music:</strong> {music}</li>
<li><strong>Age:</strong> 21+ with ID</li>
<li><strong>Cover:</strong> No cover</li>
<li><strong>RSVP and VIP tables:</strong> <a href="{rsvp_tel}">{rsvp}</a></li>
</ul>
{note}
{where}
<p>{prevnext}</p>
<!-- FIND:START -->
<!-- FIND:END -->
</div>
</body>
</html>
"""


def build_night_page(ev: dict, items: list[dict], data: dict) -> str:
    base, r, loc = data["site_url"], data["residency"], loc_of(ev, data)
    s, en = parse_iso(ev["start"]), parse_iso(ev["end"])
    night = dt.date.fromisoformat(ev["night"])
    long_date = f"{WEEKDAYS[night.weekday()]}, {MONTHS_LONG[night.month - 1]} {night.day}, {night.year}"
    short = f"{WEEKDAYS[night.weekday()]} {MONTHS_SHORT[night.month - 1]} {night.day}"
    cancelled = ev.get("status") == "cancelled"
    btn = []
    if not cancelled:
        btn.append(f'<a class="btn book" href="{tel(ev["rsvp_phone"])}">RSVP {e(ev["rsvp_phone"])}</a>')
        if ev.get("tickets"):
            btn.append(f'<a class="btn gold" href="{e(ev["tickets"])}" target="_blank" rel="noopener">RSVP on Eventbrite</a>')
        btn.append(f'<a class="btn" href="../ics/{e(ev["id"])}.ics">Add to calendar</a>')
    btn.append(f'<a class="btn gold" href="{e(loc["maps"])}" target="_blank" rel="noopener">Directions</a>')
    i = items.index(ev)
    pn = [f'<a href="../{event_slug(o)}/">{w}: {e(o["date_label"])}</a>'
          for w, o in (("Before", items[i - 1] if i else None), ("Next", items[i + 1] if i + 1 < len(items) else None)) if o]
    pn.append('<a href="../">Full calendar</a>')
    ld = {"@context": "https://schema.org", **event_jsonld(ev, data)}
    crumbs = {"@context": "https://schema.org", "@type": "BreadcrumbList", "itemListElement": [
        {"@type": "ListItem", "position": 1, "name": "DJ Zuko", "item": base},
        {"@type": "ListItem", "position": 2, "name": "Events", "item": base + "events/"},
        {"@type": "ListItem", "position": 3, "name": ev["date_label"], "item": event_url(ev, data)}]}
    page = NIGHT_PAGE
    one = not ev["id"].startswith("aad-")
    if one:  # one-off nights use their own wording: no Afrobeats or 21+ claims unless events.json says so
        t0 = hour_label(s) + " " + (ev.get("end_label") or "to " + hour_label(en))
        for a, b in {
            '<h1>{ny}Afrobeats in <span class="red">Las Vegas</span>, {long_date}</h1>': '<h1>' + e(ev["title"]) + '</h1>',
            'DJ Zuko plays Afrobeats After Dark on {long_date}, {t0} to {t1}, at {place}, {address}. 21+. No cover.': e(ev["description"]),
            '{ny}Afrobeats After Dark with DJ Zuko, 11PM to 4AM at Royal Hookah Lounge, Las Vegas': e(ev["title"]) + ', {place}, Las Vegas',
            '{t0} to {t1} ({end_day} morning), Las Vegas time': t0 + ', Las Vegas time',
            '<li><strong>Music:</strong> {music}</li>\n<li><strong>Age:</strong> 21+ with ID</li>\n<li><strong>Cover:</strong> No cover</li>': '<li><strong>Music:</strong> DJ Zuko</li>',
            'RSVP and VIP tables:': 'Tables and reservations:',
            '{where}\n': '',
        }.items():
            assert a in page, a
            page = page.replace(a, b)
    for k, v in {
        "{title}": e(f"{ev['title']}, {short} {night.year}") if one else e(("New Year Weekend " if ev.get("cover") else "") + f"Afrobeats Las Vegas, {short} {night.year} | Afrobeats After Dark ft. DJ Zuko"),
        "{desc}": e(ev["description"]) if one else e(f"Afrobeats, amapiano and dancehall in Las Vegas on {long_date}, {hour_label(s)} to {hour_label(en)} at "
                    f"{loc['place']}, {r['street']}. DJ Zuko. 21+. No cover. RSVP {ev['rsvp_phone']}."),
        "{ld}": json.dumps(ld, indent=1, ensure_ascii=False),
        "{crumbs}": json.dumps(crumbs, indent=1, ensure_ascii=False),
        "{cover}": ev.get("cover") or "afrobeats-after-dark-11pm-cover.jpg",
        "{ny}": "New Year Weekend " if ev.get("cover") else "",
        "{url}": event_url(ev, data), "{base}": base,
        "{label}": e(ev["date_label"]), "{long_date}": long_date,
        "{status}": '<strong>This night is cancelled.</strong> ' if cancelled else "",
        "{t0}": hour_label(s), "{t1}": hour_label(en), "{end_day}": WEEKDAYS[en.weekday()],
        "{place}": e(loc["place"]), "{address}": e(loc["address"]),
        "{music}": e(", ".join(r["music"])), "{buttons}": "\n".join(btn),
        "{rsvp_tel}": tel(ev["rsvp_phone"]), "{rsvp}": e(ev["rsvp_phone"]),
        "{note}": f'<p>{e(ev["note"])}</p>' if ev.get("note") else "",
        "{where}": where_block(data), "{prevnext}": " &bull; ".join(pn),
    }.items():
        page = page.replace(k, v)
    return replace_between(page, "FIND", lambda _a: find_footer(data, "../../"))


def build_night_pages(data: dict, items: list[dict]) -> list[str]:
    nights = [ev for ev in items if ev.get("night")]
    keep = {event_slug(ev) for ev in nights}
    for d in EVENTS_DIR.iterdir():
        if d.is_dir() and re.fullmatch(r"\d{4}-\d\d-\d\d", d.name) and d.name not in keep:
            (d / "index.html").unlink(missing_ok=True)
            d.rmdir()
    for ev in nights:
        d = EVENTS_DIR / event_slug(ev)
        d.mkdir(exist_ok=True)
        (d / "index.html").write_text(build_night_page(ev, nights, data), encoding="utf-8", newline="\n")
    return [f"events/{event_slug(ev)}/" for ev in nights if ev.get("status") != "cancelled"]


def build_sitemap(data: dict, today: dt.date, night_paths: list[str]) -> None:
    paths = [rel[: -len("index.html")] for rel in PAGES] + night_paths
    rows = "".join(f"  <url>\n    <loc>{data['site_url']}{p}</loc>\n    <lastmod>{today}</lastmod>\n  </url>\n" for p in paths)
    (ROOT / "sitemap.xml").write_text(
        '<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
        + rows + "</urlset>\n", encoding="utf-8", newline="\n")


# ---------------------------------------------------------------- main
def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--today", help="YYYY-MM-DD, defaults to today in Las Vegas")
    ap.add_argument("--no-roll", action="store_true", help="do not regenerate residency dates in events.json")
    args = ap.parse_args()
    today = dt.date.fromisoformat(args.today) if args.today else today_pt()

    data = load()
    if not args.no_roll:
        roll_dates(data, today)
        save(data)
    validate(data)
    items = all_upcoming(data, today)

    EVENTS_DIR.mkdir(exist_ok=True)
    (EVENTS_DIR / "index.html").write_text(build_events_page(data, items), encoding="utf-8", newline="\n")
    stamp = f"{today:%Y%m%d}T000000Z"  # stable per day, keeps git diffs quiet
    build_ics(data, stamp)
    build_sitemap(data, today, build_night_pages(data, items))

    for rel, prefix in PAGES.items():
        p = ROOT / rel
        if not p.exists():
            print(f"skip (missing): {rel}")
            continue
        text = p.read_text(encoding="utf-8")

        def up(args, prefix=prefix):
            m = re.search(r"count=(\d+)", args or "")
            return upcoming_block(items, data, prefix, int(m.group(1)) if m else 8)

        text = replace_between(text, "UPCOMING", up)
        text = replace_between(text, "FIND", lambda _a, prefix=prefix: find_footer(data, prefix))
        p.write_text(text, encoding="utf-8", newline="\n")
        print(f"built: {rel}")

    print(f"today={today}  upcoming={len(items)}  first={items[0]['date_label'] if items else 'none'}")


if __name__ == "__main__":
    main()
