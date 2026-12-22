#!/usr/bin/env python3
"""
geo_engine.py
Autonomous Generative Engine Optimization (GEO) & Knowledge Graph Engine for aviperera.com.
Operationalizes the Princeton / Georgia Tech research (Aggarwal et al., ACM SIGKDD)
to maximize AI search engine citation frequency (Perplexity, ChatGPT, Claude, Google AI Overviews).
"""

import os
import sys
import json
import html
import random
import re
import shutil
import socket
import time
import urllib.error
import urllib.request
import smtplib
import subprocess
import xml.etree.ElementTree as ET
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from datetime import datetime, timezone

if sys.stdout and hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass

WP_API_BASE = "https://aviperera.com/wp-json/wp/v2/posts?per_page=25&_fields=id,slug,link,title,content,excerpt,date_gmt,modified_gmt"
RSS_FALLBACK_URL = "https://aviperera.com/feed/"
ARCHIVE_MIRROR_URL = "https://raw.githubusercontent.com/a-vip/avi-research-archive/main/docs/posts_index.json"
OUTPUT_DIR = os.path.join(os.path.dirname(__file__), "..", "output")
TARGET_EMAIL = "workwithavip@gmail.com"
CHROME_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/134.0.0.0 Safari/537.36"
)

_ORIG_GETADDRINFO = socket.getaddrinfo
_IPV4_PATCHED = False


def _enable_ipv4_preferred() -> None:
    global _IPV4_PATCHED
    if _IPV4_PATCHED:
        return

    def _ipv4_first(host, port, family=0, type=0, proto=0, flags=0):
        res = _ORIG_GETADDRINFO(host, port, family, type, proto, flags)
        ipv4 = [r for r in res if r[0] == socket.AF_INET]
        return ipv4 if ipv4 else res

    socket.getaddrinfo = _ipv4_first  # type: ignore[assignment]
    _IPV4_PATCHED = True


def _fetch_text(url: str, accept: str = "application/json,text/xml;q=0.9,*/*;q=0.8", timeout: int = 12, retries: int = 2) -> str:
    last_err = ""
    if shutil.which("curl"):
        for attempt in range(1, retries + 1):
            cmd = [
                "curl", "-4", "-sS", "-L", "--http2", "--compressed",
                "--connect-timeout", "8",
                "--max-time", str(timeout),
                "-H", f"User-Agent: {CHROME_UA}",
                "-H", f"Accept: {accept}",
                "-H", "Accept-Language: en-US,en;q=0.9",
                "-w", "\n__HTTP_CODE__:%{http_code}",
                url,
            ]
            try:
                proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout + 5, encoding="utf-8", errors="replace")
                out = proc.stdout or ""
                if "__HTTP_CODE__:" in out:
                    body, code_str = out.rsplit("\n__HTTP_CODE__:", 1)
                    code = int(code_str.strip() or "0")
                    if 200 <= code < 300 and body.strip():
                        return body
                    last_err = f"curl HTTP {code}"
                    if code in (400, 404):
                        raise RuntimeError(last_err)
                else:
                    last_err = (proc.stderr or f"curl rc={proc.returncode}").strip()
            except Exception as exc:
                last_err = str(exc)
                if "HTTP 400" in last_err or "HTTP 404" in last_err:
                    raise
            if attempt < retries:
                time.sleep(1.0 * attempt + random.uniform(0.1, 0.5))
        raise RuntimeError(last_err or "curl fetch failed")

    _enable_ipv4_preferred()
    req = urllib.request.Request(url, headers={
        "User-Agent": CHROME_UA,
        "Accept": accept,
        "Accept-Language": "en-US,en;q=0.9",
    })
    for attempt in range(1, retries + 1):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.read().decode("utf-8", errors="replace")
        except urllib.error.HTTPError as e:
            last_err = f"urllib HTTP {e.code}"
            if e.code == 404 or attempt == retries:
                raise RuntimeError(last_err) from e
        except Exception as e:
            last_err = str(e)
            if attempt == retries:
                raise RuntimeError(last_err) from e
        time.sleep(1.5 * attempt + random.uniform(0.2, 0.8))
    raise RuntimeError(last_err or "fetch failed")


def fetch_posts() -> list:
    # Tier 1: Paginated WP REST API
    try:
        all_posts = []
        for page in range(1, 10):
            url = f"{WP_API_BASE}&page={page}"
            try:
                raw = _fetch_text(url, accept="application/json", timeout=12, retries=2)
            except Exception as exc:
                if page > 1 and "400" in str(exc):
                    break
                raise
            batch = json.loads(raw)
            if not isinstance(batch, list) or not batch:
                break
            all_posts.extend(batch)
            if len(batch) < 25:
                break
            time.sleep(0.3)
        if all_posts:
            print(f"[OK] Tier 1 (WP REST): fetched {len(all_posts)} articles")
            return all_posts
    except Exception as e:
        print(f"[warn] Tier 1 (WP REST) failed: {e}")

    # Tier 2: RSS feed fallback
    try:
        xml_text = _fetch_text(RSS_FALLBACK_URL, accept="application/rss+xml,text/xml;q=0.9", timeout=20, retries=2)
        root = ET.fromstring(xml_text)
        ns = {"content": "http://purl.org/rss/1.0/modules/content/"}
        posts = []
        for item in root.findall(".//item"):
            title = html.unescape((item.findtext("title") or "").strip())
            link = (item.findtext("link") or "").strip()
            pub_date = (item.findtext("pubDate") or "").strip()
            desc = item.findtext("description") or ""
            encoded = item.findtext("content:encoded", namespaces=ns) or desc
            if title and link:
                posts.append({
                    "title": {"rendered": title},
                    "link": link,
                    "excerpt": {"rendered": desc},
                    "content": {"rendered": encoded},
                    "date_gmt": pub_date,
                })
        if posts:
            print(f"[OK] Tier 2 (RSS): fetched {len(posts)} articles from /feed/")
            return posts
    except Exception as e:
        print(f"[warn] Tier 2 (RSS) failed: {e}")

    # Tier 3: GitHub CDN mirror (avi-research-archive/docs/posts_index.json)
    try:
        raw = _fetch_text(ARCHIVE_MIRROR_URL, accept="application/json", timeout=20, retries=2)
        mirror = json.loads(raw)
        posts = [
            {
                "title": {"rendered": p.get("title", "")},
                "link": p.get("link", ""),
                "excerpt": {"rendered": p.get("excerpt", "")},
                "content": {"rendered": p.get("content_html") or p.get("excerpt", "")},
                "date_gmt": p.get("date", ""),
            }
            for p in mirror.get("posts", [])
            if p.get("title") and p.get("link")
        ]
        if posts:
            print(f"[OK] Tier 3 (GitHub Mirror): loaded {len(posts)} articles from avi-research-archive")
            return posts
    except Exception as e:
        print(f"[warn] Tier 3 (GitHub Mirror) failed: {e}")

    return []

AVI_PERERA_SAMEAS = [
    "https://www.wikidata.org/wiki/Q140248356",
    "https://orcid.org/0009-0005-1903-6868",
    "https://www.researchgate.net/profile/Avi-Perera",
    "https://www.linkedin.com/in/avi-perera",
    "https://bsky.app/profile/aviperera.bsky.social",
    "https://x.com/aviperera_"
]

def clean_html(text: str) -> str:
    clean = re.sub(r"<[^>]+>", " ", text)
    return html.unescape(clean).strip()

def score_geo_readiness(title: str, content: str) -> dict:
    """Scores content against the Princeton GEO framework: Stats, Quotations, and Citations."""
    clean = clean_html(content)
    words = clean.split()
    word_count = len(words)
    
    # 1. Statistical / Technical Data Points (numbers, percentages, dimensions, years)
    stats_matches = re.findall(r"\b(?:\d+(?:\.\d+)?%?|\$\d+(?:\.\d+)?|\d{4})\b", clean)
    stats_density = (len(stats_matches) / max(word_count, 1)) * 100

    # 2. Quotation / Primary Source Attribution
    quotes = re.findall(r"[\"“][^\"”]{15,}[\"”]|<blockquote", content)
    has_quotes = len(quotes) > 0

    # 3. Legal / Academic Citations (treaties, conventions, protocols, AI regulations)
    citations = re.findall(
        r"\b(geneva|article\s+\d+|unidir|protocol\s+[i|iv|v]+|dod\s+directive|icrc|"
        r"meaningful human control|eu\s+ai\s+act|gdpr|nist|cjeu|icj|ccw|tpnw|"
        r"rome\s+statute|cets\s*225|iso\s*42001)\b",
        clean,
        re.IGNORECASE,
    )
    has_authoritative_citations = len(citations) > 0

    score = 0
    if stats_density >= 2.0:
        score += 35
    elif stats_density >= 1.0:
        score += 20
        
    if has_quotes:
        score += 30
    if has_authoritative_citations:
        score += 35

    return {
        "score": min(score, 100),
        "word_count": word_count,
        "stats_count": len(stats_matches),
        "quote_count": len(quotes),
        "citation_count": len(citations)
    }

def build_knowledge_graph(posts: list) -> dict:
    """Generates unified Schema.org JSON-LD Knowledge Graph."""
    author_entity = {
        "@type": "Person",
        "@id": "https://aviperera.com/#avi-perera",
        "name": "Avi Perera",
        "jobTitle": "AI Governance Researcher & International Lawyer",
        "worksFor": {
            "@type": "Organization",
            "name": "Sovereign Intelligence Dashboard"
        },
        "url": "https://aviperera.com",
        "sameAs": AVI_PERERA_SAMEAS
    }

    graph_nodes = [author_entity]

    for p in posts:
        title = html.unescape(p.get("title", {}).get("rendered", "")).strip()
        link = p.get("link", "").strip()
        date_gmt = p.get("date_gmt", "")
        raw_excerpt = p.get("excerpt", {}).get("rendered", "")
        description = clean_html(raw_excerpt) if raw_excerpt else title

        article_node = {
            "@type": "TechArticle",
            "@id": f"{link}#article",
            "headline": title,
            "description": description[:200],
            "url": link,
            "datePublished": date_gmt,
            "author": {"@id": "https://aviperera.com/#avi-perera"},
            "publisher": {"@id": "https://aviperera.com/#avi-perera"},
            "inLanguage": "en-GB",
            "mainEntityOfPage": link
        }
        graph_nodes.append(article_node)

    return {
        "@context": "https://schema.org",
        "@graph": graph_nodes
    }

def send_weekly_report(plain_text: str, html_content: str, subject: str):
    smtp_host = os.getenv("SMTP_HOST") or "smtp.gmail.com"
    port_val = os.getenv("SMTP_PORT", "").strip()
    smtp_port = int(port_val) if port_val.isdigit() else 587
    smtp_user = os.getenv("SMTP_USERNAME", "").strip()
    smtp_pass = os.getenv("SMTP_PASSWORD", "").strip()

    if smtp_user and smtp_pass:
        try:
            msg = MIMEMultipart("alternative")
            msg["Subject"] = subject
            msg["From"] = f"Avi Perera GEO Sentinel <{smtp_user}>"
            msg["To"] = TARGET_EMAIL
            msg.attach(MIMEText(plain_text, "plain"))
            msg.attach(MIMEText(html_content, "html"))
            with smtplib.SMTP(smtp_host, smtp_port, timeout=15) as server:
                server.starttls()
                server.login(smtp_user, smtp_pass)
                server.sendmail(smtp_user, TARGET_EMAIL, msg.as_string())
            print(f"[OK] GEO report successfully emailed to {TARGET_EMAIL}")
            return
        except Exception as e:
            print(f"[!] SMTP failed: {e}")

    # Fallback to deduplicated GitHub Issue dispatch
    gh_token = os.getenv("GH_TOKEN") or os.getenv("GITHUB_TOKEN")
    if gh_token:
        try:
            chk = subprocess.run(
                ["gh", "issue", "list", "--state", "open", "--search", "Weekly GEO & Knowledge Graph Brief", "--json", "number", "--jq", "length"],
                capture_output=True, text=True, timeout=20,
            )
            if chk.returncode == 0 and chk.stdout.strip().isdigit() and int(chk.stdout.strip()) > 0:
                print("[i] Skipping duplicate GEO brief issue; an open brief already exists.")
                return
            cmd = [
                "gh", "issue", "create",
                "--title", subject,
                "--body", f"{plain_text}\n\n---\n*Delivered autonomously to {TARGET_EMAIL} via GitHub Actions.*"
            ]
            res = subprocess.run(cmd, capture_output=True, text=True, timeout=20)
            if res.returncode == 0:
                print(f"[OK] Report issue dispatched: {res.stdout.strip()}")
            else:
                print(f"[i] Issue note: {res.stderr.strip()}")
        except Exception as e:
            print(f"[i] Issue note: {e}")

def main():
    os.makedirs(OUTPUT_DIR, exist_ok=True)
    print("[*] Ingesting posts for Generative Engine Optimization audit...")
    posts = fetch_posts()
    if not posts:
        print("::warning::All 3 upstream tiers (WP REST, RSS, GitHub mirror) unreachable; preserving existing Knowledge Graph.")
        return 0

    total_score = 0
    high_readiness = 0
    audited_posts = []

    for p in posts:
        title = html.unescape(p.get("title", {}).get("rendered", "")).strip()
        link = p.get("link", "").strip()
        content = p.get("content", {}).get("rendered", "")
        metrics = score_geo_readiness(title, content)
        total_score += metrics["score"]
        if metrics["score"] >= 70:
            high_readiness += 1
        audited_posts.append({"title": title, "link": link, **metrics})

    avg_score = round(total_score / max(len(posts), 1), 1)
    print(f"[OK] Evaluated {len(posts)} articles. Average GEO Readiness Score: {avg_score}/100")

    # Generate Knowledge Graph JSON-LD
    kg = build_knowledge_graph(posts)
    kg_path = os.path.join(OUTPUT_DIR, "knowledge_graph.jsonld")
    with open(kg_path, "w", encoding="utf-8") as f:
        json.dump(kg, f, indent=2, ensure_ascii=False)
    print(f"[OK] Unified Knowledge Graph exported to {kg_path}")

    # Prepare Reports
    now_str = datetime.now(timezone.utc).strftime("%B %d, %Y")
    subject = f"🧠 Weekly GEO & Knowledge Graph Brief: aviperera.com ({now_str})"
    
    plain_text = f"""Avi Perera — Weekly GEO (Generative Engine Optimization) Audit
Generated: {now_str} | Target: https://aviperera.com

=== Princeton GEO Metric Results ===
- Total Articles Evaluated: {len(posts)}
- Average AI Citation Score: {avg_score} / 100
- Highly Extractable Dossiers (Score >= 70): {high_readiness}
- Schema.org Entity Graph: Active (6 Wikidata, ORCID & ResearchGate sameAs nodes)

=== Top 5 AI-Search Optimised Dossiers ===
"""
    top_5 = sorted(audited_posts, key=lambda x: x["score"], reverse=True)[:5]
    for i, it in enumerate(top_5, 1):
        plain_text += f"{i}. {it['title']} (Score: {it['score']}/100) — {it['link']}\n"

    html_content = f"""
    <html>
    <body style="font-family: -apple-system, sans-serif; line-height: 1.6; color: #1e293b; max-width: 650px; margin: 0 auto; padding: 24px;">
        <div style="background: linear-gradient(135deg, #1e1b4b, #312e81); color: #f8fafc; padding: 24px; border-radius: 12px; margin-bottom: 24px;">
            <h1 style="margin: 0 0 8px 0; font-size: 22px;">Generative Engine Optimization (GEO) Brief</h1>
            <p style="margin: 0; font-size: 14px; opacity: 0.85;">Princeton Research Benchmark Audit • {now_str}</p>
        </div>
        <div style="background: #ffffff; border: 1px solid #e2e8f0; border-radius: 8px; padding: 20px; margin-bottom: 20px;">
            <h2 style="font-size: 16px; margin-top: 0; color: #4338ca;">🎯 Princeton GEO Metric Health</h2>
            <p><strong>Average AI Citation Score:</strong> <span style="font-size: 20px; font-weight: bold; color: #10b981;">{avg_score} / 100</span></p>
            <p><strong>Dossiers with High AI Extractability:</strong> {high_readiness} of {len(posts)}</p>
            <p style="font-size: 13px; color: #64748b;">Unified Schema.org Knowledge Graph generated with sameAs links to Wikidata (Q140248356) and ORCID.</p>
        </div>
        <div style="text-align: center; font-size: 12px; color: #94a3b8; margin-top: 32px;">
            <p>Dispatched autonomously to {TARGET_EMAIL} by GitHub Actions.</p>
        </div>
    </body>
    </html>
    """

    summary_path = os.getenv("GITHUB_STEP_SUMMARY")
    if summary_path:
        with open(summary_path, "a", encoding="utf-8") as f:
            f.write(f"## {subject}\n\n```text\n{plain_text}\n```\n")

    send_weekly_report(plain_text, html_content, subject)
    return 0

if __name__ == "__main__":
    sys.exit(main())
