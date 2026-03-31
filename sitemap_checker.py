#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
sitemap_checker.py
------------------

Vérifie :
  - couverture sitemap vs liste d’URL suivies
  - status HTTP basiques sur un échantillon
"""

import os
import requests
from bs4 import BeautifulSoup
from typing import List, Dict


def load_sitemap_urls(sitemap_url: str) -> List[str]:
    print(f"🔎 Chargement sitemap: {sitemap_url}")
    try:
        r = requests.get(
            sitemap_url,
            timeout=20,
            headers={"User-Agent": "SEOWeeklyGuardian/1.0"}
        )
        r.raise_for_status()
    except Exception as e:
        print(f"❌ Erreur sitemap: {e}")
        return []

    content_type = r.headers.get("Content-Type", "").lower()
    text = None

    # Décompression .gz
    if sitemap_url.endswith(".gz") or "gzip" in content_type:
        try:
            import gzip
            text = gzip.decompress(r.content).decode("utf-8", errors="ignore")
        except Exception as e:
            print(f"❌ Erreur décompression gzip: {e}")
            return []
    else:
        text = r.text

    soup = BeautifulSoup(text, "xml")

    urls = []

    # 1️⃣ Cas : sitemap index
    sitemap_nodes = soup.find_all("sitemap")
    if sitemap_nodes:
        print(f"📚 Sitemap index détecté ({len(sitemap_nodes)} sous-sitemaps)")
        for sm in sitemap_nodes:
            loc = sm.find("loc")
            if not loc:
                continue
            sub_url = loc.text.strip()
            print(f"➡️ Lecture sous-sitemap : {sub_url}")
            urls.extend(load_sitemap_urls(sub_url))
        return list(dict.fromkeys(urls))

    # 2️⃣ Cas : sitemap normal
    for u in soup.find_all("url"):
        loc = u.find("loc")
        if loc and loc.text:
            urls.append(loc.text.strip())

    print(f"✅ {len(urls)} URLs trouvées dans {sitemap_url}")
    return list(dict.fromkeys(urls))


def check_status_sample(urls: List[str], sample_size: int = 100) -> List[Dict]:
    sample = urls[:sample_size]
    out = []
    for u in sample:
        try:
            r = requests.head(u, timeout=10, allow_redirects=True)
            out.append({"url": u, "status": r.status_code})
        except Exception:
            out.append({"url": u, "status": "ERR"})
    return out


def sitemap_audit(tracked_urls: List[str]) -> Dict:
    sitemap_url = os.getenv("SITEMAP_URL")
    if not sitemap_url:
        return {"error": "SITEMAP_URL non défini."}

    sitemap_urls = load_sitemap_urls(sitemap_url)
    tracked_set = set(tracked_urls)
    sitemap_set = set(sitemap_urls)

    missing_in_sitemap = sorted(tracked_set - sitemap_set)
    orphan_in_sitemap = sorted(list(sitemap_set - tracked_set))[:200]  # on coupe

    status_sample = check_status_sample(sitemap_urls, sample_size=120)

    return {
        "sitemap_url_count": len(sitemap_urls),
        "tracked_count": len(tracked_urls),
        "tracked_missing_in_sitemap": missing_in_sitemap,
        "orphan_in_sitemap_sample": orphan_in_sitemap,
        "status_sample": status_sample,
    }
