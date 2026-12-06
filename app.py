import json
import os
import sqlite3
from collections.abc import Callable
from functools import wraps
from flask import Flask, flash, redirect, render_template, request, url_for
from database import Database

app = Flask(__name__)
app.secret_key = os.urandom(24)
app.config["DB_PATH"] = ""

database: Database | None = None


@app.after_request
def disable_cache(response):
    # The page reads live SQLite tables, a cached copy hides new conversations
    response.headers["Cache-Control"] = "no-store"

    return response


@app.template_filter()
def part_preview(data: dict):
    kind = data.get("type")
    if kind in ("text", "reasoning"):
        return " ".join(str(data.get("text") or "").split())[:160]

    if kind == "tool":
        return data.get("tool") or data.get("name") or ""

    return ""


def use_database(path: str):
    global database

    candidate = Database(path)

    try:
        candidate.list_sessions()
        candidate.list_messages("")
    except sqlite3.Error:
        candidate.close()
        raise

    if database is not None:
        database.close()

    database = candidate


@app.template_global()
def view_url(**parameters: str | None):
    return url_for("index", **{key: value for key, value in parameters.items() if value})


def database_action(handler: Callable[..., str]):
    @wraps(handler)
    def run(**values: str):
        if database is None:
            flash("Open a database first.", "error")
        else:
            try:
                flash(handler(database, **values))
            except json.JSONDecodeError as error:
                flash(f"Invalid JSON: {error}", "error")
            except (sqlite3.Error, ValueError) as error:
                flash(str(error), "error")

        target = request.form.get("next", "")
        if not target.startswith("/") or target.startswith(("//", "/\\")):
            target = url_for("index")
        return redirect(target)

    return run


def select_item(messages: list[dict]):
    if not messages:
        return None

    part_id = request.args.get("part")
    message_id = request.args.get("message")
    parts = [part for message in messages for part in message["parts"]]
    part = next((item for item in parts if item["id"] == part_id), None)
    message = next((item for item in messages if item["id"] == message_id), None)

    if not part and not message and parts:
        part = parts[0]

    item = part or message or messages[0]
    text = item["data"].get("text")

    return {
        "kind": "part" if part else "message",
        "id": item["id"],
        "json": json.dumps(item["data"], indent=2, ensure_ascii=False),
        "text": text if part and isinstance(text, str) else None
    }


@app.get("/")
def index():
    query = request.args.get("q", "").strip()
    session_id = request.args.get("session")
    sessions = database.list_sessions(query) if database else []
    session = next(
        (item for item in sessions if item["id"] == session_id),
        sessions[0] if sessions else None
    )
    messages = database.list_messages(session["id"]) if session else []

    return render_template(
        "editor.html",
        sessions=sessions,
        session=session,
        messages=messages,
        selected=select_item(messages),
        query=query,
        database_path=database.path if database else "",
        default_path=app.config["DB_PATH"]
    )


@app.post("/open")
def open_database():
    path = request.form.get("path", "").strip().strip("\"")

    if not path:
        flash("Enter the path to an OpenCode database.", "error")
    elif not os.path.isfile(path):
        flash(f"Database not found: {path}", "error")
    else:
        try:
            use_database(path)
        except sqlite3.Error as error:
            flash(f"Could not open the database: {error}", "error")

    return redirect(url_for("index"))


@app.post("/backup")
@database_action
def backup_database(db: Database):
    return f"Backup saved to {db.create_backup()}"


@app.post("/session/title")
@database_action
def save_title(db: Database):
    title = request.form.get("title", "").strip()
    if not title:
        raise ValueError("The title cannot be empty.")

    db.save_session_title(request.form.get("session", ""), title)
    return "Saved conversation title."


@app.post("/part/save")
@database_action
def save_part(db: Database):
    kind = request.form.get("kind", "part")
    item_id = request.form.get("id", "")
    if kind not in ("part", "message"):
        raise ValueError("Select a part or message to edit.")

    if kind == "part" and request.form.get("mode") == "text":
        db.save_part(item_id, request.form.get("text", ""))
    else:
        data = json.loads(request.form.get("json", ""))
        if not isinstance(data, dict):
            raise ValueError("The JSON must be an object.")

        save = db.save_part if kind == "part" else db.save_message
        save(item_id, data)

    return f"Saved {kind}."


@app.post("/part/delete", endpoint="delete_part", defaults={"kind": "part"})
@app.post("/message/delete", endpoint="delete_message", defaults={"kind": "message"})
@database_action
def delete_item(db: Database, kind: str):
    delete = db.delete_part if kind == "part" else db.delete_message
    delete(request.form.get(kind, ""))
    return f"Deleted {kind}."
