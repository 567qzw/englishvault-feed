#!/usr/bin/env python3
"""
EnglishVault (轻悦读) · 考研英语一每日外刊语料采集与永久归档脚本（5 刊完整中短篇矩阵）
- 纯 Python 标准库（零外部依赖，GitHub Actions 直接运行）
- 精选 5 家免费无付费墙、天然 420-1080 词完整闭环的考研英语一高频外刊：
  The Conversation / The Guardian / TIME / Smithsonian Magazine (Smart News) / NPR
- 拒绝 2000+ 词超长特稿拦腰截断，强优先保留完整论证全文
- 跨天去重 + 永久按日归档：输出 daily-feed.json、index.json 与 archive/YYYY-MM/YYYY-MM-DD.json
"""

from __future__ import annotations

import argparse
import collections
import datetime
import hashlib
import html
import json
import re
import sys
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple

USER_AGENT = "Mozilla/5.0 (compatible; EnglishVaultDailyBot/2.1; +https://github.com/567qzw/englishvault-feed)"

# 5 刊完整中短篇矩阵（免费无墙、英美语域均衡、篇幅贴合考研英语一）
FEEDS: List[Dict[str, str]] = [
    # 1. The Conversation（欧美澳大学学者短评，600-950 词完整全文）
    {"url": "https://theconversation.com/us/articles.atom", "source": "The Conversation", "topic": "社会与学术"},
    {"url": "https://theconversation.com/uk/articles.atom", "source": "The Conversation", "topic": "社会与政策"},
    {"url": "https://theconversation.com/au/articles.atom", "source": "The Conversation", "topic": "文化与教育"},
    # 2. The Guardian（英式评论、科学、科技、商业、教育）
    {"url": "https://www.theguardian.com/uk/commentisfree/rss", "source": "The Guardian", "topic": "社会与观点"},
    {"url": "https://www.theguardian.com/science/rss", "source": "The Guardian", "topic": "科学探索"},
    {"url": "https://www.theguardian.com/uk/technology/rss", "source": "The Guardian", "topic": "科技与商业"},
    {"url": "https://www.theguardian.com/uk/business/rss", "source": "The Guardian", "topic": "经济与商业"},
    {"url": "https://www.theguardian.com/education/rss", "source": "The Guardian", "topic": "教育与社会"},
    # 3. TIME（时代周刊 — 美式时政、商业与社会评论，英语一超高频母刊）
    {"url": "https://time.com/feed/", "source": "TIME", "topic": "社会与观点"},
    # 4. Smithsonian Smart News（史密森尼短评专栏 — 650-950 词文化、历史、博物、科学发现）
    {"url": "https://www.smithsonianmag.com/rss/smart-news/", "source": "Smithsonian", "topic": "文化与教育"},
    # 5. NPR（美国国家公共广播 — 450-950 词美式科学、科技与深度报道）
    {"url": "https://feeds.npr.org/1007/rss.xml", "source": "NPR", "topic": "科学探索"},
    {"url": "https://feeds.npr.org/1019/rss.xml", "source": "NPR", "topic": "科技与商业"},
    {"url": "https://feeds.npr.org/1001/rss.xml", "source": "NPR", "topic": "社会与观点"},
]

SKIP_TITLE_RE = re.compile(
    r"(?i)\b("
    r"live|podcast|video|gallery|quiz|crossword|letters|briefing|watch|listen|"
    r"photos?|in pictures|sport|football|premier league|transfer|weather|obituary|"
    r"review:|book review|film review|tv review|album review|movie|cinema|netflix|"
    r"celebrity|royal family|gta|playstation|xbox|nintendo|video game|gaming|"
    r"box office|horoscope|recipe|fashion week|red carpet|trailer|premiere|wordle"
    r")\b"
)

WIRE_NEWS_RE = re.compile(
    r"(?i)\b("
    r"breaking|arrested|charged with|sentenced to|dies aged|killed in|shot dead|"
    r"to face .* hearing|live updates|as it happened|morning mail|afternoon update|"
    r"first edition|transfer window|match report|murder|shooting|stabbing"
    r")\b"
)

NOISE_PARA_RE = re.compile(
    r"(?i)^("
    r"read more|continue reading|sign up|subscribe|photograph:|illustration:|credit:|"
    r"related:|follow us|share this|comments|get the best|newsletter|click here|"
    r"originally published|this article is republished|disclosure statement|"
    r"the author does not work for|funding|support the guardian|guardianguardian|"
    r"more on this story|source:|image:|listen to|watch:|copyright \d{4}|"
    r"toggle caption|hide caption|enlarge this image|sponsor message|"
    r"get the latest stories|smithsonian magazine|contact us at letters@time"
    r")"
)

STOP_WORDS: Set[str] = {
    "about", "after", "again", "against", "almost", "along", "already", "although",
    "always", "among", "another", "around", "because", "before", "being", "between",
    "beyond", "could", "during", "every", "first", "found", "going", "great",
    "however", "into", "large", "later", "least", "likely", "might", "more", "most",
    "much", "never", "often", "other", "people", "place", "point", "rather", "really",
    "right", "should", "since", "small", "something", "state", "still", "study",
    "their", "there", "these", "thing", "think", "those", "though", "three", "through",
    "today", "under", "until", "using", "where", "whether", "which", "while", "whose",
    "within", "without", "world", "would", "years", "young"
}

SHORT_MONTHS = [
    "Jan.", "Feb.", "Mar.", "Apr.", "May", "Jun.",
    "Jul.", "Aug.", "Sep.", "Oct.", "Nov.", "Dec.",
]


class ParagraphHTMLParser(HTMLParser):
    """Extract clean block-level paragraphs while stripping scripts, figures, asides, and chrome."""

    SKIP_TAGS = {
        "script", "style", "figure", "figcaption", "aside", "nav",
        "footer", "header", "iframe", "svg", "noscript", "button", "form",
    }
    BLOCK_TAGS = {"p", "blockquote"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.skip_depth = 0
        self.in_block = False
        self.current: List[str] = []
        self.paragraphs: List[str] = []

    def handle_starttag(self, tag: str, attrs: List[Tuple[str, Optional[str]]]) -> None:
        t = tag.lower()
        if t in self.SKIP_TAGS:
            self.skip_depth += 1
            return
        if self.skip_depth > 0:
            return
        if t in self.BLOCK_TAGS:
            self._flush()
            self.in_block = True
        elif t == "br" and self.in_block:
            self.current.append(" ")

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t in self.SKIP_TAGS and self.skip_depth > 0:
            self.skip_depth -= 1
            return
        if self.skip_depth > 0:
            return
        if t in self.BLOCK_TAGS:
            self._flush()
            self.in_block = False

    def handle_data(self, data: str) -> None:
        if self.skip_depth > 0:
            return
        if self.in_block:
            self.current.append(data)

    def _flush(self) -> None:
        if not self.current:
            return
        text = "".join(self.current)
        self.current = []
        text = clean_paragraph(text)
        if text:
            self.paragraphs.append(text)


def clean_paragraph(raw: str) -> str:
    s = html.unescape(raw)
    s = s.replace("\u00a0", " ").replace("\u200b", "").replace("\ufeff", "")
    s = re.sub(r"\s+", " ", s).strip()
    if len(s) < 42:
        return ""
    if NOISE_PARA_RE.search(s):
        return ""
    lower = s.lower()
    if any(
        bad in lower
        for bad in (
            "republished from the conversation",
            "creative commons license",
            "guardian's independent journalism",
            "sign up to our",
            "sign up for our",
            "newsletter every",
            "subscribe to",
            "read the original article",
            "download the guardian app",
            "click here to",
            "do you have an opinion on the issues raised",
            "if you would like to submit a response",
            "letters@time.com",
            "support npr",
            "get the latest from smithsonian",
            "smithsonian institution",
            "recommended videos",
            "all rights reserved",
            "privacy policy",
        )
    ):
        return ""
    ascii_letters = sum(1 for c in s if "a" <= c.lower() <= "z")
    if ascii_letters < max(26, int(len(s) * 0.60)):
        return ""
    return s


def word_count(paragraphs: List[str]) -> int:
    joined = " ".join(paragraphs).strip()
    return len(joined.split()) if joined else 0


def normalize_title(title: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", title.lower())


def extract_keywords(title: str, paragraphs: List[str], limit: int = 6) -> List[str]:
    tokens = re.findall(r"\b[a-z]{5,18}\b", (title + " " + title + " " + " ".join(paragraphs[:4])).lower())
    counts = collections.Counter(t for t in tokens if t not in STOP_WORDS)
    return [w for w, _ in counts.most_common(limit)]


def format_short_date(raw_date: str) -> str:
    if raw_date:
        try:
            dt = parsedate_to_datetime(raw_date)
            return f"{dt.day} {SHORT_MONTHS[dt.month - 1]} {dt.year}"
        except Exception:
            pass
        m = re.match(r"(\d{4})-(\d{2})-(\d{2})", raw_date.strip())
        if m:
            y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
            if 1 <= mo <= 12:
                return f"{d} {SHORT_MONTHS[mo - 1]} {y}"
    now = datetime.datetime.now(datetime.timezone.utc)
    return f"{now.day} {SHORT_MONTHS[now.month - 1]} {now.year}"


def extract_paragraphs_from_html(html_str: str) -> List[str]:
    parser = ParagraphHTMLParser()
    parser.feed(html_str)
    parser._flush()
    out: List[str] = []
    for p in parser.paragraphs:
        if not out or out[-1] != p:
            out.append(p)
    return out


def fetch_url(url: str, timeout: int = 14) -> Optional[str]:
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": USER_AGENT,
            "Accept": "application/xml, application/atom+xml, text/xml, text/html, */*",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read()
            charset = resp.headers.get_content_charset() or "utf-8"
            return raw.decode(charset, errors="replace")
    except Exception as exc:
        print(f"[warn] fetch failed {url}: {exc}", file=sys.stderr)
        return None


def local_tag(tag: str) -> str:
    return tag.rsplit("}", 1)[-1].lower()


def child_text(elem: ET.Element, *names: str) -> str:
    wanted = {n.lower() for n in names}
    for ch in elem:
        if local_tag(ch.tag) in wanted:
            txt = "".join(ch.itertext()).strip()
            if txt:
                return txt
    return ""


def child_link(elem: ET.Element) -> str:
    for ch in elem:
        if local_tag(ch.tag) == "link":
            href = ch.attrib.get("href", "").strip()
            rel = ch.attrib.get("rel", "alternate").lower()
            if href and rel in ("alternate", ""):
                return href
            txt = (ch.text or "").strip()
            if txt.startswith("http"):
                return txt
    return ""


def trim_to_kaoyan_range(paragraphs: List[str]) -> Tuple[List[str], bool]:
    """
    考研英语一完整中短篇篇幅控制：
    - < 380 词：过短快讯，放弃；
    - 380–1080 词：100% 完整全文（优先，保证论证起承转合完整）；
    - > 1800 词：超长深度特稿，不拦腰硬切，直接跳过；
    - 1081–1800 词：仅保留自然段完整收束的 620–840 词精读节选（标记 isExcerpt=True，权重低于完整全文）。
    """
    wc = word_count(paragraphs)
    if wc < 380 or wc > 1800:
        return [], False
    if wc <= 1080:
        return paragraphs, False
    kept: List[str] = []
    acc = 0
    for p in paragraphs:
        pw = len(p.split())
        if acc >= 620 and acc + pw > 860:
            break
        kept.append(p)
        acc += pw
        if acc >= 760:
            break
    if acc < 460 or len(kept) < 4:
        return [], False
    return kept, True


def score_kaoyan_fit(title: str, paragraphs: List[str], source: str, is_excerpt: bool) -> float:
    """Quality heuristic tuned for authentic Kaoyan English I complete essays."""
    wc = word_count(paragraphs)
    score = 50.0

    # Ideal full-essay Kaoyan length
    if 460 <= wc <= 860:
        score += 24.0
    elif 380 <= wc <= 1080:
        score += 15.0

    # Strongly prefer complete essays over excerpts
    if not is_excerpt:
        score += 22.0

    # Balanced prestige boost across our 5 core publications
    if source == "The Conversation":
        score += 13.0
    elif source in ("TIME", "Smithsonian"):
        score += 12.0
    elif source in ("The Guardian", "NPR"):
        score += 10.0

    # Paragraph depth check: analytical essays have substantive paragraphs
    avg_pw = wc / max(1, len(paragraphs))
    if 45 <= avg_pw <= 135:
        score += 12.0
    elif avg_pw < 34:
        score -= 14.0

    if 4 <= len(paragraphs) <= 15:
        score += 6.0

    # Analytical & argumentative discourse markers common in Kaoyan English I
    joined = " ".join(paragraphs).lower()
    markers = (
        "however", "yet", "although", "nevertheless", "rather than", "in contrast",
        "researchers", "research", "study", "evidence", "suggests", "argument",
        "policy", "economic", "society", "social", "cognitive", "ethics",
        "regulation", "incentive", "consequence", "paradox", "shift", "impact",
        "history", "cultural", "scientists", "discovery", "century", "system",
    )
    hits = sum(1 for m in markers if m in joined)
    score += min(18.0, hits * 1.6)

    if WIRE_NEWS_RE.search(title):
        score -= 24.0
    if len(title) > 125:
        score -= 6.0

    return score


def parse_feed(feed_cfg: Dict[str, str], max_items_per_feed: int = 7) -> List[Dict[str, object]]:
    xml_text = fetch_url(feed_cfg["url"])
    if not xml_text:
        return []
    try:
        root = ET.fromstring(xml_text)
    except Exception as exc:
        print(f"[warn] xml parse failed {feed_cfg['url']}: {exc}", file=sys.stderr)
        return []

    entries: List[ET.Element] = []
    for elem in root.iter():
        if local_tag(elem.tag) in ("item", "entry"):
            entries.append(elem)

    articles: List[Dict[str, object]] = []
    page_fetches = 0
    for elem in entries[: max_items_per_feed * 3]:
        title = html.unescape(re.sub(r"\s+", " ", child_text(elem, "title"))).strip()
        title = re.sub(r"\s*\|\s*[A-Z][a-zA-Z\s.'-]{2,42}$", "", title).strip()
        if not title or len(title) < 18 or SKIP_TITLE_RE.search(title):
            continue
        link = child_link(elem)
        raw_date = child_text(elem, "pubdate", "published", "updated", "date")

        body_html = child_text(elem, "encoded", "content")
        if not body_html or len(body_html) < 800:
            desc = child_text(elem, "description", "summary")
            if len(desc) > len(body_html):
                body_html = desc

        paragraphs = extract_paragraphs_from_html(body_html)
        if word_count(paragraphs) < 380 and link.startswith("http") and page_fetches < 10:
            page_fetches += 1
            page_html = fetch_url(link, timeout=11)
            if page_html:
                m_art = re.search(r"<article\b[^>]*>([\s\S]*?)</article>", page_html, re.IGNORECASE)
                scope = m_art.group(1) if m_art else page_html
                page_paras = extract_paragraphs_from_html(scope)
                if word_count(page_paras) > word_count(paragraphs):
                    paragraphs = page_paras

        trimmed, is_excerpt = trim_to_kaoyan_range(paragraphs)
        if not trimmed:
            continue

        wc = word_count(trimmed)
        uid = hashlib.sha1((link or title).encode("utf-8")).hexdigest()[:12]
        fit = score_kaoyan_fit(title, trimmed, feed_cfg["source"], is_excerpt)
        if fit < 62.0:
            continue
        articles.append(
            {
                "id": f"daily_{uid}",
                "title": title,
                "source": feed_cfg["source"],
                "topic": feed_cfg["topic"],
                "date": format_short_date(raw_date),
                "url": link,
                "wordCount": wc,
                "isExcerpt": is_excerpt,
                "score": round(fit, 1),
                "keywords": extract_keywords(title, trimmed),
                "teaser": trimmed[0][:180].rstrip(" ,;:") + ("…" if len(trimmed[0]) > 180 else ""),
                "paragraphs": trimmed,
            }
        )
        if len(articles) >= max_items_per_feed:
            break
    return articles


def load_recent_archive_seen(archive_root: Path, exclude_date: str, lookback_days: int = 45) -> Tuple[Set[str], Set[str]]:
    seen_ids: Set[str] = set()
    seen_titles: Set[str] = set()
    archive_dir = archive_root / "archive"
    if not archive_dir.exists():
        return seen_ids, seen_titles

    files = sorted(archive_dir.glob("*/*.json"), reverse=True)[:lookback_days]
    for fp in files:
        if fp.stem == exclude_date:
            continue
        try:
            data = json.loads(fp.read_text(encoding="utf-8"))
            for a in data.get("articles", []):
                aid = str(a.get("id", "")).strip()
                title = str(a.get("title", "")).strip()
                if aid:
                    seen_ids.add(aid)
                if title:
                    seen_titles.add(normalize_title(title))
        except Exception:
            continue
    return seen_ids, seen_titles


def rebuild_archive_index(archive_root: Path) -> Dict[str, object]:
    archive_dir = archive_root / "archive"
    days: List[Dict[str, object]] = []
    total_articles = 0

    if archive_dir.exists():
        files = sorted(archive_dir.glob("*/*.json"), reverse=True)
        for fp in files:
            try:
                data = json.loads(fp.read_text(encoding="utf-8"))
                arts = data.get("articles", [])
                if not arts:
                    continue
                date_key = str(data.get("dateKey") or fp.stem)
                rel_path = fp.relative_to(archive_root).as_posix()
                sources = sorted({str(a.get("source", "")) for a in arts if a.get("source")})
                topics = sorted({str(a.get("topic", "")) for a in arts if a.get("topic")})
                total_articles += len(arts)
                days.append(
                    {
                        "dateKey": date_key,
                        "count": len(arts),
                        "path": rel_path,
                        "sources": sources,
                        "topics": topics,
                        "sampleTitle": str(arts[0].get("title", "")),
                    }
                )
            except Exception:
                continue

    now_utc = datetime.datetime.now(datetime.timezone.utc)
    index_payload: Dict[str, object] = {
        "format": "englishvault-feed-index",
        "version": 1,
        "examTarget": "考研英语一",
        "updatedAt": now_utc.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "latestDate": days[0]["dateKey"] if days else "",
        "totalDays": len(days),
        "totalArticles": total_articles,
        "days": days[:365],
    }
    index_path = archive_root / "index.json"
    index_path.write_text(json.dumps(index_payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return index_payload


def build_daily_payload(
    target_count: int = 20,
    seen_ids: Optional[Set[str]] = None,
    seen_titles: Optional[Set[str]] = None,
) -> Dict[str, object]:
    raw_pool: List[Dict[str, object]] = []
    local_titles: Set[str] = set()
    hist_ids = seen_ids or set()
    hist_titles = seen_titles or set()

    for feed_cfg in FEEDS:
        items = parse_feed(feed_cfg, max_items_per_feed=7)
        print(f"[feed] {feed_cfg['source']} ({feed_cfg['topic']}): {len(items)} quality candidates")
        for item in items:
            norm_t = normalize_title(str(item["title"]))
            if norm_t in local_titles:
                continue
            local_titles.add(norm_t)
            item["_is_repeat"] = (str(item["id"]) in hist_ids) or (norm_t in hist_titles)
            raw_pool.append(item)

    fresh_pool = [x for x in raw_pool if not x["_is_repeat"]]
    repeat_pool = [x for x in raw_pool if x["_is_repeat"]]
    fresh_pool.sort(key=lambda x: float(x["score"]), reverse=True)
    repeat_pool.sort(key=lambda x: float(x["score"]), reverse=True)

    ordered = fresh_pool + repeat_pool

    # Dual-balanced selection: round-robin across all 5 publications while preferring
    # underrepresented short topics (科学 / 科技 / 经济 / 教育 / 社会) so both sources & tabs stay even.
    def short_topic(t: str) -> str:
        for key in ("科学", "科技", "经济", "教育", "社会", "文化"):
            if key in t:
                return key
        return t[:2]

    source_priority = ["TIME", "The Conversation", "Smithsonian", "The Guardian", "NPR"]
    by_source: Dict[str, List[Dict[str, object]]] = {}
    for item in ordered:
        by_source.setdefault(str(item["source"]), []).append(item)

    topic_counts: Dict[str, int] = collections.Counter()
    selected: List[Dict[str, object]] = []
    source_keys = sorted(
        by_source.keys(),
        key=lambda k: source_priority.index(k) if k in source_priority else 99,
    )
    while len(selected) < target_count and source_keys:
        next_keys: List[str] = []
        for sk in source_keys:
            bucket = by_source[sk]
            if bucket and len(selected) < target_count:
                # Among top candidates in this source, lightly favor less-represented topics
                best_idx = 0
                best_val = -1e9
                for idx, cand in enumerate(bucket[:6]):
                    st = short_topic(str(cand["topic"]))
                    val = float(cand["score"]) - topic_counts[st] * 7.5
                    if cand["_is_repeat"]:
                        val -= 100.0
                    if val > best_val:
                        best_val = val
                        best_idx = idx
                picked = bucket.pop(best_idx)
                topic_counts[short_topic(str(picked["topic"]))] += 1
                selected.append(picked)
            if bucket:
                next_keys.append(sk)
        source_keys = next_keys

    clean_articles = []
    for item in selected:
        clean_articles.append(
            {
                "id": item["id"],
                "title": item["title"],
                "source": item["source"],
                "topic": item["topic"],
                "date": item["date"],
                "url": item["url"],
                "wordCount": item["wordCount"],
                "isExcerpt": item["isExcerpt"],
                "keywords": item["keywords"],
                "teaser": item["teaser"],
                "paragraphs": item["paragraphs"],
            }
        )

    now_utc = datetime.datetime.now(datetime.timezone.utc)
    beijing = now_utc + datetime.timedelta(hours=8)
    return {
        "format": "englishvault-daily-feed",
        "version": 2,
        "examTarget": "考研英语一",
        "dateKey": beijing.strftime("%Y-%m-%d"),
        "generatedAt": now_utc.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "count": len(clean_articles),
        "articles": clean_articles,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Build & archive daily Kaoyan English I reading feed")
    parser.add_argument("output", nargs="?", help="Optional single-file output path (legacy mode)")
    parser.add_argument("--archive-dir", help="Archive root directory containing archive/, index.json, daily-feed.json")
    parser.add_argument("--count", type=int, default=20, help="Number of curated articles per day (default: 20)")
    args = parser.parse_args()

    now_utc = datetime.datetime.now(datetime.timezone.utc)
    today_key = (now_utc + datetime.timedelta(hours=8)).strftime("%Y-%m-%d")

    if args.archive_dir:
        root = Path(args.archive_dir)
        root.mkdir(parents=True, exist_ok=True)
        seen_ids, seen_titles = load_recent_archive_seen(root, exclude_date=today_key)
        print(f"[archive] loaded {len(seen_ids)} recent article IDs for cross-day dedup")
        payload = build_daily_payload(target_count=args.count, seen_ids=seen_ids, seen_titles=seen_titles)
        if payload["count"] == 0:
            print("[error] zero articles fetched!", file=sys.stderr)
            sys.exit(1)

        month_dir = root / "archive" / today_key[:7]
        month_dir.mkdir(parents=True, exist_ok=True)
        day_file = month_dir / f"{today_key}.json"
        serialized = json.dumps(payload, ensure_ascii=False, indent=2)
        day_file.write_text(serialized, encoding="utf-8")
        (root / "daily-feed.json").write_text(serialized, encoding="utf-8")
        idx = rebuild_archive_index(root)
        print(
            f"[done] archived {payload['count']} articles -> {day_file} "
            f"(index: {idx['totalDays']} days, {idx['totalArticles']} total articles)"
        )
        return

    out = Path(args.output) if args.output else Path("daily-feed.json")
    out.parent.mkdir(parents=True, exist_ok=True)
    payload = build_daily_payload(target_count=args.count)
    if payload["count"] == 0:
        print("[error] zero articles fetched!", file=sys.stderr)
        sys.exit(1)
    out.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[done] wrote {payload['count']} articles to {out}")


if __name__ == "__main__":
    main()
