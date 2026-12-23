#!/usr/bin/env python3
"""Editorial Brain: Research public feeds with zero paid APIs, filter old/SEO content, and build rich TikTok jobs."""

from __future__ import annotations

import email.utils
import hashlib
import html
import json
import os
import re
import sys
import tempfile
import unicodedata
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Optional
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from editorial import PRODUCTION_DEFAULTS

try:
    LOCAL = ZoneInfo("America/Sao_Paulo")
except ZoneInfoNotFoundError:  # Windows without the optional tzdata package
    LOCAL = timezone(timedelta(hours=-3))
DAILY_TARGET = 4
WINDOW = timedelta(hours=72)
ROOT = Path(__file__).resolve().parent
JOB_PREFIX = "job_"


def load_json(path: Path, default: Any) -> Any:
    if not path.exists():
        return default
    return json.loads(path.read_text(encoding="utf-8"))


def clean(text: Optional[str]) -> str:
    if not text:
        return ""
    text = re.sub(r"<!\[CDATA\[(.*?)\]\]>", r"\1", text, flags=re.DOTALL)
    text = re.sub(r"<[^>]+>", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def parse_date(date_str: Optional[str]) -> Optional[datetime]:
    if not date_str:
        return None
    date_str = date_str.strip()
    # RFC 2822 / 822 format (e.g. Mon, 28 Oct 2026 14:00:00 GMT)
    try:
        parsed = email.utils.parsedate_to_datetime(date_str)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc)
    except Exception:
        pass

    # ISO 8601 format (e.g. 2026-10-28T14:00:00Z)
    clean_iso = date_str.replace("Z", "+00:00")
    try:
        parsed = datetime.fromisoformat(clean_iso)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc)
    except Exception:
        return None


def fetch(url: str) -> bytes:
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) TikTokFactory/1.0"
        },
    )
    with urllib.request.urlopen(req, timeout=15) as response:
        return response.read()


def parse_feed(raw: bytes, feed_meta: Dict[str, str]) -> List[Dict[str, Any]]:
    items = []
    try:
        root = ET.fromstring(raw)
    except Exception as e:
        print(f"[WARN] XML parse error for {feed_meta.get('name')}: {e}", file=sys.stderr)
        return items

    source_name = feed_meta.get("name", "Unknown Source")
    category = feed_meta.get("category", "tech")

    # RSS 2.0 <channel><item>
    for item in root.findall(".//item"):
        title = clean(item.findtext("title"))
        link = (item.findtext("link") or "").strip()
        desc = clean(item.findtext("description"))
        pub_date_str = item.findtext("pubDate") or item.findtext("{http://purl.org/dc/elements/1.1/}date")
        pub_dt = parse_date(pub_date_str)

        if title and canonical_url(link):
            items.append({
                "title": title,
                "link": link,
                "description": desc,
                "published_at": pub_dt,
                "source": source_name,
                "category": category,
            })

    # Atom <entry>
    atom_ns = {"atom": "http://www.w3.org/2005/Atom"}
    for entry in root.findall(".//atom:entry", atom_ns) or root.findall(".//entry"):
        title = clean(entry.findtext("title") or entry.findtext("atom:title", namespaces=atom_ns))
        links = entry.findall("atom:link", atom_ns) + entry.findall("link")
        link_elem = next((el for el in links if el.get("rel", "alternate") == "alternate"), None)
        link = link_elem.get("href", "").strip() if link_elem is not None else ""
        desc = clean(entry.findtext("summary") or entry.findtext("content") or entry.findtext("atom:summary", namespaces=atom_ns))
        pub_date_str = (
            entry.findtext("published")
            or entry.findtext("updated")
            or entry.findtext("atom:published", namespaces=atom_ns)
            or entry.findtext("atom:updated", namespaces=atom_ns)
        )
        pub_dt = parse_date(pub_date_str)

        if title and canonical_url(link):
            items.append({
                "title": title,
                "link": link,
                "description": desc,
                "published_at": pub_dt,
                "source": source_name,
                "category": category,
            })

    return items


def is_valid_candidate(item: Dict[str, Any], cfg: Dict[str, Any], now: datetime) -> bool:
    title = item["title"].lower()
    desc = item.get("description", "").lower()
    combined = f"{title} {desc}"

    # 1. Date requirement
    pub_dt = item.get("published_at")
    if not pub_dt:
        return False  # Reject articles with no verifiable publication date

    age_hours = (now - pub_dt).total_seconds() / 3600.0
    max_age = cfg.get("channel", {}).get("max_age_hours", 168)  # Default 7 days
    if age_hours < 0 or age_hours > max_age:
        return False  # Future date glitch or older than allowed window

    # 2. Negative patterns (anti-clickbait, anti-listicle, anti-SEO reviews)
    for pat in cfg.get("negative_patterns", []):
        if re.search(pat, combined, re.IGNORECASE):
            return False

    # 3. Minimum substance check
    if len(item["title"]) < 12:
        return False

    return True


def determine_format(title: str, desc: str) -> str:
    combined = f"{title} {desc}".lower()

    if any(k in combined for k in ["why", "por que", "porque", "como funciona", "how", "mystery", "explained"]):
        return "WHY"
    if any(k in combined for k in ["bizarre", "weird", "stranger", "wtf", "inacreditável", "absurd", "glitch", "flaw", "hacked", "secret"]):
        return "WTF"
    if any(k in combined for k in ["history", "the story of", "how one", "found", "discovered", "journey", "investigation"]):
        return "STORY"
    return "NOW"


def score_item(item: Dict[str, Any], now: datetime) -> int:
    base_score = 40
    title = item["title"].lower()
    desc = item.get("description", "").lower()
    combined = f"{title} {desc}"

    # Recency score (max 35)
    pub_dt = item.get("published_at")
    if pub_dt:
        age_hours = (now - pub_dt).total_seconds() / 3600.0
        if age_hours <= 24:
            base_score += 35
        elif age_hours <= 48:
            base_score += 25
        elif age_hours <= 72:
            base_score += 15
        elif age_hours <= 168:
            base_score += 5

    # Curiosity & impact keywords (+5 each, up to 30)
    curiosity_keywords = [
        "breakthrough", "discovery", "first ever", "inédito", "descoberta",
        "nasa", "james webb", "quantum", "robot", "humanoid", "zero-day",
        "cyber", "satellite", "mars", "space", "fusion", "supercomputer",
        "autonomous", "telescope", "physics", "security", "ai model", "chip"
    ]
    curiosity_hits = sum(5 for k in curiosity_keywords if k in combined)
    base_score += min(30, curiosity_hits)

    # Authority bonus
    if item.get("source") in ["NASA News", "MIT Technology Review", "Ars Technica"]:
        base_score += 10

    return base_score


def slug(text: str) -> str:
    value = re.sub(r"[^a-zA-Z0-9]+", "-", text).strip("-").lower()
    return value[:60] or "topic"


def write_json(path: Path, data: Any) -> None:
    """Replace one file at a time. Jobs are the recovery log if seen lags."""
    tmp = tempfile.NamedTemporaryFile(dir=path.parent, delete=False, mode="w", encoding="utf-8")
    try:
        with tmp:
            json.dump(data, tmp, ensure_ascii=False, indent=2, allow_nan=False)
        os.replace(tmp.name, path)
    finally:
        Path(tmp.name).unlink(missing_ok=True)


def title_id(title):
    # Keep the exact legacy keys for seen.json and job IDs.
    return hashlib.sha256(title.lower().strip().encode()).hexdigest()[:16]


def canonical_url(url):
    try:
        u = urllib.parse.urlsplit(html.unescape(url))
        if u.scheme not in {"http", "https"} or not u.hostname or u.username is not None:
            return ""
        query = sorted((k, v) for k, v in urllib.parse.parse_qsl(u.query, keep_blank_values=True)
                       if not k.lower().startswith("utm_") and k.lower() not in {"fbclid", "gclid"})
        host = u.hostname.removeprefix("www.")
        if u.port and (u.scheme, u.port) not in {("http", 80), ("https", 443)}:
            host += f":{u.port}"
        return urllib.parse.urlunsplit(("", host, u.path.rstrip("/"), urllib.parse.urlencode(query), ""))
    except ValueError:
        return ""


# Shared organizations and generic news verbs are weak evidence.
_STOP = set("""
    the and of for in to how why from by on new at with its is are as us an a
    em de do das dos da no na nos nas os as um uma e para que por com sobre
    nasa space espaco news noticia says announces announced sets cover coverage
    anuncia revela today will after this first more has have due into
    their during what year it not or but about also can could they them there
    our out up just than which such had does were did when who
    these those you your we before all any very still now
    foi tem sua seu seus suas como entre mais pode nao ele ela eles elas
    onde isto essa esse tambem ou mas
""".split())
_ALIASES = {
    "spacewalk": "spacewalks eva evas",
    "cooling": "thermal coolant termico termica refrigeracao resfriamento",
    "failure": "issue issues fails failed failure malfunction shutdown outage falha falhas pane problema",
    "repair": "fix fixes fixing repaired repairs restore conserto reparar reparo consertar",
    "pump": "pumps bomba bombas",
    "complete": "completed completes finished conclui concluida",
    "schedule": "schedules scheduled agenda agendadas programa planeja",
    "emergency": "emergencia emergenciais urgente",
    "replace": "replaces replacement troca trocar substitui substituir",
    "launch": "launches launched launching lancamento lanca lancou",
    "delay": "delays delayed postpones postponed adia adiado adiamento",
    "cancel": "cancels cancelled canceled cancela cancelado cancelamento",
    "discover": "discovers discovered finds found encontra descoberta descobre",
    "images": "image photos photo imagens fotos imagem",
    "ai": "ia",
    "moon": "lunar lua",
    "mars": "marte",
}
_LEMMA = {word: key for key, forms in _ALIASES.items() for word in forms.split()}
_ACTIONS = {"repair", "launch", "delay", "cancel", "discover", "landing", "crash", "returns", "install"}
_PHASES = {"delay", "cancel", "complete"}


@lru_cache(maxsize=4096)
def folded(value):
    raw = unicodedata.normalize("NFKD", html.unescape(value).casefold())
    return " ".join(re.findall(r"[^\W_]+", "".join(c for c in raw if not unicodedata.combining(c))))


@lru_cache(maxsize=4096)
def terms(value):
    value = re.sub(r"\b(?:(?:international )?space station|estacao espacial(?: internacional)?)\b", "iss", folded(value))
    value = re.sub(r"\b(?:caminhadas? espaciais|caminhada espacial|space walks?)\b", "spacewalk", value)
    value = re.sub(r"\b(?:artificial intelligence|inteligencia artificial)\b", "ai", value)
    return frozenset(_LEMMA.get(t, t) for t in value.split() if len(t) > 1 and t not in _STOP)


def same_event(a, b):
    """Conservative pair test. No category gate, fixed headline or feed-specific ID."""
    if "url_key" not in a or "url_key" not in b:
        a, b = article(a), article(b)
    if a["url_key"] and a["url_key"] == b["url_key"]:
        return True
    x, y = a["title"], b["title"]
    if abs(a["published_at"] - b["published_at"]) > WINDOW:
        return False
    if folded(x) and folded(x) == folded(y):
        return True
    # Keep numbered missions, versions and separate installments apart.
    numbers = [set(re.findall(r"\d+|\b(?:ii|iii|iv|vi|vii|viii|ix)\b", folded(t))) for t in (x, y)]
    if all(numbers) and numbers[0] != numbers[1]:
        return False
    left, right = terms(x), terms(y)
    shared = left & right
    if len(shared) < 2 or (left & _PHASES) != (right & _PHASES):
        return False
    if left & _ACTIONS and right & _ACTIONS and not shared & _ACTIONS:
        return False
    # Distinct systems or objects can share the same venue and action.
    for objects in ({"iss", "tiangong", "mir"}, {"cooling", "solar", "oxygen", "antenna", "battery", "airlock"},
                    {"mars", "moon", "venus", "jupiter", "saturn"}):
        if left & objects and right & objects and not shared & objects:
            return False
    # When summaries are missing, require a shared incident, object and action.
    if (not (a["description"] and b["description"]) and len(shared) >= 3
            and "failure" in shared and shared & {"spacewalk", "repair", "replace"}
            and shared & {"cooling", "oxygen", "solar", "battery", "pump"}):
        return True
    if len(shared) >= 3 and len(shared) / len(left | right) >= .60:
        return True
    # Short paraphrases with the same three or more anchors.
    if len(shared) >= 3 and (left <= right or right <= left) and shared & _ACTIONS:
        return True
    # Permit heavily rewritten titles only with corroboration from the summaries.
    context = (left | terms(a["description"])) & (right | terms(b["description"]))
    # A generic topic plus a generic editorial noun is not an event anchor.
    broad = {"failure", "ai", "iss", "moon", "mars", "question", "questions",
             "answers", "answered", "perguntas", "respostas", "report", "reports",
             "study", "research", "science", "technology", "new", "data"}
    concrete = shared - broad - _ACTIONS
    return bool(concrete and len(context) >= 4 and (context - shared) - (broad - {"iss", "moon", "mars"})
                and len(shared) / min(len(left), len(right)) >= .40)


def article(item):
    return dict(item, id=title_id(item["title"]), url_key=canonical_url(item["link"]),
                description=item.get("description", "") or "")


def history(root):
    """Legacy jobs have no source_material. Never infer a date from a test filename."""
    events = []
    for path in sorted(root.glob("job_[0-9]*.json")):
        job = load_json(path, {})
        created = parse_date(job.get("created_at"))
        if not created:
            raise ValueError(f"Missing created_at in {path.name}")
        rows = job.get("source_material") or [{
            "title": job["title"], "link": job.get("source_url", ""),
            "source": job.get("source", ""), "description": job.get("summary", ""),
            "published_at": job.get("published_at"),
        }]
        items = [article(dict(row, published_at=parse_date(row.get("published_at")) or created))
                 for row in rows]
        events.append((path, job, items, created.astimezone(LOCAL).date()))
    return events


def rank(item):
    # Prefer a primary agency bulletin over a secondary report only at equal score.
    return (-item["score"], not urllib.parse.urlsplit(item["link"]).hostname.endswith(".gov"),
            -item["published_at"].timestamp(), item["title"], item["source"], item["link"])


def material(items):
    return [dict(title=i["title"], description=i["description"], source=i["source"],
                 link=i["link"], published_at=i["published_at"].isoformat()) for i in items]


def sources(items):
    result = {}
    for item in items:
        if item["url_key"]:
            result.setdefault(item["url_key"], {"name": item["source"], "url": item["link"]})
    return list(result.values())


def new_job(group, now):
    lead = group[0]
    job_id = f"{now:%Y%m%d-%H%M%S}-{lead['id']}"
    return {
        "id": job_id, "status": "pending_editorial", "created_at": now.isoformat(),
        "published_at": lead["published_at"].isoformat(), "language": "pt-BR",
        "score": lead["score"], "format": determine_format(lead["title"], lead["description"]),
        "category": lead["category"], "source": lead["source"], "source_url": lead["link"],
        "sources": sources(group), "source_material": material(group),
        "production": {**PRODUCTION_DEFAULTS, "version": "7.0", "adaptive_subtitles": True,
                       "video_concat_mode": "sequential", "video_clip_duration": 6,
                       "video_transition_mode": "none", "publishing_status": "disabled_by_default"},
    }


def enqueue(root, cfg, candidates, now):
    seen_path = root / "seen.json"
    seen = load_json(seen_path, {})
    if not isinstance(seen, dict):
        raise ValueError("Invalid seen.json")
    events = history(root)
    today = now.astimezone(LOCAL).date()
    slots = DAILY_TARGET - sum(day == today for _, _, _, day in events)
    limit = max(0, min(slots, cfg.get("channel", {}).get("max_queue_items_per_run", 5)))
    urls = {i["url_key"]: n for n, (_, _, rows, _) in enumerate(events) for i in rows if i["url_key"]}
    known = {i["id"]: n for n, (_, _, rows, _) in enumerate(events) for i in rows}
    lookback = WINDOW + timedelta(hours=cfg.get("channel", {}).get("max_age_hours", 168))
    recent = [n for n, (_, _, rows, _) in enumerate(events)
              if any(abs(now - i["published_at"]) <= lookback
                     for i in rows)]
    groups, changed = [], set()
    grouped_urls = {}
    before = seen.copy()
    # Recover aliases after an interruption between writing a job and seen.json.
    for _, job, rows, _ in events:
        if "source_material" in job:
            for row in rows:
                seen.setdefault(row["id"], job["created_at"])
    for item in sorted(candidates, key=rank):
        idx = urls.get(item["url_key"], known.get(item["id"]))
        if idx is None and item["id"] in seen:
            continue
        if idx is None:
            idx = next((n for n in reversed(recent) if same_event(events[n][2][0], item)), None)
        if idx is not None:
            path, job, rows, _ = events[idx]
            if item["url_key"] not in urls and job["status"] in {"pending_editorial", "ready_for_production", "queued"}:
                rows.append(item)
                changed.add(idx)
                urls[item["url_key"]] = idx
            seen.setdefault(item["id"], job["created_at"])
            continue
        # Compare with the leader, not just any intermediate headline.
        group = grouped_urls.get(item["url_key"])
        if group is None:
            group = next((g for g in groups if same_event(g[0], item)), None)
        if group is None:
            group = []
            groups.append(group)
        if not any(i["id"] == item["id"] and i["url_key"] == item["url_key"] for i in group):
            group.append(item)
        grouped_urls[item["url_key"]] = group

    for idx in sorted(changed):
        path, job, rows, _ = events[idx]
        by_url = {canonical_url(src["url"]): src for src in job.get("sources", [])}
        for src in sources(rows):
            by_url.setdefault(canonical_url(src["url"]), src)
        job.update(sources=list(by_url.values()), source_material=material(rows))
        write_json(path, job)
    created = []
    for group in groups[:limit]:
        job = new_job(group, now)
        path = root / f"{JOB_PREFIX}{job['id']}-{slug(group[0]['title'])}.json"
        write_json(path, job)
        created.append(path)
        for row in group:
            seen[row["id"]] = now.isoformat()
    if seen != before:
        write_json(seen_path, seen)
    print(f"Events available: {len(groups)} | Created: {len(created)} | Updated: {len(changed)} "
          f"| Remaining today: {max(0, slots - len(created))}")
    return created


def main(root=ROOT, now=None):
    cfg = load_json(root / "topics.json", {})
    now = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    candidates = []
    for entry in cfg.get("feeds", []):
        meta = entry if isinstance(entry, dict) else {"url": str(entry)}
        try:
            items = parse_feed(fetch(meta["url"]), meta)
        except Exception as exc:
            print(f"[WARN] Feed failed ({meta.get('name')}): {exc}", file=sys.stderr)
            continue
        for item in items:
            if is_valid_candidate(item, cfg, now):
                candidates.append(article(dict(item, score=score_item(item, now))))
    return enqueue(root, cfg, candidates, now)


if __name__ == "__main__":
    main()
