from __future__ import annotations

import json
import mimetypes
import threading
import time
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from market_model import MarketConfig, MarketSimulation
from market_model.dashboard_analytics import generate_dashboard_analytics


BASE_DIR = Path(__file__).resolve().parent
WEB_DIR = BASE_DIR / "web"
OUTPUT_DIR = BASE_DIR / "outputs"


class SimulationController:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._simulation = MarketSimulation(MarketConfig().to_dict())
        self._session_id = 0
        self._latest_export_path: str | None = None
        self._ticks_per_second = 2.0
        self._api_history_limit = 960
        self._runner_thread: threading.Thread | None = None
        self._runner_stop = threading.Event()
        self._runner_performance: dict[str, float | int | bool | None] = {
            "enabled": False,
            "sample_count": 0,
            "last_step_ms": None,
            "average_step_ms": None,
            "last_sleep_ms": None,
            "average_sleep_ms": None,
            "last_utilization": None,
            "average_utilization": None,
        }

    def _is_running_locked(self) -> bool:
        thread = self._runner_thread
        return thread is not None and thread.is_alive() and not self._runner_stop.is_set()

    def _runtime_state_locked(self) -> dict:
        tick_limit = self._simulation.config.n_ticks
        remaining_ticks = None if tick_limit == 0 else max(0, tick_limit - self._simulation.tick)
        return {
            "is_running": self._is_running_locked(),
            "ticks_per_second": self._ticks_per_second,
            "tick_interval_ms": 1000.0 / self._ticks_per_second,
            "mode": "continuous" if tick_limit == 0 else "bounded",
            "tick_limit": tick_limit,
            "remaining_ticks": remaining_ticks,
            "performance": dict(self._runner_performance),
        }

    def _reset_runner_performance_locked(self) -> None:
        self._runner_performance = {
            "enabled": bool(self._simulation.config.performance_tracking_enabled),
            "sample_count": 0,
            "last_step_ms": None,
            "average_step_ms": None,
            "last_sleep_ms": None,
            "average_sleep_ms": None,
            "last_utilization": None,
            "average_utilization": None,
        }

    def _update_runner_performance_locked(self, *, step_ms: float, sleep_ms: float) -> None:
        enabled = bool(self._simulation.config.performance_tracking_enabled)
        if not enabled:
            self._reset_runner_performance_locked()
            return

        sample_count = int(self._runner_performance.get("sample_count", 0) or 0) + 1
        previous_weight = max(sample_count - 1, 0)
        utilization = 0.0 if step_ms <= 0.0 and sleep_ms <= 0.0 else step_ms / max(step_ms + sleep_ms, 1e-9)

        def blended(key: str, latest_value: float) -> float:
            previous = self._runner_performance.get(key)
            if previous is None:
                return float(latest_value)
            return float((float(previous) * previous_weight + latest_value) / sample_count)

        self._runner_performance = {
            "enabled": True,
            "sample_count": sample_count,
            "last_step_ms": float(step_ms),
            "average_step_ms": blended("average_step_ms", float(step_ms)),
            "last_sleep_ms": float(sleep_ms),
            "average_sleep_ms": blended("average_sleep_ms", float(sleep_ms)),
            "last_utilization": float(utilization),
            "average_utilization": blended("average_utilization", float(utilization)),
        }

    def _simulation_done_locked(self) -> bool:
        tick_limit = self._simulation.config.n_ticks
        return tick_limit > 0 and self._simulation.tick >= tick_limit

    def _compose_state_locked(self) -> dict:
        state = self._simulation.current_state(history_limit=self._api_history_limit)
        state["runtime"] = self._runtime_state_locked()
        state["session_id"] = self._session_id
        return state

    def _compose_delta_locked(
        self,
        since_tick: int,
        *,
        focus_node_id: str | None = None,
        focus_asset_id: str | None = None,
        requested_node_ids: set[str] | None = None,
    ) -> dict:
        state = self._simulation.delta_state(
            since_tick=since_tick,
            history_limit=self._api_history_limit,
            focus_node_id=focus_node_id,
            focus_asset_id=focus_asset_id,
            requested_node_ids=requested_node_ids,
        )
        state["runtime"] = self._runtime_state_locked()
        state["session_id"] = self._session_id
        return state

    def _runner_loop(self, stop_event: threading.Event) -> None:
        next_step_at = time.monotonic()
        try:
            while not stop_event.is_set():
                with self._lock:
                    if self._simulation_done_locked():
                        break
                    step_started_at = time.perf_counter()
                    self._simulation.world_step(return_state=False)
                    step_ms = (time.perf_counter() - step_started_at) * 1000.0
                    ticks_per_second = self._ticks_per_second

                interval = 1.0 / max(ticks_per_second, 0.001)
                now = time.monotonic()
                next_step_at = max(next_step_at + interval, now)
                sleep_s = max(0.0, next_step_at - now)
                with self._lock:
                    self._update_runner_performance_locked(step_ms=step_ms, sleep_ms=sleep_s * 1000.0)
                if stop_event.wait(sleep_s):
                    break
        finally:
            with self._lock:
                if self._runner_thread is threading.current_thread():
                    self._runner_thread = None
                    if self._runner_stop is stop_event:
                        self._runner_stop = threading.Event()

    def _stop_runner(self) -> None:
        thread: threading.Thread | None = None
        with self._lock:
            thread = self._runner_thread
            if thread is not None and thread.is_alive():
                self._runner_stop.set()

        if thread is not None and thread.is_alive() and thread is not threading.current_thread():
            thread.join()

    def reset(self, raw_config: dict | None) -> dict:
        self._stop_runner()
        with self._lock:
            simulation = MarketSimulation(raw_config)
            self._session_id += 1
            self._simulation = simulation
            self._reset_runner_performance_locked()
            return self._compose_state_locked()

    def step(self, steps: int) -> dict:
        self._stop_runner()
        with self._lock:
            self._simulation.run(steps=steps)
            return self._compose_state_locked()

    def state(self) -> dict:
        with self._lock:
            return self._compose_state_locked()

    def delta(
        self,
        since_tick: int,
        focus_node_id: str | None = None,
        focus_asset_id: str | None = None,
        requested_node_ids: set[str] | None = None,
    ) -> dict:
        with self._lock:
            return self._compose_delta_locked(
                since_tick,
                focus_node_id=focus_node_id,
                focus_asset_id=focus_asset_id,
                requested_node_ids=requested_node_ids,
            )

    def trigger_event(self, definition_id: str, node_id: str | None = None) -> dict:
        self._stop_runner()
        with self._lock:
            self._simulation.trigger_event(definition_id, node_id=node_id)
            return self._compose_state_locked()

    def start(self, ticks_per_second: float | None = None) -> dict:
        requested_rate = None if ticks_per_second is None else float(ticks_per_second)
        if requested_rate is not None and requested_rate <= 0:
            raise ValueError("ticks_per_second must be positive")

        join_thread: threading.Thread | None = None
        while True:
            with self._lock:
                if requested_rate is not None:
                    self._ticks_per_second = requested_rate

                thread = self._runner_thread
                if thread is not None and thread.is_alive():
                    if not self._runner_stop.is_set():
                        return self._compose_state_locked()
                    join_thread = thread
                else:
                    if self._simulation_done_locked():
                        return self._compose_state_locked()
                    stop_event = threading.Event()
                    runner = threading.Thread(
                        target=self._runner_loop,
                        args=(stop_event,),
                        daemon=True,
                        name="market-simulation-runner",
                    )
                    self._runner_stop = stop_event
                    self._runner_thread = runner
                    runner.start()
                    return self._compose_state_locked()

            if join_thread is not None:
                join_thread.join()
                join_thread = None

    def pause(self) -> dict:
        self._stop_runner()
        with self._lock:
            return self._compose_state_locked()

    def export(self) -> dict:
        with self._lock:
            path = self._simulation.export_run(OUTPUT_DIR)
            self._latest_export_path = str(path)
            return {"export_path": str(path)}

    def analytics(self, payload: dict | None) -> dict:
        with self._lock:
            analytics = generate_dashboard_analytics(self._simulation, payload)
            analytics["session_id"] = self._session_id
            return analytics

    def latest_export(self) -> str | None:
        with self._lock:
            return self._latest_export_path


controller = SimulationController()


class MarketRequestHandler(BaseHTTPRequestHandler):
    server_version = "MockEquityKernelHTTP/1.1"

    def _send_json(self, payload: dict, status: int = HTTPStatus.OK) -> None:
        body = json.dumps(payload, separators=(",", ":")).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _send_bytes(self, payload: bytes, content_type: str, status: int = HTTPStatus.OK) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Pragma", "no-cache")
        self.send_header("Expires", "0")
        self.end_headers()
        self.wfile.write(payload)

    def _read_json(self) -> dict:
        length = int(self.headers.get("Content-Length", "0") or 0)
        if length <= 0:
            return {}
        raw = self.rfile.read(length)
        if not raw:
            return {}
        return json.loads(raw.decode("utf-8"))

    def _serve_static(self, path: str) -> bool:
        target = (WEB_DIR / path.lstrip("/")).resolve()
        if not str(target).startswith(str(WEB_DIR.resolve())) or not target.exists() or not target.is_file():
            return False
        content_type, _ = mimetypes.guess_type(target.name)
        self._send_bytes(target.read_bytes(), content_type or "application/octet-stream")
        return True

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path

        if path == "/" or path == "/index.html":
            return self._send_bytes((WEB_DIR / "index.html").read_bytes(), "text/html; charset=utf-8")
        if path == "/styles.css" or path == "/app.js":
            served = self._serve_static(path)
            if served:
                return
        if path == "/api/default-config":
            return self._send_json(MarketConfig().to_dict())
        if path == "/api/state":
            return self._send_json(controller.state())
        if path == "/api/delta":
            query = parse_qs(parsed.query)
            try:
                since_tick = int(query.get("since_tick", ["0"])[0])
            except ValueError:
                return self._send_json(
                    {"error": "invalid_since_tick", "detail": "since_tick must be an integer"},
                    status=HTTPStatus.BAD_REQUEST,
                )
            focus_node_id = query.get("focus_node_id", [None])[0]
            focus_asset_id = query.get("focus_asset_id", [None])[0]
            requested_node_tokens = query.get("requested_node_ids", [""])[0]
            requested_node_ids = {
                token.strip()
                for token in str(requested_node_tokens).split(",")
                if token.strip()
            }
            return self._send_json(
                controller.delta(
                    since_tick,
                    focus_node_id=None if focus_node_id in (None, "") else str(focus_node_id),
                    focus_asset_id=None if focus_asset_id in (None, "") else str(focus_asset_id),
                    requested_node_ids=requested_node_ids or None,
                )
            )

        self._send_json({"error": "not_found", "path": path}, status=HTTPStatus.NOT_FOUND)

    def do_POST(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path

        try:
            payload = self._read_json()
        except json.JSONDecodeError:
            return self._send_json({"error": "invalid_json"}, status=HTTPStatus.BAD_REQUEST)

        if path == "/api/reset":
            try:
                return self._send_json(controller.reset(payload))
            except Exception as exc:
                return self._send_json({"error": "reset_failed", "detail": str(exc)}, status=HTTPStatus.BAD_REQUEST)

        if path == "/api/step":
            try:
                steps = int(payload.get("steps", 1))
                return self._send_json(controller.step(steps))
            except Exception as exc:
                return self._send_json({"error": "step_failed", "detail": str(exc)}, status=HTTPStatus.BAD_REQUEST)

        if path == "/api/runtime":
            command = str(payload.get("command", "")).strip().lower()
            try:
                if command == "start":
                    return self._send_json(controller.start(payload.get("ticks_per_second")))
                if command == "pause":
                    return self._send_json(controller.pause())
                return self._send_json(
                    {"error": "invalid_runtime_command", "detail": "expected start or pause"},
                    status=HTTPStatus.BAD_REQUEST,
                )
            except Exception as exc:
                return self._send_json({"error": "runtime_failed", "detail": str(exc)}, status=HTTPStatus.BAD_REQUEST)

        if path == "/api/event-trigger":
            definition_id = str(payload.get("definition_id", "")).strip()
            node_id = payload.get("node_id")
            if not definition_id:
                return self._send_json(
                    {"error": "invalid_event_trigger", "detail": "definition_id is required"},
                    status=HTTPStatus.BAD_REQUEST,
                )
            try:
                return self._send_json(controller.trigger_event(definition_id, None if node_id in (None, "") else str(node_id)))
            except Exception as exc:
                return self._send_json({"error": "event_trigger_failed", "detail": str(exc)}, status=HTTPStatus.BAD_REQUEST)

        if path == "/api/export":
            OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
            return self._send_json(controller.export())

        if path == "/api/analytics":
            try:
                return self._send_json(controller.analytics(payload))
            except Exception as exc:
                return self._send_json({"error": "analytics_failed", "detail": str(exc)}, status=HTTPStatus.BAD_REQUEST)

        self._send_json({"error": "not_found", "path": path}, status=HTTPStatus.NOT_FOUND)

    def log_message(self, format: str, *args) -> None:
        return


def run(host: str = "127.0.0.1", port: int = 8000) -> None:
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    httpd = ThreadingHTTPServer((host, port), MarketRequestHandler)
    print(f"Serving Mock Equity Market Kernel on http://{host}:{port}")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        controller.pause()
        httpd.server_close()


if __name__ == "__main__":
    run()
