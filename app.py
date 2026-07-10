from flask import Flask, render_template, request, jsonify
import random

app = Flask(__name__)


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/new-problem")
def new_problem():
    """Generate two random numbers between 1 and 10."""
    a = random.randint(1, 10)
    b = random.randint(1, 10)
    return jsonify({"a": a, "b": b})


@app.route("/check", methods=["POST"])
def check():
    """Check whether the student's answer matches a + b."""
    data = request.get_json()
    a = data.get("a")
    b = data.get("b")
    student_answer = data.get("answer")

    correct_sum = a + b
    is_correct = student_answer == correct_sum

    return jsonify({"correct": is_correct, "correct_sum": correct_sum})


if __name__ == "__main__":
    app.run(debug=True)
