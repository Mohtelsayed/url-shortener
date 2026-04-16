import os
import sqlite3
from datetime import datetime, timedelta
from urllib.parse import urlparse

from flask import Flask, g, jsonify, redirect, render_template, request

from database import close_db, get_db, init_db
from shortener import generate_short_code

DEFAULT_TTL_HOURS = int(os.environ.get("DEFAULT_TTL_HOURS", 24))
MAX_URL_LENGTH = int(os.environ.get("MAX_URL_LENGTH", 2048))
CLEANUP_INTERVAL = int(os.environ.get("CLEANUP_INTERVAL", 100))
MAX_COLLISION_RETRIES = 10

app = Flask(__name__)
app.config["DATABASE_PATH"] = os.environ.get(
    "DATABASE_PATH", os.path.join(app.root_path, "urls.db")
)

_request_count = 0


@app.teardown_appcontext
def teardown_db(exception):
    close_db(exception)


@app.before_request
def maybe_cleanup():
    global _request_count
    _request_count += 1
    if _request_count % CLEANUP_INTERVAL == 0:
        db = get_db(app.config["DATABASE_PATH"])
        db.execute("DELETE FROM urls WHERE expires_at < ?", (datetime.utcnow(),))
        db.commit()


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/api/shorten", methods=["POST"])
def shorten():
    if not request.is_json:
        return jsonify({"error": "Request must be JSON"}), 400

    data = request.get_json()
    url = data.get("url", "").strip()
    ttl_hours = data.get("ttl_hours", DEFAULT_TTL_HOURS)

    if not url:
        return jsonify({"error": "URL is required"}), 400

    if len(url) > MAX_URL_LENGTH:
        return jsonify({"error": f"URL must be under {MAX_URL_LENGTH} characters"}), 400

    try:
        ttl_hours = float(ttl_hours)
        if ttl_hours <= 0:
            return jsonify({"error": "TTL must be a positive number"}), 400
    except (TypeError, ValueError):
        return jsonify({"error": "TTL must be a positive number"}), 400

    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        return jsonify({"error": "Invalid URL. Please provide a full URL starting with http:// or https://"}), 400

    db = get_db(app.config["DATABASE_PATH"])
    expires_at = datetime.utcnow() + timedelta(hours=ttl_hours)

    for attempt in range(MAX_COLLISION_RETRIES):
        hash_input = url if attempt == 0 else f"{url}#{attempt}"
        short_code = generate_short_code(hash_input)

        existing = db.execute(
            "SELECT original_url, click_count FROM urls WHERE short_code = ?",
            (short_code,),
        ).fetchone()

        if existing is None:
            db.execute(
                "INSERT INTO urls (short_code, original_url, expires_at) VALUES (?, ?, ?)",
                (short_code, url, expires_at),
            )
            db.commit()
            return jsonify({
                "short_url": request.host_url + short_code,
                "short_code": short_code,
                "expires_at": expires_at.isoformat(),
                "is_new": True,
            })

        if existing["original_url"] == url:
            db.execute(
                "UPDATE urls SET expires_at = ? WHERE short_code = ?",
                (expires_at, short_code),
            )
            db.commit()
            return jsonify({
                "short_url": request.host_url + short_code,
                "short_code": short_code,
                "expires_at": expires_at.isoformat(),
                "is_new": False,
            })

    return jsonify({"error": "Unable to generate a unique short code. Please try again."}), 500


@app.route("/api/stats/<short_code>")
def stats(short_code):
    db = get_db(app.config["DATABASE_PATH"])
    row = db.execute(
        "SELECT short_code, original_url, created_at, expires_at, click_count FROM urls WHERE short_code = ?",
        (short_code,),
    ).fetchone()

    if row is None:
        return jsonify({"error": "Short URL not found"}), 404

    is_expired = datetime.utcnow() > row["expires_at"]
    return jsonify({
        "short_code": row["short_code"],
        "original_url": row["original_url"],
        "created_at": row["created_at"].isoformat() if isinstance(row["created_at"], datetime) else row["created_at"],
        "expires_at": row["expires_at"].isoformat() if isinstance(row["expires_at"], datetime) else row["expires_at"],
        "click_count": row["click_count"],
        "is_expired": is_expired,
    })


@app.route("/<short_code>")
def redirect_url(short_code):
    db = get_db(app.config["DATABASE_PATH"])
    row = db.execute(
        "SELECT original_url, expires_at FROM urls WHERE short_code = ?",
        (short_code,),
    ).fetchone()

    if row is None:
        return render_template("index.html", error="Link not found"), 404

    if datetime.utcnow() > row["expires_at"]:
        return render_template("index.html", error="This link has expired"), 410

    db.execute(
        "UPDATE urls SET click_count = click_count + 1 WHERE short_code = ?",
        (short_code,),
    )
    db.commit()
    return redirect(row["original_url"], code=302)


with app.app_context():
    init_db(app.config["DATABASE_PATH"])

if __name__ == "__main__":
    app.run(debug=True)
