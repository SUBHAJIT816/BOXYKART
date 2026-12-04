import io
import os
import random
import smtplib
import socket
import sqlite3
import time
import uuid
from datetime import datetime
from email.message import EmailMessage
from functools import wraps
from flask import (
    Flask, render_template, request, redirect,
    url_for, session, flash, send_file, g
)
from werkzeug.security import generate_password_hash
from werkzeug.utils import secure_filename
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "change-this-secret-key-in-production")
DATABASE = os.environ.get("DATABASE_PATH", os.path.join(app.root_path, "store.db"))
UPLOAD_FOLDER = os.environ.get("UPLOAD_FOLDER", os.path.join(app.root_path, "static", "uploads"))
ALLOWED_EXTENSIONS = {"png", "jpg", "jpeg", "webp", "gif"}

SMTP_EMAIL = os.environ.get("SMTP_EMAIL", "sadhusubhajit20@gmail.com")
SMTP_APP_PASSWORD = os.environ.get("SMTP_APP_PASSWORD", "iicm goad fbzo vkfz")

os.makedirs(UPLOAD_FOLDER, exist_ok=True)
app.config["UPLOAD_FOLDER"] = UPLOAD_FOLDER
app.config["MAX_CONTENT_LENGTH"] = 5 * 1024 * 1024  # 5 MB max upload


def allowed_file(filename):
    return "." in filename and filename.rsplit(".", 1)[1].lower() in ALLOWED_EXTENSIONS


def get_local_ip():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("8.8.8.8", 80))
        return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        s.close()


def send_email_otp(recipient_email: str, otp_code: str) -> bool:
    if not SMTP_EMAIL or not SMTP_APP_PASSWORD:
        return False

    msg = EmailMessage()
    msg["Subject"] = "BoxyKart Verification OTP"
    msg["From"] = SMTP_EMAIL
    msg["To"] = recipient_email
    msg.set_content(
        f"Hello,\n\n"
        f"Your BoxyKart verification OTP is: {otp_code}\n"
        f"This code is valid for 5 minutes.\n\n"
        f"If you did not request this, please ignore this email."
    )

    try:
        with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=10) as server:
            server.login(SMTP_EMAIL, SMTP_APP_PASSWORD.replace(" ", ""))
            server.send_message(msg)
        return True
    except Exception as e:
        print("Email OTP Error:", e)
        return False


def format_full_address(address: str, landmark: str = "", pincode: str = "") -> str:
    parts = []
    if address and address.strip():
        parts.append(address.strip())
    if landmark and landmark.strip():
        parts.append(f"Landmark: {landmark.strip()}")
    if pincode and pincode.strip():
        parts.append(f"PIN: {pincode.strip()}")
    return " | ".join(parts)


def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(DATABASE)
        g.db.row_factory = sqlite3.Row
    return g.db


@app.teardown_appcontext
def close_db(error):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def ensure_columns(db, table: str, column_defs: dict):
    existing_cols = {
        row["name"] for row in db.execute(f"PRAGMA table_info({table})").fetchall()
    }
    for col_name, col_type in column_defs.items():
        if col_name not in existing_cols:
            db.execute(f"ALTER TABLE {table} ADD COLUMN {col_name} {col_type}")


def init_db():
    db = get_db()
    db.executescript("""
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            email TEXT UNIQUE NOT NULL,
            password_hash TEXT NOT NULL,
            phone TEXT DEFAULT '',
            address TEXT DEFAULT '',
            landmark TEXT DEFAULT '',
            pincode TEXT DEFAULT '',
            role TEXT DEFAULT 'user'
        );

        CREATE TABLE IF NOT EXISTS products (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            brand TEXT NOT NULL,
            category TEXT NOT NULL,
            price REAL NOT NULL,
            mrp REAL NOT NULL,
            stock INTEGER NOT NULL DEFAULT 10,
            rating REAL NOT NULL DEFAULT 4.2,
            image_url TEXT NOT NULL,
            description TEXT NOT NULL,
            specs TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS reviews (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            product_id INTEGER NOT NULL,
            user_name TEXT NOT NULL,
            rating INTEGER NOT NULL,
            comment TEXT NOT NULL,
            created_at TEXT NOT NULL,
            FOREIGN KEY (product_id) REFERENCES products(id)
        );

        CREATE TABLE IF NOT EXISTS wishlist (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            product_id INTEGER NOT NULL,
            UNIQUE(user_id, product_id)
        );

        CREATE TABLE IF NOT EXISTS orders (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            order_code TEXT UNIQUE NOT NULL,
            user_id INTEGER NOT NULL,
            customer_name TEXT NOT NULL,
            customer_email TEXT DEFAULT '',
            customer_phone TEXT DEFAULT '',
            delivery_address TEXT NOT NULL,
            payment_method TEXT NOT NULL,
            total_amount REAL NOT NULL,
            status TEXT NOT NULL DEFAULT 'Ordered',
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS order_items (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            order_id INTEGER NOT NULL,
            product_id INTEGER NOT NULL,
            product_name TEXT NOT NULL,
            price REAL NOT NULL,
            quantity INTEGER NOT NULL
        );
    """)

    ensure_columns(db, "users", {
        "landmark": "TEXT DEFAULT ''",
        "pincode": "TEXT DEFAULT ''",
    })
    ensure_columns(db, "orders", {
        "customer_email": "TEXT DEFAULT ''",
        "customer_phone": "TEXT DEFAULT ''",
    })

    admin_email = "subhajitsadhukhan816@gmail.com"
    admin = db.execute("SELECT id FROM users WHERE email = ?", (admin_email,)).fetchone()
    if not admin:
        db.execute(
            """INSERT INTO users
               (name, email, password_hash, phone, address, landmark, pincode, role)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                "Store Admin",
                admin_email,
                generate_password_hash("admin123"),
                "9800000000",
                "Boxy Commerce Hub, Kolkata, WB",
                "Near Central Market",
                "700001",
                "admin",
            ),
        )
    else:
        db.execute("UPDATE users SET role = 'admin' WHERE email = ?", (admin_email,))

    count = db.execute("SELECT COUNT(*) AS c FROM products").fetchone()["c"]
    if count == 0:
        sample_products = [
            (
                "ProBook 15 Ryzen 5 Laptop",
                "AeroTech",
                "Electronics",
                42990,
                54990,
                14,
                4.5,
                "https://placehold.co/400x300/f1f5f9/0f172a?text=Laptop",
                "15.6-inch FHD anti-glare display laptop built for daily productivity, coding, and multitasking.",
                "Processor: Hexa-Core | RAM: 16GB DDR4 | Storage: 512GB NVMe SSD | OS: Linux / Windows Ready",
            ),
            (
                "Pulse X 5G Smartphone (128GB)",
                "NovaPhone",
                "Mobiles",
                15499,
                18999,
                25,
                4.4,
                "https://placehold.co/400x300/f1f5f9/0f172a?text=Smartphone",
                "Smooth 120Hz AMOLED display smartphone with dual stereo speakers and fast charging support.",
                "Display: 6.67 FHD+ AMOLED | RAM: 8GB | Storage: 128GB | Battery: 5000mAh | Fast Charge: 33W",
            ),
            (
                "Classic Cotton Twill Jacket",
                "UrbanStitch",
                "Fashion",
                1299,
                2199,
                30,
                4.1,
                "https://placehold.co/400x300/f1f5f9/0f172a?text=Jacket",
                "Structured boxy-fit cotton twill jacket with metal zip closure and side utility pockets.",
                "Material: 100% Cotton Twill | Fit: Boxy Regular | Care: Machine Wash Cold",
            ),
            (
                "AirFlow 1200W Dry & Steam Iron",
                "HomeCraft",
                "Home Appliances",
                899,
                1399,
                18,
                4.3,
                "https://placehold.co/400x300/f1f5f9/0f172a?text=Appliance",
                "Ceramic non-stick soleplate iron with overheat protection and precision button groove.",
                "Power: 1200W | Soleplate: Ceramic Coated | Cord Length: 1.8m | Warranty: 1 Year",
            ),
        ]
        db.executemany(
            """INSERT INTO products
               (name, brand, category, price, mrp, stock, rating, image_url, description, specs)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            sample_products,
        )

    db.commit()


def save_uploaded_image(file_storage):
    if not file_storage or not file_storage.filename:
        return None
    if not allowed_file(file_storage.filename):
        return None
    ext = file_storage.filename.rsplit(".", 1)[1].lower()
    safe_name = f"{uuid.uuid4().hex}_{secure_filename(file_storage.filename)}"
    if not safe_name.endswith(f".{ext}"):
        safe_name = f"{uuid.uuid4().hex}.{ext}"
    dest = os.path.join(app.config["UPLOAD_FOLDER"], safe_name)
    file_storage.save(dest)
    return url_for("static", filename=f"uploads/{safe_name}")


def current_user():
    uid = session.get("user_id")
    if not uid:
        return None
    return get_db().execute("SELECT * FROM users WHERE id = ?", (uid,)).fetchone()


def login_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if not current_user():
            flash("Please log in first.", "warning")
            return redirect(url_for("login", next=request.path))
        return f(*args, **kwargs)
    return decorated


def admin_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        user = current_user()
        if not user or user["role"] != "admin":
            flash("This page is restricted to administrators.", "danger")
            return redirect(url_for("index"))
        return f(*args, **kwargs)
    return decorated


def get_cart():
    return session.setdefault("cart", {})


def get_cart_summary():
    db = get_db()
    cart = get_cart()
    items = []
    subtotal = 0.0
    total_qty = 0
    for pid_str, qty in cart.items():
        prod = db.execute("SELECT * FROM products WHERE id = ?", (int(pid_str),)).fetchone()
        if prod and qty > 0:
            line_total = prod["price"] * qty
            subtotal += line_total
            total_qty += qty
            items.append({
                "product": prod,
                "quantity": qty,
                "line_total": line_total,
            })
    return items, subtotal, total_qty


@app.context_processor
def inject_globals():
    _, _, total_qty = get_cart_summary()
    user = current_user()
    wish_count = 0
    if user:
        wish_count = get_db().execute(
            "SELECT COUNT(*) AS c FROM wishlist WHERE user_id = ?", (user["id"],)
        ).fetchone()["c"]
    return {
        "user": user,
        "cart_count": total_qty,
        "wish_count": wish_count,
        "categories": ["All", "Electronics", "Mobiles", "Fashion", "Home Appliances"],
    }


@app.route("/")
def index():
    db = get_db()
    q = request.args.get("q", "").strip()
    category = request.args.get("category", "All")
    brand = request.args.get("brand", "All")
    min_price = request.args.get("min_price", type=float)
    max_price = request.args.get("max_price", type=float)
    min_rating = request.args.get("min_rating", type=float)
    sort = request.args.get("sort", "default")

    sql = "SELECT * FROM products WHERE 1=1"
    params = []

    if q:
        sql += " AND (LOWER(name) LIKE ? OR LOWER(brand) LIKE ? OR LOWER(description) LIKE ?)"
        like = f"%{q.lower()}%"
        params.extend([like, like, like])

    if category and category != "All":
        sql += " AND category = ?"
        params.append(category)

    if brand and brand != "All":
        sql += " AND brand = ?"
        params.append(brand)

    if min_price is not None:
        sql += " AND price >= ?"
        params.append(min_price)

    if max_price is not None:
        sql += " AND price <= ?"
        params.append(max_price)

    if min_rating is not None:
        sql += " AND rating >= ?"
        params.append(min_rating)

    if sort == "price_asc":
        sql += " ORDER BY price ASC"
    elif sort == "price_desc":
        sql += " ORDER BY price DESC"
    elif sort == "rating_desc":
        sql += " ORDER BY rating DESC"
    else:
        sql += " ORDER BY id DESC"

    products = db.execute(sql, params).fetchall()
    brands = [r["brand"] for r in db.execute("SELECT DISTINCT brand FROM products ORDER BY brand").fetchall()]

    return render_template(
        "index.html",
        products=products,
        brands=brands,
        q=q,
        selected_category=category,
        selected_brand=brand,
        min_price=min_price,
        max_price=max_price,
        min_rating=min_rating,
        sort=sort,
    )


@app.route("/product/<int:pid>", methods=["GET", "POST"])
def product_detail(pid):
    db = get_db()
    prod = db.execute("SELECT * FROM products WHERE id = ?", (pid,)).fetchone()
    if not prod:
        flash("Product not found.", "danger")
        return redirect(url_for("index"))

    if request.method == "POST":
        user = current_user()
        reviewer = user["name"] if user else (request.form.get("reviewer_name", "").strip() or "Guest Buyer")
        rating = int(request.form.get("rating", 5))
        comment = request.form.get("comment", "").strip()
        if comment:
            db.execute(
                "INSERT INTO reviews (product_id, user_name, rating, comment, created_at) VALUES (?, ?, ?, ?, ?)",
                (pid, reviewer, max(1, min(5, rating)), comment, datetime.now().strftime("%Y-%m-%d %H:%M")),
            )
            avg = db.execute("SELECT AVG(rating) AS r FROM reviews WHERE product_id = ?", (pid,)).fetchone()["r"]
            if avg:
                db.execute("UPDATE products SET rating = ? WHERE id = ?", (round(float(avg), 1), pid))
            db.commit()
            flash("Your review has been submitted.", "success")
        return redirect(url_for("product_detail", pid=pid))

    reviews = db.execute(
        "SELECT * FROM reviews WHERE product_id = ? ORDER BY id DESC", (pid,)
    ).fetchall()
    return render_template("product_detail.html", product=prod, reviews=reviews)


@app.route("/cart")
def cart_view():
    items, subtotal, _ = get_cart_summary()
    return render_template("cart.html", items=items, subtotal=subtotal)


@app.route("/cart/add/<int:pid>", methods=["POST"])
def add_to_cart(pid):
    db = get_db()
    prod = db.execute("SELECT * FROM products WHERE id = ?", (pid,)).fetchone()
    if not prod or prod["stock"] <= 0:
        flash("Product is out of stock.", "warning")
        return redirect(request.referrer or url_for("index"))

    qty = max(1, int(request.form.get("qty", 1)))
    cart = get_cart()
    current_qty = cart.get(str(pid), 0)
    cart[str(pid)] = min(prod["stock"], current_qty + qty)
    session.modified = True
    flash(f"Added '{prod['name']}' to cart.", "success")
    return redirect(request.referrer or url_for("cart_view"))


@app.route("/cart/update/<int:pid>", methods=["POST"])
def update_cart(pid):
    qty = int(request.form.get("qty", 1))
    cart = get_cart()
    if qty <= 0:
        cart.pop(str(pid), None)
    else:
        prod = get_db().execute("SELECT stock FROM products WHERE id = ?", (pid,)).fetchone()
        max_s = prod["stock"] if prod else qty
        cart[str(pid)] = min(max_s, qty)
    session.modified = True
    return redirect(url_for("cart_view"))


@app.route("/cart/remove/<int:pid>", methods=["POST"])
def remove_from_cart(pid):
    cart = get_cart()
    cart.pop(str(pid), None)
    session.modified = True
    flash("Item removed from cart.", "info")
    return redirect(url_for("cart_view"))


@app.route("/wishlist")
@login_required
def wishlist_view():
    user = current_user()
    rows = get_db().execute(
        """SELECT w.id AS wish_id, p.*
           FROM wishlist w JOIN products p ON w.product_id = p.id
           WHERE w.user_id = ? ORDER BY w.id DESC""",
        (user["id"],),
    ).fetchall()
    return render_template("wishlist.html", products=rows)


@app.route("/wishlist/toggle/<int:pid>", methods=["POST"])
@login_required
def toggle_wishlist(pid):
    db = get_db()
    user = current_user()
    existing = db.execute(
        "SELECT id FROM wishlist WHERE user_id = ? AND product_id = ?", (user["id"], pid)
    ).fetchone()
    if existing:
        db.execute("DELETE FROM wishlist WHERE id = ?", (existing["id"],))
        flash("Removed from wishlist.", "info")
    else:
        db.execute("INSERT INTO wishlist (user_id, product_id) VALUES (?, ?)", (user["id"], pid))
        flash("Saved to wishlist.", "success")
    db.commit()
    return redirect(request.referrer or url_for("wishlist_view"))


@app.route("/checkout", methods=["GET", "POST"])
@login_required
def checkout():
    items, subtotal, _ = get_cart_summary()
    if not items:
        flash("Your cart is empty.", "warning")
        return redirect(url_for("index"))

    user = current_user()
    if request.method == "POST":
        customer_name = user["name"]
        customer_email = user["email"]
        customer_phone = user["phone"]

        address = request.form.get("address", "").strip()
        landmark = request.form.get("landmark", "").strip()
        pincode = request.form.get("pincode", "").strip()
        payment_method = request.form.get("payment_method", "COD")

        if not address or not pincode:
            flash("Please provide both Delivery Address and Pin Code.", "danger")
            return render_template(
                "checkout.html",
                items=items,
                subtotal=subtotal,
                user=user,
                form_address=address,
                form_landmark=landmark,
                form_pincode=pincode,
            )

        full_delivery_address = format_full_address(address, landmark, pincode)

        db = get_db()
        db.execute(
            "UPDATE users SET address = ?, landmark = ?, pincode = ? WHERE id = ?",
            (address, landmark, pincode, user["id"]),
        )

        order_code = f"ORD-{datetime.now().strftime('%Y%m%d%H%M%S')}-{user['id']}"
        cur = db.execute(
            """INSERT INTO orders
               (order_code, user_id, customer_name, customer_email, customer_phone,
                delivery_address, payment_method, total_amount, status, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'Ordered', ?)""",
            (
                order_code,
                user["id"],
                customer_name,
                customer_email,
                customer_phone,
                full_delivery_address,
                payment_method,
                subtotal,
                datetime.now().strftime("%Y-%m-%d %H:%M"),
            ),
        )
        order_id = cur.lastrowid

        for entry in items:
            prod = entry["product"]
            qty = entry["quantity"]
            db.execute(
                """INSERT INTO order_items (order_id, product_id, product_name, price, quantity)
                   VALUES (?, ?, ?, ?, ?)""",
                (order_id, prod["id"], prod["name"], prod["price"], qty),
            )
            db.execute(
                "UPDATE products SET stock = MAX(0, stock - ?) WHERE id = ?",
                (qty, prod["id"]),
            )

        db.commit()
        session["cart"] = {}
        session.modified = True
        flash(f"Order placed! Order ID: {order_code}", "success")
        return redirect(url_for("orders_view"))

    return render_template(
        "checkout.html",
        items=items,
        subtotal=subtotal,
        user=user,
        form_address=user["address"] or "",
        form_landmark=user["landmark"] or "",
        form_pincode=user["pincode"] or "",
    )


@app.route("/orders")
@login_required
def orders_view():
    db = get_db()
    user = current_user()
    orders = db.execute(
        "SELECT * FROM orders WHERE user_id = ? ORDER BY id DESC", (user["id"],)
    ).fetchall()
    order_details = []
    for o in orders:
        o_items = db.execute("SELECT * FROM order_items WHERE order_id = ?", (o["id"],)).fetchall()
        order_details.append({"order": o, "items": o_items})
    return render_template("orders.html", order_details=order_details)


@app.route("/invoice/<int:order_id>")
@login_required
def invoice_view(order_id):
    db = get_db()
    user = current_user()
    order = db.execute(
        """SELECT o.*, u.phone AS user_phone, u.email AS user_email
           FROM orders o LEFT JOIN users u ON o.user_id = u.id
           WHERE o.id = ?""",
        (order_id,),
    ).fetchone()
    if not order or (order["user_id"] != user["id"] and user["role"] != "admin"):
        flash("Invoice access denied.", "danger")
        return redirect(url_for("orders_view"))
    items = db.execute("SELECT * FROM order_items WHERE order_id = ?", (order_id,)).fetchall()
    phone = order["customer_phone"] or order["user_phone"] or "-"
    email = order["customer_email"] or order["user_email"] or "-"
    return render_template(
        "invoice.html",
        order=order,
        items=items,
        customer_phone=phone,
        customer_email=email,
    )


@app.route("/invoice/<int:order_id>/pdf")
@login_required
def invoice_pdf(order_id):
    db = get_db()
    user = current_user()
    order = db.execute(
        """SELECT o.*, u.phone AS user_phone, u.email AS user_email
           FROM orders o LEFT JOIN users u ON o.user_id = u.id
           WHERE o.id = ?""",
        (order_id,),
    ).fetchone()
    if not order or (order["user_id"] != user["id"] and user["role"] != "admin"):
        flash("PDF access denied.", "danger")
        return redirect(url_for("orders_view"))

    items = db.execute("SELECT * FROM order_items WHERE order_id = ?", (order_id,)).fetchall()
    phone = order["customer_phone"] or order["user_phone"] or "-"

    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    _, height = A4

    c.setFont("Helvetica-Bold", 16)
    c.drawString(50, height - 50, "BOXYKART - ORDER INVOICE")

    c.setFont("Helvetica", 10)
    c.drawString(50, height - 75, f"Order Code: {order['order_code']}")
    c.drawString(50, height - 90, f"Date: {order['created_at']}")
    c.drawString(50, height - 105, f"Customer: {order['customer_name']}")
    c.drawString(50, height - 120, f"Mobile: {phone}")
    c.drawString(50, height - 135, f"Address: {order['delivery_address']}")
    c.drawString(50, height - 150, f"Payment: {order['payment_method']} | Status: {order['status']}")

    y = height - 190
    c.setFont("Helvetica-Bold", 10)
    c.drawString(50, y, "Item")
    c.drawString(310, y, "Qty")
    c.drawString(360, y, "Price")
    c.drawString(440, y, "Total")
    c.line(50, y - 5, 540, y - 5)

    y -= 22
    c.setFont("Helvetica", 10)
    for it in items:
        line_tot = it["price"] * it["quantity"]
        c.drawString(50, y, str(it["product_name"])[:40])
        c.drawString(310, y, str(it["quantity"]))
        c.drawString(360, y, f"Rs. {it['price']:.2f}")
        c.drawString(440, y, f"Rs. {line_tot:.2f}")
        y -= 18

    c.line(50, y - 5, 540, y - 5)
    c.setFont("Helvetica-Bold", 12)
    c.drawString(360, y - 25, f"Grand Total: Rs. {order['total_amount']:.2f}")

    c.showPage()
    c.save()
    buf.seek(0)
    return send_file(
        buf,
        as_attachment=True,
        download_name=f"{order['order_code']}.pdf",
        mimetype="application/pdf",
    )


@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        step = request.form.get("step", "send_otp")

        if step == "send_otp":
            name = request.form.get("name", "").strip()
            phone = request.form.get("phone", "").strip()
            email = request.form.get("email", "").strip().lower()
            address = request.form.get("address", "").strip()
            landmark = request.form.get("landmark", "").strip()
            pincode = request.form.get("pincode", "").strip()

            digits_only = "".join(ch for ch in phone if ch.isdigit())
            pin_digits = "".join(ch for ch in pincode if ch.isdigit())

            if not name or not phone or not email or not address or not pincode:
                flash("Name, Mobile Number, Email, Address, and Pin Code are required.", "danger")
                return render_template("register.html", otp_sent=False, form_data=request.form)

            if len(digits_only) < 10:
                flash("Please enter a valid mobile number (at least 10 digits).", "danger")
                return render_template("register.html", otp_sent=False, form_data=request.form)

            if len(pin_digits) < 6:
                flash("Please enter a valid 6-digit Pin Code.", "danger")
                return render_template("register.html", otp_sent=False, form_data=request.form)

            existing = get_db().execute("SELECT id FROM users WHERE email = ?", (email,)).fetchone()
            if existing:
                flash("An account with this email already exists.", "warning")
                return render_template("register.html", otp_sent=False, form_data=request.form)

            otp_code = f"{random.randint(100000, 999999)}"
            password_hash = generate_password_hash(uuid.uuid4().hex)

            session["pending_registration"] = {
                "name": name,
                "email": email,
                "password_hash": password_hash,
                "phone": phone,
                "address": address,
                "landmark": landmark,
                "pincode": pincode,
                "otp": otp_code,
                "expires_at": time.time() + 300,
            }
            session.modified = True

            email_sent = send_email_otp(email, otp_code)
            if email_sent:
                flash(f"6-digit OTP sent to {email} (valid for 5 minutes).", "success")
            else:
                flash(f"Could not send email OTP. Check SMTP settings or use Demo OTP: {otp_code}", "warning")

            return render_template(
                "register.html",
                otp_sent=True,
                form_data={
                    "name": name,
                    "phone": phone,
                    "email": email,
                    "address": address,
                    "landmark": landmark,
                    "pincode": pincode,
                },
            )

        elif step == "verify_otp":
            entered_otp = request.form.get("otp", "").strip()
            pending = session.get("pending_registration")

            if not pending:
                flash("OTP session expired. Please fill out the registration form again.", "warning")
                return redirect(url_for("register"))

            if time.time() > pending["expires_at"]:
                session.pop("pending_registration", None)
                session.modified = True
                flash("OTP has expired. Please request a new OTP.", "danger")
                return redirect(url_for("register"))

            if entered_otp != pending["otp"]:
                flash("Invalid OTP. Please try again.", "danger")
                return render_template(
                    "register.html",
                    otp_sent=True,
                    form_data={
                        "name": pending["name"],
                        "phone": pending["phone"],
                        "email": pending["email"],
                        "address": pending["address"],
                        "landmark": pending.get("landmark", ""),
                        "pincode": pending.get("pincode", ""),
                    },
                )

            db = get_db()
            try:
                db.execute(
                    """INSERT INTO users
                       (name, email, password_hash, phone, address, landmark, pincode)
                       VALUES (?, ?, ?, ?, ?, ?, ?)""",
                    (
                        pending["name"],
                        pending["email"],
                        pending["password_hash"],
                        pending["phone"],
                        pending["address"],
                        pending.get("landmark", ""),
                        pending.get("pincode", ""),
                    ),
                )
                db.commit()
                session.pop("pending_registration", None)
                session.modified = True
                flash("Email verified and account created! Please log in with Email OTP.", "success")
                return redirect(url_for("login"))
            except sqlite3.IntegrityError:
                flash("An account with this email already exists.", "warning")
                return redirect(url_for("register"))

    return render_template("register.html", otp_sent=False, form_data={})


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        step = request.form.get("step", "send_otp")

        if step == "send_otp":
            email = request.form.get("email", "").strip().lower()
            if not email:
                flash("Please enter your email address.", "danger")
                return render_template("login.html", otp_sent=False, email="")

            user = get_db().execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()
            if not user:
                flash("No account found with this email. Please register first.", "warning")
                return render_template("login.html", otp_sent=False, email=email)

            otp_code = f"{random.randint(100000, 999999)}"
            session["pending_login"] = {
                "user_id": user["id"],
                "email": email,
                "otp": otp_code,
                "expires_at": time.time() + 300,
            }
            session.modified = True

            email_sent = send_email_otp(email, otp_code)
            if email_sent:
                flash(f"Login OTP sent to {email} (valid for 5 minutes).", "success")
            else:
                flash(f"Could not send email OTP. Check SMTP settings or use Demo OTP: {otp_code}", "warning")

            return render_template("login.html", otp_sent=True, email=email)

        elif step == "verify_otp":
            entered_otp = request.form.get("otp", "").strip()
            pending = session.get("pending_login")

            if not pending:
                flash("Login OTP session expired. Please enter your email again.", "warning")
                return redirect(url_for("login"))

            if time.time() > pending["expires_at"]:
                session.pop("pending_login", None)
                session.modified = True
                flash("Login OTP has expired. Please request a new OTP.", "danger")
                return redirect(url_for("login"))

            if entered_otp != pending["otp"]:
                flash("Invalid OTP. Please try again.", "danger")
                return render_template("login.html", otp_sent=True, email=pending["email"])

            user = get_db().execute("SELECT * FROM users WHERE id = ?", (pending["user_id"],)).fetchone()
            session.pop("pending_login", None)
            session.modified = True

            if not user:
                flash("User account not found.", "danger")
                return redirect(url_for("login"))

            session["user_id"] = user["id"]
            flash(f"Welcome back, {user['name']}!", "success")
            nxt = request.args.get("next") or url_for("index")
            return redirect(nxt)

    return render_template("login.html", otp_sent=False, email="")


@app.route("/logout")
def logout():
    session.pop("user_id", None)
    flash("Logged out.", "info")
    return redirect(url_for("index"))


@app.route("/profile", methods=["GET", "POST"])
@login_required
def profile():
    db = get_db()
    user = current_user()
    if request.method == "POST":
        name = request.form.get("name", "").strip() or user["name"]
        address = request.form.get("address", "").strip()
        landmark = request.form.get("landmark", "").strip()
        pincode = request.form.get("pincode", "").strip()
        db.execute(
            "UPDATE users SET name = ?, address = ?, landmark = ?, pincode = ? WHERE id = ?",
            (name, address, landmark, pincode, user["id"]),
        )
        db.commit()
        flash("Address details updated. (Email and Mobile Number cannot be changed.)", "success")
        return redirect(url_for("profile"))
    return render_template("profile.html", user=user)


@app.route("/admin", methods=["GET", "POST"])
@admin_required
def admin_panel():
    db = get_db()
    if request.method == "POST":
        action = request.form.get("action")
        if action == "add_product":
            uploaded_file = request.files.get("image_file")
            if uploaded_file and uploaded_file.filename:
                img_path = save_uploaded_image(uploaded_file)
                if not img_path:
                    flash("Unsupported image format. Use PNG, JPG, JPEG, WEBP, or GIF.", "danger")
                    return redirect(url_for("admin_panel"))
            else:
                img_path = (
                    request.form.get("image_url", "").strip()
                    or "https://placehold.co/400x300/f1f5f9/0f172a?text=Product"
                )

            db.execute(
                """INSERT INTO products
                   (name, brand, category, price, mrp, stock, rating, image_url, description, specs)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    request.form["name"].strip(),
                    request.form["brand"].strip(),
                    request.form["category"].strip(),
                    float(request.form["price"]),
                    float(request.form["mrp"]),
                    int(request.form["stock"]),
                    float(request.form.get("rating") or 4.0),
                    img_path,
                    request.form["description"].strip(),
                    request.form["specs"].strip(),
                ),
            )
            db.commit()
            flash("New product added.", "success")

        elif action == "update_product":
            pid = int(request.form["product_id"])
            db.execute(
                "UPDATE products SET price = ?, stock = ? WHERE id = ?",
                (float(request.form["price"]), int(request.form["stock"]), pid),
            )
            db.commit()
            flash("Product price and stock updated.", "success")

        elif action == "delete_product":
            pid = int(request.form["product_id"])
            db.execute("DELETE FROM products WHERE id = ?", (pid,))
            db.commit()
            flash("Product deleted.", "info")

        elif action == "update_order_status":
            oid = int(request.form["order_id"])
            status = request.form["status"]
            db.execute("UPDATE orders SET status = ? WHERE id = ?", (status, oid))
            db.commit()
            flash("Order status updated.", "success")

        return redirect(url_for("admin_panel"))

    products = db.execute("SELECT * FROM products ORDER BY id DESC").fetchall()
    orders = db.execute(
        """SELECT o.*, u.phone AS user_phone, u.email AS user_email
           FROM orders o LEFT JOIN users u ON o.user_id = u.id
           ORDER BY o.id DESC"""
    ).fetchall()
    customers = db.execute(
        """SELECT u.id, u.name, u.email, u.phone, u.address, u.landmark, u.pincode, u.role,
                  COUNT(o.id) AS total_orders
           FROM users u
           LEFT JOIN orders o ON u.id = o.user_id
           GROUP BY u.id
           ORDER BY u.id DESC"""
    ).fetchall()
    return render_template("admin.html", products=products, orders=orders, customers=customers)


with app.app_context():
    init_db()

if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    local_ip = get_local_ip()
    print(f"Local URL:   http://127.0.0.1:{port}")
    print(f"Network URL: http://{local_ip}:{port}")
    app.run(host="0.0.0.0", port=port, debug=True)