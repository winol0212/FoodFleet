# FoodFleet — Food Delivery Platform

A full-stack food delivery web application with customer ordering, restaurant
owner management, and an admin overview — built with **Flask, SQLAlchemy and
SQLite**, with a responsive Jinja + CSS frontend and Chart.js dashboards.

The demo database seeds itself on first run: 6 Mangaluru-themed restaurants
with full menus, demo accounts for every role, and a week of sample orders so
the dashboards and charts look alive immediately.

[![FoodFleet home page](FoodFleet/docs/screenshot.jpg)](https://foodfleet-0ere.onrender.com)

**▶ Live demo:** [https://foodfleet-0ere.onrender.com](https://foodfleet-0ere.onrender.com) *(free tier — the first load may take ~30–60 seconds to wake up)*

## Features

### Customer
- Browse restaurants with search, cuisine filter, and sorting (rating,
  delivery time, cost for two)
- Restaurant menus grouped by category, veg/non-veg indicators, bestseller
  badges, and a veg-only toggle
- Session cart with quantity controls and a single-restaurant rule
- Checkout with address, payment method (COD / UPI / Card demo), delivery fee,
  5% GST, and coupon codes:
  - `WELCOME50` — Rs.50 off on orders above Rs.299
  - `FREEDEL` — free delivery (delivery is also free above Rs.499)
- My Orders with a live status timeline
  (Placed → Preparing → On the way → Delivered), cancel while Placed,
  reorder, and rate/review delivered orders

### Restaurant owner
- Dashboard with KPI cards (today's orders, revenue, average order value,
  pending orders)
- Chart.js charts: revenue over the last 7 days, orders by status
- Menu management: add, edit, delete, and toggle item availability
- Incoming orders with one-click status advancement that customers see live

### Admin
- Platform overview: users, restaurants, total orders, gross revenue
- Enable/disable restaurants, view recent orders across the platform

### Engineering
- Session authentication with hashed passwords (Werkzeug) and role-based
  access control (customer / owner / admin)
- Relational schema: users, restaurants, menu items, orders, order items,
  reviews (SQLAlchemy ORM)
- Idempotent seeding — safe to restart; works with both
  `gunicorn wsgi:app` and `gunicorn app:app`
- No build step and no image assets: gradient restaurant cards rendered in CSS

## Tech stack

| Layer | Technology |
|---|---|
| Backend | Python, Flask |
| Database | SQLite via Flask-SQLAlchemy (swap `DATABASE_URL` for PostgreSQL/MySQL) |
| Frontend | Jinja templates, vanilla CSS/JS, Chart.js (CDN) |
| Server | Gunicorn |
| Hosting | Render-ready (free tier) |

## Demo logins

| Role | Email | Password |
|---|---|---|
| Customer | customer@example.com | customer123 |
| Restaurant owner | owner@example.com | owner123 |
| Admin | admin@example.com | admin123 |

The demo owner manages Coastal Curry House and Udupi Sagar Veg.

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
- Optional environment variable: `SECRET_KEY`

Note: on free hosting the SQLite file resets when the instance restarts, so
demo data re-seeds fresh — ideal for a portfolio demo.

## Project structure

```
FoodFleet/
├── app.py                  # models, routes, seeding (single-file backend)
├── wsgi.py                 # production entry point
├── requirements.txt
├── templates/
│   ├── base.html           # layout, sticky header, cart badge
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
    ├── style.css           # orange/red food-app theme, responsive
    └── app.js              # flash message auto-dismiss
```

## Author

**Winol Fernandes** — MCA student, Mangaluru

- Portfolio: https://winol0212.github.io/
- GitHub: https://github.com/winol0212
- LinkedIn: https://www.linkedin.com/in/winol-fernandes-803591349
