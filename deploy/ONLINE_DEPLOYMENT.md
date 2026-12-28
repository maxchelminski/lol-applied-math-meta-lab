# League Meta Lab — Online Deployment Guide (GCP Cloud Run)

Host **League Meta Lab** live online using **Cloud Run + BigQuery + GCS Parquet + Cloud Scheduler + Secret Manager**. Designed to run within the **$10/mo Google AI Pro GCP credit** (typical cost: **$0–$2/mo**):

- **Cloud Run (`min-instances=0`)**: Scale-to-zero API and Next.js frontend (2M requests/mo free tier).
- **BigQuery**: Date-partitioned, champion-clustered scored tables (10 GB storage + 1 TB queries/mo free tier).
- **Cloud Storage**: Daily-partitioned Parquet archive (~$0.02/GB/mo).
- **Cloud Run Jobs + Cloud Scheduler**: Periodic multi-region scraping and model training with zero idle VM cost.

> **Live vs. Demo Data Separation:** Local demo seeds live in `data/parquet/demo/`. The live scraper writes daily partitions to `data/parquet/region=<region>/date=<YYYY-MM-DD>/*.parquet`, and `load_scraped_parquet_into_duckdb()` strictly reads **only** `region=*/date=*/*.parquet` — it ignores `data/parquet/demo/` and refuses to wipe/overwrite DuckDB if 0 live `matches.parquet` files are found.

---

## 1. Prerequisites & Enable GCP APIs

Install the [Google Cloud CLI](https://cloud.google.com/sdk/docs/install), authenticate, link billing to your GCP project, and enable the required APIs:

```bash
export PROJECT_ID="your-gcp-project-id"
export REGION="us-central1"
export BUCKET_NAME="${PROJECT_ID}-league-meta-lab"

gcloud auth login
gcloud config set project "$PROJECT_ID"

gcloud services enable \
  run.googleapis.com \
  artifactregistry.googleapis.com \
  cloudbuild.googleapis.com \
  bigquery.googleapis.com \
  storage.googleapis.com \
  cloudscheduler.googleapis.com \
  secretmanager.googleapis.com
```

---

## 2. Create GCS Bucket, BigQuery Dataset/Tables & Secrets

```bash
# Cloud Storage bucket for daily Parquet partitions
gcloud storage buckets create "gs://${BUCKET_NAME}" --location="$REGION"

# BigQuery dataset & tables (idempotent schema)
bq --location="$REGION" mk -d league_meta_lab
bq query --use_legacy_sql=false < deploy/bigquery_schema.sql

# Secret Manager secrets (never commit or echo these values)
echo -n "YOUR_RIOT_API_KEY" | gcloud secrets create riot-api-key --data-file=-
echo -n "YOUR_DASHBOARD_PASSPHRASE" | gcloud secrets create lml-auth-password --data-file=-
echo -n "$(openssl rand -hex 32)" | gcloud secrets create lml-auth-secret --data-file=-
```

> To rotate a secret later (e.g., renewing a 24-hour Riot dev key), run:
> ```bash
> echo -n "NEW_KEY" | gcloud secrets versions add riot-api-key --data-file=-
> ```

---

## 3. Build & Push Docker Images

Create an Artifact Registry repository and build both images from the repo root:

```bash
gcloud artifacts repositories create league-meta-lab \
  --repository-format=docker \
  --location="$REGION"

export IMAGE_BASE="${REGION}-docker.pkg.dev/${PROJECT_ID}/league-meta-lab"

# Backend (FastAPI + DuckDB/BigQuery + Analytics)
gcloud builds submit \
  --tag "${IMAGE_BASE}/backend:latest" \
  --file deploy/Dockerfile.backend .

# Frontend (Next.js standalone)
gcloud builds submit \
  --tag "${IMAGE_BASE}/frontend:latest" \
  --file deploy/Dockerfile.frontend .
```

---

## 4. Deploy Backend & Frontend to Cloud Run (Scale-to-Zero)

Deploy the backend API first so you can pass its URL to the frontend as `BACKEND_INTERNAL_URL`:

```bash
gcloud run deploy league-meta-lab-api \
  --image "${IMAGE_BASE}/backend:latest" \
  --region "$REGION" \
  --allow-unauthenticated \
  --min-instances 0 \
  --max-instances 2 \
  --memory 1Gi \
  --set-env-vars "STORAGE_BACKEND=bigquery,GCP_PROJECT_ID=${PROJECT_ID},BQ_DATASET=league_meta_lab,GCS_BUCKET=${BUCKET_NAME},COOKIE_SECURE=true" \
  --set-secrets "AUTH_PASSWORD=lml-auth-password:latest,AUTH_SECRET=lml-auth-secret:latest"

export BACKEND_URL=$(gcloud run services describe league-meta-lab-api \
  --region "$REGION" --format="value(status.url)")

gcloud run deploy league-meta-lab-web \
  --image "${IMAGE_BASE}/frontend:latest" \
  --region "$REGION" \
  --allow-unauthenticated \
  --min-instances 0 \
  --max-instances 2 \
  --memory 512Mi \
  --set-env-vars "BACKEND_INTERNAL_URL=${BACKEND_URL}"
```

*Both services use `min-instances=0` (scale to zero when idle). All `/api/v1/*` routes remain protected by the private passphrase cookie gate (`AUTH_PASSWORD` / `AUTH_SECRET`) for Riot Personal API Key compliance.*

---

## 5. Schedule Background Scraper & Daily Trainer

Before replacing the jobs, update `YOUR_PROJECT_ID` and `YOUR_BUCKET_NAME` placeholders in `deploy/cloudrun-job-scraper.yaml` and `deploy/cloudrun-job-trainer.yaml`.

```bash
# Deploy / update Cloud Run Jobs
gcloud run jobs replace deploy/cloudrun-job-scraper.yaml --region "$REGION"
gcloud run jobs replace deploy/cloudrun-job-trainer.yaml --region "$REGION"

# Grant the default Compute/App Engine service account permission to invoke jobs
export PROJECT_NUMBER=$(gcloud projects describe "$PROJECT_ID" --format="value(projectNumber)")
export SCHED_SA="${PROJECT_NUMBER}-compute@developer.gserviceaccount.com"

gcloud projects add-iam-policy-binding "$PROJECT_ID" \
  --member="serviceAccount:${SCHED_SA}" \
  --role="roles/run.invoker"

# Schedule scraper every 6 hours (UTC)
gcloud scheduler jobs create http lml-scraper-6h \
  --location="$REGION" \
  --schedule="0 */6 * * *" \
  --time-zone="UTC" \
  --uri="https://${REGION}-run.googleapis.com/apis/run.googleapis.com/v1/namespaces/${PROJECT_ID}/jobs/league-meta-lab-scraper:run" \
  --http-method=POST \
  --oauth-service-account-email="$SCHED_SA"

# Schedule trainer once daily at 03:00 UTC
gcloud scheduler jobs create http lml-trainer-daily \
  --location="$REGION" \
  --schedule="0 3 * * *" \
  --time-zone="UTC" \
  --uri="https://${REGION}-run.googleapis.com/apis/run.googleapis.com/v1/namespaces/${PROJECT_ID}/jobs/league-meta-lab-trainer:run" \
  --http-method=POST \
  --oauth-service-account-email="$SCHED_SA"
```

---

## 6. Optional Custom Domain Mapping (Managed HTTPS SSL)

Once your domain is verified in Google Search Console / Cloud Domains:

```bash
gcloud run domain-mappings create \
  --service league-meta-lab-web \
  --domain meta.yourdomain.com \
  --region "$REGION"
```

Add the DNS records (`A`/`AAAA` or `CNAME`) printed by the command. Google Cloud automatically provisions and renews the managed HTTPS TLS certificate.

---

## 7. Quick Local Live Ingestion (Immediate Start)

To start scraping real Riot matches into local Parquet partitions, replace `data/leaguedata.duckdb` with live matches only, and run WPA + scaling training right now:

```powershell
cd E:\~Projects\leaguedata\backend
.\.venv\Scripts\python.exe -m app.ingestion.scraper `
  --regions na1,euw1,kr `
  --seeds-per-region 300 `
  --days 14 `
  --load-duckdb `
  --train
```

**Estimated throughput:** ~**1,500 matches/hr per routing cluster** (Americas / Europe / Asia) = **~4,500 matches/hr across NA/EUW/KR** concurrently (bounded by Riot Personal/Dev rate limits of 100 req / 2 min per region).
