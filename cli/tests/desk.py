"""A stand-in for SurfSense 2.4.0: its database, its folders on the disk, and the part of its local service
that yt2md uses, with the same rules and answers. The tests that use it also run against the real one:

    YT2MD_REAL_SURFSENSE=/path/to/its/data/folder pytest tests/test_surfsense.py"""

import hashlib
import json
import re
import shutil
import sqlite3
import threading
import unicodedata
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

TABLES = """
CREATE TABLE workspaces (id INTEGER PRIMARY KEY, name VARCHAR NOT NULL);
CREATE TABLE folders (id INTEGER PRIMARY KEY, workspace_id INTEGER NOT NULL, root_id INTEGER NOT NULL, parent_id INTEGER, name VARCHAR NOT NULL, name_key VARCHAR NOT NULL,
    state VARCHAR(11) NOT NULL DEFAULT 'ready');
CREATE TABLE documents (id INTEGER PRIMARY KEY, workspace_id INTEGER NOT NULL, title VARCHAR NOT NULL, document_type VARCHAR(8) NOT NULL DEFAULT 'FILE',
    status VARCHAR(10) NOT NULL DEFAULT 'pending', error_message VARCHAR, content VARCHAR, dedup_key VARCHAR, folder_id INTEGER);
"""


def key(name):
    return unicodedata.normalize("NFC", name).casefold()


class Refuse(Exception):
    pass


class Desk:
    def __init__(self, data: Path):
        self.data, self.reads = data, True
        (data / "electron").mkdir(parents=True)
        self.lock = threading.Lock()
        db = self.db()
        db.executescript("PRAGMA journal_mode = WAL;" + TABLES)
        db.close()
        self.server = None
        self.add_workspace("My Workspace")
        self.open()

    def db(self):
        db = sqlite3.connect(self.data / "surfsense.db", timeout=10)
        db.row_factory = sqlite3.Row
        return db

    def add_workspace(self, name):
        with self.lock:
            db = self.db()
            number = db.execute("INSERT INTO workspaces (name) VALUES (?)", (name,)).lastrowid
            db.execute("INSERT INTO folders (workspace_id, root_id, name, name_key) VALUES (?, ?, 'Library', 'library')", (number, number))
            db.commit()
            db.close()
        return number

    def open(self):
        desk = self

        class Handler(BaseHTTPRequestHandler):
            def answer(self):
                size = int(self.headers.get("Content-Length") or 0)
                body = self.rfile.read(size)
                try:
                    with desk.lock:
                        db = desk.db()
                        try:
                            code, said = 200, desk.serve(db, self.command, urlsplit(self.path), body, self.headers.get("Content-Type", ""))
                            db.commit()
                        finally:
                            db.close()
                except Refuse as refusal:
                    code, said = refusal.args[0], {"detail": refusal.args[1]}
                data = json.dumps(said).encode()
                self.send_response(code)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
            do_GET = do_POST = do_PATCH = do_DELETE = answer

            def log_message(self, *_):
                pass
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        (self.data / "api-url").write_text(f"http://127.0.0.1:{self.server.server_port}")

    def close(self):
        """As when its window is closed: no service, no address, and the database settled into one file."""
        if self.server:
            self.server.shutdown()
            self.server.server_close()
            self.server = None
        (self.data / "api-url").unlink(missing_ok=True)
        db = self.db()
        db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        db.close()

    def serve(self, db, method, url, body, kind):
        path = url.path
        if path == "/health":
            return {"status": "ok"}
        if (method, path) == ("POST", "/workspaces"):
            number = db.execute("INSERT INTO workspaces (name) VALUES (?)", (json.loads(body)["name"],)).lastrowid
            db.execute("INSERT INTO folders (workspace_id, root_id, name, name_key) VALUES (?, ?, 'Library', 'library')", (number, number))
            return {"id": number, "name": json.loads(body)["name"]}
        if method == "DELETE" and (gone := re.fullmatch(r"/workspaces/(\d+)", path)):
            for table, column in (("documents", "workspace_id"), ("folders", "workspace_id"), ("workspaces", "id")):
                db.execute(f"DELETE FROM {table} WHERE {column} = ?", (int(gone[1]),))
            shutil.rmtree(self.data / "data/workspaces" / gone[1], ignore_errors=True)
            return None
        if path == "/workspaces":
            return [dict(r) for r in db.execute("SELECT id, name FROM workspaces ORDER BY id")]
        space, rest = re.fullmatch(r"/workspaces/(\d+)/(.*)", path).groups()
        space = int(space)
        if (method, rest) == ("GET", "folders"):
            return [dict(r) for r in db.execute("SELECT id, parent_id, root_id, name FROM folders WHERE workspace_id = ? AND state = 'ready'", (space,))]
        if (method, rest) == ("POST", "folders"):
            told = json.loads(body)
            parent = told["parent_id"]
            if self.depth(db, parent) + 1 > 8:
                raise Refuse(400, "folders go at most 8 levels deep")
            if db.execute("SELECT 1 FROM folders WHERE parent_id = ? AND name_key = ? AND state = 'ready'", (parent, key(told["name"]))).fetchone():
                raise Refuse(409, f"a folder named {told['name']!r} is already there")
            number = db.execute("INSERT INTO folders (workspace_id, root_id, parent_id, name, name_key) VALUES (?, ?, ?, ?, ?)", (space, space, parent, told["name"].strip(), key(told["name"]))).lastrowid
            return {"id": number, "parent_id": parent, "name": told["name"].strip()}
        if method == "PATCH" and (one := re.fullmatch(r"folders/(\d+)", rest)):
            told, number = json.loads(body), int(one[1])
            row = db.execute("SELECT * FROM folders WHERE id = ? AND workspace_id = ?", (number, space)).fetchone()
            if not row:
                raise Refuse(404, "folder not found")
            if row["parent_id"] is None:
                raise Refuse(409, "a root's own folder cannot be renamed or moved")
            parent, name = told.get("parent_id") or row["parent_id"], told.get("name") or row["name"]
            if parent != row["parent_id"]:
                if number in self.above(db, parent):
                    raise Refuse(400, "a folder cannot move into itself")
                if self.depth(db, parent) + 1 + self.height(db, number) > 8:
                    raise Refuse(400, "folders go at most 8 levels deep")
            if db.execute("SELECT 1 FROM folders WHERE parent_id = ? AND name_key = ? AND id != ?", (parent, key(name), number)).fetchone():
                raise Refuse(409, f"a folder named {name!r} is already there")
            db.execute("UPDATE folders SET parent_id = ?, name = ?, name_key = ? WHERE id = ?", (parent, name, key(name), number))
            return {"id": number, "parent_id": parent, "name": name}
        if (method, rest) == ("GET", "documents"):
            asked = {k: int(v[0]) for k, v in parse_qs(url.query).items()}
            rows = [dict(r) for r in db.execute("SELECT id, title, status, error_message, folder_id FROM documents WHERE workspace_id = ? AND folder_id = ? ORDER BY id DESC LIMIT ? OFFSET ?",
                                                (space, asked["folder_id"], asked["limit"], asked.get("offset", 0)))]
            if self.reads:
                self.read(db)
            return rows
        if (method, rest) == ("POST", "documents/upload"):
            return self.upload(db, space, body, kind)
        if (method, rest) == ("POST", "documents/move"):
            told, result = json.loads(body), {"moved": [], "skipped": []}
            for number in told["document_ids"]:
                row = db.execute("SELECT * FROM documents WHERE id = ? AND workspace_id = ?", (number, space)).fetchone()
                if not row:
                    raise Refuse(422, "a chosen source is not in this workspace")
                twin = db.execute("SELECT id FROM documents WHERE folder_id = ? AND dedup_key = ? AND id != ?", (told["folder_id"], row["dedup_key"], number)).fetchone()
                if twin:
                    result["skipped"].append({"document_id": number, "reason": "duplicate", "duplicate_of": twin["id"]})
                else:
                    db.execute("UPDATE documents SET folder_id = ? WHERE id = ?", (told["folder_id"], number))
                    result["moved"].append(number)
            return result
        raise Refuse(404, "Not Found")

    @staticmethod
    def above(db, folder):
        """The folder itself and those it is in."""
        result = [folder]
        while (parent := db.execute("SELECT parent_id FROM folders WHERE id = ?", (result[-1],)).fetchone()["parent_id"]) is not None:
            result.append(parent)
        return result

    def depth(self, db, folder):
        return len(self.above(db, folder)) - 1

    def height(self, db, folder):
        return max((1 + self.height(db, r["id"]) for r in db.execute("SELECT id FROM folders WHERE parent_id = ?", (folder,)).fetchall()), default=0)

    def upload(self, db, space, body, kind):
        edge = kind.split("boundary=")[1].encode()
        folder, result = None, {"created": [], "duplicates": [], "rejected": []}
        for part in body.split(b"--" + edge)[1:-1]:
            head, _, data = part.strip(b"\r\n").partition(b"\r\n\r\n") if part.count(b"\r\n\r\n") else (part, b"", b"")
            head, data = head.decode(), part.partition(b"\r\n\r\n")[2][:-2]
            if 'name="folder_id"' in head:
                folder = int(data)
                continue
            name = re.search(r'filename="(.*)"', head)[1]
            if not name.lower().endswith((".md", ".txt", ".pdf")):
                result["rejected"].append({"filename": name, "reason": f"{Path(name).suffix or 'extensionless files'} are not supported"})
                continue
            digest = hashlib.sha256(data).hexdigest()
            twin = db.execute("SELECT id FROM documents WHERE workspace_id = ? AND folder_id = ? AND dedup_key = ?", (space, folder, digest)).fetchone()
            if twin:
                result["duplicates"].append({"filename": name, "document_id": twin["id"], "folder_id": folder})
                continue
            number = db.execute("INSERT INTO documents (workspace_id, title, dedup_key, folder_id) VALUES (?, ?, ?, ?)", (space, name, digest, folder)).lastrowid
            place = self.data / "data/workspaces" / str(space) / "documents" / str(number)
            place.mkdir(parents=True)
            (place / name).write_bytes(data)
            result["created"].append({"id": number, "title": name, "status": "pending", "folder_id": folder})
        return result

    def read(self, db=None):
        """What its worker does: the text of each new source goes into the database."""
        own = db or self.db()
        for row in own.execute("SELECT id, workspace_id, title FROM documents WHERE status = 'pending'").fetchall():
            file = self.data / "data/workspaces" / str(row["workspace_id"]) / "documents" / str(row["id"]) / row["title"]
            text = file.read_text(encoding="utf-8")
            broken = "UNREADABLE" in text
            own.execute("UPDATE documents SET status = ?, content = ?, error_message = ? WHERE id = ?", ("failed" if broken else "ready", None if broken else text, "it cannot be read" if broken else None, row["id"]))
        own.commit()
        if not db:
            own.close()


class Real:
    """The real SurfSense, started by hand, seen through the same handle. A new workspace for each test."""

    def __init__(self, data: Path):
        self.data = data

    def db(self):
        db = sqlite3.connect(self.data / "surfsense.db", timeout=10)
        db.row_factory = sqlite3.Row
        return db

    def add_workspace(self, name):
        from yt2md import surfsense
        return surfsense.Service(surfsense.place(self.data)).new_workspace(name).id

    def read(self, db=None):
        Desk.read(self, db)


if __name__ == "__main__":  # a stand-in that runs by itself, and is closed while there is a file "close" in its folder
    import sys
    import time
    desk = Desk(Path(sys.argv[1]))
    while True:
        time.sleep(0.5)
        if bool(desk.server) == (desk.data / "close").exists():
            desk.close() if desk.server else desk.open()
