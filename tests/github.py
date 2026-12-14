"""A GitHub that answers from a dictionary, for processes that cannot be patched."""

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, urlparse


class FakeGitHub:
    """Serves issues and pull requests, and records every request.

    GET /repos/{owner}/{name}/issues/{n} answers from a dictionary. The pull request
    routes keep what was opened in `pulls`, as GitHub does.
    """

    def __init__(self, issues: dict[str, dict[str, Any]]) -> None:
        self.issues = issues
        self.requests: list[tuple[str, str | None]] = []
        self.pulls: list[dict[str, Any]] = []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def _send(self, status: int, payload: Any) -> None:
                body = json.dumps(payload).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self) -> None:
                outer.requests.append((self.path, self.headers.get("Authorization")))
                url = urlparse(self.path)
                if url.path.endswith("/pulls"):
                    head = parse_qs(url.query)["head"][0]
                    found = [p for p in outer.pulls if p["head"]["label"] == head]
                    self._send(200, found)
                    return
                issue = outer.issues.get(self.path)
                self._send(200 if issue else 404, issue or {"message": "Not Found"})

            def do_POST(self) -> None:
                outer.requests.append((self.path, self.headers.get("Authorization")))
                size = int(self.headers.get("Content-Length", 0))
                body = json.loads(self.rfile.read(size))
                number = len(outer.pulls) + 1
                repository = self.path.removeprefix("/repos/").removesuffix("/pulls")
                owner = repository.split("/")[0]
                pull = {
                    "number": number,
                    "html_url": f"https://github.com/{repository}/pull/{number}",
                    "draft": body["draft"],
                    "state": "open",
                    "head": {"label": f"{owner}:{body['head']}"},
                    "sent": body,
                }
                outer.pulls.append(pull)
                self._send(201, pull)

            def log_message(self, format: str, *args: object) -> None:  # noqa: A002
                return

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()
