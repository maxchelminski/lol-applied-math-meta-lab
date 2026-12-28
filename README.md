# League Meta Lab

A minimal, research-grade League of Legends analytics platform combining:
- **Arbitrary calendar date ranges (>30 days)** across all ranks (`IRON`–`CHALLENGER`) and multiple regions (`NA`, `EUW`, `KR`).
- **Win Probability Added (WPA)** for items & runes (Jalovaara 2024 / coachless.gg methodology) with **Contextual WPA** (`All`, `Ahead`, `Behind`, `Vs Tank`, `Vs AP`, `Vs Healing`) in a streamlined Lolalytics-style slot table (**no** top "highest win" / "most common build" banners, **no** time row, statistically filtered).
- **Causal / Game-State-Controlled Scaling Curves** (MachineLoLing 2026 style).
- **Regularized Counter & Synergy Interaction Models** (Empirical Bayes shrinkage) + **Blindability**.
- **Spectral Draft Topology** (k-NN synergy Laplacian, Fiedler axis, K-Means archetype clusters, Eigenvector Centrality, Draft Fit Recommender — upgraded from `league-spectral-topology`).
- **Skill Curve / Mastery Delta** (games-played win-rate progression).
- **Private passphrase auth gate** for Riot Personal API Key compliance.

## Quickstart (Local Dev with Demo Data)

### 1. Backend
```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env

# Seed 90-day multi-region demo dataset & run batch WPA/scaling training
python -m app.ingestion.seed_demo
python -m app.analytics.pipeline --train

# Start API on http://localhost:8000
uvicorn app.main:app --reload --port 8000
```
Default local passphrase in `.env.example` / config: `leaguedata` (change `AUTH_PASSWORD` in `.env`).

### 2. Frontend
```powershell
cd frontend
npm install
npm run dev
```
Open http://localhost:3000 and sign in with your passphrase.

### 3. Using Real Riot API Data
Once your Riot Personal API Key is approved, set `RIOT_API_KEY` in `backend/.env` and run:
```powershell
python -m app.ingestion.scraper --regions na1,euw1,kr --seeds-per-region 300 --days 14
```

### 4. Cloud Deployment (GCP)
See [`deploy/GCP_SETUP.md`](deploy/GCP_SETUP.md) for deploying with Cloud Run + BigQuery + GCS Parquet inside the $10/mo Google AI Pro GCP credit.
