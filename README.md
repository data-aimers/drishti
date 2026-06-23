---
title: DRISHTI
emoji: 🚦
colorFrom: purple
colorTo: indigo
sdk: docker
app_port: 8501
pinned: false
short_description: Digital Real-time Intelligence for Smart Hotspot & Traffic Insights
---

# दृष्टि — DRISHTI — Digital Real-time Intelligence for Smart Hotspot & Traffic Insights (Bengaluru)

AI-driven parking-violation intelligence that **detects illegal-parking
hotspots and quantifies their impact on traffic flow**, then **forecasts where
hotspots will flare up next** — turning reactive, patrol-based enforcement into
data-driven, targeted deployment.

Built for *Flipkart Gridlock Hackathon 2.0 — Theme 1*.

- **Detect** chronic hotspots over a city-wide H3 hex grid.
- **Quantify** flow impact with a transparent **Congestion Impact Index (CII)**.
- **Forecast** next-day intensity per zone with LightGBM.
- **Act** — a ranked, downloadable enforcement-priority list + interactive map.

> Results on the provided data: **298,445** parking violations → **2,534**
> impact zones; forecast MAE **0.71**, ~**34% better** than a same-weekday
> baseline.

---

## Architecture in one line
The heavy offline pipeline (`src/`) crunches the 110 MB CSV and writes a few
small artifacts (`data/processed/*`). The Streamlit app (`app.py`) reads only
those, so it loads in seconds and runs inside free-tier memory.

```
parking-impact/
├── app.py                  # Streamlit dashboard (serving layer)
├── requirements.txt
├── .streamlit/config.toml  # dark theme
├── data/
│   ├── raw/violations.csv  # the provided CSV (gitignored)
│   └── processed/          # hotspots.parquet · forecast.parquet · meta.json
├── src/                    # offline pipeline
│   ├── config.py           # ALL tunable knobs (weights, H3 res, lags ...)
│   ├── data_prep.py        # load · parse · tz-fix · filter to parking
│   ├── features.py         # H3 indexing
│   ├── hotspots.py         # per-cell stats
│   ├── impact_index.py     # the CII
│   ├── model.py            # LightGBM next-day forecast
│   └── build_artifacts.py  # runs the whole pipeline
├── models/lgbm_intensity.txt
└── docs/methodology.md     # CII rationale (cite this in the deck)
```

---

## Step-by-step: run it locally

**1. Python 3.10–3.12 and a virtual env**
```bash
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
```

**2. Install dependencies**
```bash
pip install -r requirements.txt
```

**3. Put the dataset in place**
Copy the provided CSV to `data/raw/violations.csv`.

**4. Build the artifacts (offline, run once)**
```bash
python -m src.build_artifacts
```
This writes `data/processed/hotspots.parquet`, `forecast.parquet`, `meta.json`
and `models/lgbm_intensity.txt`. Takes ~1–2 minutes.

**5. Launch the dashboard**
```bash
streamlit run app.py
```
Opens at `http://localhost:8501`.

---

## Deploy to a public URL (free)

The repo is deploy-ready for **either** platform. Commit the small
`data/processed/*` artifacts (they're tiny); the raw CSV stays gitignored.

### Option A — Hugging Face Spaces (recommended, 16 GB free RAM)
1. Create a Space → SDK = **Streamlit**.
2. Push this repo to the Space (entry file must be `app.py` at root — it is).
3. Commit `data/processed/*` so the app has data. Done — you get a public URL.

### Option B — Streamlit Community Cloud (simplest)
1. Push to GitHub (public).
2. share.streamlit.io → New app → pick the repo, main file `app.py`.
3. Set a custom subdomain. Every `git push` auto-redeploys.

---

## Tuning (for your 2 optimization days)
Everything is in `src/config.py`:
- `PARKING_SEVERITY` — re-weight violation types.
- `CII_WEIGHTS`, `CII_JUNCTION_ALPHA` — re-balance the index.
- `H3_RES` — 8 (coarser) ↔ 10 (finer) zones.
- `LAGS`, `ROLL_WINDOWS`, `MIN_CELL_VIOLATIONS`, `VALID_DAYS` — the model.
Re-run `python -m src.build_artifacts` after any change.

---

## Multi-language, theme, history & login

**Languages (English / ಕನ್ನಡ / हिन्दी)** — sidebar selector translates the UI and
powers **voice + text search in Kannada and Hindi**. Native-script place names
are resolved to the data's English localities via transliteration + fuzzy match
(e.g. ಶಿವಾಜಿನಗರ → Shivaji Nagar). Voice input uses the matching locale
(`kn-IN` / `hi-IN`). *Spoken read-back* uses the selected locale but depends on
the OS/browser having that voice installed — it may fall back to English; demo
in Chrome.

**Theme** — Streamlit already ships a reliable light/dark toggle in
⋮ → Settings → Theme. The sidebar toggle additionally flips the map basemap
(reliable) and nudges the chrome via CSS (partial — native per-user runtime
theming isn't supported yet, so the Settings menu is the robust path).

**Session history** — the sidebar logs your searches this session (downloadable,
clearable). Cross-session, per-user history needs the login add-on **plus** a
database — free-tier disks are wiped on restart, so a server-side history file
will not survive. For real persistence, write to a free Postgres (Neon/Supabase)
via `st.secrets`.

**Login add-on (optional, off by default)** — `src/auth.py` +
`auth_config.yaml` give bcrypt-hashed, role-based login (admin / officer) via
`streamlit-authenticator`. Enable by adding to the top of `app.py`:
```python
from src.auth import require_login
name, username, roles = require_login()
```
Run `python hash.py` to hash passwords and replace the plain-text values in
`auth_config.yaml` (which is gitignored — never commit real credentials). The
login `login()` signature varies by library version, so pin it and test locally.


| Form field | What to submit |
|---|---|
| Title | ParkSight — Parking-Induced Congestion Intelligence |
| Description | Problem, CII method, forecast, impact (see deck) |
| Theme | Poor Visibility on Parking-Induced Congestion |
| Snapshots | Screenshots of the map / priorities / forecast tabs |
| Video URL | 3-min screen-recorded demo (Loom / unlisted YouTube) |
| Presentation | Your pitch deck (PDF) |
| Demo Link | The public Spaces / Streamlit URL |
| Repository URL | Your GitHub repo |
| Source Code | A zip of this repo |
| Instructions to Run | The "run it locally" section above |
