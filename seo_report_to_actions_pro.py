#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
SEO Report → Actions (Pro)
--------------------------
Transforms the CSV from seo_analyzer_plus.py (+ optional internal links CSV)
into a high-quality, prioritized action plan with suggested fixes, owners,
effort/impact estimates, and templated drafts (title/meta).

Inputs:
  --in report.csv                      (required)
  --links report_links_internal.csv    (optional but recommended)
  --topn 40                            (dashboard top issues to display)
  --brand "NeedHelp"                   (optional brand name for templates)
  --site "needhelp.com"                (optional site for templates)

Outputs:
  - actions_prioritized.csv    One row per (URL x issue) with priority, owner, effort, impact, ROI
  - content_suggestions.csv    Per URL: suggested title/meta based on H1 and heuristics
  - internal_link_tasks.csv    From links file: CTA gaps & anchor improvements per URL
  - issues_summary.csv         Aggregated recurring issues (site-wide)
  - url_health.csv             KPI per URL (quick health view)
  - dashboard.md               Executive summary (Markdown)

Usage:
  python seo_report_to_actions_pro.py --in report.csv --links report_links_internal.csv --brand "NeedHelp" --site "needhelp.com"

Notes:
- No external APIs used. Everything is computed locally.
- You can safely open all CSVs in Google Sheets.
"""
import argparse, csv, math, re, os, statistics
from collections import Counter, defaultdict

def read_csv(path):
    rows = []
    if not path or not os.path.exists(path):
        return rows
    with open(path, newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    return rows

def write_csv(rows, path, headers=None):
    if not rows:
        # Write empty file with headers if provided
        with open(path, "w", newline="", encoding="utf-8") as f:
            if headers:
                w = csv.DictWriter(f, fieldnames=headers)
                w.writeheader()
        return
    fieldnames = headers or list(rows[0].keys())
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fieldnames)
        w.writeheader()
        for r in rows:
            w.writerow({k: r.get(k, "") for k in fieldnames})

def safe_float(x, default=None):
    try:
        if x is None or x == "":
            return default
        return float(x)
    except Exception:
        return default

def safe_int(x, default=None):
    try:
        if x is None or x == "":
            return default
        return int(float(x))
    except Exception:
        return default

# --- Categorization/Ownership heuristics ---
def classify_issue(issue_text):
    it = (issue_text or "").lower()
    # Categories (broad), Owners, and areas
    if any(k in it for k in ["http", "status", "erreur", "error"]):
        return "Indexability", "SEO Tech"
    if "noindex" in it or "robots" in it:
        return "Indexability", "SEO Tech"
    if "canonical" in it:
        return "Canonical", "SEO Tech"
    if "titre <title> manquant" in it or "titre potentiellement long" in it:
        return "SERP - Title", "Content"
    if "meta description" in it:
        return "SERP - Meta", "Content"
    if "h1" in it:
        return "Headings", "Content"
    if "schéma" in it or "schema" in it:
        return "Structured Data", "SEO Tech"
    if "cta" in it:
        return "Conversion", "Product/Design"
    if "auteur" in it or "date de publication" in it or "contenu potentiellement court" in it:
        return "Content Quality", "Content"
    if "images sans attribut alt" in it:
        return "Accessibility/Images", "Content"
    if any(k in it for k in ["lcp", "cls", "tbt", "speed index", "tti"]):
        return "Performance", "Engineering"
    return "Other", "SEO Tech"

def owner_for_category(category):
    mapping = {
        "Indexability": "SEO Tech",
        "Canonical": "SEO Tech",
        "SERP - Title": "Content",
        "SERP - Meta": "Content",
        "Headings": "Content",
        "Structured Data": "SEO Tech",
        "Conversion": "Product/Design",
        "Content Quality": "Content",
        "Accessibility/Images": "Content",
        "Performance": "Engineering",
        "Other": "SEO Tech"
    }
    return mapping.get(category, "SEO Tech")

# --- Priority model (impact/effort/ROI) ---
def priority_model(row, issue_text, page_bias="mixed"):
    status = safe_int(row.get("status_code"))
    title_len = safe_int(row.get("title_length"), 0)
    desc_len = safe_int(row.get("meta_description_length"), 0)
    word_count = safe_int(row.get("word_count"), 0)
    h1_count = safe_int(row.get("h1_count"), 0)
    images_missing_alt = safe_int(row.get("images_missing_alt"), 0)
    lcp = safe_float(row.get("lh_lcp_s"))
    cls = safe_float(row.get("lh_cls"))
    tbt = safe_float(row.get("lh_tbt_ms"))

    category, _ = classify_issue(issue_text)

    # Impact scoring (0-100)
    impact = 0
    if category == "Indexability":
        impact = 100
    elif category == "Canonical":
        impact = 70
    elif category in ("SERP - Title", "SERP - Meta"):
        impact = 60
    elif category == "Headings":
        impact = 45
    elif category == "Structured Data":
        impact = 45
    elif category == "Conversion":
        impact = 65
    elif category == "Content Quality":
        impact = 50
    elif category == "Accessibility/Images":
        impact = min(10 + 2*max(images_missing_alt, 0), 35)
    elif category == "Performance":
        # Base on CWV severity
        if lcp and lcp > 4: impact += 40
        elif lcp and lcp > 2.5: impact += 20
        if cls and cls > 0.25: impact += 35
        elif cls and cls > 0.1: impact += 20
        if tbt and tbt > 600: impact += 25
        elif tbt and tbt > 300: impact += 10
        impact = max(impact, 30)
    else:
        impact = 20

    # Effort scoring (lower = easier)
    effort = 0
    if category in ("SERP - Title", "SERP - Meta", "Headings"):
        effort = 15
    elif category in ("Structured Data", "Canonical"):
        effort = 35
    elif category == "Indexability":
        effort = 25
    elif category == "Conversion":
        effort = 35
    elif category == "Accessibility/Images":
        effort = 25 if images_missing_alt and images_missing_alt > 10 else 15
    elif category == "Performance":
        effort = 60  # tends to involve engineering
    else:
        effort = 30

    # Page bias: if mixed, boost conversion on landing-like, and content on article-like
    has_article = str(row.get("has_article_schema")) == "1" or "Article" in (row.get("schema_types") or "")
    has_landing = str(row.get("has_landing_schema")) == "1" or any(k in (row.get("schema_types") or "") for k in ["Service","Product","Organization","LocalBusiness","FAQPage"])
    if page_bias == "mixed":
        if has_landing and category == "Conversion":
            impact += 10
        if has_article and category == "Content Quality":
            impact += 10

    # Normalize and compute score/priority bucket
    impact = max(0, min(100, impact))
    effort = max(0, min(100, effort))
    score = round(impact * 0.7 - effort * 0.3, 1)
    bucket = "HIGH" if score >= 45 else ("MEDIUM" if score >= 20 else "LOW")
    return score, bucket, impact, effort, category

# --- Fix templates & content suggestions ---
def suggest_title(row, brand="", site=""):
    h1 = (row.get("h1") or "").split(" | ")[0].strip()
    base = h1 or (row.get("title") or "").strip()
    base = base[:60].strip()
    if brand and base:
        return f"{base} | {brand}"
    return base or ""

def suggest_meta(row, brand=""):
    h1 = (row.get("h1") or "").split(" | ")[0].strip()
    desc = row.get("meta_description") or ""
    if not desc and h1:
        desc = f"{h1} — Conseils, prix, et solutions. Obtenez de l’aide quand vous en avez besoin."
    # Normalize length to ~150 chars
    if len(desc) > 155:
        desc = desc[:152].rstrip() + "…"
    if len(desc) < 90 and h1:
        desc = (desc + " Découvrez nos solutions et nos conseils pour agir maintenant.").strip()
        if len(desc) > 155:
            desc = desc[:152].rstrip() + "…"
    return desc

def effort_label(val):
    if val <= 20: return "LOW"
    if val <= 45: return "MEDIUM"
    return "HIGH"

def impact_label(val):
    if val >= 70: return "HIGH"
    if val >= 40: return "MEDIUM"
    return "LOW"

def build_suggested_fix(issue_text):
    t = (issue_text or "").lower()
    if "titre <title> manquant" in t:
        return "Rédiger un <title> unique (≤65c) avec mot-clé principal et valeur."
    if "titre potentiellement long" in t:
        return "Raccourcir le <title> à 55–65 caractères, mot-clé en tête."
    if "meta description manquante" in t:
        return "Rédiger une meta description ~150c avec bénéfice + CTA soft."
    if "meta description hors fourchette" in t:
        return "Ajuster la meta description à ~50–160 caractères."
    if "aucun h1" in t:
        return "Ajouter un H1 unique décrivant clairement le sujet."
    if "h1 trouvés" in t:
        return "Limiter à 1 H1, transformer les autres en H2."
    if "lien canonical manquant" in t:
        return "Ajouter <link rel='canonical'> vers l’URL canonique attendue."
    if "canonical différent" in t:
        return "Vérifier la cohérence canonical vs URL; éviter canoniques croisés."
    if "noindex" in t:
        return "Retirer noindex si indexation souhaitée, sinon documenter l’intention."
    if "schéma article" in t:
        return "Ajouter JSON-LD Article/BlogPosting (auteur, date, headline, image)."
    if "schéma adapté" in t:
        return "Ajouter JSON-LD (Service/Product/Organization/FAQ) selon la page."
    if "cta non détecté" in t:
        return "Ajouter un CTA visible au above-the-fold ('Demander un devis', 'Contact')."
    if "auteur non détecté" in t:
        return "Ajouter meta author ou schéma author."
    if "date de publication" in t:
        return "Ajouter <time> ou og:article:published_time, visible sur la page."
    if "images sans attribut alt" in t:
        return "Compléter les ALT descriptifs pour accessibilité & indexation images."
    if "lcp" in t or "cls" in t or "tbt" in t or "performance" in t:
        return "Optimiser LCP/CLS/TBT: image LCP compressée/late-load, stabiliser layout, réduire JS."
    return "Appliquer la correction associée à cette recommandation."

def build_owner(category):
    return owner_for_category(category)

def build_playbook(category):
    if category == "Performance":
        return "Perf playbook: compresser images LCP (WebP/AVIF), preload LCP, lazyload non-critiques, réduire JS (code-splitting), éviter fonts FOIT/FOUT, stabiliser layouts (dimensions explicites)."
    if category == "Indexability":
        return "Vérifier robots meta/headers, status 200, non-bloqué par robots.txt, canonical cohérent, présent dans sitemap."
    if category == "Canonical":
        return "Définir une URL canonique stable, éviter duplications/paramètres, auditer pages proches et mettre en place canonical/redirects."
    if category == "SERP - Title":
        return "Modèle title: {H1 ou requête courte} | {Brand}. 55–65c; mot-clé en tête, pas de keyword stuffing."
    if category == "SERP - Meta":
        return "Modèle meta: bénéfice + preuve + CTA doux, ~140–155c, unique par page."
    if category == "Headings":
        return "1 seul H1; H2 pour sections; H3 pour sous-sections; cohérence sémantique."
    if category == "Structured Data":
        return "Ajouter JSON-LD conforme (Article/Service/Product/FAQ). Valider via Rich Results Test."
    if category == "Conversion":
        return "CTA clair above-the-fold, visible, contrasté; répété en fin d’article; ancre descriptive."
    if category == "Accessibility/Images":
        return "Renseigner ALT descriptifs; éviter ALT vide sauf décoratives; limitez le texte superflu."
    if category == "Content Quality":
        return "Compléter le fond (FAQ, exemples, preuves), maillage interne contextuel, mise à jour des dates si pertinent."
    return ""

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--in", dest="in_csv", required=True, help="Path to report.csv")
    ap.add_argument("--links", dest="links_csv", help="Path to report_links_internal.csv")
    ap.add_argument("--topn", type=int, default=40, help="Top issues to show in dashboard")
    ap.add_argument("--type", choices=["article","landing","mixed"], default="mixed")
    ap.add_argument("--brand", default="", help="Brand name for templates")
    ap.add_argument("--site", default="", help="Site hostname for templates")
    args = ap.parse_args()

    rows = read_csv(args.in_csv)
    links = read_csv(args.links_csv) if args.links_csv else []


    # --- Anchor & internal link analysis ---
    generic_set = {"ici","cliquez ici","en savoir plus","plus","voir plus","lire plus","voir l'offre","voir loffre","learn more","more","read more","click here"}
    link_insights = []
    by_page = defaultdict(list)
    for l in links:
        src_url = l.get("source_url") or ""
        anchor = (l.get("anchor") or "").strip()
        href = l.get("href") or ""
        is_cta = str(l.get("is_cta")) in ("1","true","True")
        if anchor:
            by_page[src_url].append({"anchor": anchor, "href": href, "is_cta": is_cta})
    # Per-page stats + recos
    link_recommendations = []
    for page, items in by_page.items():
        total = len(items)
        cta = sum(1 for i in items if i["is_cta"])
        generic = sum(1 for i in items if i["anchor"].lower() in generic_set or len(i["anchor"]) < 3)
        unique_anchors = len(set(i["anchor"].lower() for i in items))
        # Flags
        if cta == 0:
            link_recommendations.append({
                "final_url": page,
                "issue": "CTA interne absent",
                "suggested_fix": "Ajouter un lien interne CTA au above-the-fold (ex: Demander un devis, Contact)."
            })
        if total >= 5 and (generic/total) >= 0.3:
            link_recommendations.append({
                "final_url": page,
                "issue": "Ancres génériques fréquentes",
                "suggested_fix": "Remplacer les ancres génériques par des ancres descriptives ciblées."
            })
        if total >= 8 and unique_anchors/total <= 0.5:
            link_recommendations.append({
                "final_url": page,
                "issue": "Faible diversité d’ancres",
                "suggested_fix": "Varier les ancres (synonymes, intentions) pour un maillage plus naturel."
            })
    # Site-wide anchor repetition (potential over-optimization)
    from collections import Counter
    all_anchors = [i["anchor"].lower() for items in by_page.values() for i in items]
    top_anchors = Counter(all_anchors).most_common(50)
    over_optimized = [a for a, n in top_anchors if n >= 20 and len(a) > 3 and a not in generic_set]
    actions = []
    url_health = []
    issue_counter = Counter()

    # Build an index of internal links per source page
    links_by_page = defaultdict(list)
    for l in links:
        src = l.get("source_url") or ""
        links_by_page[src].append(l)

    # Content suggestions (title/meta)
    content_suggestions = []

    for r in rows:
        final_url = r.get("final_url") or r.get("target")
        # Prepare title/meta suggestions
        sug_title = suggest_title(r, brand=args.brand, site=args.site)
        sug_meta  = suggest_meta(r, brand=args.brand)
        content_suggestions.append({
            "final_url": final_url,
            "suggested_title": sug_title,
            "suggested_meta": sug_meta,
            "current_title": r.get("title"),
            "current_meta": r.get("meta_description"),
        })

        # KPI health row
        url_health.append({
            "final_url": final_url,
            "status_code": r.get("status_code"),
            "title_length": r.get("title_length"),
            "meta_description_length": r.get("meta_description_length"),
            "h1_count": r.get("h1_count"),
            "word_count": r.get("word_count"),
            "images_missing_alt": r.get("images_missing_alt"),
            "schema_types": r.get("schema_types"),
            "has_article_schema": r.get("has_article_schema"),
            "has_landing_schema": r.get("has_landing_schema"),
            "author_present": r.get("author_present"),
            "date_present": r.get("date_present"),
            "cta_detected": r.get("cta_detected"),
            "lh_score": r.get("lh_score"),
            "lh_lcp_s": r.get("lh_lcp_s"),
            "lh_cls": r.get("lh_cls"),
            "lh_tbt_ms": r.get("lh_tbt_ms"),
        })

        # Explode recommendations into separate issues
        recotxt = r.get("recommendations") or ""
        parts = [p.strip() for p in re.split(r"\s*\|\|\s*|\s*\d+\.\s+", recotxt) if p.strip()]
        if not parts:
            parts = ["(Aucune reco textuelle — vérifier manuellement)"]

        for rec in parts:
            issue_counter[rec] += 1
            score, bucket, impact, effort, category = priority_model(r, rec, page_bias=args.type)
            owner = build_owner(category)
            suggested_fix = build_suggested_fix(rec)
            playbook = build_playbook(category)
            actions.append({
                "final_url": final_url,
                "issue": rec,
                "category": category,
                "owner": owner,
                "impact": impact_label(impact),
                "effort": effort_label(effort),
                "priority_bucket": bucket,
                "priority_score": score,
                "suggested_fix": suggested_fix,
                "playbook": playbook
            })

    # Internal link tasks (based on CTA & anchors)
    internal_link_tasks = []
    for page, items in links_by_page.items():
        cta_present = any(str(i.get("is_cta")) == "1" for i in items)
        # If no CTA anchor detected on page, suggest adding one
        if not cta_present:
            internal_link_tasks.append({
                "final_url": page,
                "task": "Ajouter un CTA interne visible (above-the-fold)",
                "why": "Aucun CTA détecté dans les ancres internes.",
                "example": "Ex: 'Demander un devis', 'Contact', 'Obtenir de l’aide'"
            })
        # Identify weak anchors (very short or generic)
        for it in items:
            anchor = (it.get("anchor") or "").strip()
            if not anchor:
                continue
            if len(anchor) < 3 or anchor.lower() in {"ici", "cliquez ici", "en savoir plus"}:
                internal_link_tasks.append({
                    "final_url": page,
                    "href": it.get("href"),
                    "anchor_current": anchor,
                    "task": "Améliorer l’ancre",
                    "why": "Ancre trop faible ou générique — peu informative pour SEO & UX.",
                    "suggestion": "Utiliser une ancre descriptive avec mot-clé et intention."
                })

    # Sort actions by priority (bucket then score)
    bucket_order = {"HIGH": 0, "MEDIUM": 1, "LOW": 2}
    actions.sort(key=lambda x: (bucket_order.get(x["priority_bucket"], 9), -float(x["priority_score"])))

    # Summaries
    issues_summary = [{"issue": k, "count": v} for k, v in issue_counter.most_common(args.topn)]

    # Write outputs
    write_csv(actions, "actions_prioritized.csv",
              headers=["final_url","issue","category","owner","impact","effort","priority_bucket","priority_score","suggested_fix","playbook"])
    write_csv(content_suggestions, "content_suggestions.csv",
              headers=["final_url","suggested_title","suggested_meta","current_title","current_meta"])
    write_csv(internal_link_tasks, "internal_link_tasks.csv",
              headers=["final_url","href","anchor_current","task","why","suggestion","example"])
    write_csv(issues_summary, "issues_summary.csv")
    write_csv(url_health, "url_health.csv")
    write_csv(link_recommendations, "link_recommendations.csv", headers=["final_url","issue","suggested_fix"])

    # Dashboard
    total_urls = len(rows)
    highs = sum(1 for a in actions if a["priority_bucket"] == "HIGH")
    mediums = sum(1 for a in actions if a["priority_bucket"] == "MEDIUM")
    lows = sum(1 for a in actions if a["priority_bucket"] == "LOW")

    # CWV aggregates
    def pct(vals, p):
        if not vals: return "-"
        vals = sorted(vals); idx = int(round((p/100.0)*(len(vals)-1)))
        return vals[idx]

    lcp_vals = [safe_float(r.get("lh_lcp_s")) for r in rows if safe_float(r.get("lh_lcp_s")) is not None]
    cls_vals = [safe_float(r.get("lh_cls")) for r in rows if safe_float(r.get("lh_cls")) is not None]
    tbt_vals = [safe_float(r.get("lh_tbt_ms")) for r in rows if safe_float(r.get("lh_tbt_ms")) is not None]

    md = []
    md.append("# Tableau de bord SEO – Pro\n")
    md.append(f"- Pages auditées : **{total_urls}**")
    md.append(f"- Actions HIGH : **{highs}** | MEDIUM : **{mediums}** | LOW : **{lows}**\n")
    if lcp_vals:
        md.append(f"- LCP (p50/p90, s) : {statistics.median(lcp_vals):.2f} / {pct(lcp_vals,90):.2f}")
    else:
        md.append("- LCP (p50/p90, s) : -")
    if cls_vals:
        md.append(f"- CLS (p50/p90) : {statistics.median(cls_vals):.2f} / {pct(cls_vals,90):.2f}")
    else:
        md.append("- CLS (p50/p90) : -")
    if tbt_vals:
        md.append(f"- TBT (p50/p90, ms) : {statistics.median(tbt_vals):.0f} / {pct(tbt_vals,90):.0f}\n")
    else:
        md.append("- TBT (p50/p90, ms) : -\n")

    md.append("## Top problèmes (occurrences)\n")
    md.append("\n## Maillage & Ancres (site-wide)\n")
    if over_optimized:
        md.append("- Ancres potentiellement sur-optimisées (fréquence ≥ 20) :")
        for a in over_optimized[:10]:
            md.append(f"  - {a}")
    else:
        md.append("- Pas d’ancre sur-optimisée détectée (seuils actuels).")
    for i, (k, v) in enumerate(issue_counter.most_common(args.topn), 1):
        md.append(f"{i}. {k} — **{v}**")
    md.append("\n## Reco globales\n- Traiter d’abord les **HIGH** (indexabilité, canonical, titres/meta manquants, CWV pauvres).")
    md.append("- Standardiser les gabarits (title/meta/H1) par type de page.")
    md.append("- Ajouter les schémas JSON-LD manquants (Article/Service/Product/FAQ).")
    md.append("- Renforcer le maillage interne avec ancres descriptives et **CTA visibles**.")
    md.append("- Pour la perf: image LCP, stabilisation du layout (CLS), réduction JS (TBT).")

    with open("dashboard.md", "w", encoding="utf-8") as f:
        f.write("\n".join(md))

    print("✅ actions_prioritized.csv, content_suggestions.csv, internal_link_tasks.csv, issues_summary.csv, url_health.csv, dashboard.md écrits.")

if __name__ == "__main__":
    main()
