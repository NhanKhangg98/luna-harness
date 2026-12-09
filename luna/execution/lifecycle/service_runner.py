"""Live Service Lifecycle Runner & Health Prober.

Addresses:
- Q-06: Green Bar Illusion (Launches real server binary to catch native startup crashes)
- S-03 / A-05: Strict process timeout, allowlisted env, and process-tree cleanup
- C5: Delegates execution to `BaseSandboxRuntime` (`HardenedLocalRuntime` or `DockerSandboxRuntime`)
"""

from luna.execution.lifecycle.runtime import (
    BaseSandboxRuntime,
    probe_tcp_port,
    resolve_sandbox_runtime,
)
from luna.execution.models import ServiceConfig, ServiceInstance


class ServiceRunner:
    """Manages the background execution, health probe, and graceful teardown of live services."""

    def __init__(
        self,
        config: ServiceConfig,
        runtime: BaseSandboxRuntime | None = None,
        sandbox_mode: str | None = None,
    ) -> None:
        self.config = config
        self.runtime = runtime or resolve_sandbox_runtime(sandbox_mode)
        self.instance: ServiceInstance | None = None

    @property
    def sandbox_mode(self) -> str:
        return self.runtime.mode_name

    @property
    def dropped_env_names(self) -> list[str]:
        """Names the sandbox removed from extra env (Requirement 9.2); never values."""
        return list(getattr(self.runtime, "dropped_env_names", []) or [])

    @property
    def server_logs(self) -> list[str]:
        """Returns collected stdout and stderr output lines."""
        return self.runtime.server_logs

    def is_port_open(self, host: str, port: int, timeout: float = 0.5) -> bool:
        """Probes whether a TCP socket is listening."""
        return probe_tcp_port(host, port, timeout=timeout)

    def start(self) -> ServiceInstance:
        """Boots the service inside the configured sandbox runtime and waits for readiness."""
        self.instance = self.runtime.start(self.config)
        return self.instance

    def stop(self) -> None:
        """Terminates the background process/container cleanly."""
        self.runtime.stop()
        if self.instance:
            self.instance.is_alive = False
