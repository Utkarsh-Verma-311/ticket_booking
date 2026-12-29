# Getting a link other people can open

`http://127.0.0.1:8000` only works on your own Mac. Two ways to share the site.

## Option A: temporary link from your Mac (5 minutes, good for a live demo)

A tunnel gives your local server a public `https://` address. Everything (website, API, database) keeps running
on your Mac, so **the link only works while your laptop is on, awake and running `bash run.sh`**.

1. Before sharing anything, set a private admin key: edit `.env` and change `ADMIN_KEY` (the admin page is
   reachable by anyone who has the link).
2. Terminal window 1: `bash run.sh`
3. Terminal window 2:
   ```
   brew install cloudflared
   cloudflared tunnel --url http://127.0.0.1:8000
   ```
4. It prints an address like `https://something-random.trycloudflare.com`. Send that to your friend or examiner.

(`ngrok http 8000` works the same way but needs a free ngrok account.) I could not test the tunnel tools from my
environment; they are standard, but if one misbehaves, the other is a fine substitute.

## Option B: permanent link (free tiers, about 30 minutes)

You need **two** things hosted: the web app and a **real MySQL** database.

> **Important:** this project uses triggers and stored procedures. Databases that are only "MySQL-compatible"
> (TiDB, PlanetScale/Vitess and similar) do not support them, so the project would break. Use a real MySQL service.

| Part | Suggestion | What to know (checked October 2026) |
|---|---|---|
| Database | **Aiven for MySQL, free plan** | 1 GB storage, 1 GB RAM, 76 connections. Aiven may power the service off if it sits idle (it notifies you first, and you can switch it back on). No uptime guarantee. [Aiven free plan](https://aiven.io/docs/products/mysql/concepts/mysql-free-tier) |
| Web app | **Render, free web service** | Render has no MySQL, so the database must be elsewhere. A free service sleeps after 15 minutes without traffic and takes about a minute to wake. 750 free hours a month. [Render free tier](https://render.com/docs/free) |

Free-tier terms change, so confirm them on those pages before you rely on them. **I could not test the hosted route
from here**, so treat the steps below as a checklist, not a guarantee.

### Steps

1. **Put the code on GitHub** (the `.gitignore` already keeps `.env` and `venv/` out):
   ```
   git init && git add . && git commit -m "Ticket booking project"
   ```
   Create an empty repo on github.com, then follow the two `git remote add ...` / `git push` lines it shows.
2. **Create the database on Aiven**: new service, MySQL, free plan. From its overview page copy the **host, port,
   user, password and database name** (the default database is usually called `defaultdb`) and download the
   **CA certificate**.
3. **Create the tables from your Mac.** Put the Aiven values in your local `.env`:
   ```
   DB_HOST=...    DB_PORT=...    DB_USER=...    DB_PASSWORD=...    DB_NAME=defaultdb
   DB_SSL=true
   DB_SSL_CA=/full/path/to/ca.pem
   ```
   then run:
   ```
   source venv/bin/activate
   python scripts/init_db.py --skip-create-db
   ```
   Add `--no-seed` if you don't want the demo data. Keep a copy of your normal `.env` values, since this overwrites
   what `run.sh` uses locally.
   * If you see *"You do not have the SUPER privilege and binary logging is enabled"* while creating triggers or
     procedures, your host needs the setting `log_bin_trust_function_creators` switched on (Aiven lists it under the
     service's advanced configuration).
4. **Create the web service on Render**: New, Blueprint (or Web Service), choose your GitHub repo. `render.yaml` already
   contains the build and start commands. Add the environment variables:
   `DB_HOST`, `DB_PORT`, `DB_USER`, `DB_PASSWORD`, `DB_NAME`, `ADMIN_KEY`, and `DB_SSL_CA_PEM` (open the CA certificate
   in a text editor and paste its whole text).
5. When the deploy finishes, open `https://<your-service>.onrender.com/api/health`. You should see `"status":"ok"`.
   Then open the site root.

Before a demo, open the link a minute early so the free service has woken up, and check the Aiven service is powered on.

## Which should I pick?

For a viva or a live demo with the examiner in the room: **Option A** is quicker and the database is entirely under
your control. For a link that must work while your laptop is off: **Option B**.
