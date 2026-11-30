"""Live Service Lifecycle Runner & Health Prober.

Addresses:
- Q-06: Green Bar Illusion (Launches real server binary to catch native startup crashes)
- S-03 / A-05: Strict process timeout and cleanup
"""

import os
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

from luna.execution.lifecycle.port_manager import PortManager
from luna.execution.models import ServiceConfig, ServiceInstance


class ServiceRunner:
    """Manages the background execution, health probe, and graceful teardown of live services."""

    def __init__(self, config: ServiceConfig) -> None:
        self.config = config
        self.process: subprocess.Popen | None = None
        self.instance: ServiceInstance | None = None
        self._stdout_logs: list[str] = []
        self._stderr_logs: list[str] = []
        self._log_thread: threading.Thread | None = None

    @property
    def server_logs(self) -> list[str]:
        """Returns collected stdout and stderr output lines."""
        return self._stdout_logs + self._stderr_logs

    def is_port_open(self, host: str, port: int, timeout: float = 0.5) -> bool:
        """Probes whether a TCP socket is listening."""
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.settimeout(timeout)
            try:
                s.connect((host, port))
                return True
            except (OSError, TimeoutError):
                return False

    def start(self) -> ServiceInstance:
        """Boots the service in background and waits for TCP socket readiness."""
        # 1. Allocate port if needed
        if not self.config.port:
            self.config.port = PortManager.get_free_port()

        host = self.config.host
        port = self.config.port
        base_url = f"http://{host}:{port}"

        # 2. Determine command to launch
        cmd = list(self.config.command)
        if not cmd:
            entrypoint = self.config.entrypoint
            # If entrypoint is a python file
            if entrypoint.endswith(".py"):
                cmd = [sys.executable, entrypoint]
            elif ":" in entrypoint:
                # Uvicorn style: "main:app"
                cmd = [sys.executable, "-m", "uvicorn", entrypoint, "--host", host, "--port", str(port)]
            else:
                cmd = [sys.executable, entrypoint]

        # 3. Prepare environment
        env = dict(os.environ)
        env["PORT"] = str(port)
        env["HOST"] = host
        env["PYTHONUNBUFFERED"] = "1"
        env.update(self.config.env_vars)

        start_time = time.time()
        cwd = Path(self.config.working_dir).resolve()

        # 4. Spawn background process
        self.process = subprocess.Popen(
            cmd,
            cwd=str(cwd),
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            bufsize=1,
        )

        # 5. Background log reader thread
        def _read_stream(stream, target_list):
            try:
                for line in stream:
                    target_list.append(line.rstrip())
            except (ValueError, OSError):
                pass

        threading.Thread(target=_read_stream, args=(self.process.stdout, self._stdout_logs), daemon=True).start()
        threading.Thread(target=_read_stream, args=(self.process.stderr, self._stderr_logs), daemon=True).start()

        # 6. Readiness Probe loop (Wait for TCP port to open)
        deadline = start_time + self.config.startup_timeout_seconds
        is_ready = False

        while time.time() < deadline:
            # Check if process terminated prematurely (Crash on launch)
            ret_code = self.process.poll()
            if ret_code is not None:
                time.sleep(0.2)
                err_logs = "\n".join(self.server_logs[-10:])
                raise RuntimeError(
                    f"Service crashed immediately on startup (Exit code: {ret_code}).\nLogs:\n{err_logs}"
                )

            if self.is_port_open(host, port):
                is_ready = True
                break
            time.sleep(0.2)

        if not is_ready:
            self.stop()
            raise TimeoutError(
                f"Service failed to open port {port} within {self.config.startup_timeout_seconds}s timeout.\n"
                f"Logs: {self.server_logs[-5:]}"
            )

        elapsed = time.time() - start_time
        self.instance = ServiceInstance(
            pid=self.process.pid,
            host=host,
            port=port,
            base_url=base_url,
            is_alive=True,
            startup_time_seconds=round(elapsed, 2),
        )
        return self.instance

    def stop(self) -> None:
        """Terminates the background process cleanly."""
        if not self.process:
            return

        try:
            self.process.terminate()
            try:
                self.process.wait(timeout=3.0)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait(timeout=1.0)
        except OSError:
            pass
        finally:
            if self.instance:
                self.instance.is_alive = False
            self.process = None
