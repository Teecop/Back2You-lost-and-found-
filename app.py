from flask import Flask, render_template, request, redirect, url_for, flash, session, jsonify
from flask_mail import Mail, Message
from flask_socketio import SocketIO, join_room, emit
from werkzeug.security import generate_password_hash
from werkzeug.utils import secure_filename
import os
import uuid
import re
import numpy as np

from config import (
    MAIL_SERVER,
    MAIL_PORT,
    MAIL_USE_TLS,
    MAIL_USERNAME,
    MAIL_PASSWORD,
    UNIVERSITY_EMAIL_DOMAIN
)

from models import create_user, verify_user, user_exists
from db import init_db, get_db_connection
# NEW
import model_manager

app = Flask(__name__)
app.config["SECRET_KEY"] = "secret123"
socketio = SocketIO(app, cors_allowed_origins="*")

UPLOAD_FOLDER = "static/uploads"
ALLOWED_EXTENSIONS = {"png", "jpg", "jpeg", "gif"}
app.config["UPLOAD_FOLDER"] = UPLOAD_FOLDER
os.makedirs(UPLOAD_FOLDER, exist_ok=True)

app.config["MAIL_SERVER"] = MAIL_SERVER
app.config["MAIL_PORT"] = MAIL_PORT
app.config["MAIL_USE_TLS"] = MAIL_USE_TLS
app.config["MAIL_USERNAME"] = MAIL_USERNAME
app.config["MAIL_PASSWORD"] = MAIL_PASSWORD
mail = Mail(app)

def allowed_file(filename):
    return "." in filename and filename.rsplit(".", 1)[1].lower() in ALLOWED_EXTENSIONS

def send_verification_email(email, token):
    verify_link = url_for("verify_email", token=token, _external=True)
    msg = Message(subject="Back2You – Verify Your Email", sender=MAIL_USERNAME, recipients=[email])
    msg.body = f"Please verify your email:\n{verify_link}"
    mail.send(msg)

def send_match_email(to_email, your_item_title, matched_item_title, match_id):
    try:
        chat_link = url_for("chat_page", match_id=match_id, _external=True)
        msg = Message(subject="Back2You – Potential Match Found!", sender=MAIL_USERNAME, recipients=[to_email])
        msg.body = f"Your item '{your_item_title}' matched with '{matched_item_title}'.\nChat here: {chat_link}"
        mail.send(msg)
    except Exception as e:
        print(f"[Email error] {e}")

# ── CLIP-based matching ──────────────────────────────────────────────────────

def cosine_similarity(a, b):
    """Compute cosine similarity between two vectors."""
    a = a.flatten().astype(np.float32)
    b = b.flatten().astype(np.float32)
    denom = np.linalg.norm(a) * np.linalg.norm(b)
    if denom == 0:
        return 0.0
    return float(np.dot(a, b) / denom)

def compute_clip_score(title1, desc1, img_path1, title2, desc2, img_path2):
    """
    Delegate scoring to model_manager — works with CLIP or B2U AI 1.0
    depending on what the admin has selected.
    """
    return model_manager.compute_match_score(
        title1, desc1, img_path1,
        title2, desc2, img_path2
    )

# ── Match finding ────────────────────────────────────────────────────────────

def find_and_create_matches(new_item_id, new_item_type, new_title, new_desc, new_user_id):
    opposite_type = "found" if new_item_type == "lost" else "lost"
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("""
        SELECT items.*, users.email AS poster_email
        FROM items LEFT JOIN users ON items.user_id = users.id
        WHERE items.item_type = ? AND items.user_id != ?
    """, (opposite_type, new_user_id))
    candidates = cursor.fetchall()

    # Get image for the new item
    cursor.execute("SELECT image_path FROM item_images WHERE item_id=? LIMIT 1", (new_item_id,))
    new_img_row = cursor.fetchone()
    new_img_path = new_img_row["image_path"] if new_img_row else None

    for candidate in candidates:
        cursor.execute("""
            SELECT id FROM matches
            WHERE (lost_item_id=? AND found_item_id=?) OR (lost_item_id=? AND found_item_id=?)
        """, (new_item_id, candidate["id"], candidate["id"], new_item_id))
        if cursor.fetchone():
            continue

        # Get image for the candidate item
        cursor.execute("SELECT image_path FROM item_images WHERE item_id=? LIMIT 1", (candidate["id"],))
        cand_img_row = cursor.fetchone()
        cand_img_path = cand_img_row["image_path"] if cand_img_row else None

        score = compute_clip_score(
            new_title, new_desc, new_img_path,
            candidate["title"], candidate["description"], cand_img_path
        )
        print(f"[Match] {new_item_id} vs {candidate['id']} CLIP score={score:.4f}")

        # Threshold: 0.5 (50%) — adjust as needed
        if score >= 0.5:
            lost_id, found_id = (new_item_id, candidate["id"]) if new_item_type == "lost" else (candidate["id"], new_item_id)
            cursor.execute("INSERT INTO matches (lost_item_id, found_item_id, match_score) VALUES (?,?,?)",
                           (lost_id, found_id, score))
            match_id = cursor.lastrowid
            conn.commit()
            print(f"[Match Created] match_id={match_id} score={score:.4f}")
            send_match_email(candidate["poster_email"], candidate["title"], new_title, match_id)
            cursor.execute("SELECT email FROM users WHERE id=?", (new_user_id,))
            nu = cursor.fetchone()
            if nu:
                send_match_email(nu["email"], new_title, candidate["title"], match_id)
    conn.close()

# ── Routes ───────────────────────────────────────────────────────────────────

@app.route("/", methods=["GET", "POST"])
def register_page():
    if request.method == "POST":
        email = request.form["email"]
        password = request.form["password"]
        if not email.endswith(UNIVERSITY_EMAIL_DOMAIN):
            flash("Only university email allowed", "error")
            return redirect(url_for("register_page"))
        if user_exists(email):
            flash("User already exists. Please login.", "error")
            return redirect(url_for("login"))
        token = create_user(email, generate_password_hash(password))
        send_verification_email(email, token)
        flash("Registration successful! Please verify your email.", "success")
        return redirect(url_for("login"))
    return render_template("register.html")

@app.route("/login", methods=["GET", "POST"])
def login():
    if "user_id" in session:
        return redirect(url_for("dashboard"))
    if request.method == "POST":
        result = verify_user(request.form["email"], request.form["password"])
        if result == "NOT_VERIFIED":
            flash("Please verify your email before logging in", "error")
        elif result is not None:
            session["user_id"]    = int(result["id"])
            session["user_email"] = result["email"]
            session["username"]   = result["email"].split("@")[0].upper()
            session["is_admin"]   = bool(result["is_admin"])
            if session["is_admin"]:
                return redirect(url_for("admin_dashboard"))
            return redirect(url_for("dashboard"))
        else:
            flash("Invalid email or password", "error")
    return render_template("login.html")

@app.route("/dashboard")
def dashboard():
    if "user_id" not in session:
        return redirect(url_for("login"))
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("""
        SELECT items.*, item_images.image_path FROM items
        LEFT JOIN item_images ON items.id = item_images.item_id
        WHERE items.status = 'approved'
        GROUP BY items.id ORDER BY items.created_at DESC
    """)
    items = cursor.fetchall()
    cursor.execute("""
        SELECT * FROM items WHERE user_id=? AND status='pending' ORDER BY created_at DESC
    """, (session["user_id"],))
    pending_own = cursor.fetchall()
    cursor.execute("""
        SELECT COUNT(*) as cnt FROM matches
        JOIN items AS li ON matches.lost_item_id  = li.id
        JOIN items AS fi ON matches.found_item_id = fi.id
        WHERE li.user_id=? OR fi.user_id=?
    """, (session["user_id"], session["user_id"]))
    chat_count = cursor.fetchone()["cnt"]
    conn.close()
    return render_template("dashboard.html", email=session["user_email"], items=items, chat_count=chat_count, pending_own=pending_own)

@app.route("/lost")
def lost_items():
    if "user_id" not in session:
        return redirect(url_for("login"))
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("""
        SELECT items.*, item_images.image_path FROM items
        LEFT JOIN item_images ON items.id = item_images.item_id
        WHERE items.item_type='lost' AND items.status='approved' GROUP BY items.id ORDER BY items.created_at DESC
    """)
    items = cursor.fetchall()
    conn.close()
    return render_template("lost.html", items=items)

@app.route("/found")
def found_items():
    if "user_id" not in session:
        return redirect(url_for("login"))
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("""
        SELECT items.*, item_images.image_path FROM items
        LEFT JOIN item_images ON items.id = item_images.item_id
        WHERE items.item_type='found' AND items.status='approved' GROUP BY items.id ORDER BY items.created_at DESC
    """)
    items = cursor.fetchall()
    conn.close()
    return render_template("found.html", items=items)

@app.route("/post-item", methods=["POST"])
def post_item():
    if "user_id" not in session:
        return redirect(url_for("login"))
    item_type   = request.form["item_type"]
    title       = request.form["title"]
    description = request.form["description"]
    files       = request.files.getlist("images")
    if len(files) < 1 or len(files) > 5:
        flash("Upload between 1 and 5 images", "error")
        return redirect(url_for("dashboard"))
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("INSERT INTO items (user_id, item_type, title, description, status) VALUES (?,?,?,?,?)",
                   (session["user_id"], item_type, title, description, "pending"))
    item_id = cursor.lastrowid
    for file in files:
        if file and allowed_file(file.filename):
            ext = file.filename.rsplit(".", 1)[1].lower()
            filename = f"{uuid.uuid4()}.{ext}"
            file.save(os.path.join(app.config["UPLOAD_FOLDER"], filename))
            cursor.execute("INSERT INTO item_images (item_id, image_path) VALUES (?,?)",
                           (item_id, f"uploads/{filename}"))
    conn.commit()
    conn.close()
    flash("Item submitted for review! It will appear once approved by an admin.", "success")
    find_and_create_matches(item_id, item_type, title, description, session["user_id"])
    return redirect(url_for("dashboard"))

@app.route("/chats")
def chats_page():
    if "user_id" not in session:
        return redirect(url_for("login"))
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("""
        SELECT matches.*,
               li.title AS lost_title,  li.user_id AS lost_user_id,
               fi.title AS found_title, fi.user_id AS found_user_id,
               lu.email AS lost_email,  fu.email AS found_email
        FROM matches
        JOIN items AS li ON matches.lost_item_id  = li.id
        JOIN items AS fi ON matches.found_item_id = fi.id
        JOIN users AS lu ON li.user_id = lu.id
        JOIN users AS fu ON fi.user_id = fu.id
        WHERE li.user_id=? OR fi.user_id=?
        ORDER BY matches.created_at DESC
    """, (session["user_id"], session["user_id"]))
    matches = cursor.fetchall()
    conn.close()
    return render_template("chats.html", matches=matches)

@app.route("/chat/<int:match_id>")
def chat_page(match_id):
    if "user_id" not in session:
        return redirect(url_for("login"))
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("""
        SELECT matches.*,
               li.title AS lost_title,  li.user_id AS lost_user_id,
               fi.title AS found_title, fi.user_id AS found_user_id,
               lu.email AS lost_email,  fu.email AS found_email
        FROM matches
        JOIN items AS li ON matches.lost_item_id  = li.id
        JOIN items AS fi ON matches.found_item_id = fi.id
        JOIN users AS lu ON li.user_id = lu.id
        JOIN users AS fu ON fi.user_id = fu.id
        WHERE matches.id=?
    """, (match_id,))
    match = cursor.fetchone()
    if not match:
        flash("Chat not found.", "error")
        conn.close()
        return redirect(url_for("chats_page"))

    current_uid  = int(session["user_id"])
    lost_uid     = int(match["lost_user_id"])
    found_uid    = int(match["found_user_id"])

    if current_uid not in (lost_uid, found_uid):
        flash("You are not part of this chat.", "error")
        conn.close()
        return redirect(url_for("chats_page"))

    if current_uid == lost_uid:
        other_username = match["found_email"].split("@")[0].upper()
        your_item      = match["lost_title"]
        other_item     = match["found_title"]
    else:
        other_username = match["lost_email"].split("@")[0].upper()
        your_item      = match["found_title"]
        other_item     = match["lost_title"]

    cursor.execute("""
        SELECT messages.*, users.email AS sender_email
        FROM messages JOIN users ON messages.sender_id = users.id
        WHERE messages.match_id=? ORDER BY messages.created_at ASC
    """, (match_id,))
    messages = cursor.fetchall()
    conn.close()
    return render_template("chat.html", match_id=match_id,
                           other_username=other_username,
                           your_item=your_item, other_item=other_item,
                           messages=messages)

@socketio.on("join")
def on_join(data):
    join_room(str(data["room"]))

@socketio.on("send_message")
def on_message(data):
    if "user_id" not in session:
        return
    message = data["message"].strip()
    if not message:
        return
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("INSERT INTO messages (match_id, sender_id, message) VALUES (?,?,?)",
                   (data["match_id"], session["user_id"], message))
    conn.commit()
    conn.close()
    emit("receive_message", {"username": session["username"], "message": message}, room=str(data["match_id"]))

@socketio.on("typing")
def on_typing(data):
    emit("user_typing", {"username": session.get("username")}, room=str(data["room"]), include_self=False)

@socketio.on("stop_typing")
def on_stop_typing(data):
    emit("user_stopped_typing", {"username": session.get("username")}, room=str(data["room"]), include_self=False)

@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))

@app.route("/verify/<token>")
def verify_email(token):
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM users WHERE verification_token=?", (token,))
    user = cursor.fetchone()
    if not user:
        flash("Invalid or expired verification link", "error")
        conn.close()
        return redirect(url_for("login"))
    cursor.execute("UPDATE users SET verified=1, verification_token=NULL WHERE id=?", (user["id"],))
    conn.commit()
    conn.close()
    flash("Email verified successfully. You can now login.", "success")
    return redirect(url_for("login"))


# ── ADMIN ROUTES ─────────────────────────────────────────────────────────────

def admin_required(f):
    from functools import wraps
    @wraps(f)
    def decorated(*args, **kwargs):
        if "user_id" not in session or not session.get("is_admin"):
            flash("Admin access required.", "error")
            return redirect(url_for("login"))
        return f(*args, **kwargs)
    return decorated

@app.route("/admin")
@admin_required
def admin_dashboard():
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("""
        SELECT items.*, item_images.image_path, users.email AS poster_email
        FROM items
        LEFT JOIN item_images ON items.id = item_images.item_id
        LEFT JOIN users ON items.user_id = users.id
        WHERE items.status = 'pending'
        GROUP BY items.id ORDER BY items.created_at DESC
    """)
    pending_items = cursor.fetchall()

    cursor.execute("SELECT COUNT(*) as cnt FROM items WHERE status='approved'")
    approved_count = cursor.fetchone()["cnt"]
    cursor.execute("SELECT COUNT(*) as cnt FROM items WHERE status='pending'")
    pending_count = cursor.fetchone()["cnt"]
    cursor.execute("SELECT COUNT(*) as cnt FROM items WHERE status='rejected'")
    rejected_count = cursor.fetchone()["cnt"]
    cursor.execute("SELECT COUNT(*) as cnt FROM users")
    user_count = cursor.fetchone()["cnt"]
    cursor.execute("SELECT COUNT(*) as cnt FROM matches")
    match_count = cursor.fetchone()["cnt"]

    cursor.execute("""
        SELECT messages.*, users.email AS sender_email,
               matches.id AS match_id,
               li.title AS lost_title, fi.title AS found_title
        FROM messages
        JOIN users ON messages.sender_id = users.id
        JOIN matches ON messages.match_id = matches.id
        JOIN items AS li ON matches.lost_item_id = li.id
        JOIN items AS fi ON matches.found_item_id = fi.id
        ORDER BY messages.created_at DESC
        LIMIT 100
    """)
    all_messages = cursor.fetchall()

    cursor.execute("""
        SELECT matches.*, li.title AS lost_title, fi.title AS found_title,
               lu.email AS lost_email, fu.email AS found_email
        FROM matches
        JOIN items AS li ON matches.lost_item_id = li.id
        JOIN items AS fi ON matches.found_item_id = fi.id
        JOIN users AS lu ON li.user_id = lu.id
        JOIN users AS fu ON fi.user_id = fu.id
        ORDER BY matches.created_at DESC
    """)
    all_matches = cursor.fetchall()
    active_model = model_manager.get_active_model_name()
    conn.close()
    return render_template("admin.html",
        pending_items=pending_items,
        approved_count=approved_count,
        pending_count=pending_count,
        rejected_count=rejected_count,
        user_count=user_count,
        match_count=match_count,
        all_messages=all_messages,
        all_matches=all_matches,
        active_model=active_model,
    )

@app.route("/admin/item/<int:item_id>/approve", methods=["POST"])
@admin_required
def admin_approve_item(item_id):
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM items WHERE id=?", (item_id,))
    item = cursor.fetchone()
    if item:
        cursor.execute("UPDATE items SET status='approved' WHERE id=?", (item_id,))
        conn.commit()
        find_and_create_matches(item_id, item["item_type"], item["title"], item["description"], item["user_id"])
        flash(f"Item '{item['title']}' approved and live.", "success")
    conn.close()
    return redirect(url_for("admin_dashboard"))

@app.route("/admin/item/<int:item_id>/reject", methods=["POST"])
@admin_required
def admin_reject_item(item_id):
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("UPDATE items SET status='rejected' WHERE id=?", (item_id,))
    conn.commit()
    conn.close()
    flash("Item rejected.", "success")
    return redirect(url_for("admin_dashboard"))

@app.route("/admin/item/<int:item_id>/delete", methods=["POST"])
@admin_required
def admin_delete_item(item_id):
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("DELETE FROM item_images WHERE item_id=?", (item_id,))
    cursor.execute("DELETE FROM items WHERE id=?", (item_id,))
    conn.commit()
    conn.close()
    flash("Item deleted.", "success")
    return redirect(url_for("admin_dashboard"))

@app.route("/admin/chat/<int:match_id>")
@admin_required
def admin_view_chat(match_id):
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("""
        SELECT matches.*, li.title AS lost_title, fi.title AS found_title,
               lu.email AS lost_email, fu.email AS found_email
        FROM matches
        JOIN items AS li ON matches.lost_item_id = li.id
        JOIN items AS fi ON matches.found_item_id = fi.id
        JOIN users AS lu ON li.user_id = lu.id
        JOIN users AS fu ON fi.user_id = fu.id
        WHERE matches.id=?
    """, (match_id,))
    match = cursor.fetchone()
    cursor.execute("""
        SELECT messages.*, users.email AS sender_email
        FROM messages JOIN users ON messages.sender_id = users.id
        WHERE messages.match_id=? ORDER BY messages.created_at ASC
    """, (match_id,))
    messages = cursor.fetchall()
    conn.close()
    return render_template("admin_chat.html", match=match, messages=messages)

@app.route("/admin/set-model", methods=["POST"])
@admin_required
def admin_set_model():
    """Admin endpoint to switch between AI models."""
    chosen = request.form.get("model")
    if chosen not in ("clip", "b2u"):
        flash("Invalid model choice.", "error")
        return redirect(url_for("admin_dashboard"))
    try:
        model_manager.set_active_model(chosen)
        names = {"clip": "CLIP (OpenAI)", "b2u": "B2U AI 1.0"}
        flash(f"✅ AI Model switched to: {names[chosen]}", "success")
    except Exception as e:
        flash(f"Error switching model: {e}", "error")
    return redirect(url_for("admin_dashboard"))

@app.route("/admin/model-status")
@admin_required
def admin_model_status():
    """Returns current active model as JSON — for live UI updates."""
    from flask import jsonify
    active = model_manager.get_active_model_name()
    return jsonify({"active_model": active})

if __name__ == "__main__":
    init_db()

    # ✅ ADD THIS BLOCK (admin creation)
    conn = get_db_connection()
    cursor = conn.cursor()

    cursor.execute("SELECT * FROM users WHERE email=?", ("admin@admin.com",))
    admin = cursor.fetchone()

    if not admin:
        from werkzeug.security import generate_password_hash

        cursor.execute("""
            INSERT INTO users (email, password, is_admin, verified)
            VALUES (?, ?, ?, ?)
        """, (
            "admin@admin.com",
            generate_password_hash("admin123"),
            1,   # is_admin = True
            1    # verified = True
        ))

        conn.commit()
        print("✅ Admin user created: admin@admin.com / admin123")

    conn.close()
    # 🔥 END OF BLOCK

    socketio.run(app, host="0.0.0.0", port=5000, debug=True)