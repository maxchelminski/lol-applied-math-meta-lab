# GCP Deployment Guide (Low-Cost / Google AI Pro Credits)

This setup stays around **$0–$2/month** (well within your $10/mo Google AI Pro Google Cloud credit):
- **Cloud Storage**: Daily-partitioned Parquet archive (~$0.02/GB/month).
- **BigQuery**: Date-partitioned, champion-clustered scored tables (**10 GB storage + 1 TB queries/month free**).
- **Cloud Run**: Scale-to-zero API & frontend containers (**free tier covers 2M requests/month**).
- **Cloud Run Jobs + Cloud Scheduler**: Runs the multi-region scraper and batch model trainer on a schedule with zero idle VM cost.

## 1. Enable APIs
```bash
export PROJECT_ID="your-gcp-project-id"
export REGION="us-central1"
gcloud config set project $PROJECT_ID

gcloud services enable \
  run.googleapis.com \
  artifactregistry.googleapis.com \
  bigquery.googleapis.com \
  storage.googleapis.com \
  cloudscheduler.googleapis.com \
  secretmanager.googleapis.com
```

## 2. Create Bucket, Secrets, and BigQuery Schema
```bash
gsutil mb -l $REGION gs://${PROJECT_ID}-league-meta-lab
bq query --use_legacy_sql=false < deploy/bigquery_schema.sql

echo -n "YOUR_RIOT_API_KEY" | gcloud secrets create riot-api-key --data-file=-
echo -n "YOUR_DASHBOARD_PASSPHRASE" | gcloud secrets create lml-auth-password --data-file=-
echo -n "$(openssl rand -hex 32)" | gcloud secrets create lml-auth-secret --data-file=-
```

## 3. Build & Push Images
```bash
gcloud artifacts repositories create league-meta-lab \
  --repository-format=docker --location=$REGION

gcloud builds submit --tag ${REGION}-docker.pkg.dev/${PROJECT_ID}/league-meta-lab/backend:latest \
  -f deploy/Dockerfile.backend .
```

## 4. Deploy Backend & Frontend to Cloud Run (Scale-to-Zero)
```bash
gcloud run deploy league-meta-lab-api \
  --image ${REGION}-docker.pkg.dev/${PROJECT_ID}/league-meta-lab/backend:latest \
  --region $REGION \
  --allow-unauthenticated \
  --min-instances 0 --max-instances 2 \
  --set-env-vars STORAGE_BACKEND=bigquery,GCP_PROJECT_ID=$PROJECT_ID,BQ_DATASET=league_meta_lab,COOKIE_SECURE=true \
  --set-secrets AUTH_PASSWORD=lml-auth-password:latest,AUTH_SECRET=lml-auth-secret:latest
```
*(The API itself enforces the private passphrase cookie gate on all `/api/v1/*` routes so it stays compliant with Riot Personal API Key policy.)*

## 5. Schedule Daily Scraper & Trainer
```bash
gcloud run jobs replace deploy/cloudrun-job-scraper.yaml --region $REGION
gcloud run jobs replace deploy/cloudrun-job-trainer.yaml --region $REGION
```
Then create two Cloud Scheduler jobs triggering the Cloud Run Jobs API every 6–24 hours.
