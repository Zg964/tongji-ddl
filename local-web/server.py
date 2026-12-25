"""Serve the desktop Canvas workbench on this computer."""
import argparse
import json
import os
import re
import subprocess
import sys
import threading
import uuid
from datetime import datetime, timezone, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.error import URLError
from urllib.parse import urlsplit
from urllib.request import ProxyHandler, build_opener


WEB_ROOT = Path(__file__).resolve().parent
APP_ROOT = WEB_ROOT.parent
DATA_ROOT = APP_ROOT / "data"
DEFAULT_CANVAS = "https://canvas.tongji.edu.cn"
STATIC_FILES = {
    "/": ("index.html", "text/html"),
    "/app.js": ("app.js", "text/javascript"),
    "/style.css": ("style.css", "text/css"),
}
GROUPS = ("assignments", "announcements", "overdue", "no_due", "submitted")
TASK_FIELDS = ("name", "course", "due_at", "due_local", "days_left", "html_url",
               "submitted", "source", "body")
EMPTY_THEME = {"Background": "#EDF2F8", "Surface": "#FFFFFF", "Text": "#192842",
               "Accent": "#245DC0"}
IMAGE_LIMIT = 5 * 1024 * 1024


def read_object(path):
    try:
        value = json.loads(path.read_text(encoding="utf-8-sig"))
        return value if isinstance(value, dict) else {}
    except (OSError, ValueError):
        return {}


def replace_file(path, contents):
    scratch = path.with_name(path.name + ".tmp")
    scratch.write_bytes(contents)
    scratch.replace(path)


def clean_theme(value):
    return {key: value.get(key, default) if isinstance(value.get(key), str)
            and re.fullmatch(r"#[0-9a-fA-F]{6}", value[key]) else default
            for key, default in EMPTY_THEME.items()}


def image_type(image):
    if image.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if image.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if image.startswith(b"RIFF") and image[8:12] == b"WEBP":
        return "image/webp"
    return None


def canvas_origin(value):
    try:
        parsed = urlsplit(value)
        if parsed.scheme == "https" and parsed.hostname and not parsed.username and not parsed.password:
            return f"https://{parsed.netloc}"
    except (TypeError, ValueError):
        pass
    return DEFAULT_CANVAS


class Board:
    def __init__(self, data_root):
        self.data_root = data_root
        self.data_root.mkdir(exist_ok=True, parents=True)
        self.lock = threading.Lock()
        self.job = {"state": "idle", "message": ""}
        self.cached_snapshot = {}

    @property
    def appearance_path(self):
        return self.data_root / "web-appearance.json"

    @property
    def background_path(self):
        return self.data_root / "web-background"

    def appearance(self):
        settings = read_object(self.appearance_path)
        colors = settings.get("colors")
        if not isinstance(colors, dict):
            colors = read_object(self.data_root / "theme.json")
        native_background = self.data_root / "theme-background.png"
        return {
            "colors": clean_theme(colors),
            "background": self.background_path.is_file() or
            (not settings.get("withoutImage") and native_background.is_file()),
        }

    def background(self):
        selected = self.background_path
        if not selected.is_file() and not read_object(self.appearance_path).get("withoutImage"):
            selected = self.data_root / "theme-background.png"
        try:
            if selected.stat().st_size <= IMAGE_LIMIT:
                data = selected.read_bytes()
                kind = image_type(data)
                if kind:
                    return data, kind
        except OSError:
            pass
        return None

    def save_appearance(self, value):
        if not isinstance(value.get("colors"), dict):
            raise ValueError("颜色格式无效。")
        with self.lock:
            settings = read_object(self.appearance_path)
            settings["colors"] = clean_theme(value["colors"])
            if value.get("removeImage") is True:
                self.background_path.unlink(missing_ok=True)
                settings["withoutImage"] = True
            replace_file(self.appearance_path, json.dumps(settings).encode("utf-8"))
        return self.appearance()

    def save_background(self, data):
        if not image_type(data):
            raise ValueError("请选择 JPG、PNG 或 WebP 图片。")
        with self.lock:
            replace_file(self.background_path, data)
        return self.appearance()

    def state(self):
        with self.lock:
            value = read_object(self.data_root / "canvas_ddl.json")
            if value and any(isinstance(value.get(group), list) for group in GROUPS):
                self.cached_snapshot = value
            data = self.cached_snapshot
            tasks = []
            for group in GROUPS:
                rows = data.get(group)
                if not isinstance(rows, list):
                    continue
                for entry in rows:
                    if isinstance(entry, dict) and isinstance(entry.get("name"), str):
                        item = {key: entry.get(key) for key in TASK_FIELDS}
                        item["submitted"] = group == "submitted" or entry.get("submitted") is True
                        item["source"] = entry.get("source") or ("announcement" if group == "announcements" else "assignment")
                        tasks.append(item)
            manual = read_object(self.data_root / "manual_tasks.json").get("tasks", [])
            if isinstance(manual, list):
                tasks.extend(row for row in manual if isinstance(row, dict))
            return {
                "hasSnapshot": bool(data) or bool(manual),
                "tasks": tasks,
                "syncedAt": data.get("generated_at"),
                "coursesChecked": data.get("courses_checked"),
                "canvas": canvas_origin(os.environ.get("CANVAS_BASE") or data.get("base_url") or DEFAULT_CANVAS),
                "appearance": self.appearance(),
                "job": self.job.copy(),
            }

    def save_manual(self, value):
        if not isinstance(value, dict):
            raise ValueError("事项格式无效。")
        action = value.get("action", "save")
        with self.lock:
            path = self.data_root / "manual_tasks.json"
            if path.exists():
                try:
                    existing = json.loads(path.read_text(encoding="utf-8-sig"))
                except (OSError, ValueError):
                    raise ValueError("手动事项文件无法读取，请检查文件。")
                if not isinstance(existing, dict):
                    raise ValueError("手动事项文件格式无效，请检查文件。")
            else:
                existing = {}
            rows = existing.get("tasks", [])
            if not isinstance(rows, list):
                raise ValueError("手动事项文件格式无效，请检查文件。")
            task_id = value.get("id")
            old = next((x for x in rows if isinstance(x, dict) and x.get("id") == task_id), None) if task_id else None
            if action in ("delete", "toggle"):
                if old is None:
                    raise ValueError("找不到该事项。")
                if action == "delete":
                    rows.remove(old)
                else:
                    old["submitted"] = not old.get("submitted", False)
            elif action == "save":
                if task_id and old is None:
                    raise ValueError("找不到要编辑的事项。")
                name = str(value.get("name", "")).strip()
                course = str(value.get("course", "")).strip()
                body = str(value.get("body", "")).strip()
                due = value.get("due_at", "")
                if not name or len(name) > 120 or len(course) > 120 or len(body) > 4000:
                    raise ValueError("请填写名称，并检查字段长度。")
                if due:
                    try:
                        parsed = datetime.fromisoformat(due)
                        if parsed.tzinfo is None:
                            parsed = parsed.replace(tzinfo=timezone(timedelta(hours=8)))
                        due = parsed.isoformat()
                    except (ValueError, TypeError):
                        raise ValueError("日期时间格式无效。")
                row = {"id": task_id or uuid.uuid4().hex, "name": name, "course": course,
                       "body": body, "due_at": due or None, "source": "manual",
                       "submitted": bool(old.get("submitted")) if old else False}
                if old:
                    rows[rows.index(old)] = row
                else:
                    rows.append(row)
            else:
                raise ValueError("操作无效。")
            replace_file(path, json.dumps({"tasks": rows}, ensure_ascii=False, indent=2).encode("utf-8"))
        return {"ok": True}

    def start(self, login):
        with self.lock:
            if self.job["state"] in {"syncing", "loggingIn"}:
                return False
            self.job = ({"state": "loggingIn", "message": "请在打开的学校登录窗口完成登录。"}
                        if login else {"state": "syncing", "message": "正在同步 Canvas…"})
        threading.Thread(target=self.run_sync, args=(login,), daemon=True).start()
        return True

    def run_sync(self, login):
        python = Path(sys.executable)
        if python.name.lower() == "pythonw.exe":
            python = python.with_name("python.exe")
        options = {"cwd": APP_ROOT, "stdin": subprocess.DEVNULL, "stdout": subprocess.DEVNULL,
                   "stderr": subprocess.DEVNULL,
                   "creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0)}
        status = "error"
        message = "同步失败，仍可查看上次保存的作业。"
        try:
            command = [python, APP_ROOT / "canvas_ddl.py"]
            if login:
                command.append("--login")
            result = subprocess.run(command, timeout=330 if login else 180, **options)
            if result.returncode == 0:
                status, message = "done", "同步完成。"
            elif result.returncode == 6:
                status, message = "error", "浏览器登录需要 Playwright。请按 README 安装，或使用你自己的 Canvas API 令牌。"
            elif result.returncode in {5, 7}:
                status, message = "needsLogin", "Canvas 会话未登录或已过期，请重新登录。"
        except subprocess.TimeoutExpired:
            message = "操作超时，请重试。上次保存的作业仍可查看。"
        except OSError:
            message = "无法启动本机 Canvas 同步程序。"
        finally:
            with self.lock:
                self.job = {"state": status, "message": message}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_args):
        pass

    def local_request(self, write=False):
        local = {f"localhost:{self.server.server_port}", f"127.0.0.1:{self.server.server_port}"}
        if self.headers.get("Host") not in local or self.headers.get("Sec-Fetch-Site") == "cross-site":
            self.send_error(403)
            return False
        if write and (self.headers.get("Origin") not in {f"http://{host}" for host in local}
                      or self.headers.get("X-Canvas-Workbench") != "local"):
            self.send_error(403)
            return False
        return True

    def output(self, data, content_type, status=200):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", "default-src 'self'; style-src 'self' 'unsafe-inline'; "
                         "img-src 'self' blob:; frame-ancestors 'none'; base-uri 'none'")
        self.end_headers()
        self.wfile.write(data)

    def json(self, data, status=200):
        self.output(json.dumps(data, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8", status)

    def do_GET(self):
        if not self.local_request():
            return
        route = urlsplit(self.path).path
        board = self.server.board
        if route == "/health":
            self.json({"service": "local-canvas-workbench"})
        elif route == "/api/state":
            self.json(board.state())
        elif route == "/api/background":
            image = board.background()
            if image:
                self.output(*image)
            else:
                self.send_error(404)
        elif route in STATIC_FILES:
            name, content_type = STATIC_FILES[route]
            self.output((WEB_ROOT / name).read_bytes(), content_type + "; charset=utf-8")
        else:
            self.send_error(404)

    def do_POST(self):
        if not self.local_request(write=True):
            return
        route = urlsplit(self.path).path
        board = self.server.board
        if route in {"/api/sync", "/api/login"}:
            accepted = board.start(login=route == "/api/login")
            self.json({"accepted": accepted}, 202 if accepted else 409)
            return
        if route not in {"/api/appearance", "/api/background", "/api/manual"}:
            self.send_error(404)
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= (IMAGE_LIMIT if route == "/api/background" else 16384):
                raise ValueError("文件过大或为空。")
            self.connection.settimeout(15)
            data = self.rfile.read(length)
            if route == "/api/background":
                self.json(board.save_background(data))
            else:
                value = json.loads(data)
                if not isinstance(value, dict):
                    raise ValueError("设置格式无效。")
                self.json(board.save_manual(value) if route == "/api/manual" else board.save_appearance(value))
        except (ValueError, UnicodeError) as error:
            self.json({"error": str(error)}, 400)
        except OSError:
            self.json({"error": "无法写入本机设置。"}, 500)


def open_edge(url):
    for key in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA"):
        if os.environ.get(key):
            edge = Path(os.environ[key]) / "Microsoft" / "Edge" / "Application" / "msedge.exe"
            if edge.is_file():
                subprocess.Popen([edge, url])
                return
    import webbrowser
    webbrowser.open(url)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--open-edge", action="store_true")
    args = parser.parse_args()
    url = f"http://localhost:{args.port}"
    try:
        server = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    except OSError:
        # A second shortcut click should open the same workbench.
        try:
            opener = build_opener(ProxyHandler({}))
            with opener.open(f"http://127.0.0.1:{args.port}/health", timeout=2) as response:
                existing = json.load(response).get("service") == "local-canvas-workbench"
        except (OSError, URLError, ValueError):
            existing = False
        if not existing:
            raise
        if args.open_edge:
            open_edge(url)
        return
    with server:
        server.board = Board(DATA_ROOT)
        if args.open_edge:
            threading.Thread(target=open_edge, args=(url,), daemon=True).start()
        server.serve_forever()


if __name__ == "__main__":
    main()
