#!/usr/bin/env python3
# -*- coding: utf-8 -*-

import os
import csv
import json
from typing import Dict, Any, List

import requests


WEBHOOK = os.getenv("SLACK_WEBHOOK_URL", "").strip()


def _fmt(v):
    if v is None or v == "":
        return "—"
    if isinstance(v, float):
        return f"{v:.2f}"
    return str(v)


def load_csv(path: str) -> List[Dict[str, Any]]:
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8") as f:
        return list(csv.DictReader(f))


def build_message(
    sitemap_summary: Dict[str, Any],
    gsc_trends: Dict[str, Dict[str, Any]],
    actions_path: str = "actions_prioritized.csv",
) -> str:
    actions = load_csv(actions_path)

    msg = []
    msg.append(":chart_with_upwards_trend: *SEO Weekly Guardian — Synthèse critique*")
    msg.append("")

    # 1) Santé globale sitemap
    if sitemap_summary.get("error"):
        msg.append(f":warning: Sitemap: {sitemap_summary['error']}")
    else:
        msg.append(
            f":link: *Sitemap* → {sitemap_summary['sitemap_url_count']} URLs "
            f"(tracked: {sitemap_summary['tracked_count']})"
        )
        miss = len(sitemap_summary.get("tracked_missing_in_sitemap", []))
        if miss:
            msg.append(f"• {miss} URL(s) suivies *absentes du sitemap* (priorité forte).")
        bad_status = [
            s for s in sitemap_summary.get("status_sample", [])
            if isinstance(s.get("status"), int) and s["status"] >= 400
        ]
        if bad_status:
            msg.append(f"• {len(bad_status)} URL(s) du sitemap renvoient 4xx/5xx (échantillon).")
    msg.append("")

    # 2) Top problèmes techniques / contenus (depuis actions_prioritized.csv)
    critical = [a for a in actions if (a.get("priority") or "").upper() == "HIGH"]
    critical = sorted(critical, key=lambda x: float(x.get("impact_score", "0") or 0), reverse=True)[:15]

    msg.append(":rotating_light: *Top problèmes critiques (HIGH)*")
    if not critical:
        msg.append("• Aucun HIGH détecté cette semaine (selon les règles actuelles).")
    else:
        for a in critical:
            url = a.get("url") or a.get("target") or ""
            issue = a.get("issue") or a.get("issue_category") or "Problème"
            owner = a.get("owner") or "N/A"
            msg.append(f"• <{url}|{url}> — *{issue}* ({owner})")

    msg.append("")

    # 3) Pages qui bougent en Search Console (BigQuery)
    if gsc_trends:
        # top gagnants / perdants par delta_clicks_7
        rows = [
            {"url": u, **m}
            for u, m in gsc_trends.items()
            if m.get("imps_7", 0) >= 50  # on filtre un peu
        ]
        winners = sorted(rows, key=lambda r: r["delta_clicks_7"], reverse=True)[:5]
        losers = sorted(rows, key=lambda r: r["delta_clicks_7"])[:5]

        msg.append(":rocket: *Top gagnants (clics 7j vs 7j précédent)*")
        if winners:
            for r in winners:
                msg.append(
                    f"• <{r['url']}|{r['url']}> → Δclics +{r['delta_clicks_7']} "
                    f"(7j: {r['clicks_7']} / pos { _fmt(r['pos_7']) })"
                )
        else:
            msg.append("• Aucun gagnant significatif détecté.")

        msg.append(":skull: *Top perdants (clics 7j vs 7j précédent)*")
        if losers:
            for r in losers:
                msg.append(
                    f"• <{r['url']}|{r['url']}> → Δclics {r['delta_clicks_7']} "
                    f"(7j: {r['clicks_7']} / pos { _fmt(r['pos_7']) })"
                )
        else:
            msg.append("• Aucun perdant significatif détecté.")
    else:
        msg.append(":mag: Pas de données GSC BigQuery remontées (voir BQ_* vars).")

    msg.append("")
    msg.append("_NB : ce rapport se concentre volontairement sur les points critiques._")

    return "\n".join(msg)


def post_to_slack(text: str):
    if not WEBHOOK:
        print("⚠️ SLACK_WEBHOOK_URL non défini, message :")
        print(text)
        return
    r = requests.post(WEBHOOK, json={"text": text}, timeout=10)
    try:
        r.raise_for_status()
        print("✅ Slack weekly envoyé.")
    except Exception as e:
        print(f"❌ Slack error: {e}")


if __name__ == "__main__":
    # usage manuel de debug possible :
    sitemap = {}
    gsc = {}
    msg = build_message(sitemap, gsc)
    post_to_slack(msg)
