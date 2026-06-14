from __future__ import annotations

import json
import mimetypes
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, urlparse

from service import ChargingService, ServiceError


ROOT = Path(__file__).resolve().parent.parent
FRONTEND_DIST = ROOT / "frontend" / "dist"
FRONTEND_SRC = ROOT / "frontend"
DATA_PATH = ROOT / "data" / "state.json"
service = ChargingService(DATA_PATH)


class Handler(BaseHTTPRequestHandler):
    server_version = "ChargingStation/1.0"

    def do_GET(self) -> None:
        self._handle("GET")

    def do_POST(self) -> None:
        self._handle("POST")

    def do_PATCH(self) -> None:
        self._handle("PATCH")

    def do_PUT(self) -> None:
        self._handle("PUT")

    def _handle(self, method: str) -> None:
        parsed = urlparse(self.path)
        path = parsed.path
        try:
            if path.startswith("/api/"):
                result = self._route_api(method, path, parse_qs(parsed.query))
                if isinstance(result, tuple) and result[0] == "csv":
                    self._send_bytes(result[1].encode("utf-8-sig"), "text/csv; charset=utf-8", "验收快照.csv")
                elif isinstance(result, tuple) and result[0] == "xlsx":
                    self._send_bytes(result[1], "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", result[2])
                else:
                    self._send_json({"ok": True, "data": result})
                return
            self._serve_static(path)
        except ServiceError as exc:
            self._send_json({"ok": False, "error": exc.message}, exc.status)
        except Exception as exc:
            self._send_json({"ok": False, "error": f"服务器内部错误：{exc}"}, 500)

    def _route_api(self, method: str, path: str, query: dict[str, list[str]]) -> object:
        body = self._json_body()
        if method == "GET" and path == "/api/health":
            return {"status": "ok"}
        if method == "POST" and path == "/api/register":
            return service.register(body.get("username", ""), body.get("password", ""), body.get("car_id", ""), float(body.get("battery_capacity", 0)))
        if method == "POST" and path == "/api/login":
            return service.login(body.get("username", ""), body.get("password", ""))
        if method == "POST" and path == "/api/logout":
            service.logout(self._token())
            return {"message": "已退出"}
        if method == "GET" and path == "/api/state":
            return service.get_state()
        if method == "GET" and path == "/api/me":
            return service._public_user(service.user_from_token(self._token()))

        if path.startswith("/api/server/"):
            service.user_from_token(self._token(), "server")
            return self._route_server(method, path)

        if path.startswith("/api/user/"):
            user = service.user_from_token(self._token(), "user")
            return self._route_user(method, path, body, user)

        if path.startswith("/api/admin/"):
            service.user_from_token(self._token(), "admin")
            return self._route_admin(method, path, body, query)

        if path.startswith("/api/demo/"):
            service.user_from_token(self._token(), "admin")
            return self._route_demo(method, path, body)

        raise ServiceError("接口不存在", 404)

    def _route_server(self, method: str, path: str) -> object:
        if method == "GET" and path == "/api/server/overview":
            return service.server_overview()
        raise ServiceError("服务器端接口不存在", 404)

    def _route_user(self, method: str, path: str, body: dict, user: dict) -> object:
        username = user["username"]
        if method == "GET" and path == "/api/user/status":
            return service.request_status(username)
        if method == "GET" and path == "/api/user/bills":
            return service.user_bills(username)
        if method == "POST" and path == "/api/user/request":
            return service.create_request(username, body.get("mode", ""), float(body.get("requested_kwh", 0)))
        if method == "POST" and path == "/api/user/batch-request":
            return service.create_batch_request(username, float(body.get("requested_kwh", 0)))
        if method in {"PATCH", "POST"} and path == "/api/user/request":
            amount = body.get("requested_kwh")
            return service.modify_request(username, body.get("mode"), None if amount in (None, "") else float(amount))
        if method == "POST" and path == "/api/user/cancel":
            return service.cancel_or_end(username, body.get("reason", "用户取消"))
        raise ServiceError("用户接口不存在", 404)

    def _route_admin(self, method: str, path: str, body: dict, query: dict[str, list[str]]) -> object:
        if method == "PUT" and path == "/api/admin/config":
            return service.update_config(body)
        if method == "POST" and path == "/api/admin/reset":
            return service.reset_system(bool(body.get("keep_config", True)), body.get("start_time") or None, True)
        if method == "POST" and path == "/api/admin/time/set":
            return service.set_time(body.get("time", "06:00"))
        if method == "POST" and path == "/api/admin/time/advance":
            return service.advance_time(float(body.get("minutes", 0)))
        if method == "POST" and path == "/api/admin/time/advance-to":
            return service.advance_to_clock(body.get("time", "06:00"))
        if method == "POST" and path == "/api/admin/time/run":
            return service.set_clock_running(bool(body.get("running", True)))
        if method == "POST" and path == "/api/admin/pile":
            return service.set_pile_action(body.get("pile_id", ""), body.get("action", ""))
        if method == "GET" and path == "/api/admin/reports":
            return service.reports(query.get("period", ["day"])[0])
        raise ServiceError("管理员接口不存在", 404)

    def _route_demo(self, method: str, path: str, body: dict) -> object:
        if method == "GET" and path == "/api/demo/events":
            return service.demo_events()
        if method == "POST" and path == "/api/demo/reset":
            return service.demo_reset()
        if method == "POST" and path == "/api/demo/step":
            index = body.get("index")
            return service.demo_step(None if index in (None, "") else int(index))
        if method == "POST" and path == "/api/demo/run-all":
            return service.demo_run_all()
        if method == "POST" and path == "/api/demo/run-range":
            return service.demo_run_range(body.get("start_time", "06:00"), body.get("end_time", "09:30"))
        if method == "POST" and path == "/api/demo/template":
            return service.load_demo_template(body.get("filename", ""), body.get("content_base64", ""))
        if method == "POST" and path == "/api/demo/template/default":
            return service.reset_demo_template()
        if method == "POST" and path == "/api/demo/extension-single":
            return service.demo_extension_single()
        if method == "POST" and path == "/api/demo/extension-batch":
            return service.demo_extension_batch()
        if method == "POST" and path == "/api/demo/event":
            return service.execute_event(body.get("event", ""), body.get("time") or None)
        if method == "GET" and path == "/api/demo/snapshots.csv":
            return ("csv", service.snapshots_csv())
        if method == "GET" and path == "/api/demo/snapshots.xlsx":
            return ("xlsx", service.snapshots_xlsx(), "作业验收用例-自动填写.xlsx")
        raise ServiceError("验收演示接口不存在", 404)

    def _json_body(self) -> dict:
        length = int(self.headers.get("Content-Length", "0") or "0")
        if length <= 0:
            return {}
        raw = self.rfile.read(length)
        if not raw:
            return {}
        return json.loads(raw.decode("utf-8"))

    def _token(self) -> str | None:
        header = self.headers.get("Authorization", "")
        if header.startswith("Bearer "):
            return header[7:]
        return None

    def _send_json(self, payload: dict, status: int = 200) -> None:
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _send_bytes(self, data: bytes, content_type: str, filename: str | None = None) -> None:
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        if filename:
            fallback = "acceptance-report.csv" if filename.lower().endswith(".csv") else "acceptance-report.xlsx"
            self.send_header("Content-Disposition", f"attachment; filename=\"{fallback}\"; filename*=UTF-8''{quote(filename)}")
        self.end_headers()
        self.wfile.write(data)

    def _serve_static(self, path: str) -> None:
        frontend_root = FRONTEND_DIST if FRONTEND_DIST.exists() else FRONTEND_SRC
        if path in {"", "/"}:
            file_path = frontend_root / "index.html"
        else:
            relative = path.lstrip("/")
            file_path = (frontend_root / relative).resolve()
            if frontend_root.resolve() not in file_path.parents and file_path != frontend_root.resolve():
                raise ServiceError("非法路径", 403)
        if not file_path.exists() or not file_path.is_file():
            raise ServiceError("页面不存在", 404)
        content_type = mimetypes.guess_type(file_path.name)[0] or "application/octet-stream"
        self._send_bytes(file_path.read_bytes(), content_type)

    def log_message(self, format: str, *args) -> None:
        return


def main() -> None:
    host = "127.0.0.1"
    port = 8000
    httpd = ThreadingHTTPServer((host, port), Handler)
    print(f"智能充电桩调度计费系统已启动：http://{host}:{port}")
    print("默认管理员：admin / admin")
    print("默认服务器端：server / server")
    httpd.serve_forever()


if __name__ == "__main__":
    main()
