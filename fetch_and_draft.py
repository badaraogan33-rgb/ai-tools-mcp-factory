#!/usr/bin/env python3
"""Zero-cost collector for free AI tools/OSS & AI API/MCP changes/outages.

Pure Python stdlib (no pip install required).
Writes drafts/YYYY-MM-DD.md, updates state/seen.json, and optionally opens a GitHub Issue.
"""
from __future__ import annotations

import argparse
import datetime as dt
import email.utils
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parent
CONFIG_PATH = ROOT / "config.json"
STATE_PATH = ROOT / "state" / "seen.json"
DRAFTS_DIR = ROOT / "drafts"
UA = "ai-tools-mcp-factory/1.0 (github-actions)"
KST = dt.timezone(dt.timedelta(hours=9))


def load_json(path: Path, default):
    if not path.exists():
        return default
    return json.loads(path.read_text(encoding="utf-8"))


def save_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def http_get(url: str, headers: dict | None = None, timeout: int = 20) -> str:
    hdrs = {"User-Agent": UA}
    if headers:
        hdrs.update(headers)
    req = urllib.request.Request(url, headers=hdrs)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", errors="replace")


def parse_dt(raw: str | None) -> dt.datetime | None:
    if not raw:
        return None
    raw = raw.strip()
    try:
        d = email.utils.parsedate_to_datetime(raw)
        if d.tzinfo is None:
            d = d.replace(tzinfo=dt.timezone.utc)
        return d.astimezone(dt.timezone.utc)
    except Exception:
        pass
    try:
        cleaned = raw.replace("Z", "+00:00")
        d = dt.datetime.fromisoformat(cleaned)
        if d.tzinfo is None:
            d = d.replace(tzinfo=dt.timezone.utc)
        return d.astimezone(dt.timezone.utc)
    except Exception:
        return None


def clean_html(text: str, limit: int = 500) -> str:
    if not text:
        return ""
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text[:limit]


def score_item(title: str, summary: str, category: str, cfg: dict, base_points: int = 0) -> int:
    blob = f"{title} {summary}".lower()
    if any(n.lower() in blob for n in cfg.get("noise_keywords", [])):
        return -100
    score = min(base_points // 10, 15)
    ai_hits = sum(1 for k in cfg.get("ai_keywords", []) if k.lower() in blob)
    prio_hits = sum(1 for k in cfg.get("priority_keywords", []) if k.lower() in blob)
    if ai_hits == 0 and category not in ("api_outage", "api_notice", "github_release"):
        return -1
    score += ai_hits * 2 + prio_hits * 6
    if category == "api_outage":
        score += 12
    elif category == "github_release":
        score += 8
    elif category == "api_notice":
        score += 6
    return score


def collect_hn(cfg: dict, cutoff: dt.datetime) -> list[dict]:
    items: list[dict] = []
    ts = int(cutoff.timestamp())
    queries = [""] + cfg.get("hn", {}).get("extra_queries", [])
    min_pts = cfg.get("hn", {}).get("min_points", 20)
    seen_urls: set[str] = set()
    for q in queries:
        params = {
            "tags": "story",
            "numericFilters": f"created_at_i>{ts},points>={min_pts if not q else 5}",
            "hitsPerPage": "40",
        }
        if q:
            params["query"] = q
        url = "https://hn.algolia.com/api/v1/search?" + urllib.parse.urlencode(params)
        try:
            data = json.loads(http_get(url))
        except Exception as e:
            print(f"[warn] HN fetch failed ({q}): {e}", file=sys.stderr)
            continue
        for hit in data.get("hits", []):
            link = hit.get("url") or f"https://news.ycombinator.com/item?id={hit.get('objectID')}"
            if link in seen_urls:
                continue
            seen_urls.add(link)
            title = hit.get("title") or ""
            created = parse_dt(hit.get("created_at"))
            if not created:
                continue
            pts = int(hit.get("points") or 0)
            summary = clean_html(hit.get("story_text") or "")
            items.append({
                "source": "Hacker News",
                "category": "ai_tool",
                "title": title,
                "url": link,
                "published_at": created.astimezone(KST).strftime("%Y-%m-%d"),
                "summary": summary or f"HN points={pts}, comments={hit.get('num_comments', 0)}",
                "base_points": pts,
            })
    return items


def collect_rss(cfg: dict, cutoff: dt.datetime) -> list[dict]:
    items: list[dict] = []
    for feed in cfg.get("rss", []):
        name = feed["name"]
        url = feed["url"]
        category = feed.get("category", "ai_tool")
        try:
            xml_text = http_get(url)
            root = ET.fromstring(xml_text)
        except Exception as e:
            print(f"[warn] RSS failed ({name}): {e}", file=sys.stderr)
            continue

        # Support RSS 2.0 (<item>) and Atom (<entry>)
        entries = root.findall(".//item")
        is_atom = False
        if not entries:
            entries = root.findall(".//{http://www.w3.org/2005/Atom}entry")
            is_atom = True

        for entry in entries[:25]:
            if is_atom:
                title = (entry.findtext("{http://www.w3.org/2005/Atom}title") or "").strip()
                link_el = entry.find("{http://www.w3.org/2005/Atom}link")
                link = link_el.attrib.get("href", "").strip() if link_el is not None else ""
                pub_raw = (
                    entry.findtext("{http://www.w3.org/2005/Atom}updated")
                    or entry.findtext("{http://www.w3.org/2005/Atom}published")
                )
                desc = (
                    entry.findtext("{http://www.w3.org/2005/Atom}summary")
                    or entry.findtext("{http://www.w3.org/2005/Atom}content")
                    or ""
                )
            else:
                title = (entry.findtext("title") or "").strip()
                link = (entry.findtext("link") or "").strip()
                pub_raw = entry.findtext("pubDate") or entry.findtext("{http://purl.org/dc/elements/1.1/}date")
                desc = entry.findtext("description") or ""

            pub_dt = parse_dt(pub_raw)
            if not pub_dt or pub_dt < cutoff or not link:
                continue
            items.append({
                "source": name,
                "category": category,
                "title": title,
                "url": link,
                "published_at": pub_dt.astimezone(KST).strftime("%Y-%m-%d"),
                "summary": clean_html(desc, 450),
                "base_points": 30,
            })
    return items


def collect_github_releases(cfg: dict, cutoff: dt.datetime) -> list[dict]:
    items: list[dict] = []
    token = os.environ.get("GITHUB_TOKEN", "")
    headers = {"Accept": "application/vnd.github+json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"

    for repo in cfg.get("github_releases", []):
        url = f"https://api.github.com/repos/{repo}/releases?per_page=5"
        try:
            releases = json.loads(http_get(url, headers=headers))
        except Exception as e:
            print(f"[warn] GitHub release failed ({repo}): {e}", file=sys.stderr)
            continue
        if not isinstance(releases, list):
            continue
        for rel in releases:
            if rel.get("draft"):
                continue
            pub_dt = parse_dt(rel.get("published_at"))
            if not pub_dt or pub_dt < cutoff:
                continue
            tag = rel.get("tag_name") or ""
            name = rel.get("name") or tag
            html_url = rel.get("html_url") or ""
            if not html_url:
                continue
            items.append({
                "source": f"GitHub Releases ({repo})",
                "category": "github_release",
                "title": f"{repo} {name} released",
                "url": html_url,
                "published_at": pub_dt.astimezone(KST).strftime("%Y-%m-%d"),
                "summary": clean_html(rel.get("body") or "", 450),
                "base_points": 40,
            })
    return items


def call_gemini(prompt: str, models: list[str], api_key: str) -> str:
    last_err = None
    for model in models:
        url = (
            f"https://generativelanguage.googleapis.com/v1beta/models/"
            f"{urllib.parse.quote(model)}:generateContent?key={urllib.parse.quote(api_key)}"
        )
        payload = {
            "contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {"temperature": 0.2, "maxOutputTokens": 2048},
        }
        req = urllib.request.Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json", "User-Agent": UA},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=45) as r:
                data = json.loads(r.read().decode("utf-8"))
            text = data["candidates"][0]["content"]["parts"][0]["text"].strip()
            print(f"[info] Gemini succeeded with model={model}")
            return text
        except Exception as e:
            last_err = e
            print(f"[warn] Gemini model={model} failed: {e}", file=sys.stderr)
    raise RuntimeError(f"All Gemini models failed: {last_err}")


def fallback_markdown(candidates: list[dict]) -> str:
    lines = ["*(Gemini API 미사용·실패로 검증된 원문 후보 목록만 정리했습니다.)*", ""]
    for c in candidates:
        tag = "API·MCP 변경/장애" if c["category"] in ("api_outage", "api_notice", "github_release") else "AI도구/오픈소스"
        lines.extend([
            f"### [{tag}] {c['title']}",
            f"- **출처:** {c['source']} ({c['published_at']}) · {c['url']}",
            f"- **요약:** {c['summary'] or '(본문 발췌 없음)'}",
            "",
            "---",
            "",
        ])
    return "\n".join(lines).strip()


def open_github_issue(title: str, body: str) -> None:
    repo = os.environ.get("GITHUB_REPOSITORY", "")
    token = os.environ.get("GITHUB_TOKEN", "")
    if not repo or not token:
        print("[info] Skipping GitHub Issue creation (no GITHUB_REPOSITORY/GITHUB_TOKEN).")
        return
    url = f"https://api.github.com/repos/{repo}/issues"
    req = urllib.request.Request(
        url,
        data=json.dumps({"title": title, "body": body}, ensure_ascii=False).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
            "Content-Type": "application/json",
            "User-Agent": UA,
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=20) as r:
        data = json.loads(r.read().decode("utf-8"))
        print(f"[info] Created issue: {data.get('html_url')}")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--no-issue", action="store_true")
    parser.add_argument("--limit", type=int, default=0)
    args = parser.parse_args()

    cfg = load_json(CONFIG_PATH, {})
    seen_data = load_json(STATE_PATH, {"urls": []})
    seen_urls = set(seen_data.get("urls", []))

    now_utc = dt.datetime.now(dt.timezone.utc)
    today_kst = now_utc.astimezone(KST).strftime("%Y-%m-%d")
    cutoff = now_utc - dt.timedelta(hours=cfg.get("window_hours", 48))

    def gather(since: dt.datetime) -> list[dict]:
        raw = []
        raw.extend(collect_github_releases(cfg, since))
        raw.extend(collect_rss(cfg, since))
        raw.extend(collect_hn(cfg, since))
        scored = []
        uniq = set()
        for it in raw:
            u = it["url"]
            if u in seen_urls or u in uniq:
                continue
            uniq.add(u)
            sc = score_item(it["title"], it["summary"], it["category"], cfg, it.get("base_points", 0))
            if sc > 0:
                it["score"] = sc
                scored.append(it)
        scored.sort(key=lambda x: (x["score"], x["published_at"]), reverse=True)
        return scored

    candidates = gather(cutoff)
    if len(candidates) < 3:
        fb_cutoff = now_utc - dt.timedelta(hours=cfg.get("fallback_window_hours", 120))
        candidates = gather(fb_cutoff)

    limit = args.limit or cfg.get("draft_count", 5)
    selected = candidates[: cfg.get("candidate_limit", 12)]
    print(f"[info] Collected {len(candidates)} scored candidates, selected top {len(selected)}.")

    if not selected:
        print("[info] No new matching items found.")
        return 0

    if args.dry_run:
        for i, c in enumerate(selected, 1):
            print(f"{i}. [{c['score']}] ({c['category']}) {c['title']} — {c['published_at']} {c['url']}")
        return 0

    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if api_key:
        prompt_tpl = (ROOT / cfg.get("prompt_file", "prompts/digest_ko.md")).read_text(encoding="utf-8")
        prompt = (
            prompt_tpl.replace("{{DRAFT_COUNT}}", str(limit))
            .replace("{{MAX_CHARS}}", str(cfg.get("max_chars", 600)))
            .replace("{{CANDIDATES_JSON}}", json.dumps(selected, ensure_ascii=False, indent=2))
        )
        try:
            body_md = call_gemini(prompt, cfg.get("models", ["gemini-2.5-flash-lite"]), api_key)
        except Exception as e:
            print(f"[warn] Falling back to raw candidate list: {e}", file=sys.stderr)
            body_md = fallback_markdown(selected[:limit])
    else:
        print("[warn] GEMINI_API_KEY not set; writing raw verified candidates.")
        body_md = fallback_markdown(selected[:limit])

    # Verify at least one candidate URL actually appears in output
    kept_urls = [c["url"] for c in selected if c["url"] in body_md]
    if not kept_urls:
        body_md += "\n\n---\n\n### 검증된 원문 참고 목록\n" + "\n".join(
            f"- [{c['title']}]({c['url']}) ({c['published_at']})" for c in selected[:limit]
        )

    DRAFTS_DIR.mkdir(parents=True, exist_ok=True)
    draft_path = DRAFTS_DIR / f"{today_kst}.md"
    header = f"# AI 도구·오픈소스 & API·MCP 변경·장애 수집 ({today_kst})\n\n"
    if draft_path.exists():
        draft_path.write_text(
            draft_path.read_text(encoding="utf-8") + f"\n\n---\n\n## 추가 수집 ({now_utc.astimezone(KST).strftime('%H:%M KST')})\n\n" + body_md + "\n",
            encoding="utf-8",
        )
    else:
        draft_path.write_text(header + body_md + "\n", encoding="utf-8")

    # Record seen URLs (keep last 500)
    new_seen = list(dict.fromkeys([c["url"] for c in selected] + list(seen_urls)))[:500]
    save_json(STATE_PATH, {"urls": new_seen, "updated_at": now_utc.isoformat()})

    if not args.no_issue:
        issue_title = f"[AI 도구·API/MCP 수집] {today_kst} · 후보 {len(selected)}건"
        open_github_issue(issue_title, header + body_md)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
