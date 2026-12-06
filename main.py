import os
import sqlite3
import sys
from threading import Thread
import webview
from werkzeug.serving import BaseWSGIServer, make_server
import app as editor

database_locations = [
    "~/.local/share/opencode/opencode.db",
    "~/Library/Application Support/opencode/opencode.db"
]


def find_database():
    for location in database_locations:
        path = os.path.expanduser(location)
        if os.path.isfile(path):
            return path

    return os.path.expanduser(database_locations[0])


def serve(server: BaseWSGIServer, database_path: str):
    if os.path.isfile(database_path):
        try:
            editor.use_database(database_path)
            print(f"loaded {database_path}")
        except sqlite3.Error as error:
            print(f"could not open {database_path}: {error}")

    try:
        server.serve_forever()
    finally:
        if editor.database is not None:
            editor.database.close()
            editor.database = None


if __name__ == "__main__":
    database_path = sys.argv[1] if len(sys.argv) > 1 else find_database()
    editor.app.config["DB_PATH"] = database_path

    server = make_server("127.0.0.1", 0, editor.app)
    url = f"http://127.0.0.1:{server.server_port}"

    thread = Thread(target=serve, args=(server, database_path), daemon=True)
    thread.start()

    print(f"editor running at {url}")

    webview.create_window(
        "OpenCode Conversation Editor",
        url,
        width=1280,
        height=800,
        min_size=(900, 600)
    )

    try:
        webview.start()
    finally:
        server.shutdown()
        thread.join()
        server.server_close()
