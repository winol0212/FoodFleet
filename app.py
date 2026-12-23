"""FoodFleet — Food Delivery Platform.

Full-stack demo application built with Flask + SQLAlchemy + SQLite.
Roles: customer, restaurant owner, admin. The demo database is seeded
automatically on first run (restaurants, menus, users, sample orders).

SQLite is the primary database. If NEON_DATABASE_URL is set, snapshots
of the SQLite file are backed up to Neon Postgres in the background and
restored on boot when the local file is missing/empty (see
neon_backup.py and the README). Without that variable, behaviour is
exactly as before.
"""
import csv
import io
import os
import random
from collections import Counter
from datetime import datetime, timedelta
from functools import wraps

from flask import (Flask, Response, abort, flash, jsonify, redirect,
                   render_template, request, send_from_directory, session,
                   url_for)
from flask_sqlalchemy import SQLAlchemy
from sqlalchemy import event as sa_event
from werkzeug.security import check_password_hash, generate_password_hash

import neon_backup

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

app = Flask(__name__)
app.config['SECRET_KEY'] = os.environ.get('SECRET_KEY', 'dev-only-change-me')
app.config['SQLALCHEMY_DATABASE_URI'] = os.environ.get(
    'DATABASE_URL', 'sqlite:///' + os.path.join(BASE_DIR, 'foodfleet.db'))
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False

db = SQLAlchemy(app)

# SQLite stays primary; Neon (when NEON_DATABASE_URL is set) only holds
# background snapshots of this file. Inert when the variable is unset.
SQLITE_DB_PATH = neon_backup.sqlite_path_from_uri(
    app.config['SQLALCHEMY_DATABASE_URI'], BASE_DIR)
backup_manager = neon_backup.BackupManager(SQLITE_DB_PATH,
                                           logger=app.logger)

ORDER_STATUSES = ['Placed', 'Preparing', 'On the way', 'Delivered']
COUPONS = {
    'WELCOME50': {'type': 'flat', 'amount': 50, 'min_subtotal': 299,
                  'label': 'Rs.50 off on orders above Rs.299'},
    'FREEDEL': {'type': 'free_delivery', 'amount': 0, 'min_subtotal': 0,
                'label': 'Free delivery'},
}
DELIVERY_FEE = 40
GST_RATE = 0.05


# ---------------------------------------------------------------- models
class User(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(80), nullable=False)
    email = db.Column(db.String(120), unique=True, nullable=False)
    password_hash = db.Column(db.String(255), nullable=False)
    role = db.Column(db.String(20), nullable=False, default='customer')
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    def set_password(self, password):
        self.password_hash = generate_password_hash(password)

    def check_password(self, password):
        return check_password_hash(self.password_hash, password)


class Restaurant(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), nullable=False)
    cuisine = db.Column(db.String(80), nullable=False)
    area = db.Column(db.String(80), nullable=False)
    rating = db.Column(db.Float, default=4.0)
    delivery_mins = db.Column(db.Integer, default=35)
    cost_for_two = db.Column(db.Integer, default=500)
    tagline = db.Column(db.String(160), default='')
    gradient = db.Column(db.String(20), default='g1')
    image_url = db.Column(db.String(500), default='')
    active = db.Column(db.Boolean, default=True)
    owner_id = db.Column(db.Integer, db.ForeignKey('user.id'))
    owner = db.relationship('User', backref='restaurants')
    items = db.relationship('MenuItem', backref='restaurant',
                            cascade='all, delete-orphan')

    @property
    def initials(self):
        return ''.join(w[0] for w in self.name.split()[:2]).upper()


class MenuItem(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    restaurant_id = db.Column(db.Integer, db.ForeignKey('restaurant.id'),
                              nullable=False)
    name = db.Column(db.String(100), nullable=False)
    description = db.Column(db.String(220), default='')
    price = db.Column(db.Integer, nullable=False)
    category = db.Column(db.String(60), default='Main Course')
    veg = db.Column(db.Boolean, default=True)
    popular = db.Column(db.Boolean, default=False)
    available = db.Column(db.Boolean, default=True)
    image_url = db.Column(db.String(500), default='')


class Order(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    restaurant_id = db.Column(db.Integer, db.ForeignKey('restaurant.id'),
                              nullable=False)
    status = db.Column(db.String(30), default='Placed')
    address = db.Column(db.String(260), default='')
    payment_method = db.Column(db.String(30), default='COD')
    coupon = db.Column(db.String(30), default='')
    subtotal = db.Column(db.Integer, default=0)
    delivery_fee = db.Column(db.Integer, default=0)
    gst = db.Column(db.Integer, default=0)
    discount = db.Column(db.Integer, default=0)
    total = db.Column(db.Integer, default=0)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    user = db.relationship('User', backref='orders')
    restaurant = db.relationship('Restaurant', backref='orders')
    items = db.relationship('OrderItem', backref='order',
                            cascade='all, delete-orphan')
    review = db.relationship('Review', backref='order', uselist=False)

    @property
    def status_index(self):
        return ORDER_STATUSES.index(self.status) if self.status in ORDER_STATUSES else -1


class OrderItem(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    order_id = db.Column(db.Integer, db.ForeignKey('order.id'), nullable=False)
    menu_item_id = db.Column(db.Integer, db.ForeignKey('menu_item.id'))
    name = db.Column(db.String(100), nullable=False)
    price = db.Column(db.Integer, nullable=False)
    qty = db.Column(db.Integer, default=1)
    customization = db.Column(db.String(300), default='')


class FavouriteRestaurant(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    restaurant_id = db.Column(db.Integer, db.ForeignKey('restaurant.id'),
                              nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    __table_args__ = (db.UniqueConstraint('user_id', 'restaurant_id'),)
    restaurant = db.relationship('Restaurant')


class FavouriteDish(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    menu_item_id = db.Column(db.Integer, db.ForeignKey('menu_item.id'),
                             nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    __table_args__ = (db.UniqueConstraint('user_id', 'menu_item_id'),)
    item = db.relationship('MenuItem')


class SavedAddress(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    label = db.Column(db.String(30), default='Home')
    address = db.Column(db.String(260), nullable=False)
    is_default = db.Column(db.Boolean, default=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)


class Review(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    order_id = db.Column(db.Integer, db.ForeignKey('order.id'), unique=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'))
    restaurant_id = db.Column(db.Integer, db.ForeignKey('restaurant.id'))
    rating = db.Column(db.Integer, default=5)
    comment = db.Column(db.String(300), default='')
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    user = db.relationship('User')


# ---------------------------------------------------------------- helpers
def current_user():
    uid = session.get('user_id')
    return db.session.get(User, uid) if uid else None


@app.context_processor
def inject_globals():
    user = current_user()
    fav_restaurants, fav_dishes = set(), set()
    if user:
        fav_restaurants = {f.restaurant_id for f in
                           FavouriteRestaurant.query.filter_by(
                               user_id=user.id).all()}
        fav_dishes = {f.menu_item_id for f in
                      FavouriteDish.query.filter_by(user_id=user.id).all()}
    return {'user': user, 'cart_count': cart_count(),
            'fav_restaurant_ids': fav_restaurants,
            'fav_dish_ids': fav_dishes, 'addons_for': addons_for,
            'spice_applies': spice_applies}


def login_required(role=None):
    def decorator(view):
        @wraps(view)
        def wrapped(*args, **kwargs):
            user = current_user()
            if not user:
                flash('Please log in to continue.', 'info')
                return redirect(url_for('login', next=request.path))
            if role and user.role != role:
                flash('You do not have access to that page.', 'error')
                return redirect(url_for('home'))
            return view(*args, **kwargs)
        return wrapped
    return decorator


# Schedule a Neon snapshot after writes. Both hooks only set a flag on
# the background backup thread, so they can never block or fail a
# request; with no NEON_DATABASE_URL set they are no-ops.
try:
    sa_event.listen(db.session, 'after_commit',
                    lambda session: backup_manager.schedule('commit'))
except Exception:  # pragma: no cover - after_request hook still covers us
    pass


@app.after_request
def _schedule_neon_backup(response):
    if request.method in ('POST', 'PUT', 'PATCH', 'DELETE') \
            and response.status_code < 400:
        backup_manager.schedule('write')
    return response


def get_cart():
    return session.setdefault('cart', {'restaurant_id': None, 'items': {}})


def _line_qty(value):
    """Cart lines are dicts; very old sessions stored a plain qty int."""
    return value.get('qty', 0) if isinstance(value, dict) else value


def cart_count():
    cart = session.get('cart', {})
    return sum(_line_qty(v) for v in cart.get('items', {}).values())


def cart_details():
    cart = get_cart()
    lines, subtotal = [], 0
    for key, value in cart['items'].items():
        if isinstance(value, dict):
            item_id, qty = value.get('item_id'), value.get('qty', 0)
            customization = value.get('customization', '')
            unit_price = value.get('unit_price')
        else:  # legacy session format: {item_id: qty}
            item_id, qty, customization, unit_price = key, value, '', None
        item = db.session.get(MenuItem, int(item_id)) if item_id else None
        if item and qty > 0:
            price = unit_price if unit_price is not None else item.price
            lines.append({'key': key, 'item': item, 'qty': qty,
                          'unit_price': price,
                          'customization': customization,
                          'line_total': price * qty})
            subtotal += price * qty
    restaurant = (db.session.get(Restaurant, cart['restaurant_id'])
                  if cart.get('restaurant_id') else None)
    return lines, subtotal, restaurant


def bill(subtotal, coupon_code=''):
    delivery = 0 if subtotal == 0 or subtotal >= 499 else DELIVERY_FEE
    discount = 0
    coupon = COUPONS.get((coupon_code or '').strip().upper())
    if coupon and subtotal >= coupon['min_subtotal']:
        if coupon['type'] == 'flat':
            discount = coupon['amount']
        elif coupon['type'] == 'free_delivery':
            delivery = 0
    gst = round(subtotal * GST_RATE)
    total = max(subtotal + delivery + gst - discount, 0)
    return {'subtotal': subtotal, 'delivery_fee': delivery, 'gst': gst,
            'discount': discount, 'total': total}


def coupon_feedback(subtotal, coupon_code):
    """(state, message) for a coupon the customer tried to apply.

    state is 'success' when the coupon is actually applied to the bill,
    'error' when it cannot be used (unknown code, or below its minimum
    order value) and 'info' when no coupon is applied. Never returns an
    empty message for a code the customer typed in, so an invalid coupon
    can no longer fail silently.
    """
    code = (coupon_code or '').strip().upper()
    if not code:
        return 'info', 'No coupon applied.'
    coupon = COUPONS.get(code)
    if coupon is None:
        return ('error',
                f'"{code}" is not a valid coupon. '
                'Try WELCOME50 or FREEDEL.')
    if subtotal < coupon['min_subtotal']:
        return ('error',
                f'{code} needs a minimum item total of '
                f"\u20b9{coupon['min_subtotal']}. Your item total is "
                f'\u20b9{subtotal} \u2014 add '
                f"\u20b9{coupon['min_subtotal'] - subtotal} more to use it.")
    if coupon['type'] == 'flat':
        return ('success',
                f"{code} applied \u2014 \u20b9{coupon['amount']} off "
                'your order.')
    return 'success', f'{code} applied \u2014 delivery is free on this order.'



# ------------------------------------------------- dish photos & add-ons
# All URLs verified to return 200 image/jpeg from images.unsplash.com
# with a cross-origin Referer (checked 2026-12-21).
def _unsplash(photo_id):
    return ('https://images.unsplash.com/' + photo_id +
            '?auto=format&fit=crop&w=600&q=80')


DISH_IMAGES = [
    (('ghee roast', 'chicken 65', 'chilli chicken'), 'photo-1569058242253-92a9c755a0ec'),
    (('wings',), 'photo-1603360946369-dc9bb6258143'),
    (('prawn', 'bangude', 'mackerel', 'fish'), 'photo-1615141982883-c7ad0e69fd62'),
    (('thali', 'meals'), 'photo-1546833999-b9f581a1996d'),
    (('neer dosa',), 'photo-1589301760014-d929f3979dbc'),
    (('dosa',), 'photo-1668236543090-82eba5ee5976'),
    (('idli', 'pongal'), 'photo-1630383249896-424e482df921'),
    (('biryani',), 'photo-1563379091339-03b21ab4a4f8'),
    (('paneer',), 'photo-1631452180519-c014fe946bc7'),
    (('butter chicken', 'gassi', 'curry'), 'photo-1585937421612-70a008356fbe'),
    (('pizza',), 'photo-1513104890138-7c749659a591'),
    (('pasta',), 'photo-1473093295043-cdd812d0e601'),
    (('naan', 'breadstick', 'garlic bread'), 'photo-1509440159596-0249088772ff'),
    (('noodle',), 'photo-1585032226651-759b368d7246'),
    (('fried rice', 'bisi bele'), 'photo-1603133872878-684f208fb84b'),
    (('momo',), 'photo-1496116218417-1a781b1c416c'),
    (('manchurian', 'spring roll'), 'photo-1606525437679-037aca74a3e9'),
    (('soup',), 'photo-1547592166-23ac45744acd'),
    (('burger',), 'photo-1568901346375-23c9450c58cd'),
    (('fries',), 'photo-1541592106381-b31e9677c0e5'),
    (('coffee',), 'photo-1509042239860-f550ce710b93'),
    (('shake', 'sol kadhi'), 'photo-1572490122747-3968b75cc699'),
    (('ice cream', 'gadbad'), 'photo-1563805042-7684c019e1cb'),
    (('lava cake', 'cake'), 'photo-1578985545062-69928b1d9587'),
    (('kesari', 'meetha'), 'photo-1551024506-0bccd828d307'),
]
CATEGORY_IMAGES = {
    'Starters': 'photo-1569058242253-92a9c755a0ec',
    'Main Course': 'photo-1565557623262-b51c2513a641',
    'Breakfast': 'photo-1668236543090-82eba5ee5976',
    'Biryani': 'photo-1563379091339-03b21ab4a4f8',
    'Pizza': 'photo-1565299624946-b28f40a0ae38',
    'Pasta': 'photo-1621996346565-e3dbc646d9a9',
    'Breads': 'photo-1509440159596-0249088772ff',
    'Noodles': 'photo-1585032226651-759b368d7246',
    'Rice': 'photo-1512058564366-18510be2db19',
    'Soups': 'photo-1547592180-85f173990554',
    'Burgers': 'photo-1550547660-d9450f859349',
    'Sides': 'photo-1541592106381-b31e9677c0e5',
    'Beverages': 'photo-1509042239860-f550ce710b93',
    'Desserts': 'photo-1551024506-0bccd828d307',
}


def dish_image_url(name, category=''):
    lowered = (name or '').lower()
    for keywords, photo_id in DISH_IMAGES:
        if any(k in lowered for k in keywords):
            return _unsplash(photo_id)
    return _unsplash(CATEGORY_IMAGES.get(
        category, 'photo-1546069901-ba9599a7e63c'))


ADDON_CATALOG = {
    'extra_cheese': ('Extra cheese', 40),
    'extra_sauce': ('Extra sauce / dip', 20),
    'extra_butter': ('Extra butter', 25),
    'add_egg': ('Add egg', 30),
    'extra_chicken': ('Extra chicken', 80),
    'extra_paneer': ('Extra paneer', 60),
    'extra_raita': ('Extra raita', 20),
    'extra_icecream': ('Extra ice cream scoop', 50),
    'large_size': ('Make it large', 40),
}
SPICE_LEVELS = ['Mild', 'Medium', 'Hot']


def addons_for(item):
    """Sensible extras for a dish, based on its category and veg flag."""
    category = item.category or ''
    if category in ('Pizza', 'Pasta', 'Burgers'):
        keys = ['extra_cheese', 'extra_sauce']
    elif category in ('Biryani', 'Rice', 'Noodles'):
        keys = ['extra_raita' if category == 'Biryani' else 'extra_sauce']
        keys.append('extra_paneer' if item.veg else 'add_egg')
        if not item.veg:
            keys.append('extra_chicken')
    elif category in ('Main Course',):
        keys = ['extra_paneer' if item.veg else 'extra_chicken',
                'extra_butter']
    elif category in ('Starters', 'Sides'):
        keys = ['extra_sauce', 'extra_cheese']
    elif category in ('Breads', 'Breakfast'):
        keys = ['extra_butter', 'extra_sauce']
    elif category == 'Desserts':
        keys = ['extra_icecream']
    elif category == 'Beverages':
        keys = ['large_size']
    else:
        keys = ['extra_sauce']
    return [{'key': k, 'label': ADDON_CATALOG[k][0],
             'price': ADDON_CATALOG[k][1]} for k in keys]


def spice_applies(item):
    return (item.category or '') not in ('Desserts', 'Beverages')


# ---------------------------------------------------------------- auth
@app.route('/register', methods=['GET', 'POST'])
def register():
    if request.method == 'POST':
        name = request.form.get('name', '').strip()
        email = request.form.get('email', '').strip().lower()
        password = request.form.get('password', '')
        if not name or not email or len(password) < 6:
            flash('Enter your name, email and a password of 6+ characters.', 'error')
        elif User.query.filter_by(email=email).first():
            flash('An account with that email already exists.', 'error')
        else:
            user = User(name=name, email=email, role='customer')
            user.set_password(password)
            db.session.add(user)
            db.session.commit()
            session['user_id'] = user.id
            flash(f'Welcome to FoodFleet, {name.split()[0]}!', 'success')
            return redirect(url_for('home'))
    return render_template('auth.html', mode='register')


@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        email = request.form.get('email', '').strip().lower()
        user = User.query.filter_by(email=email).first()
        if user and user.check_password(request.form.get('password', '')):
            session['user_id'] = user.id
            flash(f'Welcome back, {user.name.split()[0]}!', 'success')
            nxt = request.args.get('next')
            if nxt and nxt.startswith('/'):
                return redirect(nxt)
            if user.role == 'owner':
                return redirect(url_for('owner_dashboard'))
            if user.role == 'admin':
                return redirect(url_for('admin_dashboard'))
            return redirect(url_for('home'))
        flash('Invalid email or password.', 'error')
    return render_template('auth.html', mode='login')


@app.route('/logout')
def logout():
    session.clear()
    flash('You have been logged out.', 'info')
    return redirect(url_for('home'))


# ---------------------------------------------------------------- customer
# "Inspiration for your first order" dish circles (Unsplash CDN photos);
# each links to a home search that matches seeded restaurants/menu items.
INSPIRATION = [
    ('Biryani', 'photo-1563379091339-03b21ab4a4f8'),
    ('Pizza', 'photo-1513104890138-7c749659a591'),
    ('Chicken', 'photo-1569058242253-92a9c755a0ec'),
    ('Burger', 'photo-1568901346375-23c9450c58cd'),
    ('Fried Rice', 'photo-1603133872878-684f208fb84b'),
    ('Thali', 'photo-1546833999-b9f581a1996d'),
    ('Dosa', 'photo-1668236543090-82eba5ee5976'),
    ('Noodles', 'photo-1585032226651-759b368d7246'),
]


def recommended_dishes(user, limit=8):
    """Dishes matched to a customer's past orders, else popular dishes.

    Scores every available dish by cuisine affinity (restaurants ordered
    from before) and category affinity (kinds of dishes ordered before),
    with bestseller/rating as tie-breakers. Guests and new customers get
    popular dishes from top-rated restaurants.
    """
    items = [i for i in MenuItem.query.filter_by(available=True).all()
             if i.restaurant and i.restaurant.active]
    cuisine_affinity, category_affinity = Counter(), Counter()
    if user and user.role == 'customer':
        for order in Order.query.filter_by(user_id=user.id).all():
            if order.status == 'Cancelled':
                continue
            for cuisine in order.restaurant.cuisine.split(','):
                cuisine_affinity[cuisine.strip()] += 1
            for line in order.items:
                if line.menu_item_id:
                    dish = db.session.get(MenuItem, line.menu_item_id)
                    if dish:
                        category_affinity[dish.category] += line.qty
    personalised = bool(cuisine_affinity or category_affinity)

    def score(item):
        value = item.restaurant.rating
        if item.popular:
            value += 1.5
        for cuisine in item.restaurant.cuisine.split(','):
            value += 3 * cuisine_affinity.get(cuisine.strip(), 0)
        value += 2 * category_affinity.get(item.category, 0)
        return value

    ranked = sorted(items, key=score, reverse=True)
    # Keep variety: at most two dishes per restaurant.
    picked, per_restaurant = [], Counter()
    for item in ranked:
        if per_restaurant[item.restaurant_id] >= 2:
            continue
        picked.append(item)
        per_restaurant[item.restaurant_id] += 1
        if len(picked) >= limit:
            break
    return picked, personalised


@app.route('/')
def home():
    q = request.args.get('q', '').strip()
    cuisine = request.args.get('cuisine', '')
    sort = request.args.get('sort', 'rating')
    veg_only = request.args.get('veg') == '1'
    query = Restaurant.query.filter_by(active=True)
    if q:
        # Match restaurant name/cuisine/area or any dish on its menu,
        # so inspiration circles like "Chicken" or "Thali" find places.
        query = query.outerjoin(MenuItem).filter(
            db.or_(Restaurant.name.ilike(f'%{q}%'),
                   Restaurant.cuisine.ilike(f'%{q}%'),
                   Restaurant.area.ilike(f'%{q}%'),
                   MenuItem.name.ilike(f'%{q}%'))).distinct()
    if cuisine:
        query = query.filter(Restaurant.cuisine.ilike(f'%{cuisine}%'))
    if sort == 'time':
        query = query.order_by(Restaurant.delivery_mins)
    elif sort == 'cost':
        query = query.order_by(Restaurant.cost_for_two)
    else:
        query = query.order_by(Restaurant.rating.desc())
    restaurants = query.all()
    if veg_only:
        # Pure Veg = every available dish on the menu is vegetarian.
        restaurants = [r for r in restaurants
                       if any(i.available for i in r.items)
                       and all(i.veg for i in r.items if i.available)]
    cuisines = sorted({c.strip() for r in Restaurant.query.all()
                       for c in r.cuisine.split(',')})
    brands = (Restaurant.query.filter_by(active=True)
              .order_by(Restaurant.rating.desc()).all())
    inspiration = [(label, 'https://images.unsplash.com/' + photo +
                    '?auto=format&fit=crop&w=400&h=400&q=80')
                   for label, photo in INSPIRATION]
    recommendations, personalised = ([], False)
    if not q and not cuisine and not veg_only:
        recommendations, personalised = recommended_dishes(current_user())
    return render_template('home.html', restaurants=restaurants,
                           brands=brands, inspiration=inspiration,
                           cuisines=cuisines, q=q, cuisine=cuisine,
                           sort=sort, veg_only=veg_only,
                           recommendations=recommendations,
                           personalised=personalised)


@app.route('/restaurant/<int:restaurant_id>')
def restaurant_page(restaurant_id):
    restaurant = db.get_or_404(Restaurant, restaurant_id)
    if not restaurant.active and (not current_user()
                                  or current_user().role != 'admin'):
        abort(404)
    veg_only = request.args.get('veg') == '1'
    items = [i for i in restaurant.items if i.available
             and (i.veg or not veg_only)]
    grouped = {}
    for item in items:
        grouped.setdefault(item.category, []).append(item)
    reviews = (Review.query.filter_by(restaurant_id=restaurant.id)
               .order_by(Review.created_at.desc()).limit(5).all())
    return render_template('restaurant.html', restaurant=restaurant,
                           grouped=grouped, veg_only=veg_only, reviews=reviews)


@app.route('/cart/add/<int:item_id>', methods=['POST'])
def cart_add(item_id):
    item = db.get_or_404(MenuItem, item_id)
    cart = get_cart()
    if cart['items'] and cart['restaurant_id'] != item.restaurant_id:
        flash('Your cart has items from another restaurant. '
              'Clear the cart to order from here instead.', 'error')
        return redirect(url_for('restaurant_page',
                                restaurant_id=item.restaurant_id))
    # Validate requested extras/spice against what this dish offers.
    allowed = {a['key']: a for a in addons_for(item)}
    chosen = [allowed[k] for k in request.form.getlist('addons')
              if k in allowed]
    spice = request.form.get('spice', '')
    if spice not in SPICE_LEVELS or not spice_applies(item):
        spice = ''
    qty = max(1, min(10, request.form.get('qty', 1, type=int) or 1))
    unit_price = item.price + sum(a['price'] for a in chosen)
    parts = [a['label'] for a in chosen]
    if spice:
        parts.append(f'Spice: {spice}')
    customization = ', '.join(parts)
    # Same dish + same options merge; different options are separate lines.
    line_key = '{}|{}|{}'.format(
        item.id, spice, ','.join(sorted(a['key'] for a in chosen)))
    cart['restaurant_id'] = item.restaurant_id
    existing = cart['items'].get(line_key)
    if isinstance(existing, dict):
        existing['qty'] = existing.get('qty', 0) + qty
    else:
        cart['items'][line_key] = {
            'item_id': item.id, 'qty': qty, 'unit_price': unit_price,
            'customization': customization}
    session.modified = True
    flash(f'{item.name} added to cart.', 'success')
    return redirect(request.referrer or url_for('home'))


@app.route('/cart/update/<int:item_id>', methods=['POST'])
def cart_update(item_id):
    cart = get_cart()
    # Lines are keyed by dish + options; fall back to the plain dish key
    # for old sessions / simple links.
    line_key = request.form.get('line_key') or str(item_id)
    if line_key not in cart['items']:
        # Legacy plain-add lines used the bare item id as key.
        line_key = next((k for k in cart['items']
                         if k == str(item_id) or
                         k.startswith(f'{item_id}|')), line_key)
    value = cart['items'].get(line_key)
    qty = _line_qty(value) if value is not None else 0
    qty += 1 if request.form.get('action') == 'inc' else -1
    if qty <= 0:
        cart['items'].pop(line_key, None)
        if not cart['items']:
            cart['restaurant_id'] = None
    elif isinstance(value, dict):
        value['qty'] = qty
    else:
        cart['items'][line_key] = qty
    session.modified = True
    return redirect(url_for('cart_page'))


@app.route('/cart/clear', methods=['POST'])
def cart_clear():
    session['cart'] = {'restaurant_id': None, 'items': {}}
    flash('Cart cleared.', 'info')
    return redirect(request.referrer or url_for('home'))


@app.route('/cart')
def cart_page():
    lines, subtotal, restaurant = cart_details()
    return render_template('cart.html', lines=lines, restaurant=restaurant,
                           bill=bill(subtotal), coupons=COUPONS)


@app.route('/checkout', methods=['GET', 'POST'])
@login_required()
def checkout():
    lines, subtotal, restaurant = cart_details()
    if not lines:
        flash('Your cart is empty.', 'info')
        return redirect(url_for('home'))
    # Apply submits the form as a GET, placing the order as a POST.
    # Read from that source only: request.values would let a stale
    # ?coupon=... in the URL override what the customer just typed.
    submitted = request.form if request.method == 'POST' else request.args
    coupon_code = (submitted.get('coupon') or '').strip().upper()
    totals = bill(subtotal, coupon_code)
    coupon_state, coupon_message = coupon_feedback(subtotal, coupon_code)
    # Only speak up when the customer actually submitted the coupon box;
    # a plain first visit to /checkout stays quiet.
    coupon_submitted = 'coupon' in submitted
    if request.method == 'GET' and coupon_submitted:
        flash(coupon_message, coupon_state)
    # Keep what the customer typed when Apply reloads the page.
    address_value = submitted.get('address', '')
    payment_value = submitted.get('payment', 'COD')
    saved_address_id = submitted.get('saved_address_id', type=int)
    saved_addresses = (SavedAddress.query
                       .filter_by(user_id=current_user().id)
                       .order_by(SavedAddress.is_default.desc(),
                                 SavedAddress.id).all())
    if request.method == 'POST':
        if coupon_code and coupon_state == 'error':
            # Do not silently drop a coupon the customer meant to use.
            flash(coupon_message, 'error')
            address = ''
        else:
            address = request.form.get('address', '').strip()
            if not address:
                saved_id = request.form.get('saved_address_id', type=int)
                saved = (db.session.get(SavedAddress, saved_id)
                         if saved_id else None)
                if saved and saved.user_id == current_user().id:
                    address = f'{saved.label}: {saved.address}'
        if coupon_code and coupon_state == 'error':
            pass  # message already flashed above; stay on checkout
        elif not address:
            flash('Please enter or choose a delivery address.', 'error')
        else:
            order = Order(
                user_id=current_user().id, restaurant_id=restaurant.id,
                status='Placed', address=address,
                payment_method=request.form.get('payment', 'COD'),
                coupon=coupon_code if totals['discount'] or
                coupon_code == 'FREEDEL' else '',
                subtotal=totals['subtotal'],
                delivery_fee=totals['delivery_fee'], gst=totals['gst'],
                discount=totals['discount'], total=totals['total'])
            for line in lines:
                order.items.append(OrderItem(
                    menu_item_id=line['item'].id, name=line['item'].name,
                    price=line['unit_price'], qty=line['qty'],
                    customization=line['customization']))
            db.session.add(order)
            db.session.commit()
            session['cart'] = {'restaurant_id': None, 'items': {}}
            flash(f'Order #{order.id} placed successfully!', 'success')
            return redirect(url_for('track_order', order_id=order.id))
    return render_template('checkout.html', lines=lines,
                           restaurant=restaurant, bill=totals,
                           coupon=coupon_code, coupons=COUPONS,
                           coupon_state=coupon_state if coupon_submitted
                           else '',
                           coupon_message=coupon_message
                           if coupon_submitted else '',
                           address_value=address_value,
                           payment_value=payment_value,
                           saved_address_id=saved_address_id,
                           saved_addresses=saved_addresses)


@app.route('/orders')
@login_required()
def my_orders():
    orders = (Order.query.filter_by(user_id=current_user().id)
              .order_by(Order.created_at.desc()).all())
    return render_template('orders.html', orders=orders,
                           statuses=ORDER_STATUSES)


@app.route('/orders/<int:order_id>/cancel', methods=['POST'])
@login_required()
def cancel_order(order_id):
    order = db.get_or_404(Order, order_id)
    if order.user_id != current_user().id:
        abort(403)
    if order.status == 'Placed':
        order.status = 'Cancelled'
        db.session.commit()
        flash(f'Order #{order.id} cancelled.', 'info')
    else:
        flash('This order can no longer be cancelled.', 'error')
    return redirect(url_for('my_orders'))


@app.route('/orders/<int:order_id>/review', methods=['POST'])
@login_required()
def review_order(order_id):
    order = db.get_or_404(Order, order_id)
    if order.user_id != current_user().id:
        abort(403)
    if order.status != 'Delivered':
        flash('You can review an order after delivery.', 'error')
    elif order.review:
        flash('You have already reviewed this order.', 'info')
    else:
        rating = max(1, min(5, int(request.form.get('rating', 5))))
        db.session.add(Review(order_id=order.id, user_id=current_user().id,
                              restaurant_id=order.restaurant_id,
                              rating=rating,
                              comment=request.form.get('comment', '').strip()))
        db.session.commit()
        flash('Thanks for your review!', 'success')
    return redirect(url_for('my_orders'))


@app.route('/orders/<int:order_id>/reorder', methods=['POST'])
@login_required()
def reorder(order_id):
    order = db.get_or_404(Order, order_id)
    if order.user_id != current_user().id:
        abort(403)
    cart = {'restaurant_id': order.restaurant_id, 'items': {}}
    for line in order.items:
        if line.menu_item_id:
            key = f"{line.menu_item_id}|reorder|{line.customization or ''}"
            existing = cart['items'].get(key)
            if existing:
                existing['qty'] += line.qty
            else:
                cart['items'][key] = {
                    'item_id': line.menu_item_id, 'qty': line.qty,
                    'unit_price': line.price,
                    'customization': line.customization or ''}
    session['cart'] = cart
    flash('Items added back to your cart.', 'success')
    return redirect(url_for('cart_page'))



# ------------------------------------------------------- order tracking
DELIVERY_PARTNERS = [
    ('Ravi Kumar', 'Honda Activa'), ('Imran Shaikh', 'TVS Jupiter'),
    ('Sandeep Poojary', 'Bajaj Pulsar'), ('Nikhil Dsouza', 'Honda Dio'),
    ('Prakash Shetty', 'TVS Ntorq'), ('Arun Fernandes', 'Suzuki Access'),
]


def tracking_info(order):
    """Visual tracking state derived from real status + elapsed time.

    This never changes the stored status: the restaurant owner still
    advances Placed -> Preparing -> On the way -> Delivered. The rider
    position and ETA are a friendly simulation between those updates.
    """
    name, vehicle = DELIVERY_PARTNERS[order.id % len(DELIVERY_PARTNERS)]
    partner = {'name': name, 'vehicle': vehicle,
               'initials': ''.join(w[0] for w in name.split()).upper(),
               'rating': round(4.6 + (order.id % 4) * 0.1, 1),
               'trips': 900 + (order.id * 137) % 2400}
    elapsed = max(0.0, (datetime.utcnow() - order.created_at)
                  .total_seconds() / 60)
    total_mins = order.restaurant.delivery_mins or 35
    if order.status == 'Delivered':
        progress, eta = 1.0, 0
    elif order.status == 'Cancelled':
        progress, eta = 0.0, None
    elif order.status == 'On the way':
        progress = min(0.92, 0.62 + elapsed / max(total_mins, 1) * 0.3)
        eta = int(max(5, min(20, total_mins * 0.45 - elapsed * 0.2)))
    elif order.status == 'Preparing':
        progress = min(0.5, 0.3 + elapsed / max(total_mins, 1) * 0.2)
        eta = int(max(12, total_mins - elapsed))
    else:  # Placed
        progress = min(0.2, 0.06 + elapsed / max(total_mins, 1) * 0.15)
        eta = int(max(18, total_mins - elapsed))
    return {'status': order.status, 'status_index': order.status_index,
            'progress': round(progress, 3), 'eta_minutes': eta,
            'partner': partner}


def _trackable_order(order_id):
    order = db.get_or_404(Order, order_id)
    user = current_user()
    if (order.user_id != user.id and user.role != 'admin'
            and order.restaurant.owner_id != user.id):
        abort(403)
    return order


@app.route('/orders/<int:order_id>/track')
@login_required()
def track_order(order_id):
    order = _trackable_order(order_id)
    return render_template('track.html', order=order,
                           statuses=ORDER_STATUSES,
                           info=tracking_info(order))


@app.route('/orders/<int:order_id>/status.json')
@login_required()
def order_status_json(order_id):
    order = _trackable_order(order_id)
    info = tracking_info(order)
    info['order_id'] = order.id
    return jsonify(info)


# ------------------------------------------------------------- favourites
@app.route('/favourite/restaurant/<int:restaurant_id>', methods=['POST'])
@login_required()
def toggle_favourite_restaurant(restaurant_id):
    restaurant = db.get_or_404(Restaurant, restaurant_id)
    existing = FavouriteRestaurant.query.filter_by(
        user_id=current_user().id, restaurant_id=restaurant.id).first()
    if existing:
        db.session.delete(existing)
        flash(f'{restaurant.name} removed from favourites.', 'info')
    else:
        db.session.add(FavouriteRestaurant(
            user_id=current_user().id, restaurant_id=restaurant.id))
        flash(f'{restaurant.name} added to favourites.', 'success')
    db.session.commit()
    return redirect(request.referrer or url_for('favourites'))


@app.route('/favourite/dish/<int:item_id>', methods=['POST'])
@login_required()
def toggle_favourite_dish(item_id):
    item = db.get_or_404(MenuItem, item_id)
    existing = FavouriteDish.query.filter_by(
        user_id=current_user().id, menu_item_id=item.id).first()
    if existing:
        db.session.delete(existing)
        flash(f'{item.name} removed from favourites.', 'info')
    else:
        db.session.add(FavouriteDish(user_id=current_user().id,
                                     menu_item_id=item.id))
        flash(f'{item.name} added to favourites.', 'success')
    db.session.commit()
    return redirect(request.referrer or url_for('favourites'))


@app.route('/favourites')
@login_required()
def favourites():
    restaurants = [f.restaurant for f in FavouriteRestaurant.query
                   .filter_by(user_id=current_user().id)
                   .order_by(FavouriteRestaurant.created_at.desc()).all()
                   if f.restaurant and f.restaurant.active]
    dishes = [f.item for f in FavouriteDish.query
              .filter_by(user_id=current_user().id)
              .order_by(FavouriteDish.created_at.desc()).all()
              if f.item and f.item.available]
    return render_template('favourites.html', restaurants=restaurants,
                           dishes=dishes)


# ------------------------------------------------- profile & addresses
@app.route('/profile')
@login_required()
def profile():
    user = current_user()
    addresses = (SavedAddress.query.filter_by(user_id=user.id)
                 .order_by(SavedAddress.is_default.desc(),
                           SavedAddress.id).all())
    return render_template(
        'profile.html', addresses=addresses,
        order_count=Order.query.filter_by(user_id=user.id).count(),
        favourite_count=(FavouriteRestaurant.query
                         .filter_by(user_id=user.id).count()
                         + FavouriteDish.query
                         .filter_by(user_id=user.id).count()))


def _own_address(address_id):
    address = db.get_or_404(SavedAddress, address_id)
    if address.user_id != current_user().id:
        abort(403)
    return address


def _clear_default_addresses(user_id):
    for other in SavedAddress.query.filter_by(user_id=user_id).all():
        other.is_default = False


@app.route('/profile/addresses', methods=['POST'])
@login_required()
def add_address():
    label = request.form.get('label', 'Home').strip() or 'Home'
    if label not in ('Home', 'Work', 'Other'):
        label = 'Other'
    text = request.form.get('address', '').strip()
    if not text:
        flash('Please enter an address.', 'error')
        return redirect(url_for('profile'))
    make_default = (request.form.get('is_default') == 'on'
                    or not SavedAddress.query.filter_by(
                        user_id=current_user().id).first())
    if make_default:
        _clear_default_addresses(current_user().id)
    db.session.add(SavedAddress(user_id=current_user().id, label=label,
                                address=text, is_default=make_default))
    db.session.commit()
    flash(f'{label} address saved.', 'success')
    return redirect(url_for('profile'))


@app.route('/profile/addresses/<int:address_id>/edit', methods=['POST'])
@login_required()
def edit_address(address_id):
    address = _own_address(address_id)
    label = request.form.get('label', address.label).strip()
    address.label = label if label in ('Home', 'Work', 'Other') else 'Other'
    text = request.form.get('address', '').strip()
    if text:
        address.address = text
    if request.form.get('is_default') == 'on':
        _clear_default_addresses(current_user().id)
        address.is_default = True
    db.session.commit()
    flash('Address updated.', 'success')
    return redirect(url_for('profile'))


@app.route('/profile/addresses/<int:address_id>/delete', methods=['POST'])
@login_required()
def delete_address(address_id):
    address = _own_address(address_id)
    was_default = address.is_default
    db.session.delete(address)
    db.session.commit()
    if was_default:
        nxt = SavedAddress.query.filter_by(
            user_id=current_user().id).first()
        if nxt:
            nxt.is_default = True
            db.session.commit()
    flash('Address deleted.', 'info')
    return redirect(url_for('profile'))


# ---------------------------------------------------------------- owner
def owner_restaurants():
    return Restaurant.query.filter_by(owner_id=current_user().id).all()


@app.route('/owner')
@login_required('owner')
def owner_dashboard():
    restaurants = owner_restaurants()
    ids = [r.id for r in restaurants]
    orders = (Order.query.filter(Order.restaurant_id.in_(ids))
              .order_by(Order.created_at.desc()).all()) if ids else []
    today = datetime.utcnow().date()
    todays = [o for o in orders if o.created_at.date() == today
              and o.status != 'Cancelled']
    revenue_today = sum(o.total for o in todays)
    pending = [o for o in orders if o.status in ORDER_STATUSES[:3]]
    status_counts = {s: sum(1 for o in orders if o.status == s)
                     for s in ORDER_STATUSES}
    labels, revenue_series = [], []
    for days_ago in range(6, -1, -1):
        day = today - timedelta(days=days_ago)
        labels.append(day.strftime('%a %d %b'))
        revenue_series.append(sum(
            o.total for o in orders
            if o.created_at.date() == day and o.status != 'Cancelled'))
    # Analytics: top-selling dishes + peak order hours (own restaurants).
    dish_stats = {}
    for order in orders:
        if order.status == 'Cancelled':
            continue
        for line in order.items:
            entry = dish_stats.setdefault(
                line.name, {'name': line.name, 'qty': 0, 'revenue': 0})
            entry['qty'] += line.qty
            entry['revenue'] += line.price * line.qty
    top_dishes = sorted(dish_stats.values(),
                        key=lambda d: (d['qty'], d['revenue']),
                        reverse=True)[:5]
    hour_counts = [0] * 24
    for order in orders:
        if order.status != 'Cancelled':
            hour_counts[order.created_at.hour] += 1
    hour_labels = [f'{h % 12 or 12} {"AM" if h < 12 else "PM"}'
                   for h in range(24)]
    return render_template(
        'owner_dashboard.html', restaurants=restaurants, orders=orders[:8],
        kpis={'today_orders': len(todays), 'revenue_today': revenue_today,
              'avg_value': round(revenue_today / len(todays)) if todays else 0,
              'pending': len(pending)},
        status_labels=list(status_counts), status_values=list(status_counts.values()),
        day_labels=labels, revenue_series=revenue_series,
        top_dishes=top_dishes, hour_labels=hour_labels,
        hour_counts=hour_counts)


@app.route('/owner/export.csv')
@login_required('owner')
def owner_export_csv():
    ids = [r.id for r in owner_restaurants()]
    orders = (Order.query.filter(Order.restaurant_id.in_(ids))
              .order_by(Order.created_at).all()) if ids else []
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(['order_id', 'date', 'restaurant', 'customer', 'items',
                     'status', 'payment_method', 'coupon', 'subtotal',
                     'delivery_fee', 'gst', 'discount', 'total', 'address'])
    for order in orders:
        items = '; '.join(
            f'{line.name} x{line.qty}'
            + (f' ({line.customization})' if line.customization else '')
            for line in order.items)
        writer.writerow([
            order.id, order.created_at.strftime('%Y-%m-%d %H:%M'),
            order.restaurant.name, order.user.name, items, order.status,
            order.payment_method, order.coupon, order.subtotal,
            order.delivery_fee, order.gst, order.discount, order.total,
            order.address])
    return Response(
        output.getvalue(), mimetype='text/csv',
        headers={'Content-Disposition':
                 'attachment; filename=foodfleet-sales.csv'})


@app.route('/owner/menu')
@login_required('owner')
def owner_menu():
    return render_template('owner_menu.html', restaurants=owner_restaurants())


def _own_item(item_id):
    item = db.get_or_404(MenuItem, item_id)
    if item.restaurant.owner_id != current_user().id:
        abort(403)
    return item


@app.route('/owner/menu/new', methods=['GET', 'POST'])
@login_required('owner')
def owner_menu_new():
    restaurants = owner_restaurants()
    if request.method == 'POST':
        restaurant = db.session.get(
            Restaurant, int(request.form.get('restaurant_id', 0)))
        if not restaurant or restaurant.owner_id != current_user().id:
            abort(403)
        name = request.form.get('name', '').strip()
        category = request.form.get('category', 'Main Course').strip()
        db.session.add(MenuItem(
            restaurant_id=restaurant.id, name=name,
            description=request.form.get('description', '').strip(),
            price=int(request.form.get('price', 0) or 0),
            category=category,
            veg=request.form.get('veg') == 'on',
            popular=request.form.get('popular') == 'on',
            image_url=request.form.get('image_url', '').strip()
            or dish_image_url(name, category)))
        db.session.commit()
        flash('Menu item added.', 'success')
        return redirect(url_for('owner_menu'))
    return render_template('menu_form.html', restaurants=restaurants, item=None)


@app.route('/owner/menu/<int:item_id>/edit', methods=['GET', 'POST'])
@login_required('owner')
def owner_menu_edit(item_id):
    item = _own_item(item_id)
    if request.method == 'POST':
        item.name = request.form.get('name', item.name).strip()
        item.description = request.form.get('description', '').strip()
        item.price = int(request.form.get('price', item.price) or item.price)
        item.category = request.form.get('category', item.category).strip()
        item.veg = request.form.get('veg') == 'on'
        item.popular = request.form.get('popular') == 'on'
        item.image_url = (request.form.get('image_url', '').strip()
                          or item.image_url
                          or dish_image_url(item.name, item.category))
        db.session.commit()
        flash('Menu item updated.', 'success')
        return redirect(url_for('owner_menu'))
    return render_template('menu_form.html', restaurants=owner_restaurants(),
                           item=item)


@app.route('/owner/menu/<int:item_id>/toggle', methods=['POST'])
@login_required('owner')
def owner_menu_toggle(item_id):
    item = _own_item(item_id)
    item.available = not item.available
    db.session.commit()
    flash(f"{item.name} is now {'available' if item.available else 'unavailable'}.",
          'info')
    return redirect(url_for('owner_menu'))


@app.route('/owner/menu/<int:item_id>/delete', methods=['POST'])
@login_required('owner')
def owner_menu_delete(item_id):
    item = _own_item(item_id)
    db.session.delete(item)
    db.session.commit()
    flash('Menu item deleted.', 'info')
    return redirect(url_for('owner_menu'))


@app.route('/owner/orders')
@login_required('owner')
def owner_orders():
    ids = [r.id for r in owner_restaurants()]
    orders = (Order.query.filter(Order.restaurant_id.in_(ids))
              .order_by(Order.created_at.desc()).all()) if ids else []
    return render_template('owner_orders.html', orders=orders)


@app.route('/owner/orders/<int:order_id>/advance', methods=['POST'])
@login_required('owner')
def owner_advance(order_id):
    order = db.get_or_404(Order, order_id)
    if order.restaurant.owner_id != current_user().id:
        abort(403)
    if order.status in ORDER_STATUSES[:3]:
        order.status = ORDER_STATUSES[ORDER_STATUSES.index(order.status) + 1]
        db.session.commit()
        flash(f'Order #{order.id} is now: {order.status}.', 'success')
    return redirect(request.referrer or url_for('owner_orders'))


# ---------------------------------------------------------------- admin
@app.route('/admin')
@login_required('admin')
def admin_dashboard():
    orders = Order.query.order_by(Order.created_at.desc()).all()
    stats = {
        'users': User.query.count(),
        'restaurants': Restaurant.query.count(),
        'orders': len(orders),
        'revenue': sum(o.total for o in orders if o.status != 'Cancelled'),
    }
    return render_template('admin.html', stats=stats,
                           restaurants=Restaurant.query.all(),
                           orders=orders[:15])


@app.route('/admin/restaurant/<int:restaurant_id>/toggle', methods=['POST'])
@login_required('admin')
def admin_toggle_restaurant(restaurant_id):
    restaurant = db.get_or_404(Restaurant, restaurant_id)
    restaurant.active = not restaurant.active
    db.session.commit()
    flash(f"{restaurant.name} {'enabled' if restaurant.active else 'disabled'}.",
          'info')
    return redirect(url_for('admin_dashboard'))


@app.route('/admin/backup', methods=['POST'])
@login_required('admin')
def admin_backup_now():
    """Manual Neon backup trigger (admin only)."""
    result = backup_manager.backup_now_sync()
    if result.get('ok'):
        status = 200
    elif not result.get('configured'):
        status = 503
    else:
        status = 502
    return jsonify(result), status


@app.route('/admin/backup/status')
@login_required('admin')
def admin_backup_status():
    return jsonify(backup_manager.status())


# ------------------------------------------------------------ error pages
@app.errorhandler(404)
def page_not_found(error):
    return render_template(
        '404.html', code=404, heading='This page took a wrong turn',
        message='The page you are looking for does not exist on '
                'FoodFleet \u2014 it may have moved, or the link may '
                'have a typo.'), 404


@app.errorhandler(403)
def forbidden(error):
    return render_template(
        '404.html', code=403, heading='That page is not for this account',
        message='You do not have access to that page on FoodFleet. '
                'Head back home and pick something tasty instead.'), 403


# ------------------------------------------------------------------- PWA
@app.route('/manifest.webmanifest')
def manifest():
    return send_from_directory(
        os.path.join(BASE_DIR, 'static'), 'manifest.webmanifest',
        mimetype='application/manifest+json')


@app.route('/sw.js')
def service_worker():
    response = send_from_directory(
        os.path.join(BASE_DIR, 'static'), 'sw.js',
        mimetype='application/javascript')
    # Allow the worker (served from /sw.js) to control the whole site.
    response.headers['Service-Worker-Allowed'] = '/'
    response.headers['Cache-Control'] = 'no-cache'
    return response


@app.route('/offline')
def offline():
    return render_template('offline.html')


# ---------------------------------------------------------------- seed
# Appetising cover photos (Unsplash CDN, durable URLs; gradient shows behind
# the image as a fallback while it loads or if it ever fails).
RESTAURANT_IMAGES = {
    'Coastal Curry House':
        'https://images.unsplash.com/photo-1585937421612-70a008356fbe'
        '?auto=format&fit=crop&w=900&q=80',
    'Udupi Sagar Veg':
        'https://images.unsplash.com/photo-1668236543090-82eba5ee5976'
        '?auto=format&fit=crop&w=900&q=80',
    'Biryani Blues':
        'https://images.unsplash.com/photo-1563379091339-03b21ab4a4f8'
        '?auto=format&fit=crop&w=900&q=80',
    'Pizza Port':
        'https://images.unsplash.com/photo-1513104890138-7c749659a591'
        '?auto=format&fit=crop&w=900&q=80',
    'Dragon Wok':
        'https://images.unsplash.com/photo-1585032226651-759b368d7246'
        '?auto=format&fit=crop&w=900&q=80',
    'Burger Barn':
        'https://images.unsplash.com/photo-1568901346375-23c9450c58cd'
        '?auto=format&fit=crop&w=900&q=80',
}

MENU = {
    'Coastal Curry House': ('Mangalorean, Seafood', 'Hampankatta', 4.6, 30, 700,
                            'Authentic coastal curries and neer dosa', 'g1', [
        ('Chicken Ghee Roast', 'Fiery ghee-roasted chicken, Mangaluru style', 320, 'Starters', False, True),
        ('Neer Dosa with Chicken Curry', 'Soft rice crepes with kori rotti style curry', 280, 'Main Course', False, True),
        ('Fish Thali', 'Anjal fry, fish curry, rice and sol kadhi', 350, 'Main Course', False, True),
        ('Prawns Sukka', 'Dry prawn masala with grated coconut', 380, 'Starters', False, False),
        ('Veg Gassi with Neer Dosa', 'Mixed veg coconut curry with neer dosa', 210, 'Main Course', True, False),
        ('Bangude Pulimunchi', 'Mackerel in tangy spicy gravy', 260, 'Main Course', False, False),
        ('Sol Kadhi', 'Kokum and coconut cooler', 90, 'Beverages', True, False),
        ('Gadbad Ice Cream', 'Mangaluru famous layered sundae', 160, 'Desserts', True, True)]),
    'Udupi Sagar Veg': ('South Indian, Udupi', 'Balmatta', 4.5, 25, 350,
                        'Classic Udupi breakfast and meals', 'g2', [
        ('Masala Dosa', 'Crisp dosa, spiced potato, chutney and sambar', 120, 'Breakfast', True, True),
        ('Idli Vada Combo', 'Soft idlis and crisp vada with sambar dip', 90, 'Breakfast', True, False),
        ('Bisi Bele Bath', 'Hot lentil rice with ghee and boondi', 140, 'Main Course', True, False),
        ('South Indian Meals', 'Rice, sambar, rasam, palya, curd and papad', 180, 'Main Course', True, True),
        ('Pongal', 'Ven pongal with pepper and cashew', 110, 'Breakfast', True, False),
        ('Filter Coffee', 'Strong frothy South Indian coffee', 50, 'Beverages', True, True),
        ('Kesari Bath', 'Saffron semolina sweet', 70, 'Desserts', True, False)]),
    'Biryani Blues': ('Biryani, North Indian', 'Kadri', 4.4, 35, 600,
                      'Dum biryanis and kebabs', 'g3', [
        ('Chicken Dum Biryani', 'Layered basmati with saffron and mirchi salan', 290, 'Biryani', False, True),
        ('Mutton Biryani', 'Tender mutton pieces, dum cooked', 380, 'Biryani', False, True),
        ('Veg Biryani', 'Garden vegetables and whole spices', 210, 'Biryani', True, False),
        ('Paneer Tikka', 'Charred cottage cheese with mint chutney', 240, 'Starters', True, False),
        ('Chicken 65', 'Spicy deep-fried chicken with curry leaves', 260, 'Starters', False, True),
        ('Butter Chicken', 'Creamy tomato makhani gravy', 320, 'Main Course', False, False),
        ('Butter Naan (2 pc)', 'Tandoor naan brushed with butter', 90, 'Breads', True, False),
        ('Double Ka Meetha', 'Bread pudding with rabri and nuts', 130, 'Desserts', True, False)]),
    'Pizza Port': ('Pizza, Italian', 'Bejai', 4.3, 30, 650,
                   'Wood-fired pizzas and pastas', 'g4', [
        ('Margherita Pizza', 'San Marzano tomato, mozzarella, basil', 249, 'Pizza', True, True),
        ('Farmhouse Pizza', 'Capsicum, onion, mushroom, sweet corn', 349, 'Pizza', True, False),
        ('Chicken Tikka Pizza', 'Tandoori chicken chunks and mint drizzle', 399, 'Pizza', False, True),
        ('Alfredo Pasta', 'Creamy white sauce penne with exotic veg', 279, 'Pasta', True, False),
        ('Arrabbiata Pasta', 'Spicy tomato basil penne', 259, 'Pasta', True, False),
        ('Garlic Breadsticks', 'With cheesy dip', 149, 'Sides', True, True),
        ('Choco Lava Cake', 'Molten centre chocolate cake', 109, 'Desserts', True, False)]),
    'Dragon Wok': ('Chinese, Asian', 'Falnir', 4.2, 32, 550,
                   'Wok-tossed noodles, momos and manchurian', 'g5', [
        ('Hakka Noodles Veg', 'Smoky wok noodles with crunchy veg', 190, 'Noodles', True, True),
        ('Chicken Fried Rice', 'Classic schezwan optional', 220, 'Rice', False, True),
        ('Steamed Momos (8 pc)', 'Chicken momos with spicy chutney', 180, 'Starters', False, True),
        ('Gobi Manchurian', 'Crisp cauliflower in manchurian sauce', 200, 'Starters', True, False),
        ('Chilli Chicken', 'Batter chicken, peppers, chilli glaze', 280, 'Main Course', False, False),
        ('Veg Manchow Soup', 'Garlic soup with fried noodles', 140, 'Soups', True, False),
        ('Spring Rolls', 'Crispy veg rolls with sweet chilli dip', 160, 'Starters', True, False)]),
    'Burger Barn': ('Burgers, Fast Food', 'Attavar', 4.1, 22, 450,
                    'Smash burgers, fries and shakes', 'g6', [
        ('Classic Veg Burger', 'Crispy veg patty, cheese, house sauce', 149, 'Burgers', True, True),
        ('Chicken Smash Burger', 'Double smashed chicken, pickles, cheese', 219, 'Burgers', False, True),
        ('Paneer Crunch Burger', 'Crunchy paneer patty with mint mayo', 189, 'Burgers', True, False),
        ('Peri Peri Fries', 'Fries dusted with peri peri spice', 129, 'Sides', True, True),
        ('Chicken Wings (6 pc)', 'BBQ glazed wings', 249, 'Sides', False, False),
        ('Cold Coffee', 'Blended cold coffee with ice cream', 149, 'Beverages', True, False),
        ('KitKat Shake', 'Chocolate wafer milkshake', 179, 'Beverages', True, True)]),
}


def _ensure_columns():
    """Add columns that older demo databases do not have yet.

    create_all() never alters existing tables, and the live demo database
    predates these columns, so check and ALTER TABLE when needed (SQLite).
    New tables (favourites, saved addresses) are handled by create_all().
    """
    from sqlalchemy import inspect, text
    wanted = {
        'restaurant': [('image_url', "VARCHAR(500) DEFAULT ''")],
        'menu_item': [('image_url', "VARCHAR(500) DEFAULT ''")],
        'order_item': [('customization', "VARCHAR(300) DEFAULT ''")],
    }
    inspector = inspect(db.engine)
    existing_tables = set(inspector.get_table_names())
    for table, columns in wanted.items():
        if table not in existing_tables:
            continue
        present = {c['name'] for c in inspector.get_columns(table)}
        for name, ddl in columns:
            if name not in present:
                with db.engine.begin() as conn:
                    conn.execute(text(
                        f'ALTER TABLE {table} ADD COLUMN {name} {ddl}'))


def _backfill_restaurant_images():
    """Set cover photos on existing seeded restaurants (idempotent)."""
    changed = False
    for name, url in RESTAURANT_IMAGES.items():
        restaurant = Restaurant.query.filter_by(name=name).first()
        if restaurant is not None and restaurant.image_url != url:
            restaurant.image_url = url
            changed = True
    if changed:
        db.session.commit()


def _backfill_dish_images():
    """Give every dish without a photo a matching one (idempotent)."""
    changed = False
    for item in MenuItem.query.all():
        if not item.image_url:
            item.image_url = dish_image_url(item.name, item.category)
            changed = True
    if changed:
        db.session.commit()


def _backfill_demo_addresses():
    """Seed saved addresses for the demo customer if they have none."""
    customer = User.query.filter_by(email='customer@example.com').first()
    if customer and not SavedAddress.query.filter_by(
            user_id=customer.id).first():
        db.session.add_all([
            SavedAddress(user_id=customer.id, label='Home',
                         address='Demo Home, MG Road, Mangaluru',
                         is_default=True),
            SavedAddress(user_id=customer.id, label='Work',
                         address='Demo Office, Balmatta, Mangaluru',
                         is_default=False)])
        db.session.commit()


def seed():
    """Create tables and demo data if the database is empty (idempotent)."""
    db.create_all()
    _ensure_columns()
    if User.query.first():
        _backfill_restaurant_images()
        _backfill_dish_images()
        _backfill_demo_addresses()
        return
    rng = random.Random(42)

    def make_user(name, email, password, role):
        user = User(name=name, email=email, role=role)
        user.set_password(password)
        db.session.add(user)
        return user

    customer = make_user('Demo Customer', 'customer@example.com',
                         'customer123', 'customer')
    owner = make_user('Demo Owner', 'owner@example.com', 'owner123', 'owner')
    make_user('Demo Admin', 'admin@example.com', 'admin123', 'admin')
    other_owner = make_user('Priya Shetty', 'priya@example.com',
                            'owner123', 'owner')
    extra_customers = [
        make_user(name, email, 'customer123', 'customer')
        for name, email in [('Ananya Rao', 'ananya@example.com'),
                            ('Rahul Patil', 'rahul@example.com'),
                            ('Sneha Kulkarni', 'sneha@example.com'),
                            ('Arjun Mehta', 'arjun@example.com')]]
    db.session.flush()

    restaurants = []
    for idx, (name, data) in enumerate(MENU.items()):
        cuisine, area, rating, mins, cost, tagline, gradient, items = data
        restaurant = Restaurant(
            name=name, cuisine=cuisine, area=area, rating=rating,
            delivery_mins=mins, cost_for_two=cost, tagline=tagline,
            gradient=gradient, image_url=RESTAURANT_IMAGES.get(name, ''),
            owner_id=owner.id if idx < 2 else other_owner.id)
        for item_name, desc, price, category, veg, popular in items:
            restaurant.items.append(MenuItem(
                name=item_name, description=desc, price=price,
                category=category, veg=veg, popular=popular,
                image_url=dish_image_url(item_name, category)))
        db.session.add(restaurant)
        restaurants.append(restaurant)
    db.session.flush()
    db.session.add_all([
        SavedAddress(user_id=customer.id, label='Home',
                     address='Demo Home, MG Road, Mangaluru',
                     is_default=True),
        SavedAddress(user_id=customer.id, label='Work',
                     address='Demo Office, Balmatta, Mangaluru',
                     is_default=False)])

    # Historical orders over the last 7 days so dashboards look real.
    all_customers = [customer] + extra_customers
    for days_ago in range(6, -1, -1):
        for _ in range(rng.randint(3, 6)):
            restaurant = rng.choice(restaurants[:3]) if days_ago < 2 \
                else rng.choice(restaurants)
            chosen = rng.sample(restaurant.items, rng.randint(1, 3))
            created = (datetime.utcnow() - timedelta(days=days_ago)).replace(
                hour=rng.randint(11, 21), minute=rng.randint(0, 59))
            if days_ago == 0:
                status = rng.choice(['Placed', 'Preparing', 'On the way',
                                     'Delivered', 'Delivered'])
            else:
                status = rng.choice(['Delivered'] * 8 + ['Cancelled'])
            order = Order(
                user_id=rng.choice(all_customers).id,
                restaurant_id=restaurant.id, status=status,
                address='Demo address, Mangaluru',
                payment_method=rng.choice(['UPI', 'COD', 'Card']),
                created_at=created)
            subtotal = 0
            for item in chosen:
                qty = rng.randint(1, 2)
                order.items.append(OrderItem(
                    menu_item_id=item.id, name=item.name,
                    price=item.price, qty=qty))
                subtotal += item.price * qty
            totals = bill(subtotal)
            order.subtotal = totals['subtotal']
            order.delivery_fee = totals['delivery_fee']
            order.gst = totals['gst']
            order.total = totals['total']
            db.session.add(order)
            db.session.flush()
            if status == 'Delivered' and rng.random() < 0.4:
                db.session.add(Review(
                    order_id=order.id, user_id=order.user_id,
                    restaurant_id=restaurant.id,
                    rating=rng.randint(4, 5),
                    comment=rng.choice([
                        'Food arrived hot and fresh. Loved it!',
                        'Great taste, quick delivery.',
                        'Good portions for the price.',
                        'Will definitely order again.']),
                    created_at=created + timedelta(hours=1)))
    db.session.commit()


with app.app_context():
    # Restore the newest Neon snapshot first if the local SQLite file is
    # missing/empty (no-op without NEON_DATABASE_URL, when local data
    # exists, or when Neon is unreachable), then seed idempotently.
    neon_backup.restore_if_needed(SQLITE_DB_PATH, logger=app.logger)
    seed()

backup_manager.start()


if __name__ == '__main__':
    app.run(debug=True, host='0.0.0.0', port=5000)
