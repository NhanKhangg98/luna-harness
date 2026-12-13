"""Execution Sandbox Runtime Port & Adapters (Hexagonal Architecture — W2-03).

Addresses:
- C5 / OWASP LLM02 & LLM06: Never expose host API keys / secrets to target code under test.
- H9 / A-05: Hard process-tree termination on Windows & POSIX to eliminate zombie/hung processes.
- Multi-environment readiness: `HardenedLocalRuntime` for internal dev, `DockerSandboxRuntime`
  for untrusted / CI / Enterprise environments (fail-closed when Docker is requested but unavailable).
"""

import logging
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
from abc import ABC, abstractmethod
from pathlib import Path
from uuid import uuid4

from luna.core.errors import InvalidInputError, SandboxStartupTimeoutError, SandboxUnavailableError
from luna.core.security.dlp import ZeroTrustDLP
from luna.execution.lifecycle.port_manager import PortManager
from luna.execution.models import ServiceConfig, ServiceInstance
from luna.settings import DEFAULT_DOCKER_IMAGE, LunaSettings
from luna.settings_context import current as current_settings

# BL-26 M6: HOME and USERPROFILE are intentionally excluded so sandboxed child processes do not
# inherit pointers to host personal directories (e.g. ~/.ssh, ~/.luna/keys).
SAFE_HOST_ENV_ALLOWLIST: frozenset[str] = frozenset({
    "PATH",
    "SYSTEMROOT",
    "COMSPEC",
    "PATHEXT",
    "WINDIR",
    "TEMP",
    "TMP",
    "LANG",
    "LC_ALL",
    "PYTHONPATH",
    "VIRTUAL_ENV",
})

SENSITIVE_ENV_MARKERS: tuple[str, ...] = (
    "KEY",
    "TOKEN",
    "SECRET",
    "PASSWORD",
    "PASSWD",
    "CREDENTIAL",
    "AUTH",
    "COOKIE",
    "PRIVATE",
)

_CAMEL_BOUNDARY_RE = re.compile(r"([a-z0-9])([A-Z])")
# BL-26 M6 (fail-closed): block every AUTH occurrence except genuine AUTHOR* words
# (AUTHOR, AUTHORS, AUTHORED, AUTHORING, AUTHORSHIP, AUTHORIAL, AUTHOR_NAME, authorName...).
# Splitting camelCase before uppercasing keeps both `authorName` safe and `basicAuth` blocked.
_AUTH_MARKER_RE = re.compile(
    r"AUTH(?!OR(?:$|[^A-Z]|S(?:$|[^A-Z])|ED(?:$|[^A-Z])|ING(?:$|[^A-Z])|SHIP|IAL))"
)
_SUBSTRING_ENV_MARKERS: tuple[str, ...] = tuple(m for m in SENSITIVE_ENV_MARKERS if m != "AUTH")


logger = logging.getLogger(__name__)
_dlp = ZeroTrustDLP()


def _is_sensitive_name(name: str) -> bool:
    raw_upper = name.upper()
    if any(marker in raw_upper for marker in _SUBSTRING_ENV_MARKERS):
        return True
    normalized = _CAMEL_BOUNDARY_RE.sub(r"\1_\2", name).upper()
    # Fail-closed if mixed-case split an `AUTH` occurrence (e.g. `AuTh` -> `AU_TH`).
    if raw_upper.count("AUTH") != normalized.count("AUTH"):
        return True
    return bool(_AUTH_MARKER_RE.search(normalized))


def filter_extra_env(
    extra_env: dict[str, str] | None,
    allowlist: list[str] | tuple[str, ...] | frozenset[str] | None = None,
) -> tuple[dict[str, str], list[str]]:
    """Applies the sensitive-name filter to `extra_env` (Requirement 9, D15).

    Returns (kept, dropped_names). A name listed in `allowlist` is kept even if it looks
    sensitive (9.3). Dropped names are logged at warning level; values never are (9.2).
    """
    allowed = {a.strip() for a in (allowlist or []) if a and a.strip()}
    kept: dict[str, str] = {}
    dropped: list[str] = []
    for name, value in (extra_env or {}).items():
        if _is_sensitive_name(name) and name not in allowed:
            dropped.append(name)
        else:
            kept[name] = value
    if dropped:
        logger.warning("Sandbox dropped sensitive extra_env names (values withheld): %s", ", ".join(sorted(dropped)))
    return kept, sorted(dropped)


def build_sanitized_env(
    port: int,
    host: str,
    extra_env: dict[str, str] | None = None,
    allowlist: list[str] | tuple[str, ...] | frozenset[str] | None = None,
) -> dict[str, str]:
    """Constructs a minimal allowlisted environment stripping all host secrets/API keys.

    `extra_env` goes through the same sensitive-name filter as inherited variables (9.1)."""
    sanitized: dict[str, str] = {}
    for key in SAFE_HOST_ENV_ALLOWLIST:
        val = os.environ.get(key)
        if val is not None:
            sanitized[key] = val

    for key in list(sanitized.keys()):
        if _is_sensitive_name(key):
            sanitized.pop(key, None)

    sanitized["PORT"] = str(port)
    sanitized["HOST"] = host
    sanitized["PYTHONUNBUFFERED"] = "1"
    kept, _ = filter_extra_env(extra_env, allowlist)
    sanitized.update(kept)
    return sanitized


def probe_tcp_port(host: str, port: int, timeout: float = 0.5) -> bool:
    """Probes whether a TCP socket is accepting connections."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(timeout)
        try:
            sock.connect((host, port))
            return True
        except (OSError, TimeoutError):
            return False


class BaseSandboxRuntime(ABC):
    """Port interface for running a target service under controlled isolation."""

    mode_name: str = "abstract"
    #: Names removed from `extra_env` by the last start/command build (never values).
    dropped_env_names: list[str] = []  # noqa: RUF012 - replaced per instance before use

    @property
    @abstractmethod
    def server_logs(self) -> list[str]:
        """Returns collected stdout/stderr log lines from the running service."""

    @abstractmethod
    def start(self, config: ServiceConfig) -> ServiceInstance:
        """Boots the service inside the sandbox runtime and waits for readiness."""

    @abstractmethod
    def stop(self) -> None:
        """Cleanly terminates and destroys the sandbox process/container."""


class HardenedLocalRuntime(BaseSandboxRuntime):
    """Hardened local process runtime for internal development environments."""

    mode_name: str = "local-hardened"

    def __init__(self) -> None:
        self.process: subprocess.Popen | None = None
        self.instance: ServiceInstance | None = None
        self._stdout_logs: list[str] = []
        self._stderr_logs: list[str] = []

    @property
    def server_logs(self) -> list[str]:
        return self._stdout_logs + self._stderr_logs

    def start(self, config: ServiceConfig) -> ServiceInstance:
        if not config.port:
            config.port = PortManager.get_free_port()

        host = config.host
        port = config.port
        base_url = f"http://{host}:{port}"

        cmd = list(config.command)
        if not cmd:
            entrypoint = config.entrypoint
            if entrypoint.endswith(".py"):
                cmd = [sys.executable, entrypoint]
            elif ":" in entrypoint:
                cmd = [sys.executable, "-m", "uvicorn", entrypoint, "--host", host, "--port", str(port)]
            else:
                cmd = [sys.executable, entrypoint]

        kept_env, self.dropped_env_names = filter_extra_env(config.env_vars, config.env_allowlist)
        env = build_sanitized_env(port=port, host=host, extra_env=kept_env, allowlist=config.env_allowlist)
        start_time = time.time()
        cwd = Path(config.working_dir).resolve()

        popen_kwargs: dict = {
            "cwd": str(cwd),
            "env": env,
            "stdin": subprocess.DEVNULL,
            "stdout": subprocess.PIPE,
            "stderr": subprocess.PIPE,
            "text": True,
            "bufsize": 1,
        }
        if os.name == "nt":
            popen_kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP  # type: ignore[attr-defined]  # win32-only constant
        else:
            popen_kwargs["start_new_session"] = True

        self.process = subprocess.Popen(cmd, **popen_kwargs)

        def _read_stream(stream, target_list: list[str]) -> None:
            try:
                for line in stream:
                    target_list.append(line.rstrip())
            except (ValueError, OSError):
                pass

        threading.Thread(target=_read_stream, args=(self.process.stdout, self._stdout_logs), daemon=True).start()
        threading.Thread(target=_read_stream, args=(self.process.stderr, self._stderr_logs), daemon=True).start()

        deadline = start_time + config.startup_timeout_seconds
        is_ready = False

        while time.time() < deadline:
            ret_code = self.process.poll()
            if ret_code is not None:
                time.sleep(0.15)
                err_logs = _dlp.sanitize("\n".join(self.server_logs[-10:])).clean_text
                raise SandboxUnavailableError(
                    f"Service crashed immediately on startup (Exit code: {ret_code}).\nLogs:\n{err_logs}",
                    details={"runtime": self.mode_name, "exit_code": ret_code},
                )

            if probe_tcp_port(host, port):
                is_ready = True
                break
            time.sleep(0.2)

        if not is_ready:
            self.stop()
            tail_logs = _dlp.sanitize(str(self.server_logs[-5:])).clean_text
            raise SandboxStartupTimeoutError(
                f"Service failed to open port {port} within {config.startup_timeout_seconds}s timeout.\n"
                f"Logs: {tail_logs}",
                details={
                    "runtime": self.mode_name,
                    "port": port,
                    "timeout_seconds": config.startup_timeout_seconds,
                    "reason": "STARTUP_TIMEOUT",
                },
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
        if not self.process:
            return

        pid = self.process.pid
        try:
            if os.name == "nt":
                self.process.terminate()
                try:
                    self.process.wait(timeout=2.0)
                except subprocess.TimeoutExpired:
                    subprocess.run(
                        ["taskkill", "/T", "/F", "/PID", str(pid)],
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                        timeout=5.0,
                        check=False,
                    )
                    self.process.wait(timeout=1.0)
            else:
                try:
                    os.killpg(os.getpgid(pid), signal.SIGTERM)  # type: ignore[attr-defined]  # POSIX-only: killpg, getpgid
                except ProcessLookupError:
                    pass
                try:
                    self.process.wait(timeout=2.0)
                except subprocess.TimeoutExpired:
                    try:
                        os.killpg(os.getpgid(pid), signal.SIGKILL)  # type: ignore[attr-defined]  # POSIX-only: killpg, getpgid
                    except ProcessLookupError:
                        pass
                    self.process.wait(timeout=1.0)
        except OSError:
            pass
        finally:
            if self.instance:
                self.instance.is_alive = False
            self.process = None


class DockerSandboxRuntime(BaseSandboxRuntime):
    """Containerized sandbox runtime for CI, Enterprise, and untrusted workloads (fail-closed)."""

    mode_name: str = "docker-sandbox"

    def __init__(
        self,
        image: str | None = None,
        memory_limit: str = "512m",
        cpu_limit: str = "1.0",
        pids_limit: int = 128,
        network_mode: str = "bridge",
    ) -> None:
        self.image: str = image or DEFAULT_DOCKER_IMAGE
        self.memory_limit = memory_limit
        self.cpu_limit = cpu_limit
        self.pids_limit = pids_limit
        self.network_mode = network_mode
        self.container_name: str | None = None
        self.process: subprocess.Popen | None = None
        self.instance: ServiceInstance | None = None
        self._logs: list[str] = []

    @property
    def server_logs(self) -> list[str]:
        return list(self._logs)

    @staticmethod
    def is_docker_available() -> bool:
        if not shutil.which("docker"):
            return False
        try:
            res = subprocess.run(
                ["docker", "info"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=3.0,
                check=False,
            )
            return res.returncode == 0
        except (OSError, subprocess.SubprocessError):
            return False

    def build_docker_command(self, config: ServiceConfig, port: int, container_name: str) -> list[str]:
        cwd = str(Path(config.working_dir).resolve())
        cmd = [
            "docker", "run",
            "--rm",
            "--name", container_name,
            "--read-only",
            "--tmpfs", "/tmp:rw,noexec,nosuid,size=64m",
            "--cap-drop=ALL",
            "--security-opt=no-new-privileges",
            "--memory", self.memory_limit,
            "--cpus", self.cpu_limit,
            "--pids-limit", str(self.pids_limit),
            "--network", self.network_mode,
            "-v", f"{cwd}:/workspace:ro",
            "-w", "/workspace",
            "-e", f"PORT={port}",
            "-e", "HOST=0.0.0.0",
            "-e", "PYTHONUNBUFFERED=1",
        ]
        if self.network_mode != "none":
            cmd.extend(["-p", f"127.0.0.1:{port}:{port}"])

        kept_env, self.dropped_env_names = filter_extra_env(config.env_vars, config.env_allowlist)
        for k, v in kept_env.items():
            cmd.extend(["-e", f"{k}={v}"])

        cmd.append(self.image)

        if config.command:
            cmd.extend(config.command)
        elif config.entrypoint.endswith(".py"):
            cmd.extend(["python", config.entrypoint])
        elif ":" in config.entrypoint:
            cmd.extend(["python", "-m", "uvicorn", config.entrypoint, "--host", "0.0.0.0", "--port", str(port)])
        else:
            cmd.extend(["python", config.entrypoint])
        return cmd

    def start(self, config: ServiceConfig) -> ServiceInstance:
        if not self.is_docker_available():
            raise SandboxUnavailableError(
                "DockerSandboxRuntime (fail-closed): LUNA_SANDBOX_MODE=docker was requested but the Docker daemon "
                "is unavailable. Refusing to silently fall back to running directly on the host.",
                details={"runtime": self.mode_name, "reason": "DOCKER_DAEMON_UNAVAILABLE"},
            )

        if not config.port:
            config.port = PortManager.get_free_port()

        port = config.port
        host = config.host
        self.container_name = f"luna-sandbox-{uuid4().hex[:8]}"
        cmd = self.build_docker_command(config, port=port, container_name=self.container_name)

        start_time = time.time()
        self.process = subprocess.Popen(
            cmd,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            bufsize=1,
        )

        def _collect(stream) -> None:
            try:
                for line in stream:
                    self._logs.append(line.rstrip())
            except (ValueError, OSError):
                pass

        threading.Thread(target=_collect, args=(self.process.stdout,), daemon=True).start()

        deadline = start_time + config.startup_timeout_seconds
        while time.time() < deadline:
            if self.process.poll() is not None:
                err_logs = _dlp.sanitize("\n".join(self._logs[-10:])).clean_text
                safe_image = _dlp.sanitize(self.image).clean_text
                raise SandboxUnavailableError(
                    f"Docker sandbox exited prematurely:\n{err_logs}",
                    details={"runtime": self.mode_name, "image": safe_image},
                )
            if self.network_mode == "none" or probe_tcp_port(host, port):
                self.instance = ServiceInstance(
                    pid=self.process.pid,
                    host=host,
                    port=port,
                    base_url=f"http://{host}:{port}",
                    is_alive=True,
                    startup_time_seconds=round(time.time() - start_time, 2),
                )
                return self.instance
            time.sleep(0.25)

        self.stop()
        raise SandboxStartupTimeoutError(
            f"Docker sandbox failed to open port {port} within {config.startup_timeout_seconds}s.",
            details={
                "runtime": self.mode_name,
                "port": port,
                "timeout_seconds": config.startup_timeout_seconds,
                "reason": "STARTUP_TIMEOUT",
            },
        )

    def stop(self) -> None:
        if self.container_name:
            try:
                subprocess.run(
                    ["docker", "rm", "-f", self.container_name],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=5.0,
                    check=False,
                )
            except (OSError, subprocess.SubprocessError):
                pass
            self.container_name = None
        if self.process:
            try:
                self.process.terminate()
                self.process.wait(timeout=2.0)
            except (OSError, subprocess.TimeoutExpired):
                pass
            self.process = None
        if self.instance:
            self.instance.is_alive = False


def resolve_sandbox_runtime(mode: str | None = None, *, settings: LunaSettings | None = None) -> BaseSandboxRuntime:
    """Resolves the configured sandbox runtime adapter (`LUNA_SANDBOX_MODE`, `LUNA_DOCKER_IMAGE` via Luna_Settings)."""
    settings = settings or current_settings()
    raw_mode = (mode or settings.luna_sandbox_mode).strip()
    selected = raw_mode.lower()
    if selected in ("docker", "docker-sandbox"):
        return DockerSandboxRuntime(image=settings.luna_docker_image)
    if selected in ("local", "local-hardened"):
        return HardenedLocalRuntime()
    # Sanitize original-case input before any lowercasing so case-sensitive DLP patterns match (B-2).
    safe_mode = _dlp.sanitize(raw_mode).clean_text
    raise InvalidInputError(
        f"Unknown LUNA_SANDBOX_MODE '{safe_mode}'. Use 'local' or 'docker'.",
        details={"field": "LUNA_SANDBOX_MODE", "value": safe_mode, "allowed": ["local", "docker"]},
    )
