import os
import random
import math
import smtplib
import sqlite3
from email.mime.text import MIMEText
from fractions import Fraction

from flask import Flask, render_template, request, jsonify, session, redirect, url_for
from dotenv import load_dotenv

load_dotenv()

app = Flask(__name__)
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY", "dev-secret-change-this")

DB_PATH = os.path.join(os.path.dirname(__file__), "app.db")


# ---------- Database ----------

def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    conn = get_db()
    conn.execute(
        "CREATE TABLE IF NOT EXISTS settings (id INTEGER PRIMARY KEY, parent_email TEXT)"
    )
    conn.commit()
    conn.close()


def get_parent_email():
    conn = get_db()
    row = conn.execute("SELECT parent_email FROM settings WHERE id = 1").fetchone()
    conn.close()
    return row["parent_email"] if row else None


def set_parent_email(email):
    conn = get_db()
    conn.execute(
        "INSERT INTO settings (id, parent_email) VALUES (1, ?) "
        "ON CONFLICT(id) DO UPDATE SET parent_email = excluded.parent_email",
        (email,),
    )
    conn.commit()
    conn.close()


init_db()


# ---------- Fraction problem generation ----------

DIFFICULTY_CONFIG = {
    "easy": {"whole_range": (0, 5), "denoms": [2, 3, 4, 5, 6], "force_regroup": False},
    "medium": {"whole_range": (0, 10), "denoms": list(range(2, 13)), "force_regroup": None},
    "hard": {"whole_range": (5, 20), "denoms": list(range(2, 13)), "force_regroup": True},
}


def make_fraction_part(denom):
    num = random.randint(1, denom - 1)
    return num, denom


def generate_problem(difficulty):
    config = DIFFICULTY_CONFIG[difficulty]
    low, high = config["whole_range"]
    force_regroup = config["force_regroup"]

    for _ in range(200):  # retry until constraint satisfied
        w1 = random.randint(low, high)
        w2 = random.randint(low, high)
        d1 = random.choice(config["denoms"])
        d2 = random.choice(config["denoms"])
        n1, d1 = make_fraction_part(d1)
        n2, d2 = make_fraction_part(d2)

        frac_sum = Fraction(n1, d1) + Fraction(n2, d2)
        needs_regroup = frac_sum >= 1

        if force_regroup is True and not needs_regroup:
            continue
        if force_regroup is False and needs_regroup:
            continue

        total = Fraction(w1) + Fraction(n1, d1) + Fraction(w2) + Fraction(n2, d2)
        return {
            "w1": w1, "n1": n1, "d1": d1,
            "w2": w2, "n2": n2, "d2": d2,
            "correct_whole": total.numerator // total.denominator,
            "correct_num": total.numerator % total.denominator,
            "correct_denom": total.denominator,
        }

    # fallback if constraints somehow never satisfied
    return generate_problem_fallback(w1, n1, d1, w2, n2, d2)


def generate_problem_fallback(w1, n1, d1, w2, n2, d2):
    total = Fraction(w1) + Fraction(n1, d1) + Fraction(w2) + Fraction(n2, d2)
    return {
        "w1": w1, "n1": n1, "d1": d1,
        "w2": w2, "n2": n2, "d2": d2,
        "correct_whole": total.numerator // total.denominator,
        "correct_num": total.numerator % total.denominator,
        "correct_denom": total.denominator,
    }


def format_mixed(whole, num, denom):
    if num == 0:
        return str(whole)
    if whole == 0:
        return f"{num}/{denom}"
    return f"{whole} {num}/{denom}"


# ---------- Answer checking ----------

def check_student_answer(problem, s_whole, s_num, s_denom):
    correct_total = (
        Fraction(problem["correct_whole"])
        + Fraction(problem["correct_num"], problem["correct_denom"])
    )

    if s_denom == 0:
        student_total = Fraction(s_whole)
    else:
        student_total = Fraction(s_whole) + Fraction(s_num, s_denom)

    value_matches = student_total == correct_total

    is_simplest = True
    if s_num != 0:
        if s_denom == 0 or s_num >= s_denom:
            is_simplest = False
        elif math.gcd(s_num, s_denom) != 1:
            is_simplest = False

    return value_matches and is_simplest


# ---------- Email ----------

def send_report_email(to_address, difficulty, score, total, wrong_list):
    gmail_address = os.environ.get("GMAIL_ADDRESS")
    gmail_password = os.environ.get("GMAIL_APP_PASSWORD")

    if not gmail_address or not gmail_password:
        print("Email not sent: GMAIL_ADDRESS / GMAIL_APP_PASSWORD not configured.")
        return False

    lines = [
        f"Quiz difficulty: {difficulty.title()}",
        f"Score: {score} out of {total}",
        "",
    ]
    if wrong_list:
        lines.append("Questions answered incorrectly:")
        for item in wrong_list:
            lines.append(
                f"  {item['question']}  -> student answered {item['student_answer']}, "
                f"correct answer was {item['correct_answer']}"
            )
    else:
        lines.append("All questions were answered correctly!")

    body = "\n".join(lines)
    msg = MIMEText(body)
    msg["Subject"] = f"Fraction quiz results ({difficulty.title()}) - {score}/{total}"
    msg["From"] = gmail_address
    msg["To"] = to_address

    try:
        with smtplib.SMTP_SSL("smtp.gmail.com", 465) as server:
            server.login(gmail_address, gmail_password)
            server.sendmail(gmail_address, [to_address], msg.as_string())
        return True
    except Exception as exc:
        print(f"Failed to send email: {exc}")
        return False


# ---------- Routes ----------

@app.route("/")
def index():
    parent_email = get_parent_email()
    return render_template("index.html", parent_email=parent_email)


@app.route("/set-parent-email", methods=["POST"])
def set_parent_email_route():
    email = request.form.get("parent_email", "").strip()
    if email:
        set_parent_email(email)
    return redirect(url_for("index"))


@app.route("/start/<difficulty>")
def start_quiz(difficulty):
    if difficulty not in DIFFICULTY_CONFIG:
        return redirect(url_for("index"))
    if not get_parent_email():
        return redirect(url_for("index"))

    problems = [generate_problem(difficulty) for _ in range(20)]
    session["quiz"] = {
        "difficulty": difficulty,
        "problems": problems,
        "index": 0,
        "score": 0,
        "wrong": [],
    }
    return redirect(url_for("quiz_page"))


@app.route("/quiz")
def quiz_page():
    if "quiz" not in session:
        return redirect(url_for("index"))
    return render_template("quiz.html", difficulty=session["quiz"]["difficulty"])


@app.route("/api/current-problem")
def current_problem():
    quiz = session.get("quiz")
    if not quiz:
        return jsonify({"error": "no active quiz"}), 400

    idx = quiz["index"]
    if idx >= len(quiz["problems"]):
        return jsonify({"finished": True})

    p = quiz["problems"][idx]
    return jsonify({
        "finished": False,
        "question_number": idx + 1,
        "total_questions": len(quiz["problems"]),
        "score_so_far": quiz["score"],
        "w1": p["w1"], "n1": p["n1"], "d1": p["d1"],
        "w2": p["w2"], "n2": p["n2"], "d2": p["d2"],
    })


@app.route("/api/submit-answer", methods=["POST"])
def submit_answer():
    quiz = session.get("quiz")
    if not quiz:
        return jsonify({"error": "no active quiz"}), 400

    data = request.get_json()
    s_whole = int(data.get("whole") or 0)
    s_num = int(data.get("num") or 0)
    s_denom = int(data.get("denom") or 0)

    idx = quiz["index"]
    problem = quiz["problems"][idx]
    correct = check_student_answer(problem, s_whole, s_num, s_denom)

    question_text = (
        f"{format_mixed(problem['w1'], problem['n1'], problem['d1'])} + "
        f"{format_mixed(problem['w2'], problem['n2'], problem['d2'])}"
    )
    correct_answer_text = format_mixed(
        problem["correct_whole"], problem["correct_num"], problem["correct_denom"]
    )
    student_answer_text = format_mixed(s_whole, s_num, s_denom if s_denom else 1)

    if correct:
        quiz["score"] += 1
    else:
        quiz["wrong"].append({
            "question": question_text,
            "student_answer": student_answer_text,
            "correct_answer": correct_answer_text,
        })

    quiz["index"] += 1
    session["quiz"] = quiz

    finished = quiz["index"] >= len(quiz["problems"])
    result = {
        "correct": correct,
        "correct_answer": correct_answer_text,
        "finished": finished,
    }

    if finished:
        parent_email = get_parent_email()
        email_sent = False
        if parent_email:
            email_sent = send_report_email(
                parent_email, quiz["difficulty"], quiz["score"],
                len(quiz["problems"]), quiz["wrong"]
            )
        session["last_result"] = {
            "difficulty": quiz["difficulty"],
            "score": quiz["score"],
            "total": len(quiz["problems"]),
            "email_sent": email_sent,
            "parent_email": parent_email,
        }
        session.pop("quiz", None)
        result["redirect"] = url_for("results_page")

    return jsonify(result)


@app.route("/results")
def results_page():
    last_result = session.get("last_result")
    if not last_result:
        return redirect(url_for("index"))
    return render_template("results.html", result=last_result)


if __name__ == "__main__":
    app.run(debug=True)
