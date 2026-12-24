# FoodFleet — Food Delivery Platform

A full-stack food delivery web application with customer ordering, restaurant
owner management, and an admin overview — built with **Flask, SQLAlchemy and
SQLite**, with a responsive Jinja + CSS frontend and Chart.js dashboards.

The demo database seeds itself richly on every boot: **12 Mangaluru-themed
restaurants** with 92 dishes, **15 customers, 6 restaurant owners and an
admin**, and **172 seeded orders over the last 4 weeks** (delivered,
cancelled, placed, preparing and on-the-way, with customizations, coupon
usage, 100+ reviews/ratings, favourites and saved addresses), so the home
page, recommendations, dashboards and charts look alive immediately.
Seeding is keyed and idempotent (users by email, restaurants/dishes by
name, orders by a stable `seed_key`), so rebooting or restoring a Neon
snapshot never duplicates data; seeded order timestamps roll forward
relative to boot in IST so "today" and the last-14/30-day analytics are
always full, while real customer orders are never touched.

[![FoodFleet home page](FoodFleet/docs/screenshot.jpg)](https://foodfleet-0ere.onrender.com)

**▶ Live demo:** [https://foodfleet-0ere.onrender.com](https://foodfleet-0ere.onrender.com) *(free tier — the first load may take ~30–60 seconds to wake up)*

## Features

### Customer
- Browse restaurants with search, cuisine filter, and sorting (rating,
  delivery time, cost for two)
- Restaurant menus grouped by category, veg/non-veg indicators, bestseller
  badges, and a veg-only toggle
- A photo for every dish, plus a Customize option per dish: extras/add-ons
  with prices (extra cheese, add egg, extra paneer, ...) and spice level.
  Customized prices flow through cart, checkout and the stored order;
  the same dish with different options is a separate cart line
- Favourite restaurants and dishes (heart buttons, saved per user) with a
  Favourites page, and a "Recommended for you" home section based on past
  orders (popular dishes for guests/new customers)
- Profile page with saved addresses (Home/Work/Other, default address)
  that can be picked at checkout, or type a new address as before
- Session cart with quantity controls and a single-restaurant rule
- Checkout with address, payment method (COD / UPI / Card demo), delivery fee,
  5% GST, and coupon codes:
  - `WELCOME50` — Rs.50 off on orders above Rs.299
  - `FREEDEL` — free delivery (delivery is also free above Rs.499)
- My Orders with a live status timeline
  (Placed → Preparing → On the way → Delivered), cancel while Placed,
  reorder, and rate/review delivered orders
- Live order tracking page per order: map-style route with a moving
  delivery-partner marker, ETA countdown, partner details, and status
  polling so owner updates appear without refreshing

### Restaurant owner
- Dashboard with KPI cards (today's orders, revenue, average order value,
  pending orders, last-30-day orders/revenue, average rating)
- Chart.js charts: revenue over the last 14 days and last 30 days, orders
  by status, peak order hours (IST), plus a top-selling dishes list
- Downloadable CSV sales report (only the owner's restaurants' orders)
- Menu management: add, edit, delete, and toggle item availability
- Incoming orders with one-click status advancement that customers see live

### Admin
- Platform overview: users (customers/owners), restaurants and dishes,
  total and last-30-day orders/revenue, average order value, delivered /
  pending / cancelled counts, reviews, favourites and coupon usage
- Revenue (last 14 days) and orders-by-status charts, top restaurants by
  revenue, enable/disable restaurants, recent orders across the platform

### Engineering
- Dark mode toggle (persisted, respects the system theme initially) and
  PWA support: web manifest, SVG icon and a service worker with an
  offline fallback page, so the app is installable
- Session authentication with hashed passwords (Werkzeug) and role-based
  access control (customer / owner / admin)
- Older demo databases upgrade themselves on startup: new tables are
  created and new columns (dish photos, order customization) are added
  with idempotent ALTER TABLE + backfill
- Relational schema: users, restaurants, menu items, orders, order items,
  reviews (SQLAlchemy ORM)
- Keyed idempotent rich seeding — safe to restart and to restore from a
  Neon snapshot (an older 6-restaurant database upgrades in place to the
  full 12-restaurant / 172-order demo); works with both
  `gunicorn wsgi:app` and `gunicorn app:app`
- All timestamps are stored and displayed in Asia/Kolkata (IST), including
  order times, peak-hour analytics and the owner CSV report (`date_ist`)
- No build step; restaurant and dish photos are URL-based (Unsplash),
  so the repository stays text-only

## Tech stack

| Layer | Technology |
|---|---|
| Backend | Python, Flask |
| Database | SQLite via Flask-SQLAlchemy (primary); optional Neon Postgres snapshot backup via `NEON_DATABASE_URL` |
| Frontend | Jinja templates, vanilla CSS/JS, Chart.js (CDN) |
| Server | Gunicorn |
| Hosting | Render-ready (free tier) |

## Demo logins

| Role | Email | Password |
|---|---|---|
| Customer | customer@example.com | customer123 |
| Restaurant owner | owner@example.com | owner123 |
| Admin | admin@example.com | admin123 |

The demo owner manages Coastal Curry House, Udupi Sagar Veg and Kudla
Kitchen. The demo customer has 30 seeded orders, favourites, saved
Home/Work addresses and personalised recommendations.

More seeded demo accounts (same demo-pattern passwords — every customer
uses `customer123`, every owner uses `owner123`):

| Role | Name | Email |
|---|---|---|
| Customer | Ananya Rao | ananya@example.com |
| Customer | Rahul Patil | rahul@example.com |
| Customer | Sneha Kulkarni | sneha@example.com |
| Customer | Arjun Mehta | arjun@example.com |
| Customer | Kavya Hegde | kavya@example.com |
| Customer | Vikram Rao | vikram@example.com |
| Customer | Ishita Sharma | ishita@example.com |
| Customer | Manoj Kumar | manoj@example.com |
| Customer | Pooja Bhat | pooja@example.com |
| Customer | Aditya Verma | aditya@example.com |
| Customer | Nisha Fernandes | nisha@example.com |
| Customer | Karthik Iyer | karthik@example.com |
| Customer | Sana Khan | sana@example.com |
| Customer | Deepak Poojary | deepak@example.com |
| Owner | Priya Shetty | priya@example.com |
| Owner | Rohan Dsouza | rohan@example.com |
| Owner | Meera Pai | meera@example.com |
| Owner | Kiran Acharya | kiran@example.com |
| Owner | Divya Nair | divya@example.com |

## Run locally

```bash
git clone https://github.com/winol0212/FoodFleet.git
cd FoodFleet
pip install -r requirements.txt
python app.py
```

Open http://localhost:5000 — the database (`foodfleet.db`) is created and
seeded automatically. Delete that file to reset the demo data.

## Deploy (Render)

- Build command: `pip install -r requirements.txt`
- Start command: `gunicorn wsgi:app`
- Optional environment variables: `SECRET_KEY`, `NEON_DATABASE_URL`
  (see below)

Note: on free hosting the SQLite file resets when the instance restarts, so
demo data re-seeds fresh — ideal for a portfolio demo. Set
`NEON_DATABASE_URL` (below) if you want the data to survive restarts.

## Database: SQLite primary, Neon backup

SQLite is the primary database: the app reads and writes the local
`foodfleet.db` file exactly as before, and with no extra configuration
nothing changes.

If `NEON_DATABASE_URL` is set, the app also keeps **backup snapshots** of
that SQLite file in a Neon Postgres table (`foodfleet_sqlite_backups`:
timestamp, SHA-256 checksum, gzip-compressed snapshot as `bytea`, newest
10 kept, unchanged databases not re-uploaded):

- A snapshot is taken shortly after startup, in a background thread after
  writes (debounced/throttled, so requests never wait for Neon), and
  periodically retried if a backup failed. If Neon is down, the failure is
  only logged — the app keeps running on SQLite.
- On boot, if the local SQLite file is missing or empty (for example
  after a Render free-tier restart wiped the disk) and a snapshot exists
  in Neon, the newest snapshot is restored before seeding, so accounts,
  orders and menu edits survive restarts. If local data already exists,
  it is never overwritten.
- Manual backup: log in as admin and `POST /admin/backup`
  (`GET /admin/backup/status` shows the last result), or run
  `python -m neon_backup backup` (also `status`, and `restore --force`).

### Enable it on Render

1. Create a free project at [neon.tech](https://neon.tech) and copy its
   Postgres connection string (it looks like
   `postgresql://user:password@host/dbname?sslmode=require`). Treat it
   like a password — never commit it to GitHub.
2. In Render, open the **FoodFleet** service → **Environment** →
   **Add Environment Variable**: key `NEON_DATABASE_URL`, value = the
   Neon connection string. Save (Render redeploys/restarts the service).
3. After the restart, the first snapshot is stored automatically; later
   writes are backed up in the background. (`BACKUP_DATABASE_URL` is
   accepted as an alias.)

### Limitations

- This is snapshot backup, not live replication: writes made after the
  last successful snapshot (debounce window is ~15 seconds, minimum
  interval ~60 seconds by default; tune with
  `NEON_BACKUP_DEBOUNCE_SECONDS` / `NEON_BACKUP_MIN_INTERVAL_SECONDS` /
  `NEON_BACKUP_INTERVAL_SECONDS` / `NEON_BACKUP_RETENTION`) can be lost
  if the instance dies before the next snapshot.
- Restore happens only into a missing/empty local database; it never
  merges with or overwrites existing local data.
- Designed for a single app instance/worker (the Render free-tier
  default). Multiple workers would each snapshot the same file —
  harmless but wasteful — and could race a restore on a cold start.
- A snapshot contains the whole demo database, including password
  hashes, so keep the Neon project private and its connection string
  secret. Snapshot size counts against Neon's storage quota (the demo
  database compresses to well under 1 MB).

## Project structure

```
FoodFleet/
├── app.py                  # models, routes, seeding (single-file backend)
├── neon_backup.py          # SQLite -> Neon snapshot backup/restore + CLI
├── wsgi.py                 # production entry point
├── requirements.txt
├── templates/
│   ├── base.html           # layout, sticky header, cart badge, dark mode
│   ├── track.html          # live order tracking map + ETA
│   ├── favourites.html     # favourite restaurants and dishes
│   ├── profile.html        # profile + saved addresses
│   ├── offline.html        # PWA offline fallback
│   ├── home.html           # restaurant listing + search/filter/sort
│   ├── restaurant.html     # menu with veg toggle and reviews
│   ├── cart.html           # cart and bill details
│   ├── checkout.html       # address, payment, coupons
│   ├── orders.html         # customer orders + status timeline
│   ├── owner_dashboard.html# KPIs + Chart.js charts
│   ├── owner_orders.html   # incoming orders, advance status
│   ├── owner_menu.html     # menu management
│   ├── menu_form.html      # add/edit menu item
│   ├── admin.html          # platform overview
│   └── auth.html           # login / register
└── static/
    ├── style.css           # orange/red theme, dark mode, responsive
    ├── app.js              # flash messages, theme toggle, customize modal
    ├── manifest.webmanifest# PWA manifest (served at /manifest.webmanifest)
    ├── sw.js               # service worker (served at /sw.js)
    └── icon.svg            # app icon
```

## Author

**Winol Fernandes** — MCA student, Mangaluru

- Portfolio: https://winol0212.github.io/
- GitHub: https://github.com/winol0212
- LinkedIn: https://www.linkedin.com/in/winol-fernandes-803591349
