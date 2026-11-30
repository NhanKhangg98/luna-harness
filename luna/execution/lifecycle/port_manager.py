"""Dynamic TCP Port Allocation & Conflict Prevention.

Addresses:
- T-01: Port collision and flaky socket binding
"""

import socket


class PortManager:
    """Allocates free ephemeral TCP ports on localhost."""

    @staticmethod
    def get_free_port(start_port: int = 8820, max_tries: int = 100) -> int:
        """Finds the next available unbound TCP port."""
        for port in range(start_port, start_port + max_tries):
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
                try:
                    s.bind(("127.0.0.1", port))
                    return port
                except OSError:
                    continue

        # Fallback to OS-assigned ephemeral port (bind to 0)
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.bind(("127.0.0.1", 0))
            return s.getsockname()[1]
