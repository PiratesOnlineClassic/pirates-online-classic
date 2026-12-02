"""Loopback-only HTTPS fixture; run from the private certificate directory."""

import http.server
import json
import ssl
import sys
import threading


class Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        body = b"PANDA_TLS_TEST_OK"
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format, *args):
        pass


if len(sys.argv) != 2:
    raise SystemExit(f"Usage: {sys.argv[0]} PORTS_JSON")

servers = []
for name in ("server", "untrusted"):
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(f"{name}.pem", f"{name}.key")
    server.socket = context.wrap_socket(server.socket, server_side=True)
    servers.append(server)
    threading.Thread(target=server.serve_forever, daemon=True).start()

with open(sys.argv[1], "w", encoding="utf-8") as file:
    json.dump([server.server_port for server in servers], file)
threading.Event().wait()
