#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
weekly_audit.py
---------------

Pipeline complet hebdo :
  1. Charge URLs (urls.txt)
  2. Lance seo_analyzer_plus (analyse on-page, technique, contenu)
  3. Transforme en actions avec seo_report_to_actions_pro
  4. Ajoute la couche Search Console (BigQuery) pour prioriser
  5. Audit sitemap de base
  6. Envoie un résumé critique dans Slack
"""

import os
import sys
import subprocess

from gsc_bigquery_client import fetch_page_trends
from sitemap_checker import sitemap_audit
from slack_weekly import build_message, post_to_slack


ROOT = os.path.dirname(os.path.abspath(__file__))


def load_urls(path: str = "urls.txt"):
    urls = []
    if not os.path.exists(path):
        return urls
    with open(path, encoding="utf-8") as f:
        for line in f:
            u = line.strip()
            if u and not u.startswith("#"):
                urls.append(u)
    return urls


def run_seo_analyzer(urls_file: str):
    """
    Appelle seo_analyzer_plus en mode CLI pour rester simple.
    Sorties :
      - seo_report.csv
      - seo_report_links_internal.csv
    """
    cmd = [
        sys.executable,
        os.path.join(ROOT, "seo_analyzer_plus.py"),
        "--list", urls_file,
        "--out", "seo_report.csv",
        "--render", "none",        # tu peux passer à "js" plus tard
        "--type", "mixed"
    ]
    print("▶️  Run:", " ".join(cmd))
    subprocess.check_call(cmd)


def run_report_to_actions():
    cmd = [
        sys.executable,
        os.path.join(ROOT, "seo_report_to_actions_pro.py"),
        "--in", "seo_report.csv",
        "--links", "seo_report_links_internal.csv",
        "--brand", os.getenv("BRAND_NAME", "NeedHelp"),
        "--site", os.getenv("SITE_HOST", "needhelp.com"),
        "--topn", "60",
    ]
    print("▶️  Run:", " ".join(cmd))
    subprocess.check_call(cmd)


def main():
    print("="*60)
    print("🚀 SEO Weekly Guardian - Démarrage")
    print("="*60)
    
    urls = load_urls("urls.txt")
    if not urls:
        print("❌ Aucune URL dans urls.txt, abort.")
        sys.exit(1)
    
    print(f"✅ {len(urls)} URLs chargées depuis urls.txt")

    # 1. Analyse on-page
    print("\n" + "="*60)
    print("🔍 Étape 1: Analyse SEO on-page")
    print("="*60)
    run_seo_analyzer("urls.txt")

    # 2. Transformation en plan d'actions
    print("\n" + "="*60)
    print("📋 Étape 2: Génération du plan d'actions")
    print("="*60)
    run_report_to_actions()

    # 3. GSC BigQuery : tendances par URL
    print("\n" + "="*60)
    print("📊 Étape 3: Récupération des données Google Search Console (BigQuery)")
    print("="*60)
    gsc_trends = {}
    try:
        # Vérifier que les variables d'environnement sont définies
        bq_project = os.getenv("BQ_PROJECT")
        bq_dataset = os.getenv("BQ_DATASET")
        bq_table = os.getenv("BQ_TABLE")
        
        if not bq_project or not bq_dataset or not bq_table:
            print("⚠️ Variables BigQuery manquantes (BQ_PROJECT, BQ_DATASET, BQ_TABLE)")
            print("   BigQuery sera ignoré. Configurez ces variables dans GitHub Secrets.")
        else:
            print(f"✅ Variables BigQuery détectées: project={bq_project}, dataset={bq_dataset}, table={bq_table}")
            gsc_trends = fetch_page_trends(urls)
            if gsc_trends:
                print(f"✅ {len(gsc_trends)} URLs avec données GSC récupérées")
            else:
                print("⚠️ Aucune donnée GSC récupérée (résultats vides)")
    except Exception as e:
        print(f"❌ Erreur BigQuery/GSC: {e}")
        import traceback
        traceback.print_exc()
        gsc_trends = {}

    # 4. Audit sitemap
    print("\n" + "="*60)
    print("🗺️  Étape 4: Audit du sitemap")
    print("="*60)
    try:
        sitemap_url = os.getenv("SITEMAP_URL")
        if not sitemap_url:
            print("⚠️ SITEMAP_URL non défini, audit sitemap ignoré")
            sitemap_summary = {"error": "SITEMAP_URL non défini"}
        else:
            print(f"✅ SITEMAP_URL détecté: {sitemap_url}")
            sitemap_summary = sitemap_audit(urls)
            if sitemap_summary.get("error"):
                print(f"❌ Erreur sitemap: {sitemap_summary['error']}")
            else:
                print(f"✅ Sitemap: {sitemap_summary.get('sitemap_url_count', 0)} URLs trouvées")
    except Exception as e:
        print(f"❌ Exception sitemap: {e}")
        import traceback
        traceback.print_exc()
        sitemap_summary = {"error": f"Exception sitemap: {e}"}

    # 5. Slack synthèse
    print("\n" + "="*60)
    print("📤 Étape 5: Envoi du résumé Slack")
    print("="*60)
    text = build_message(sitemap_summary, gsc_trends)
    post_to_slack(text)
    
    print("\n" + "="*60)
    print("✅ SEO Weekly Guardian - Terminé")
    print("="*60)


if __name__ == "__main__":
    main()
