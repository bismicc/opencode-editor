import json
import sqlite3
from contextlib import closing
from datetime import datetime


class Database:
    path: str
    connection: sqlite3.Connection


    def __init__(self, path: str):
        self.path = path
        self.connection = sqlite3.connect(path, timeout=10)
        self.connection.row_factory = sqlite3.Row
        self.connection.execute("pragma foreign_keys = on")


    def close(self):
        self.connection.close()


    def create_backup(self):
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
        target = f"{self.path}.backup-{stamp}"

        with closing(sqlite3.connect(target)) as destination:
            self.connection.backup(destination)

        return target


    def list_sessions(self, query: str = ""):
        sql = "select id, title from session "
        parameters = []

        if query:
            sql += "where title like ? or id like ? or directory like ? "
            parameters = [f"%{query}%"] * 3

        sql += "order by time_updated desc"

        return [dict(row) for row in self.connection.execute(sql, parameters)]


    def list_messages(self, session_id: str):
        sql = (
            "select m.id, m.data, p.id as part_id, p.data as part_data "
            "from message m left join part p "
            "on p.message_id = m.id and p.session_id = m.session_id "
            "where m.session_id = ? "
            "order by m.time_created, m.rowid, p.time_created, p.rowid"
        )
        messages = {}

        for row in self.connection.execute(sql, [session_id]):
            message_id = row["id"]
            if message_id not in messages:
                messages[message_id] = {
                    "id": message_id,
                    "data": json.loads(row["data"]),
                    "parts": []
                }

            if row["part_id"] is not None:
                messages[message_id]["parts"].append({
                    "id": row["part_id"],
                    "data": json.loads(row["part_data"])
                })

        return list(messages.values())


    def save_part(self, part_id: str, data: dict | str):
        stamp = int(datetime.now().timestamp() * 1000)

        with self.connection:
            if isinstance(data, str):
                # Lock before reading so a text save preserves concurrent metadata changes
                self.connection.execute("begin immediate")
                row = self.connection.execute(
                    "select data from part where id = ?", [part_id]
                ).fetchone()
                if row is None:
                    raise ValueError("Part not found.")
                data = {**json.loads(row["data"]), "text": data}

            update = self.connection.execute(
                "update part set data = ?, time_updated = ? where id = ?",
                [json.dumps(data, ensure_ascii=False), stamp, part_id]
            )
            if not update.rowcount:
                raise ValueError("Part not found.")

            self.connection.execute(
                "update session set time_updated = ? where id = "
                "(select session_id from part where id = ?)",
                [stamp, part_id]
            )


    def save_message(self, message_id: str, data: dict):
        stamp = int(datetime.now().timestamp() * 1000)

        with self.connection:
            self.connection.execute(
                "update message set data = ?, time_updated = ? where id = ?",
                [json.dumps(data, ensure_ascii=False), stamp, message_id]
            )


    def save_session_title(self, session_id: str, title: str):
        stamp = int(datetime.now().timestamp() * 1000)

        with self.connection:
            self.connection.execute(
                "update session set title = ?, time_updated = ? where id = ?",
                [title, stamp, session_id]
            )


    def delete_part(self, part_id: str):
        with self.connection:
            self.connection.execute("delete from part where id = ?", [part_id])


    def delete_message(self, message_id: str):
        with self.connection:
            self.connection.execute("delete from message where id = ?", [message_id])
