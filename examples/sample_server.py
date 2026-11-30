"""Sample live server for testing luna test-live."""

import json
import os
from http.server import BaseHTTPRequestHandler, HTTPServer


class SampleHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/openapi.json":
            schema = {
                "openapi": "3.0.0",
                "info": {"title": "LUNA Sample Store API", "version": "1.0.0"},
                "paths": {
                    "/api/v1/ping": {
                        "get": {"summary": "Healthcheck ping", "responses": {"200": {}}}
                    },
                    "/api/v1/orders": {
                        "post": {"summary": "Create checkout order", "responses": {"201": {}}}
                    },
                    "/api/v1/admin/users": {
                        "post": {"summary": "Admin user management", "responses": {"200": {}}}
                    },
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
            self.wfile.write(b'{"status": "alive", "service": "luna-demo"}')
        else:
            self.send_response(404)
            self.end_headers()

    def do_POST(self):
        content_len = int(self.headers.get("Content-Length", 0))
        body = self.rfile.read(content_len) if content_len > 0 else b""

        if self.path == "/api/v1/orders":
            # Guard against negative amount
            if b'"amount": -' in body:
                self.send_response(400)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(b'{"error": "Amount cannot be negative"}')
                return

            self.send_response(201)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(b'{"order_id": "ORD-123", "status": "CONFIRMED"}')

        elif self.path == "/api/v1/admin/users":
            # Vulnerable to Mass Assignment: echoes is_admin
            if b"SUPERUSER" in body or b"is_admin" in body:
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(b'{"user_id": 999, "is_admin": true, "role": "SUPERUSER"}')
                return

            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(b'{"user_id": 999, "is_admin": false}')
        else:
            self.send_response(404)
            self.end_headers()

    def log_message(self, format, *args):
        pass


if __name__ == "__main__":
    port = int(os.environ.get("PORT", "8899"))
    server = HTTPServer(("127.0.0.1", port), SampleHandler)
    server.serve_forever()
