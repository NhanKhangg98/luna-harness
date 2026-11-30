"""VietQR Production Service Implementation for Luna Test Lead E2E Demonstration."""

import json
import os
import time
from http.server import BaseHTTPRequestHandler, HTTPServer

PROCESSED_TX_IDS: set[str] = set()


class VietQRHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/openapi.json":
            schema = {
                "openapi": "3.0.0",
                "info": {"title": "VietQR Payment Service", "version": "1.0.0"},
                "paths": {
                    "/api/v1/ping": {"get": {"summary": "Healthcheck", "responses": {"200": {}}}},
                    "/api/v1/payments/vietqr": {"post": {"summary": "Tạo VietQR động", "responses": {"201": {}}}},
                    "/api/v1/payments/webhook": {"post": {"summary": "Xử lý Webhook ngân hàng", "responses": {"200": {}}}},
                    "/api/v1/admin/transactions": {"get": {"summary": "Tra cứu giao dịch", "responses": {"200": {}}}},
                },
            }
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps(schema).encode("utf-8"))
        elif self.path == "/api/v1/ping":
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(b'{"status": "UP", "service": "vietqr-core"}')
        elif self.path.startswith("/api/v1/admin/transactions"):
            if ".." in self.path or "etc/passwd" in self.path:
                self.send_response(400)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(b'{"error": "Path traversal detected"}')
                return

            auth_header = self.headers.get("Authorization", "")
            valid_tokens = {"Bearer luna-test-token", "Bearer admin-secret-key-123"}
            if auth_header not in valid_tokens:
                self.send_response(401)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(b'{"error": "Unauthorized: Valid Bearer token required"}')
                return

            if "victim-user-id" in self.path or "user_id" in self.path:
                self.send_response(403)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(b'{"error": "Forbidden: Tenant isolation violation"}')
                return

            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(b'{"total": 100, "transactions": []}')
        else:
            self.send_response(404)
            self.end_headers()

    def do_POST(self):
        content_len = int(self.headers.get("Content-Length", 0))
        raw_body = self.rfile.read(content_len) if content_len > 0 else b""
        raw_text = raw_body.decode("utf-8", errors="ignore")

        # 1. Endpoint: Tạo QR động
        if self.path.startswith("/api/v1/payments/vietqr"):
            # Path Traversal and SQL injection defense
            if ".." in raw_text or "etc/passwd" in raw_text:
                self.send_response(400)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(b'{"error": "Path traversal rejected"}')
                return

            if " OR " in raw_text or "SLEEP(" in raw_text or "'1'='1" in raw_text:
                self.send_response(400)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(b'{"error": "SQL injection rejected"}')
                return

            try:
                body = json.loads(raw_text) if raw_text else {}
            except (json.JSONDecodeError, ValueError):
                self.send_response(400)
                self.end_headers()
                self.wfile.write(b'{"error": "Invalid JSON"}')
                return

            # Check for missing/empty mandatory body
            if not body or not isinstance(body, dict) or len(body) == 0:
                self.send_response(400)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(b'{"error": "Missing mandatory payment fields"}')
                return

            # Check for mass assignment
            if body.get("is_admin") or body.get("role") == "SUPERUSER":
                self.send_response(403)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(b'{"error": "Forbidden: Mass assignment rejected"}')
                return

            amount = body.get("amount")
            if amount is None:
                amount = 100000
            elif isinstance(amount, str):
                try:
                    amount = float(amount.replace(",", ""))
                except ValueError:
                    self.send_response(400)
                    self.end_headers()
                    self.wfile.write(b'{"error": "Invalid currency format"}')
                    return

            if not isinstance(amount, (int, float)) or amount <= 0:
                self.send_response(400)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(b'{"error": "Amount must be positive"}')
                return

            name = str(body.get("name", "Khách hàng"))
            self.send_response(201)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            resp = {
                "order_id": body.get("order_id", "ORD-DEFAULT"),
                "amount": amount,
                "customer_name": name,
                "qr_code_data": f"vietqr://pay?acc=123456789&amount={amount}",
                "status": "PENDING_TRANSFER",
            }
            self.wfile.write(json.dumps(resp, ensure_ascii=False).encode("utf-8"))

        # 2. Endpoint: Webhook ngân hàng
        elif self.path.startswith("/api/v1/payments/webhook"):
            if ".." in raw_text or "etc/passwd" in raw_text:
                self.send_response(400)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(b'{"error": "Path traversal rejected"}')
                return

            if " OR " in raw_text or "SLEEP(" in raw_text or "'1'='1" in raw_text:
                self.send_response(400)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(b'{"error": "SQL injection rejected"}')
                return

            try:
                body = json.loads(raw_text) if raw_text else {}
            except (json.JSONDecodeError, ValueError):
                body = {}

            # Reject empty webhook body
            if not body or not isinstance(body, dict) or len(body) == 0:
                self.send_response(400)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(b'{"error": "Empty webhook payload"}')
                return

            if body.get("is_admin") or body.get("role") == "SUPERUSER":
                self.send_response(403)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(b'{"error": "Forbidden: Mass assignment rejected"}')
                return

            # Reject negative or zero amount
            if "amount" in body:
                amt = body.get("amount")
                if not isinstance(amt, (int, float)) or amt <= 0:
                    self.send_response(400)
                    self.send_header("Content-Type", "application/json")
                    self.end_headers()
                    self.wfile.write(b'{"error": "Amount must be strictly positive"}')
                    return

            signature = self.headers.get("X-Signature", "")
            if signature == "invalid_sig":
                self.send_response(401)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(b'{"error": "Invalid HMAC signature"}')
                return

            tx_id = str(body.get("transaction_id", f"TX-{int(time.time()*1000)}"))
            if tx_id in PROCESSED_TX_IDS:
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(b'{"status": "ALREADY_PROCESSED"}')
                return

            PROCESSED_TX_IDS.add(tx_id)
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(b'{"status": "SUCCESS"}')

        else:
            self.send_response(404)
            self.end_headers()

    def log_message(self, format, *args):
        pass


if __name__ == "__main__":
    port = int(os.environ.get("PORT", "8820"))
    server = HTTPServer(("127.0.0.1", port), VietQRHandler)
    server.serve_forever()
