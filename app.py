import os, re, secrets, sqlite3
from functools import wraps
from flask import Flask, render_template, request, redirect, session, url_for, jsonify
from werkzeug.security import generate_password_hash, check_password_hash
from dotenv import load_dotenv
import anthropic

load_dotenv(override=True)
os.environ.pop("ANTHROPIC_AUTH_TOKEN", None)
app = Flask(__name__)
app.secret_key = os.getenv("SECRET_KEY") or secrets.token_hex(32)
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
MODEL = "claude-sonnet-5-6"

SYSTEM = """You are Medidrop, a health education assistant for users in Ghana.
You are not a doctor and cannot diagnose. Use simple English.
Ask about age, pregnancy, how long symptoms have lasted, other conditions,
medicines and allergies when relevant. Explain possible causes as possibilities,
safe self-care, and warning signs. Remember malaria and typhoid need testing.
Do not give prescription doses or children's medicine doses.
If symptoms could be an emergency or need same-day care, begin your reply with
[EMERGENCY] and tell them to go to hospital now, or call 112."""

# Backup check that works even if the AI is wrong or offline
DANGER = re.compile(
    r"chest pain|can'?t breathe|cannot breathe|difficulty breathing|unconscious|"
    r"fainted|seizure|convuls|severe bleeding|heavy bleeding|vomiting blood|"
    r"stiff neck|stroke|face (is )?droop|snake ?bite|poison|overdose|suicid|"
    r"kill myself", re.I)


def db():
    con = sqlite3.connect("users.db")
    con.execute("CREATE TABLE IF NOT EXISTS users(name TEXT PRIMARY KEY, pw TEXT)")
    return con


def login_required(view):
    @wraps(view)
    def wrapper(*args, **kwargs):
        if "user" not in session:
            return redirect(url_for("login"))
        return view(*args, **kwargs)
    return wrapper


@app.route("/login", methods=["GET", "POST"])
def login():
    error = None
    if request.method == "POST":
        name = request.form.get("name", "").strip().lower()
        pw = request.form.get("password", "")
        con = db()
        row = con.execute("SELECT pw FROM users WHERE name=?", (name,)).fetchone()
        if request.form.get("action") == "register":
            if not name or len(pw) < 8:
                error = "Enter a username and a password of 8 or more characters."
            elif row:
                error = "That username is taken."
            else:
                with con:
                    con.execute("INSERT INTO users VALUES(?,?)",
                                (name, generate_password_hash(pw)))
                session["user"] = name
        elif row and check_password_hash(row[0], pw):
            session["user"] = name
        else:
            error = "Wrong username or password."
        con.close()
        if "user" in session and not error:
            return redirect(url_for("home"))
    return render_template("login.html", error=error)


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))


@app.route("/")
@login_required
def home():
    return render_template("chat.html", user=session["user"])


@app.route("/chat", methods=["POST"])
@login_required
def chat():
    history = (request.get_json(silent=True) or {}).get("history", [])[-19:]
    if not history:
        return jsonify(reply="Please type a message.", emergency=False)
    last = history[-1]["content"]
    danger = bool(DANGER.search(last))
    try:
        res = anthropic.Anthropic(api_key=os.environ["ANTHROPIC_API_KEY"]).messages.create(
            model=MODEL, max_tokens=4000, system=SYSTEM, messages=history)
        text = "".join(b.text for b in res.content if b.type == "text")
        danger = danger or "[EMERGENCY]" in text
        text = text.replace("[EMERGENCY]", "").strip()
    except Exception as e:
        print("AI error:", e)
        return jsonify(error="The assistant is unavailable. If you feel very "
                       "unwell, go to a hospital or call 112.", emergency=danger)
    return jsonify(reply=text, emergency=danger)


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000)
