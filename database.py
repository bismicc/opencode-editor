import json
import sqlite3
from contextlib import closing
from datetime import datetime


class Database:
    path: str
    connection: sqlite3.Connection
    schema: str


    def __init__(self, path: str):
        self.path = path
        self.connection = sqlite3.connect(path, timeout=10)
        self.connection.row_factory = sqlite3.Row
        self.connection.execute("pragma foreign_keys = on")
        self.schema = self.detect_schema()


    def close(self):
        self.connection.close()


    def detect_schema(self):
        tables = [
            row["name"]
            for row in self.connection.execute(
                "select name from sqlite_master where type = 'table'"
            )
        ]

        # V2 writes new conversations to session_v2, the v1 tables are left behind
        if "session_v2" in tables:
            populated = self.connection.execute(
                "select exists(select 1 from session_v2)"
            ).fetchone()[0]
            if populated:
                return "v2"

        return "v1"


    def create_backup(self):
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
        target = f"{self.path}.backup-{stamp}"

        with closing(sqlite3.connect(target)) as destination:
            self.connection.backup(destination)

        return target


    def list_sessions(self, query: str = ""):
        if self.schema == "v2":
            sql = (
                "select id, coalesce(nullif(title, ''), slug, id) as title "
                "from session_v2 "
            )
        else:
            sql = "select id, title from session "

        parameters = []
        if query:
            sql += "where title like ? or id like ? or directory like ? "
            parameters = [f"%{query}%"] * 3

        sql += "order by coalesce(time_updated, time_created) desc"

        return [dict(row) for row in self.connection.execute(sql, parameters)]


    def list_messages(self, session_id: str):
        if self.schema == "v2":
            return self.list_messages_v2(session_id)

        return self.list_messages_v1(session_id)


    def list_messages_v1(self, session_id: str):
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
                data = json.loads(row["data"])
                messages[message_id] = {
                    "id": message_id,
                    "role": data.get("role"),
                    "data": data,
                    "parts": []
                }

            if row["part_id"] is not None:
                messages[message_id]["parts"].append({
                    "id": row["part_id"],
                    "data": json.loads(row["part_data"])
                })

        return list(messages.values())


    def list_messages_v2(self, session_id: str):
        parts = {}

        for row in self.connection.execute(
            "select message_id, ordinal, data from session_part "
            "where session_id = ? order by message_id, ordinal",
            [session_id]
        ):
            parts.setdefault(row["message_id"], []).append({
                "id": f"{row['message_id']}:{row['ordinal']}",
                "data": json.loads(row["data"])
            })

        messages = []

        for row in self.connection.execute(
            "select id, type, data from session_message "
            "where session_id = ? order by seq",
            [session_id]
        ):
            data = json.loads(row["data"])
            message_parts = parts.get(row["id"])

            # Older V2 rows keep their parts inside the message data
            if not message_parts:
                message_parts = [
                    {
                        "id": f"{row['id']}:c{index}",
                        "data": part
                    }
                    for index, part in enumerate(data.get("content") or [])
                ]

            messages.append({
                "id": row["id"],
                "role": row["type"],
                "data": data,
                "parts": message_parts
            })

        return messages


    def save_part(self, part_id: str, data: dict | str):
        if self.schema == "v2":
            self.save_part_v2(part_id, data)
        else:
            self.save_part_v1(part_id, data)


    def save_part_v1(self, part_id: str, data: dict | str):
        stamp = int(datetime.now().timestamp() * 1000)

        with self.connection:
            # Lock before reading so a text save preserves concurrent metadata changes
            self.connection.execute("begin immediate")
            row = self.connection.execute(
                "select session_id, data from part where id = ?", [part_id]
            ).fetchone()
            if row is None:
                raise ValueError("Part not found.")

            part = json.loads(row["data"])
            if isinstance(data, str):
                part = {**part, "text": data}
            else:
                part = data

            self.connection.execute(
                "update part set data = ?, time_updated = ? where id = ?",
                [json.dumps(part, ensure_ascii=False), stamp, part_id]
            )
            self.touch_session(row["session_id"], stamp)


    def save_part_v2(self, part_id: str, data: dict | str):
        stamp = int(datetime.now().timestamp() * 1000)
        message_id, target = self.split_part_id(part_id)

        with self.connection:
            self.connection.execute("begin immediate")
            session_id, message, part = self.read_part(message_id, target)

            if isinstance(data, str):
                part = {**part, "text": data}
            else:
                part = data

            if message is None:
                self.connection.execute(
                    "update session_part set data = ?, time_updated = ? "
                    "where message_id = ? and ordinal = ?",
                    [
                        json.dumps(part, ensure_ascii=False),
                        stamp,
                        message_id,
                        int(target)
                    ]
                )
            else:
                content = message.get("content") or []
                content[int(target[1:])] = part
                message["content"] = content
                self.connection.execute(
                    "update session_message set data = ?, time_updated = ? "
                    "where id = ?",
                    [json.dumps(message, ensure_ascii=False), stamp, message_id]
                )

            self.touch_session(session_id, stamp)


    def save_message(self, message_id: str, data: dict):
        stamp = int(datetime.now().timestamp() * 1000)
        table = "session_message" if self.schema == "v2" else "message"

        with self.connection:
            update = self.connection.execute(
                f"update {table} set data = ?, time_updated = ? where id = ?",
                [json.dumps(data, ensure_ascii=False), stamp, message_id]
            )
            if not update.rowcount:
                raise ValueError("Message not found.")


    def save_session_title(self, session_id: str, title: str):
        stamp = int(datetime.now().timestamp() * 1000)
        table = "session_v2" if self.schema == "v2" else "session"

        with self.connection:
            update = self.connection.execute(
                f"update {table} set title = ?, time_updated = ? where id = ?",
                [title, stamp, session_id]
            )
            if not update.rowcount:
                raise ValueError("Session not found.")


    def delete_part(self, part_id: str):
        if self.schema == "v2":
            self.delete_part_v2(part_id)
        else:
            with self.connection:
                self.connection.execute("delete from part where id = ?", [part_id])


    def delete_part_v2(self, part_id: str):
        stamp = int(datetime.now().timestamp() * 1000)
        message_id, target = self.split_part_id(part_id)

        with self.connection:
            self.connection.execute("begin immediate")
            session_id, message, _ = self.read_part(message_id, target)

            if message is None:
                self.connection.execute(
                    "delete from session_part where message_id = ? and ordinal = ?",
                    [message_id, int(target)]
                )
            else:
                content = message.get("content") or []
                del content[int(target[1:])]
                message["content"] = content
                self.connection.execute(
                    "update session_message set data = ?, time_updated = ? "
                    "where id = ?",
                    [json.dumps(message, ensure_ascii=False), stamp, message_id]
                )

            self.touch_session(session_id, stamp)


    def delete_message(self, message_id: str):
        stamp = int(datetime.now().timestamp() * 1000)

        if self.schema == "v2":
            with self.connection:
                row = self.connection.execute(
                    "select session_id from session_message where id = ?",
                    [message_id]
                ).fetchone()
                if row is None:
                    raise ValueError("Message not found.")

                self.connection.execute(
                    "delete from session_part where message_id = ?", [message_id]
                )
                self.connection.execute(
                    "delete from session_message where id = ?", [message_id]
                )
                self.touch_session(row["session_id"], stamp)
        else:
            with self.connection:
                self.connection.execute(
                    "delete from part where message_id = ?", [message_id]
                )
                self.connection.execute(
                    "delete from message where id = ?", [message_id]
                )


    def split_part_id(self, part_id: str):
        message_id, _, target = part_id.rpartition(":")

        if not message_id or not target:
            raise ValueError("Part not found.")

        if target.startswith("c") and target[1:].isdigit():
            return message_id, target

        if target.isdigit():
            return message_id, target

        raise ValueError("Part not found.")


    def read_part(self, message_id: str, target: str):
        if target.startswith("c"):
            row = self.connection.execute(
                "select session_id, data from session_message where id = ?",
                [message_id]
            ).fetchone()
            if row is None:
                raise ValueError("Part not found.")

            message = json.loads(row["data"])
            content = message.get("content") or []
            index = int(target[1:])
            if index >= len(content):
                raise ValueError("Part not found.")

            return row["session_id"], message, content[index]

        row = self.connection.execute(
            "select session_id, data from session_part "
            "where message_id = ? and ordinal = ?",
            [message_id, int(target)]
        ).fetchone()
        if row is None:
            raise ValueError("Part not found.")

        return row["session_id"], None, json.loads(row["data"])


    def touch_session(self, session_id: str, stamp: int):
        table = "session_v2" if self.schema == "v2" else "session"
        self.connection.execute(
            f"update {table} set time_updated = ? where id = ?",
            [stamp, session_id]
        )
