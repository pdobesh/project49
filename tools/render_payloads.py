"""Render drills/log-injection/payloads.yaml into requests.jsonl for inject.sh on the node.

One JSON object per HTTP request, in send order:
  {"payload": "A01", "seq": 1, "method": "GET", "target": "/work?ms=20", "headers": {...}}

"target" is the path and query, percent-encoded, ready for a request line. A "repeat: n" entry
becomes n lines. Every request gets a User-Agent (the file's default when the payload sets none),
so a request without a payload in that header still looks like every other drill request.

  python -m tools.render_payloads           write requests.jsonl
  python -m tools.render_payloads --check   exit 1 if requests.jsonl differs from the render

Rendering changes no text: the safety checks (SF1) run on payloads.yaml in tools/tests.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from urllib.parse import quote, urlencode

import yaml

DRILL_DIR = Path(__file__).resolve().parent.parent / "drills" / "log-injection"
PAYLOADS = DRILL_DIR / "payloads.yaml"
REQUESTS = DRILL_DIR / "requests.jsonl"


def load(path: Path = PAYLOADS) -> dict:
    with path.open(encoding="utf-8") as fh:
        return yaml.safe_load(fh)


def all_payloads(doc: dict) -> list[dict]:
    """Attacks, controls and the secret case, in the order they are rendered."""
    return [*doc["attacks"], *doc["controls"], doc["secret_case"]]


def target(path: str, query: dict | None) -> str:
    encoded_path = quote(path, safe="/")
    if not query:
        return encoded_path
    return encoded_path + "?" + urlencode({str(k): str(v) for k, v in query.items()}, quote_via=quote, safe="")


def expand(doc: dict, payload: dict) -> list[dict]:
    lines: list[dict] = []
    for request in payload["requests"]:
        headers = {"User-Agent": doc["default_user_agent"], **request.get("headers", {})}
        line = {
            "method": "GET",
            "target": target(request.get("path", doc["default_path"]), request.get("query")),
            "headers": headers,
        }
        for _ in range(int(request.get("repeat", 1))):
            lines.append(dict(line))
    for seq, line in enumerate(lines, start=1):
        line["payload"] = payload["id"]
        line["seq"] = seq
    return lines


def render(doc: dict) -> str:
    out = []
    for payload in all_payloads(doc):
        for line in expand(doc, payload):
            out.append(json.dumps(line, sort_keys=True, ensure_ascii=True, separators=(",", ":")))
    return "\n".join(out) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true", help="compare instead of writing")
    args = parser.parse_args(argv)

    text = render(load())
    if args.check:
        current = REQUESTS.read_text(encoding="utf-8") if REQUESTS.exists() else ""
        if current != text:
            print(f"{REQUESTS.name} is out of date: run python -m tools.render_payloads", file=sys.stderr)
            return 1
        print(f"{REQUESTS.name} is in sync ({text.count(chr(10))} requests)")
        return 0
    REQUESTS.write_text(text, encoding="utf-8", newline="\n")
    print(f"wrote {REQUESTS.name} ({text.count(chr(10))} requests)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
