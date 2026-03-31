#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
gsc_bigquery_client.py
----------------------

Lit la table BigQuery d’export Search Console et renvoie, par URL, les métriques
+ variations récentes.

Env attendues :
  BQ_PROJECT           (ex: "analytics-380616")
  BQ_DATASET           (ex: "search_console")
  BQ_TABLE             (ex: "searchdata_daily")
  GSC_SITE_URL         (facultatif, pour filtrer le site dans la table si besoin)

Schéma supposé proche de l’export GSC BigQuery :
  date        DATE
  page        STRING
  query       STRING
  clicks      INT64
  impressions INT64
  position    FLOAT64
  ctr         FLOAT64
  device      STRING
  country     STRING
"""

import os
from datetime import date, timedelta
from typing import Iterable, Dict, Any

from google.cloud import bigquery


def _client() -> bigquery.Client:
    project = os.getenv("BQ_PROJECT")
    if not project:
        raise RuntimeError("BQ_PROJECT manquant dans les variables d'env.")
    return bigquery.Client(project=project)


def _dates():
    """Retourne les bornes de périodes :
    - last_7 : 7 derniers jours complets
    - prev_7 : les 7 jours juste avant
    - last_30: 30 derniers jours complets
    """
    today = date.today()
    end = today - timedelta(days=1)          # on exclut aujourd’hui
    start_7 = end - timedelta(days=6)
    prev_end_7 = start_7 - timedelta(days=1)
    prev_start_7 = prev_end_7 - timedelta(days=6)
    start_30 = end - timedelta(days=29)

    return {
        "last_7": (start_7, end),
        "prev_7": (prev_start_7, prev_end_7),
        "last_30": (start_30, end),
    }


def _build_url_filter(urls: Iterable[str]) -> str:
    urls_list = [u.strip() for u in urls if u.strip()]
    if not urls_list:
        return ""
    # On construit une clause IN simple (ok pour un petit volume d'URL suivies)
    # Note: BigQuery a une limite de ~1000 valeurs dans IN, mais pour un audit hebdo c'est OK
    if len(urls_list) > 1000:
        print(f"⚠️ Plus de 1000 URLs, on limite à 1000 pour la requête BigQuery")
        urls_list = urls_list[:1000]
    # Échapper les apostrophes pour BigQuery (remplacer ' par '')
    escaped_urls = []
    for u in urls_list:
        escaped_url = u.replace("'", "''")
        escaped_urls.append(f"'{escaped_url}'")
    escaped = ",".join(escaped_urls)
    return f"AND page IN ({escaped})"


def fetch_page_trends(tracked_urls: Iterable[str]) -> Dict[str, Dict[str, Any]]:
    """
    Retourne un dict {url: {...metrics...}} avec :
      clicks_7, clicks_prev_7, delta_clicks_7,
      imps_7, imps_prev_7,
      pos_7, pos_prev_7, delta_pos_7,
      clicks_30, imps_30, pos_30
    """

    dataset = os.getenv("BQ_DATASET")
    table = os.getenv("BQ_TABLE")
    site = os.getenv("GSC_SITE_URL", "").strip()
    project = os.getenv("BQ_PROJECT")

    if not dataset or not table:
        print("⚠️ BQ_DATASET ou BQ_TABLE manquants. BigQuery désactivé.")
        return {}
    
    if not project:
        print("⚠️ BQ_PROJECT manquant. BigQuery désactivé.")
        return {}

    # Convertir en liste pour pouvoir l'utiliser plusieurs fois
    tracked_urls_list = list(tracked_urls) if not isinstance(tracked_urls, list) else tracked_urls
    url_filter = _build_url_filter(tracked_urls_list)
    periods = _dates()
    
    print(f"🔍 BigQuery: project={project}, dataset={dataset}, table={table}")
    print(f"📊 Périodes: last_7={periods['last_7']}, prev_7={periods['prev_7']}, last_30={periods['last_30']}")
    print(f"🔗 URLs suivies: {len(tracked_urls_list)}")

    try:
        client = _client()
    except Exception as e:
        print(f"❌ Erreur création client BigQuery: {e}")
        print("💡 Vérifiez que GOOGLE_APPLICATION_CREDENTIALS est configuré ou que les credentials sont disponibles.")
        return {}

    def q(period_name: str, start, end):
        where = [
            f"date BETWEEN '{start.isoformat()}' AND '{end.isoformat()}'"
        ]
        if site:
            where.append(f"site = '{site}'")  # si tu as une colonne 'site'
        if url_filter:
            # Correction: url_filter contient déjà "AND page IN (...)", on l'ajoute tel quel
            where_sql = " AND ".join(where) + " " + url_filter
        else:
            where_sql = " AND ".join(where)

        sql = f"""
        SELECT
          page,
          SUM(clicks) AS clicks,
          SUM(impressions) AS impressions,
          SAFE_DIVIDE(SUM(position * impressions), NULLIF(SUM(impressions),0)) AS avg_position
        FROM `{project}.{dataset}.{table}`
        WHERE {where_sql}
        GROUP BY page
        """
        
        print(f"📝 Requête {period_name}: {sql[:200]}...")
        
        try:
            job = client.query(sql)
            res = {}
            row_count = 0
            for row in job:
                row_count += 1
                page_url = row["page"]
                res[page_url] = {
                    "clicks": int(row["clicks"] or 0),
                    "impressions": int(row["impressions"] or 0),
                    "position": float(row["avg_position"]) if row["avg_position"] is not None else None,
                }
            print(f"✅ {period_name}: {row_count} pages trouvées")
            if row_count == 0:
                print(f"⚠️ Aucun résultat pour {period_name}. Vérifiez:")
                print(f"   - Les dates ({start.isoformat()} à {end.isoformat()})")
                print(f"   - Les URLs dans urls.txt correspondent aux URLs dans BigQuery")
                print(f"   - La table {project}.{dataset}.{table} contient des données")
            return res
        except Exception as e:
            print(f"❌ Erreur requête BigQuery pour {period_name}: {e}")
            print(f"   SQL: {sql}")
            return {}

    last_7 = q("last_7", *periods["last_7"])
    prev_7 = q("prev_7", *periods["prev_7"])
    last_30 = q("last_30", *periods["last_30"])

    out: Dict[str, Dict[str, Any]] = {}
    all_urls = set(last_7.keys()) | set(prev_7.keys()) | set(last_30.keys())
    
    print(f"📊 Total URLs uniques trouvées dans BigQuery: {len(all_urls)}")
    
    if len(all_urls) == 0:
        print("⚠️ Aucune URL trouvée dans BigQuery. Vérifiez:")
        print("   - Que les URLs dans urls.txt correspondent exactement aux URLs dans la table BigQuery")
        print("   - Que la table contient des données pour les périodes demandées")
        print("   - Que les colonnes 'page', 'clicks', 'impressions', 'position' existent dans la table")
        return {}

    for url in all_urls:
        m7 = last_7.get(url, {})
        p7 = prev_7.get(url, {})
        m30 = last_30.get(url, {})

        clicks_7 = m7.get("clicks", 0)
        clicks_prev_7 = p7.get("clicks", 0)
        imps_7 = m7.get("impressions", 0)
        imps_prev_7 = p7.get("impressions", 0)

        pos_7 = m7.get("position")
        pos_prev_7 = p7.get("position")
        pos_30 = m30.get("position")

        out[url] = {
            "clicks_7": clicks_7,
            "clicks_prev_7": clicks_prev_7,
            "delta_clicks_7": clicks_7 - clicks_prev_7,
            "imps_7": imps_7,
            "imps_prev_7": imps_prev_7,
            "pos_7": pos_7,
            "pos_prev_7": pos_prev_7,
            "delta_pos_7": (
                (pos_7 - pos_prev_7)
                if (pos_7 is not None and pos_prev_7 is not None)
                else None
            ),
            "clicks_30": m30.get("clicks", 0),
            "imps_30": m30.get("impressions", 0),
            "pos_30": pos_30,
        }

    return out
