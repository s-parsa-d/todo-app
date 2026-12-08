import hashlib
import os
import socket
import time
from flask import Flask, redirect, render_template_string, request, url_for
import psycopg2

app = Flask(__name__)

DB_HOST = os.environ.get("DB_HOST", "todo-db")
DB_PORT = int(os.environ.get("DB_PORT", "5432"))
DB_NAME = os.environ.get("DB_NAME", "todo")
DB_USER = os.environ.get("DB_USER", "todo")
DB_PASSWORD = os.environ.get("DB_PASSWORD", "todopass")

HTML = """<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <title>K8s To-Do Lab</title>
  <style>
    body { font-family: system-ui, sans-serif; max-width: 620px; margin: 40px auto; padding: 0 16px; background: #f6f8fa; }
    .card { background: #fff; padding: 24px; border-radius: 10px; box-shadow: 0 2px 8px rgba(0,0,0,0.08); }
    .meta { font-size: 13px; color: #57606a; margin-bottom: 16px; }
    form.add { display: flex; gap: 8px; margin-bottom: 20px; }
    input[type=text] { flex: 1; padding: 10px; border: 1px solid #d0d7de; border-radius: 6px; font-size: 15px; }
    button { padding: 10px 16px; border: 0; border-radius: 6px; background: #0969da; color: #fff; cursor: pointer; font-size: 14px; }
    button.del { background: #cf222e; padding: 6px 12px; }
    ul { list-style: none; padding: 0; margin: 0; }
    li { display: flex; justify-content: space-between; align-items: center; padding: 10px 0; border-bottom: 1px solid #eee; }
    li:last-child { border-bottom: 0; }
  </style>
</head>
<body>
  <div class="card">
    <h2>To-Do List</h2>
    <div class="meta">Served by pod: <b>{{ pod_name }}</b></div>
    <form class="add" method="post" action="{{ url_for('add_todo') }}">
      <input type="text" name="title" placeholder="New task..." required maxlength="200">
      <button type="submit">Add</button>
    </form>
    <ul>
      {% for todo_id, title in todos %}
      <li>
        <span>{{ title }}</span>
        <form method="post" action="{{ url_for('delete_todo', todo_id=todo_id) }}">
          <button class="del" type="submit">Delete</button>
        </form>
      </li>
      {% else %}
      <li style="color:#6e7781;">No tasks yet.</li>
      {% endfor %}
    </ul>
  </div>
</body>
</html>
"""


def get_conn():
    return psycopg2.connect(
        host=DB_HOST,
        port=DB_PORT,
        dbname=DB_NAME,
        user=DB_USER,
        password=DB_PASSWORD,
        connect_timeout=3,
    )


def ensure_schema():
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS todos (
                    id SERIAL PRIMARY KEY,
                    title TEXT NOT NULL,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                );
                """
            )
        conn.commit()


@app.route("/healthz")
def healthz():
    return "ok", 200


@app.route("/readyz")
def readyz():
    try:
        ensure_schema()
        return "ready", 200
    except Exception as exc:
        return f"not ready: {exc}", 503


@app.route("/")
def index():
    ensure_schema()
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT id, title FROM todos ORDER BY id DESC;")
            todos = cur.fetchall()
    return render_template_string(HTML, todos=todos, pod_name=socket.gethostname())


@app.route("/add", methods=["POST"])
def add_todo():
    title = (request.form.get("title") or "").strip()
    if title:
        ensure_schema()
        with get_conn() as conn:
            with conn.cursor() as cur:
                cur.execute("INSERT INTO todos (title) VALUES (%s);", (title,))
            conn.commit()
    return redirect(url_for("index"))


@app.route("/delete/<int:todo_id>", methods=["POST"])
def delete_todo(todo_id):
    ensure_schema()
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute("DELETE FROM todos WHERE id = %s;", (todo_id,))
        conn.commit()
    return redirect(url_for("index"))


@app.route("/stress")
def stress():
    """Light CPU work endpoint to test HPA scaling."""
    end = time.monotonic() + 0.15
    data = b"k8s-hpa-test"
    while time.monotonic() < end:
        data = hashlib.sha256(data).digest()
    return f"ok from {socket.gethostname()}\n", 200


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=8080, threaded=True)
