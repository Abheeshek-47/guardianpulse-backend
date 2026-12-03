# Putting the GuardianPulse backend online (free)

**Result:** the backend runs at an address like `https://guardianpulse-backend.onrender.com`, which works
from any phone on any network (Wi-Fi or mobile data). No laptop needs to stay on.

| Piece | Service | Why this one |
|---|---|---|
| Web server | **Render** free plan | You already used Render for the earlier webhook server. Free, HTTPS (secure web address) included, deploys straight from GitHub. |
| Database | **Neon** free PostgreSQL | Render deletes local files (so the SQLite database) on every redeploy and restart. Render's own free PostgreSQL is deleted 30 days after you create it. Neon's free plan does not expire. |
| Reply classifier | Keyword **rules** (no LLM, large language model) | Ollama needs about 4 GB of RAM (memory); Render's free plan has 512 MB. The rules were always the fallback, so every decision still works. Help words, taps and "no reply" never used the model anyway. |

Time needed: about 20 minutes.

---

## Step 1. Create the free database (Neon)

1. Go to https://neon.tech and sign up (GitHub or Google login, no card needed).
2. Create a project: name `guardianpulse`, PostgreSQL version 16 or 17, region **AWS Asia Pacific (Singapore)** (closest to India and to Render Singapore).
3. On the project dashboard click **Connect** and copy the connection string. It looks like
   `postgresql://neondb_owner:xxxx@ep-something.ap-southeast-1.aws.neon.tech/neondb?sslmode=require`
   Keep it secret: it contains the password.

The backend creates its tables by itself on first start. Nothing to run in Neon.

## Step 2. Put the code on GitHub

Render deploys from a GitHub repo. Either:

* **Team repo** (`ArnavPatel-07/guardianpulse`): replace the files in `backend/` with this folder's files, and put `render.yaml` at the **repo root** (keep `rootDir: backend` in it). Render must be connected to a GitHub account that can see that repo (Arnav's, or yours if he added you as a collaborator).
* **Your own repo**: put this folder's files at the repo root and **delete the `rootDir: backend` line** in `render.yaml`.

Never commit `.env` or a Firebase JSON file (`.gitignore` already blocks them).

## Step 3. Create the service on Render

1. https://dashboard.render.com > **New** > **Blueprint** > pick the repo. Render finds `render.yaml`.
2. It asks for the secret values:
   * `DATABASE_URL`: the Neon string from Step 1 (paste as is).
   * `FCM_SERVICE_ACCOUNT_JSON`: leave empty for now (alerts are then printed in the Render log, "dry-run"). See Step 6.
   * `TELEGRAM_BOT_TOKEN`, `TELEGRAM_BOT_USERNAME`: leave empty for now. See Step 6.
3. Click **Apply**. The first build takes 2 to 4 minutes.

(No Blueprint? **New** > **Web Service** works too: Runtime Python 3, Root Directory `backend`,
Build Command `pip install -r requirements.txt`, Start Command
`uvicorn app.main:app --host 0.0.0.0 --port $PORT --proxy-headers --forwarded-allow-ips="*"`,
Instance type Free, Health Check Path `/health`, then add the environment variables listed in `render.yaml`.)

## Step 4. Check it works

* Open `https://<your-service>.onrender.com/health`. You want
  `"status":"ok"` and `"database":{"kind":"postgresql","status":"ok"}`.
  `"kind":"sqlite"` means `DATABASE_URL` is missing; `"status":"error"` means the string is wrong.
* Open `https://<your-service>.onrender.com/docs` to try every endpoint in the browser.
* Full story from your laptop: `python scripts/demo.py --base https://<your-service>.onrender.com`
  (creates test users Asha and Ravi in the online database; harmless).

## Step 5. Point the app at it

In the app (first screen, or Settings > Server address) enter `https://<your-service>.onrender.com`
(no port, no trailing slash). Make sure Demo mode is **off**. Optionally change the default in
`app/lib/app/config.dart` so new installs use it.

## Step 6. Turn on real alerts (optional, free)

**FCM push** (Firebase Cloud Messaging), Firebase project `gaurdian-b0a77`:
1. Firebase console > Project settings > Service accounts > **Generate new private key** (or reuse the JSON the earlier webhook server used).
2. Render > your service > Environment > `FCM_SERVICE_ACCOUNT_JSON` = the whole file content. Save (Render redeploys).
3. `/health` should then show `"fcm":"configured"`.
4. The caregiver phone needs `google-services.json` from the same Firebase project in `app/android/app/`, so it gets a push token.

**Telegram**: in Telegram message @BotFather, `/newbot`, then set `TELEGRAM_BOT_TOKEN` and `TELEGRAM_BOT_USERNAME` (without @) on Render.

## Step 7. Stop the server from falling asleep (recommended)

Render's free plan puts the server to sleep after **15 minutes with no requests**. The next request then
waits **about 30 to 60 seconds** while it wakes up. If a fall happens then, the app may give up waiting
and use its own offline rules and SMS, so the caregiver might not get the push.

Fix, free: https://cron-job.org (or UptimeRobot) > new job > URL `https://<your-service>.onrender.com/ping`
> every 10 minutes. `/ping` does not touch the database, so Neon can still sleep and save its free hours.
One always-on service fits inside Render's 750 free hours per month.

(While the wearer's app is open it posts its status about once a minute, which also keeps the server awake.)

---

## Limits to mention in the report

* No LLM online: replies are classified by keyword rules (English + Hindi/Hinglish). To show the model in the demo, run the backend on the laptop with Ollama and a tunnel (Cloudflare Tunnel), as in the README.
* Free plans: Render 512 MB RAM, sleeps when idle (see Step 7). Neon 0.5 GB storage, plenty for this project. Limits can change; check their pricing pages.
* Tested here: all 53 automated tests pass on SQLite **and** on PostgreSQL 16, and the full demo flow ran against PostgreSQL using the exact Render start command.
* **Not tested:** the actual Render and Neon accounts (I cannot sign in to them), real FCM and Telegram sending, and the app talking to the online server over mobile data.
