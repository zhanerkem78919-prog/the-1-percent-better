import os
import sqlite3
import hmac
from functools import wraps
from pathlib import Path
from flask import Flask, render_template, request, redirect, url_for, flash, session, abort

BASE_DIR = Path(__file__).resolve().parent
DATABASE = BASE_DIR / "database.db"

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "local-development-key-change-me")

# Қосымша опциялардың бағасы серверде сақталады.
OPTIONS = {
    "tracker": ("PDF бақылау парағы", 200),
    "weekly": ("Жеке апталық жоспар", 400),
    "reminder": ("Еске салғыш жоспары", 150),
}

INITIAL_TASKS = [
    ("Кітап оқуды бастау", "Білім", "Күн сайын 10 минут кітап оқып, жаңа ойды жазып отырыңыз.", "Оқу әдетін қалыптастыруға арналған шағын тапсырма.", 500),
    ("Таңғы сергектік", "Денсаулық", "Күніңізді 10 минуттық жеңіл сергіту жаттығуымен бастаңыз.", "Белсенді күн тәртібін қалыптастыруға көмектеседі.", 450),
    ("Жаңа сөз үйрену", "Білім", "Күн сайын 5 жаңа сөз үйреніп, оларды сөйлемде қолданыңыз.", "Сөздік қорды біртіндеп дамытуға арналған тапсырма.", 350),
    ("Цифрлық үзіліс", "Әдеттер", "Күніне 30 минут телефонсыз уақыт өткізіңіз.", "Назарды маңызды істерге бағыттауға көмектеседі.", 400),
    ("Алғыс күнделігі", "Өзін-өзі дамыту", "Күн сайын ризашылық білдіретін 3 нәрсені жазып қойыңыз.", "Позитивті ойлау мен өзін бақылауды дамытуға арналған.", 300),
    ("Жаңа дағдыға 15 минут", "Өзін-өзі дамыту", "Өзіңіз қызығатын жаңа дағдыға 15 минут бөліңіз.", "Үздіксіз үйрену дағдысын қалыптастырады.", 550),
    ("Бөлмені реттеу", "Әдеттер", "Өз кеңістігіңізді 10 минут ретке келтіріңіз.", "Ұйымшылдық пен жауапкершілікті дамытуға көмектеседі.", 250),
    ("Күн қорытындысы", "Өзін-өзі дамыту", "Кешке бүгінгі жетістігіңіз бен ертеңгі мақсатыңызды жазыңыз.", "Өз прогресіңізді байқауға арналған шағын тәжірибе.", 300),
]

def get_db():
    conn = sqlite3.connect(DATABASE)
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    with get_db() as db:
        db.execute("""
            CREATE TABLE IF NOT EXISTS tasks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                title TEXT NOT NULL,
                category TEXT NOT NULL,
                short_description TEXT NOT NULL,
                description TEXT NOT NULL,
                price INTEGER NOT NULL CHECK(price >= 0)
            )
        """)
        db.execute("""
            CREATE TABLE IF NOT EXISTS applications (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                task_title TEXT NOT NULL,
                customer_name TEXT NOT NULL,
                contact TEXT NOT NULL,
                comment TEXT,
                selected_options TEXT,
                total_price INTEGER NOT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        count = db.execute("SELECT COUNT(*) FROM tasks").fetchone()[0]
        if count == 0:
            db.executemany("""
                INSERT INTO tasks (title, category, short_description, description, price)
                VALUES (?, ?, ?, ?, ?)
            """, INITIAL_TASKS)

def admin_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if not session.get("admin_logged_in"):
            flash("Бұл бөлімге кіру үшін әкімші ретінде кіріңіз.", "error")
            return redirect(url_for("admin_login"))
        return view(*args, **kwargs)
    return wrapped

@app.route("/")
def index():
    search = request.args.get("q", "").strip()
    category = request.args.get("category", "").strip()
    sort = request.args.get("sort", "default")

    sql = "SELECT * FROM tasks WHERE 1=1"
    params = []
    if search:
        sql += " AND title LIKE ?"
        params.append(f"%{search}%")
    if category:
        sql += " AND category = ?"
        params.append(category)

    order_options = {
        "price_asc": "price ASC",
        "price_desc": "price DESC",
        "name": "title COLLATE NOCASE ASC",
        "default": "id ASC"
    }
    sql += " ORDER BY " + order_options.get(sort, "id ASC")

    with get_db() as db:
        tasks = db.execute(sql, params).fetchall()
        categories = db.execute("SELECT DISTINCT category FROM tasks ORDER BY category").fetchall()

    return render_template("index.html", tasks=tasks, categories=categories,
                           search=search, selected_category=category, sort=sort)

@app.route("/task/<int:task_id>", methods=["GET", "POST"])
def task_detail(task_id):
    with get_db() as db:
        task = db.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone()
    if task is None:
        abort(404)

    if request.method == "POST":
        name = request.form.get("name", "").strip()
        contact = request.form.get("contact", "").strip()
        comment = request.form.get("comment", "").strip()
        selected = request.form.getlist("options")

        errors = []
        if len(name) < 2 or len(name) > 80:
            errors.append("Атыңыз кемінде 2 таңбадан тұруы керек.")
        if len(contact) < 5 or len(contact) > 120:
            errors.append("Байланыс дерегін дұрыс енгізіңіз.")
        if len(comment) > 500:
            errors.append("Түсіндірме 500 таңбадан аспауы керек.")
        if any(option not in OPTIONS for option in selected):
            errors.append("Таңдалған қосымша опция дұрыс емес.")

        if errors:
            for error in errors:
                flash(error, "error")
            return render_template("detail.html", task=task, options=OPTIONS)

        # Баға браузерден алынбайды: Python сервері қайта есептейді.
        total = task["price"] + sum(OPTIONS[key][1] for key in set(selected))
        option_names = ", ".join(OPTIONS[key][0] for key in set(selected)) or "Қосымша опция жоқ"

        with get_db() as db:
            db.execute("""
                INSERT INTO applications
                (task_title, customer_name, contact, comment, selected_options, total_price)
                VALUES (?, ?, ?, ?, ?, ?)
            """, (task["title"], name, contact, comment, option_names, total))

        flash(f"Өтініміңіз қабылданды! Есептелген жалпы сома: {total} ₸.", "success")
        return redirect(url_for("task_detail", task_id=task_id))

    return render_template("detail.html", task=task, options=OPTIONS)

@app.errorhandler(404)
def not_found(error):
    return render_template("404.html"), 404

@app.route("/admin/login", methods=["GET", "POST"])
def admin_login():
    if request.method == "POST":
        password = request.form.get("password", "")
        admin_password = os.environ.get("ADMIN_PASSWORD", "")
        if admin_password and hmac.compare_digest(password, admin_password):
            session["admin_logged_in"] = True
            return redirect(url_for("admin"))
        flash("Құпиясөз қате немесе ADMIN_PASSWORD орнатылмаған.", "error")
    return render_template("login.html")

@app.route("/admin/logout")
def admin_logout():
    session.clear()
    flash("Әкімші аккаунтынан шықтыңыз.", "success")
    return redirect(url_for("index"))

@app.route("/admin", methods=["GET", "POST"])
@admin_required
def admin():
    if request.method == "POST":
        title = request.form.get("title", "").strip()
        category = request.form.get("category", "").strip()
        short_description = request.form.get("short_description", "").strip()
        description = request.form.get("description", "").strip()
        price_text = request.form.get("price", "").strip()

        try:
            price = int(price_text)
        except ValueError:
            price = -1

        if not all([title, category, short_description, description]) or len(title) > 100 or price < 0:
            flash("Барлық өрісті дұрыс толтырыңыз. Баға 0 немесе одан жоғары бүтін сан болуы керек.", "error")
        else:
            with get_db() as db:
                db.execute("""
                    INSERT INTO tasks (title, category, short_description, description, price)
                    VALUES (?, ?, ?, ?, ?)
                """, (title, category, short_description, description, price))
            flash("Жаңа тапсырма каталогқа қосылды.", "success")
            return redirect(url_for("admin"))

    with get_db() as db:
        tasks = db.execute("SELECT * FROM tasks ORDER BY id DESC").fetchall()
        applications = db.execute("SELECT * FROM applications ORDER BY created_at DESC").fetchall()
    return render_template("admin.html", tasks=tasks, applications=applications)

if __name__ == "__main__":
    init_db()
    app.run(host="0.0.0.0", port=5000, debug=True)