#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
SEO Analyzer PLUS (mixed types + JS render + Lighthouse + internal links export)
-------------------------------------------------------------------------------
Usage:
  # Batch mixed (article + landing checks):
  python seo_analyzer_plus.py --list urls.txt --out report.csv --render js --lighthouse

  # Single URL:
  python seo_analyzer_plus.py --url https://example.com --out report.csv --type mixed

Notes:
- Creates two outputs:
    1) report.csv           -> one row per URL with KPIs + recommendations
    2) links_internal.csv   -> one row per internal link (URL source, href, anchor, is_cta, rel)
- "--type" can be: mixed (default), article, landing
- For Google Sheets, import the CSVs.
"""

import argparse, re, json, sys, math, time, csv, os, subprocess, shutil
from urllib.parse import urlparse, urljoin
import requests
from bs4 import BeautifulSoup
from langdetect import detect, DetectorFactory
import tldextract

# Optional imports
try:
    from readability import Document as ReadabilityDocument
except Exception:
    ReadabilityDocument = None

try:
    import textstat
except Exception:
    textstat = None

# Optional Playwright
PLAYWRIGHT_AVAILABLE = False
try:
    from playwright.sync_api import sync_playwright
    PLAYWRIGHT_AVAILABLE = True
except Exception:
    PLAYWRIGHT_AVAILABLE = False

DetectorFactory.seed = 0

HEADERS = {"User-Agent": "SEOAnalyzer/3.0 (+https://example.local) Mozilla/5.0"}

def _log(msg, verbose=False, log_file=None):
    ts = time.strftime("%H:%M:%S")
    line = f"[{ts}] {msg}"
    if verbose:
        print(line, flush=True)
    if log_file:
        try:
            with open(log_file, "a", encoding="utf-8") as f:
                f.write(line + "\n")
        except Exception:
            pass


CTA_RE = re.compile(
    r"\\b("
    r"devis|contact|acheter|réserver|reserver|commander|inscription|s'inscrire|sinscrire|essai|essayer|"
    r"essayez|demander|obtenir|télécharger|telecharger|en savoir plus|voir l'offre|voir loffre|"
    r"start|signup|sign up|buy now|add to cart|get started"
    r")\\b",
    flags=re.IGNORECASE
)

def fetch(url, timeout=25):
    try:
        return requests.get(url, headers=HEADERS, timeout=timeout, allow_redirects=True)
    except Exception:
        return None

def load_html_http(source_url):
    resp = fetch(source_url)
    if resp is None:
        raise RuntimeError("Network error when fetching URL.")
    content = resp.content
    final_url = resp.url
    headers = dict(resp.headers)
    status = resp.status_code
    return content, final_url, headers, status

def load_html_playwright(source_url, timeout_ms=30000, screenshot_path=None):
    if not PLAYWRIGHT_AVAILABLE:
        raise RuntimeError("Playwright not installed. Run: pip install playwright && playwright install chromium")
    final_url, headers, status, html = None, {}, None, ""
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(user_agent=HEADERS["User-Agent"])
        page = context.new_page()
        resp = page.goto(source_url, wait_until="domcontentloaded", timeout=timeout_ms)
        try:
            page.wait_for_load_state("networkidle", timeout=timeout_ms)
        except Exception:
            pass
        if resp:
            status = resp.status
            final_url = page.url
            try:
                headers = {k: v for k, v in resp.headers.items()}
            except Exception:
                headers = {}
        html = page.content()
        if screenshot_path:
            try:
                page.screenshot(path=screenshot_path, full_page=True)
            except Exception:
                pass
        context.close()
        browser.close()
    headers_norm = {}
    for k, v in headers.items():
        headers_norm[k] = v
        headers_norm[k.lower()] = v
    content = html.encode("utf-8", errors="ignore")
    return content, final_url, headers_norm, status

def extract_text(soup):
    for t in soup(["script", "style", "noscript", "template"]):
        t.extract()
    text = soup.get_text(separator=" ")
    text = re.sub(r"\\s+", " ", text).strip()
    return text

def count_words(text):
    if not text:
        return 0
    return len(re.findall(r"\\w+", text, flags=re.UNICODE))

def get_reading_time(word_count, wpm=200):
    return max(1, math.ceil(word_count / wpm))

def is_internal_link(href, base_domain):
    if not href:
        return False
    parsed = urlparse(href)
    if not parsed.netloc:
        return True  # relative link
    ext = tldextract.extract(parsed.netloc)
    dom = f"{ext.domain}.{ext.suffix}" if ext.suffix else ext.domain
    return dom == base_domain

def find_schema_types(soup):
    types = []
    for tag in soup.find_all("script", attrs={"type": "application/ld+json"}):
        try:
            data = json.loads(tag.string or "")
            def push_type(d):
                if isinstance(d, dict) and "@type" in d:
                    t = d["@type"]
                    if isinstance(t, list):
                        types.extend([str(x) for x in t])
                    else:
                        types.append(str(t))
            if isinstance(data, list):
                for item in data:
                    push_type(item)
            elif isinstance(data, dict):
                push_type(data)
        except Exception:
            continue
    return sorted(set(types))

def grade_headings(soup):
    headings = {"h1": [], "h2": [], "h3": [], "h4": [], "h5": [], "h6": []}
    for lvl in headings.keys():
        for h in soup.find_all(lvl):
            txt = re.sub(r"\\s+", " ", h.get_text(strip=True))
            headings[lvl].append(txt)
    issues = []
    if len(headings["h1"]) == 0:
        issues.append("Aucun H1 trouvé.")
    if len(headings["h1"]) > 1:
        issues.append(f"{len(headings['h1'])} H1 trouvés (idéal: 1).")
    return headings, issues

def try_detect_lang(text):
    try:
        return detect(text[:4000]) if text else ""
    except Exception:
        return ""

def analyze_core(url, page_type, mode="http", screenshot_dir=None):
    # Load HTML either via HTTP or Playwright-rendered
    if mode == "js":
        shot_path = None
        if screenshot_dir:
            os.makedirs(screenshot_dir, exist_ok=True)
            safe = re.sub(r"[^a-zA-Z0-9]+", "_", url)[:80]
            shot_path = os.path.join(screenshot_dir, f"{safe}.png")
        content, final_url, resp_headers, status = load_html_playwright(url, screenshot_path=shot_path)
    else:
        content, final_url, resp_headers, status = load_html_http(url)

    report = {
        "target": url,
        "fetched_at": int(time.time()),
        "http": {
            "final_url": final_url,
            "status_code": status,
            "content_type": (resp_headers.get("content-type") or resp_headers.get("Content-Type") or ""),
        },
        "meta": {},
        "headers": {},
        "content": {},
        "links": {},
        "media": {},
        "schema": {},
        "social": {},
        "international": {},
        "recommendations": []
    }

    xrobots = resp_headers.get("x-robots-tag") or resp_headers.get("X-Robots-Tag")
    if xrobots:
        report["headers"]["x_robots_tag"] = xrobots

    soup = BeautifulSoup(content, "lxml")
    title = (soup.title.string or "").strip() if soup.title else ""
    meta_desc = ""
    robots_meta = ""
    canonical = ""
    lang_html = (soup.html.get("lang") if soup.html else "") or ""
    charset = ""
    for m in soup.find_all("meta"):
        n = (m.get("name") or m.get("property") or "").lower()
        if n == "description":
            meta_desc = (m.get("content") or "").strip()
        if n in ("robots", "googlebot", "bingbot"):
            robots_meta = (m.get("content") or "").strip()
        if m.get("charset"):
            charset = m.get("charset").lower()
    link_canon = soup.find("link", rel=lambda v: v and "canonical" in v)
    if link_canon and link_canon.get("href"):
        canonical = urljoin(final_url, link_canon["href"])

    report["meta"] = {
        "title": title,
        "title_length": len(title),
        "meta_description": meta_desc,
        "meta_description_length": len(meta_desc),
        "robots_meta": robots_meta,
        "canonical": canonical,
        "html_lang": lang_html,
        "charset": charset,
    }

    # Social
    og, tw = {}, {}
    for m in soup.find_all("meta"):
        p = (m.get("property") or m.get("name") or "").lower()
        c = (m.get("content") or "").strip()
        if p.startswith("og:"):
            og[p] = c
        if p.startswith("twitter:"):
            tw[p] = c
    report["social"]["open_graph"] = og
    report["social"]["twitter"] = tw

    # Text stats
    raw_text = extract_text(soup)
    lang_detected = try_detect_lang(raw_text)
    word_count = count_words(raw_text)
    read_minutes = get_reading_time(word_count)

    main_text = None
    if ReadabilityDocument:
        try:
            html_input = content.decode("utf-8", errors="replace") if isinstance(content,(bytes,bytearray)) else str(content)
            doc = ReadabilityDocument(html_input, url=final_url)
            main_html = doc.summary()
            main_soup = BeautifulSoup(main_html, "lxml")
            main_text = extract_text(main_soup)
        except Exception:
            main_text = None

    readability_score = None
    if textstat and (main_text or raw_text):
        try:
            readability_score = textstat.flesch_reading_ease(main_text or raw_text)
        except Exception:
            readability_score = None

    report["content"] = {
        "language_detected": lang_detected,
        "word_count": word_count,
        "est_reading_time_min": read_minutes,
        "readability_flesch": readability_score,
        "has_main_content_extraction": bool(main_text),
    }

    # Headings
    headings, heading_issues = grade_headings(soup)
    report["content"]["headings"] = headings
    report["recommendations"].extend(heading_issues)

    # Images
    imgs = soup.find_all("img")
    img_total = len(imgs)
    img_missing_alt = sum(1 for im in imgs if not (im.get("alt") or "").strip())
    large_imgs = 0
    for im in imgs:
        try:
            w = int(im.get("width") or 0); h = int(im.get("height") or 0)
            if w >= 1600 or h >= 1200:
                large_imgs += 1
        except Exception:
            pass
    report["media"] = {
        "images_total": img_total,
        "images_missing_alt": img_missing_alt,
        "images_large_hint": large_imgs
    }
    if img_missing_alt > 0:
        report["recommendations"].append(f"{img_missing_alt} images sans attribut ALT.")

    # Links + internal links export preparation
    ext = tldextract.extract(final_url)
    base_domain = f"{ext.domain}.{ext.suffix}" if ext.suffix else ext.domain
    internal = 0
    external = 0
    nofollow = 0
    internal_links_rows = []
    cta_hits = []

    for a in soup.find_all(["a", "button"]):
        href = a.get("href")
        text = a.get_text(" ", strip=True) if a else ""
        rel = a.get("rel") if hasattr(a, "get") else None
        rel_str = " ".join(rel) if isinstance(rel, list) else (rel or "")
        classes = a.get("class") if hasattr(a, "get") else None
        class_str = " ".join(classes) if isinstance(classes, list) else (classes or "")
        is_button_like = (a.name == "button") or ("button" in class_str.lower() or "btn" in class_str.lower())

        # Count links (only for <a> with href)
        if a.name == "a":
            if not href or href.startswith("#") or (href.lower().startswith("javascript")):
                continue
            if is_internal_link(href, base_domain):
                internal += 1
            else:
                external += 1
            if "nofollow" in (rel_str or "").lower():
                nofollow += 1

            # Internal links export: only internal + anchor text non-empty
            if is_internal_link(href, base_domain) and text:
                is_cta = bool(CTA_RE.search(text)) or is_button_like
                if is_cta and len(cta_hits) < 5:
                    cta_hits.append(text[:80])
                internal_links_rows.append({
                    "source_url": final_url,
                    "href": urljoin(final_url, href),
                    "anchor": text,
                    "is_cta": 1 if is_cta else 0,
                    "rel": rel_str,
                    "classes": class_str
                })

    report["links"] = {
        "internal_links": internal,
        "external_links": external,
        "nofollow_links": nofollow,
        "cta_detected": 1 if cta_hits else 0,
        "cta_examples": " | ".join(cta_hits[:5])
    }

    # Robots directives alerts
    if "noindex" in (robots_meta or "").lower():
        report["recommendations"].append("Balise meta robots contient 'noindex'.")
    if xrobots and "noindex" in xrobots.lower():
        report["recommendations"].append("En-tête X-Robots-Tag contient 'noindex'.")

    # Schema.org
    schema_types = find_schema_types(soup)
    report["schema"]["types_found"] = schema_types

    # Hreflang
    hreflangs = []
    for l in soup.find_all("link", rel=lambda v: v and "alternate" in v):
        if l.get("hreflang"):
            hreflangs.append({
                "hreflang": l.get("hreflang"),
                "href": urljoin(final_url, l.get("href") or "")
            })
    report["international"]["hreflang"] = hreflangs

    # Page-type checks
    wants_article = {"Article", "NewsArticle", "BlogPosting"}
    wants_landing = {"Product", "Service", "Organization", "LocalBusiness", "FAQPage", "BreadcrumbList"}

    has_article_schema = any(t in schema_types for t in wants_article)
    has_landing_schema = any(t in schema_types for t in wants_landing)

    # Author / date (article signals)
    author_present = bool(soup.find(attrs={"itemprop": "author"}) or soup.find("meta", attrs={"name": "author"}))
    date_present = bool(soup.find("meta", attrs={"property": "article:published_time"}) or soup.find("time"))

    # CTA (landing signal)
    has_cta = bool(report["links"]["cta_detected"])

    report["content"]["has_article_schema"] = 1 if has_article_schema else 0
    report["content"]["has_landing_schema"] = 1 if has_landing_schema else 0
    report["content"]["author_present"] = 1 if author_present else 0
    report["content"]["date_present"] = 1 if date_present else 0
    report["content"]["has_cta"] = 1 if has_cta else 0

    # Build recommendations according to selected mode
    mode_type = page_type.lower()
    if mode_type in ("article", "mixed"):
        if not has_article_schema:
            report["recommendations"].append("Ajouter un schéma Article/BlogPosting en JSON-LD.")
        if not author_present:
            report["recommendations"].append("Auteur non détecté (meta/Schéma).")
        if not date_present:
            report["recommendations"].append("Date de publication non détectée (og:article:published_time ou <time>).")
        if word_count and word_count < 600:
            report["recommendations"].append("Contenu potentiellement court pour un article (<600 mots).")
    if mode_type in ("landing", "mixed"):
        if not has_landing_schema:
            report["recommendations"].append("Ajouter un schéma adapté (Service/Product/Organization/FAQ).")
        if not has_cta:
            report["recommendations"].append("CTA non détecté dans le texte/ancres (ex: 'Demander un devis', 'Contact').")

    # Title & description heuristics
    if len(title) == 0:
        report["recommendations"].append("Titre <title> manquant.")
    elif len(title) > 65:
        report["recommendations"].append(f"Titre potentiellement long ({len(title)} caractères).")
    if len(meta_desc) == 0:
        report["recommendations"].append("Meta description manquante.")
    elif len(meta_desc) < 50 or len(meta_desc) > 160:
        report["recommendations"].append(f"Meta description hors fourchette (~50–160), actuelle: {len(meta_desc)}.")

    # Canonical
    if not canonical:
        report["recommendations"].append("Lien canonical manquant.")
    else:
        try:
            if url and not canonical.startswith(url.split("?")[0]):
                report["recommendations"].append("Canonical différent de l'URL cible (vérifier si attendu).")
        except Exception:
            pass

    return report, internal_links_rows

def lighthouse_available():
    return shutil.which("lighthouse") is not None

def run_lighthouse(url, timeout_sec=120):
    if not lighthouse_available():
        return {}
    try:
        cmd = ["lighthouse", url, "--quiet", "--chrome-flags=--headless", "--output=json", "--output-path=stdout"]
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout_sec)
        if proc.returncode != 0:
            return {}
        data = json.loads(proc.stdout)
        audits = data.get("audits", {})
        categories = data.get("categories", {})
        perf_score = categories.get("performance", {}).get("score")
        def audit_val(key):
            a = audits.get(key, {})
            return a.get("numericValue", None)
        fcp = audit_val("first-contentful-paint")
        lcp = audit_val("largest-contentful-paint")
        si  = audit_val("speed-index")
        tbt = audit_val("total-blocking-time")
        cls = audits.get("cumulative-layout-shift", {}).get("numericValue", None)
        tti = audit_val("interactive")
        def ms_to_s(v): return round(v/1000.0, 2) if isinstance(v, (int, float)) else None
        return {
            "lh_performance_score": round(perf_score*100) if isinstance(perf_score, (int, float)) else None,
            "lh_fcp_s": ms_to_s(fcp),
            "lh_lcp_s": ms_to_s(lcp),
            "lh_si_s": ms_to_s(si),
            "lh_tbt_ms": int(tbt) if isinstance(tbt, (int, float)) else None,
            "lh_cls": float(cls) if isinstance(cls, (int, float)) else None,
            "lh_tti_s": ms_to_s(tti),
        }
    except Exception:
        return {}

def flatten_for_csv(rep, lh):
    h = rep["content"].get("headings", {})
    row = {
        "target": rep.get("target"),
        "final_url": rep["http"].get("final_url"),
        "status_code": rep["http"].get("status_code"),
        "content_type": rep["http"].get("content_type"),
        "title": rep["meta"].get("title"),
        "title_length": rep["meta"].get("title_length"),
        "meta_description": rep["meta"].get("meta_description"),
        "meta_description_length": rep["meta"].get("meta_description_length"),
        "robots_meta": rep["meta"].get("robots_meta"),
        "x_robots_tag": rep["headers"].get("x_robots_tag"),
        "canonical": rep["meta"].get("canonical"),
        "html_lang": rep["meta"].get("html_lang"),
        "charset": rep["meta"].get("charset"),
        "language_detected": rep["content"].get("language_detected"),
        "word_count": rep["content"].get("word_count"),
        "reading_time_min": rep["content"].get("est_reading_time_min"),
        "readability_flesch": rep["content"].get("readability_flesch"),
        "h1_count": len(h.get("h1", [])),
        "h1": " | ".join(h.get("h1", []))[:500],
        "h2_count": len(h.get("h2", [])),
        "h3_count": len(h.get("h3", [])),
        "links_internal": rep["links"].get("internal_links"),
        "links_external": rep["links"].get("external_links"),
        "links_nofollow": rep["links"].get("nofollow_links"),
        "cta_detected": rep["links"].get("cta_detected"),
        "cta_examples": rep["links"].get("cta_examples"),
        "images_total": rep["media"].get("images_total"),
        "images_missing_alt": rep["media"].get("images_missing_alt"),
        "hreflang_count": len(rep["international"].get("hreflang", [])),
        "schema_types": ", ".join(rep["schema"].get("types_found", []))[:200],
        "has_article_schema": rep["content"].get("has_article_schema"),
        "has_landing_schema": rep["content"].get("has_landing_schema"),
        "author_present": rep["content"].get("author_present"),
        "date_present": rep["content"].get("date_present"),
        "og_present": 1 if rep["social"].get("open_graph") else 0,
        "twitter_present": 1 if rep["social"].get("twitter") else 0,
        "recommendations": " || ".join(rep.get("recommendations", []))[:1000],
        # Lighthouse (lab) metrics
        "lh_score": lh.get("lh_performance_score"),
        "lh_fcp_s": lh.get("lh_fcp_s"),
        "lh_lcp_s": lh.get("lh_lcp_s"),
        "lh_si_s": lh.get("lh_si_s"),
        "lh_tbt_ms": lh.get("lh_tbt_ms"),
        "lh_cls": lh.get("lh_cls"),
        "lh_tti_s": lh.get("lh_tti_s"),
    }
    return row

def write_csv(rows, out_path):
    if not rows:
        return
    fieldnames = list(rows[0].keys())
    with open(out_path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fieldnames)
        w.writeheader()
        for r in rows:
            w.writerow(r)

def write_links_csv(rows, out_path):
    if not rows:
        # create empty with header
        with open(out_path, "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=["source_url","href","anchor","is_cta","rel","classes"])
            w.writeheader()
        return
    fieldnames = list(rows[0].keys())
    with open(out_path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fieldnames)
        w.writeheader()
        for r in rows:
            w.writerow(r)

def iter_urls(args):
    if args.url:
        yield args.url.strip()
    if args.list:
        with open(args.list, "r", encoding="utf-8") as f:
            for line in f:
                u = line.strip()
                if u and not u.startswith("#"):
                    yield u

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", help="URL unique à analyser")
    ap.add_argument("--list", help="Fichier TXT avec une URL par ligne")
    ap.add_argument("--type", choices=["article", "landing", "mixed"], default="mixed", help="Règles à appliquer")
    ap.add_argument("--out", default="seo_report.csv", help="Chemin du CSV de sortie (lisible par Google Sheets)")
    ap.add_argument("--json-out", help="Écrit aussi un NDJSON pour chaque URL (debug)")
    ap.add_argument("--xlsx", action="store_true", help="Écrit également un XLSX (si pandas/openpyxl dispos)")
    ap.add_argument("--render", choices=["none", "js"], default="none", help="Mode de chargement: none (HTTP brut) ou js (Playwright)")
    ap.add_argument("--screenshots", help="Dossier pour screenshots en mode --render js")
    ap.add_argument("--lighthouse", action="store_true", help="Ajoute les métriques Lighthouse (lab) si disponible")
    ap.add_argument("--verbose", action="store_true", help="Affiche la progression détaillée dans le terminal")
    ap.add_argument("--log-file", default=None, help="Chemin d'un fichier log (append)")
    args = ap.parse_args()

    if not args.url and not args.list:
        print("Fournir --url ou --list", file=sys.stderr); sys.exit(2)

    rows = []
    link_rows = []
    ndjson_f = None
    if args.json_out:
        ndjson_f = open(args.json_out, "w", encoding="utf-8")

    lh_ok = lighthouse_available() if args.lighthouse else False
    if args.lighthouse and not lh_ok:
        print("⚠️  Lighthouse introuvable dans le PATH. Installez-le avec: npm install -g lighthouse", file=sys.stderr)

    mode = "js" if args.render == "js" else "http"
    if mode == "js" and not PLAYWRIGHT_AVAILABLE:
        print("⚠️  Playwright non disponible. Installez-le: pip install playwright && playwright install chromium", file=sys.stderr)

    total = sum(1 for _ in iter_urls(args))
    done = 0
    # Re-iterate now that we consumed the generator above
    urls_iter = list(iter_urls(args))
    _log(f"Début analyse: {total} URL(s) | render={mode} | lighthouse={args.lighthouse}", args.verbose, args.log_file)
    for url in urls_iter:
        done += 1
        _log(f"[{done}/{total}] Fetch {url}", args.verbose, args.log_file)
        try:
            rep, internal_links = analyze_core(url, args.type, mode=mode, screenshot_dir=args.screenshots)
        except Exception as e:
            err_row = {
                "target": url, "final_url": "", "status_code": "", "content_type": "",
                "title": "", "title_length": "", "meta_description": "", "meta_description_length": "",
                "robots_meta": "", "x_robots_tag": "", "canonical": "", "html_lang": "", "charset": "",
                "language_detected": "", "word_count": "", "reading_time_min": "", "readability_flesch": "",
                "h1_count": "", "h1": "", "h2_count": "", "h3_count": "", "links_internal": "",
                "links_external": "", "links_nofollow": "", "cta_detected": "", "cta_examples": "",
                "images_total": "", "images_missing_alt": "", "hreflang_count": "", "schema_types": "",
                "has_article_schema": "", "has_landing_schema": "", "author_present": "", "date_present": "",
                "og_present": "", "twitter_present": "",
                "recommendations": f"ERREUR: {type(e).__name__}: {e}",
                "lh_score": "", "lh_fcp_s": "", "lh_lcp_s": "", "lh_si_s": "", "lh_tbt_ms": "", "lh_cls": "", "lh_tti_s": ""
            }
            rows.append(err_row)
            continue

        # Lighthouse (lab) metrics
        lh = {}
        t0 = time.time()
        if args.lighthouse and lh_ok and rep["http"].get("final_url"):
            try:
                _log(f"   Lighthouse → {rep['http'].get('final_url')}", args.verbose, args.log_file)
                lh = run_lighthouse(rep["http"]["get"]("final_url"))
            except Exception:
                lh = {}

        # Fix: correct access (typo fix)
        if args.lighthouse and lh_ok and rep["http"].get("final_url") and not lh:
            try:
                lh = run_lighthouse(rep["http"]["final_url"])
            except Exception:
                lh = {}
        dt = time.time()-t0
        _log(f"   OK {url} ({dt:.1f}s)", args.verbose, args.log_file)

        rows.append(flatten_for_csv(rep, lh))
        link_rows.extend(internal_links)

        if ndjson_f:
            ndjson_f.write(json.dumps({"report": rep, "lighthouse": lh}, ensure_ascii=False) + "\\n")

    # Write outputs
    write_csv(rows, args.out)
    links_out = os.path.splitext(args.out)[0] + "_links_internal.csv"
    write_links_csv(link_rows, links_out)

    # --- Extra link exports ---
    # CTA-only
    links_cta_out = os.path.splitext(args.out)[0] + "_links_internal_cta.csv"
    cta_only = [r for r in link_rows if str(r.get("is_cta")) in ("1", "True", "true")]
    write_links_csv(cta_only, links_cta_out)

    # Anchor-only list (no href), useful for quick review
    anchors_only_out = os.path.splitext(args.out)[0] + "_links_anchor_only.csv"
    anchors_only_rows = [{"source_url": r.get("source_url"), "anchor": r.get("anchor")} for r in link_rows if r.get("anchor")]
    with open(anchors_only_out, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["source_url","anchor"])
        w.writeheader()
        for r in anchors_only_rows:
            w.writerow(r)

    # Anchor summary per page (frequency)
    summary_out = os.path.splitext(args.out)[0] + "_links_anchor_summary.csv"
    from collections import defaultdict, Counter
    by_page = defaultdict(list)
    for r in link_rows:
        a = (r.get("anchor") or "").strip()
        if a:
            by_page[r.get("source_url")].append(a)
    summary_rows = []
    for page, anchors in by_page.items():
        cnt = Counter(anchors)
        for a, n in cnt.most_common():
            summary_rows.append({"source_url": page, "anchor": a, "count": n})
    with open(summary_out, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["source_url","anchor","count"])
        w.writeheader()
        for r in summary_rows:
            w.writerow(r)


    # Optionally write XLSX
    if args.xlsx:
        try:
            import pandas as pd
            xlsx_path = os.path.splitext(args.out)[0] + ".xlsx"
            with pd.ExcelWriter(xlsx_path, engine="openpyxl") as writer:
                pd.DataFrame(rows).to_excel(writer, sheet_name="report", index=False)
                pd.DataFrame(link_rows).to_excel(writer, sheet_name="links_internal", index=False)
            print("XLSX écrit avec succès.")
        except Exception as e:
            print(f"XLSX non écrit ({e}). Installez pandas & openpyxl.", file=sys.stderr)

    if ndjson_f:
        ndjson_f.close()

    _log(f"Écriture CSV -> {args.out}", True, args.log_file)
    _log(f"Écriture liens internes -> {links_out}", True, args.log_file)
    print(f"✅ Terminé. URLs: {len(rows)} -> {args.out}")
    print(f"🔗 Liens internes exportés -> {links_out}")

if __name__ == "__main__":
    main()
