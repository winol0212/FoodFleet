"""FoodFleet — Food Delivery Platform.

Full-stack demo application built with Flask + SQLAlchemy + SQLite.
Roles: customer, restaurant owner, admin. The demo database is seeded
automatically on first run (restaurants, menus, users, sample orders).
"""
import os
import random
from datetime import datetime, timedelta
from functools import wraps

from flask import (Flask, abort, flash, redirect, render_template, request,
                   session, url_for)
from flask_sqlalchemy import SQLAlchemy
from werkzeug.security import check_password_hash, generate_password_hash

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

app = Flask(__name__)
app.config['SECRET_KEY'] = os.environ.get('SECRET_KEY', 'dev-only-change-me')
app.config['SQLALCHEMY_DATABASE_URI'] = os.environ.get(
    'DATABASE_URL', 'sqlite:///' + os.path.join(BASE_DIR, 'foodfleet.db'))
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False

db = SQLAlchemy(app)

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
    cart = session.get('cart', {})
    return {'user': current_user(),
            'cart_count': sum(cart.get('items', {}).values())}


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


def get_cart():
    return session.setdefault('cart', {'restaurant_id': None, 'items': {}})


def cart_details():
    cart = get_cart()
    lines, subtotal = [], 0
    for item_id, qty in cart['items'].items():
        item = db.session.get(MenuItem, int(item_id))
        if item and qty > 0:
            lines.append({'item': item, 'qty': qty,
                          'line_total': item.price * qty})
            subtotal += item.price * qty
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
    return render_template('home.html', restaurants=restaurants,
                           brands=brands, inspiration=inspiration,
                           cuisines=cuisines, q=q, cuisine=cuisine,
                           sort=sort, veg_only=veg_only)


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
    cart['restaurant_id'] = item.restaurant_id
    cart['items'][str(item_id)] = cart['items'].get(str(item_id), 0) + 1
    session.modified = True
    flash(f'{item.name} added to cart.', 'success')
    return redirect(request.referrer or url_for('home'))


@app.route('/cart/update/<int:item_id>', methods=['POST'])
def cart_update(item_id):
    cart = get_cart()
    qty = cart['items'].get(str(item_id), 0)
    qty += 1 if request.form.get('action') == 'inc' else -1
    if qty <= 0:
        cart['items'].pop(str(item_id), None)
        if not cart['items']:
            cart['restaurant_id'] = None
    else:
        cart['items'][str(item_id)] = qty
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
    coupon_code = (request.values.get('coupon') or '').strip().upper()
    totals = bill(subtotal, coupon_code)
    if request.method == 'POST':
        address = request.form.get('address', '').strip()
        if not address:
            flash('Please enter a delivery address.', 'error')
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
                    price=line['item'].price, qty=line['qty']))
            db.session.add(order)
            db.session.commit()
            session['cart'] = {'restaurant_id': None, 'items': {}}
            flash(f'Order #{order.id} placed successfully!', 'success')
            return redirect(url_for('my_orders'))
    return render_template('checkout.html', lines=lines,
                           restaurant=restaurant, bill=totals,
                           coupon=coupon_code, coupons=COUPONS)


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
            cart['items'][str(line.menu_item_id)] = line.qty
    session['cart'] = cart
    flash('Items added back to your cart.', 'success')
    return redirect(url_for('cart_page'))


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
    return render_template(
        'owner_dashboard.html', restaurants=restaurants, orders=orders[:8],
        kpis={'today_orders': len(todays), 'revenue_today': revenue_today,
              'avg_value': round(revenue_today / len(todays)) if todays else 0,
              'pending': len(pending)},
        status_labels=list(status_counts), status_values=list(status_counts.values()),
        day_labels=labels, revenue_series=revenue_series)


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
        db.session.add(MenuItem(
            restaurant_id=restaurant.id,
            name=request.form.get('name', '').strip(),
            description=request.form.get('description', '').strip(),
            price=int(request.form.get('price', 0) or 0),
            category=request.form.get('category', 'Main Course').strip(),
            veg=request.form.get('veg') == 'on',
            popular=request.form.get('popular') == 'on'))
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


def _ensure_image_url_column():
    """Add restaurant.image_url to databases created before it existed.

    create_all() never alters existing tables, and the live demo database
    predates this column, so check and ALTER TABLE when needed (SQLite).
    """
    from sqlalchemy import inspect, text
    columns = [c['name'] for c in inspect(db.engine).get_columns('restaurant')]
    if 'image_url' not in columns:
        with db.engine.begin() as conn:
            conn.execute(text(
                "ALTER TABLE restaurant ADD COLUMN image_url VARCHAR(500) "
                "DEFAULT ''"))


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


def seed():
    """Create tables and demo data if the database is empty (idempotent)."""
    db.create_all()
    _ensure_image_url_column()
    if User.query.first():
        _backfill_restaurant_images()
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
                category=category, veg=veg, popular=popular))
        db.session.add(restaurant)
        restaurants.append(restaurant)
    db.session.flush()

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
    seed()


if __name__ == '__main__':
    app.run(debug=True, host='0.0.0.0', port=5000)
