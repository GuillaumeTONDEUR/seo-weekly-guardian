# Configuration GitHub Actions pour SEO Weekly Guardian

Ce guide explique comment configurer le projet pour qu'il fonctionne avec GitHub Actions au lieu de GitLab CI.

## 🔧 Configuration des Secrets GitHub

Allez dans **Settings > Secrets and variables > Actions** de votre repository GitHub et ajoutez les secrets suivants :

### Secrets obligatoires

| Secret | Description | Exemple |
|--------|-------------|---------|
| `GCP_SA_KEY` | **Fichier JSON** du compte de service Google Cloud (pour BigQuery) | Contenu du fichier `analytics-xxxx.json` |
| `BQ_PROJECT` | ID du projet Google Cloud | `analytics-380616` |
| `BQ_DATASET` | Nom du dataset BigQuery | `search_console` |
| `BQ_TABLE` | Nom de la table BigQuery | `searchdata_daily` |
| `SLACK_WEBHOOK_URL` | Webhook Slack pour les notifications | `https://hooks.slack.com/services/...` |
| `SITEMAP_URL` | URL du sitemap à auditer | `https://example.com/sitemap.xml` |

### Secrets optionnels

| Secret | Description | Valeur par défaut |
|--------|-------------|-------------------|
| `GSC_SITE_URL` | Filtrer par site dans BigQuery (si colonne `site` existe) | (aucun filtre) |
| `BRAND_NAME` | Nom de la marque pour les templates | `NeedHelp` |
| `SITE_HOST` | Domaine du site pour les templates | `needhelp.com` |

## 📋 Étapes de configuration

### 1. Créer un compte de service Google Cloud

1. Allez dans [Google Cloud Console](https://console.cloud.google.com/)
2. Sélectionnez votre projet
3. Allez dans **IAM & Admin > Service Accounts**
4. Cliquez sur **Create Service Account**
5. Donnez un nom (ex: `seo-weekly-guardian`)
6. Accordez le rôle **BigQuery Data Viewer** et **BigQuery Job User**
7. Créez une clé JSON et téléchargez le fichier

### 2. Configurer les secrets GitHub

1. Ouvrez le fichier JSON téléchargé
2. Copiez **tout le contenu** du fichier
3. Dans GitHub, créez un secret nommé `GCP_SA_KEY` de type **Secret** (pas File)
4. Collez le contenu JSON complet

⚠️ **Important** : Le workflow GitHub Actions convertit automatiquement ce secret en fichier JSON.

### 3. Vérifier la structure de votre table BigQuery

Votre table BigQuery doit avoir au minimum ces colonnes :
- `date` (DATE)
- `page` (STRING) - URL de la page
- `clicks` (INT64)
- `impressions` (INT64)
- `position` (FLOAT64)

Optionnellement :
- `site` (STRING) - si vous avez plusieurs sites dans la même table

### 4. Vérifier les URLs dans `urls.txt`

Les URLs dans `urls.txt` doivent correspondre **exactement** aux URLs dans la colonne `page` de BigQuery.

Exemple :
```
https://example.com/page1
https://example.com/page2
```

⚠️ **Attention** : Les URLs doivent correspondre exactement (avec ou sans trailing slash, protocole, etc.)

## 🚀 Déclenchement du workflow

### Automatique (planifié)
Le workflow s'exécute automatiquement tous les lundis à 9h00 UTC (10h00 Paris).

### Manuel
1. Allez dans **Actions** dans votre repository GitHub
2. Sélectionnez **SEO Weekly Audit**
3. Cliquez sur **Run workflow**

## 🔍 Dépannage des résultats vides

Si les résultats BigQuery sont vides, vérifiez :

### 1. Logs du workflow
Consultez les logs dans **Actions > SEO Weekly Audit > weekly_seo_audit**

### 2. Vérifications courantes

**Problème : "Aucun résultat pour last_7"**
- ✅ Vérifiez que la table contient des données pour les 7 derniers jours
- ✅ Vérifiez que les dates dans BigQuery correspondent aux dates attendues
- ✅ Vérifiez que les URLs dans `urls.txt` correspondent exactement aux URLs dans BigQuery

**Problème : "Erreur création client BigQuery"**
- ✅ Vérifiez que `GCP_SA_KEY` contient un JSON valide
- ✅ Vérifiez que le compte de service a les permissions BigQuery
- ✅ Vérifiez que `BQ_PROJECT`, `BQ_DATASET`, `BQ_TABLE` sont corrects

**Problème : "Variables BigQuery manquantes"**
- ✅ Vérifiez que tous les secrets sont définis dans GitHub Settings > Secrets

### 3. Test local

Pour tester localement avant de déployer :

```bash
# Exporter les variables d'environnement
export GOOGLE_APPLICATION_CREDENTIALS="path/to/your-key.json"
export BQ_PROJECT="analytics-380616"
export BQ_DATASET="search_console"
export BQ_TABLE="searchdata_daily"
export SLACK_WEBHOOK_URL="https://hooks.slack.com/..."
export SITEMAP_URL="https://example.com/sitemap.xml"

# Lancer l'audit
python weekly_audit.py
```

## 📊 Résultats

Le workflow génère plusieurs fichiers CSV :
- `seo_report.csv` - Analyse SEO détaillée par URL
- `actions_prioritized.csv` - Plan d'actions priorisé
- `seo_report_links_internal.csv` - Liens internes détectés

Ces fichiers sont disponibles en tant qu'artifacts dans GitHub Actions (conservés 30 jours).

## 🔄 Migration depuis GitLab CI

Si vous migrez depuis GitLab CI :

1. Les variables GitLab CI sont converties en secrets GitHub :
   - `BQ_PROJECT` → Secret `BQ_PROJECT`
   - `BQ_DATASET` → Secret `BQ_DATASET`
   - `BQ_TABLE` → Secret `BQ_TABLE`
   - `GCP_SA_JSON` (fichier) → Secret `GCP_SA_KEY` (contenu JSON)

2. Le workflow GitHub Actions configure automatiquement `GOOGLE_APPLICATION_CREDENTIALS` à partir du secret `GCP_SA_KEY`

3. Les schedules GitLab sont remplacés par des cron GitHub Actions (voir `.github/workflows/weekly-seo-audit.yml`)
