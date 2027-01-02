"""castline-ctl: the in-pod command that talks to the control API as the signed-in owner."""

from __future__ import annotations

import argparse
import os
import sys
from typing import Any
from urllib.parse import quote

import httpx

DEFAULT_URL = "http://localhost:8080"
TIMEOUT_SECONDS = 10.0
_REFUSED = (401, 403, 404, 409)


def _time_of_day(value: str) -> str:
    return value.split("T", 1)[1] if "T" in value else value


def _slot_line(number: int, slot: dict[str, Any]) -> str:
    if slot.get("state") != "building":
        return f"slot {number}: idle"
    if slot.get("worker_lost"):
        return (
            f"slot {number}: waiting {slot.get('item_id')}: its worker {slot.get('worker_id')} is "
            f"gone; handed out again after {_time_of_day(str(slot.get('lease_expires_at')))}"
        )
    text = f"slot {number}: building {slot.get('item_id')} since {slot.get('since')}"
    details = []
    if slot.get("lease_expires_at"):
        details.append(f"lease until {_time_of_day(slot['lease_expires_at'])}")
    if slot.get("worker_id"):
        details.append(f"worker {slot['worker_id']}")
    if details:
        text += f" ({', '.join(details)})"
    return text


def _need_line(need: dict[str, Any]) -> str:
    kind = need.get("kind")
    item = need.get("item_id")
    label = f"{kind} {item}" if item else f"{kind}"
    since = f"since {need.get('since')}"
    if need.get("waits_for_answer") and item:
        since += f"; answer: castline answer {item} <text>"
    return f"  {label}: {need.get('reason')} ({since})"


def render_status(doc: dict[str, Any]) -> str:
    lines = [f"line: {doc.get('line_state')}"]
    for number, slot in enumerate(doc.get("slots", []), start=1):
        lines.append(_slot_line(number, slot))
    needs = doc.get("needs") or []
    if needs:
        lines.append("needs:")
        lines.extend(_need_line(n) for n in needs)
    else:
        lines.append("needs: none")
    budget = doc.get("budget", {})
    text = (
        f"budget: ${float(budget.get('used_usd', 0)):.2f} of "
        f"${float(budget.get('daily_usd', 0)):.2f} today, resets {budget.get('resets_at')}"
    )
    if budget.get("usage_unknown"):
        text += ", the cost of some work was not reported"
    if budget.get("reached"):
        text += ", reached"
    lines.append(text)
    credentials = doc.get("credentials") or []
    if credentials:
        lines.append("credentials:")
        for cred in credentials:
            if cred.get("expiry_unknown") or not cred.get("expires_at"):
                state = "expiry unknown"
            else:
                state = f"expires {cred['expires_at']}"
            lines.append(f"  {cred.get('name')}: {state}")
    else:
        lines.append("credentials: none")
    return "\n".join(lines) + "\n"


def render_check(doc: dict[str, Any]) -> str:
    lines: list[str] = []
    for check in doc.get("checks", []):
        if check.get("status") == "ok":
            lines.append(f"ok    {check.get('name')}")
        else:
            lines.append(f"fail  {check.get('name')}")
            lines.append(f"      fix: {check.get('fix')}")
    if doc.get("passed"):
        lines.append("all checks passed")
    return "\n".join(lines) + "\n"


def _message(response: httpx.Response) -> str:
    try:
        detail = response.json()["detail"]
        return str(detail["message"])
    except (ValueError, KeyError, TypeError):
        return f"control answered {response.status_code}"


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="castline-ctl", description="Operate the castline line.")
    sub = parser.add_subparsers(dest="command", required=True)
    status = sub.add_parser("status", help="show line state, slots, needs, budget, credentials")
    status.add_argument("--json", action="store_true", help="print the status document")
    sub.add_parser("pause", help="pause the line (running units finish)")
    sub.add_parser("resume", help="resume the line")
    answer = sub.add_parser("answer", help="answer an item that waits for an answer")
    answer.add_argument("item_id")
    answer.add_argument(
        "text", nargs="?", help="the answer; omitted, read from stdin after the token line"
    )
    sub.add_parser("check", help="check the installation")
    return parser


def _read_stdin() -> tuple[str | None, str | None]:
    """The host command's stdin: line 1 the owner's GitHub token, the rest the answer text.

    The `castline` host command passes both on stdin, never as arguments (plan 001, host
    command), so neither shows in a process list. A terminal or an unreadable stdin gives nothing.
    """
    try:
        if sys.stdin is None or sys.stdin.isatty():
            return None, None
        data = sys.stdin.read()
    except (OSError, ValueError):
        return None, None
    if not data:
        return None, None
    token, _, text = data.partition("\n")
    return token.strip() or None, text or None


def _request(args: argparse.Namespace) -> tuple[str, str, dict[str, Any] | None]:
    match args.command:
        case "status":
            return "GET", "/v1/status", None
        case "pause":
            return "POST", "/v1/line/pause", None
        case "resume":
            return "POST", "/v1/line/resume", None
        case "answer":
            item = quote(args.item_id, safe="")
            return "POST", f"/v1/items/{item}/answer", {"text": args.text}
        case _:
            return "GET", "/v1/check", None


def main(argv: list[str] | None = None, *, transport: httpx.BaseTransport | None = None) -> int:
    args = _parser().parse_args(argv)
    token = os.environ.get("CASTLINE_GITHUB_TOKEN")
    if not token or (args.command == "answer" and args.text is None):
        stdin_token, stdin_text = _read_stdin()
        token = stdin_token or token
        if args.command == "answer" and args.text is None:
            args.text = stdin_text
    if args.command == "answer" and not args.text:
        print("castline-ctl answer: the answer text is empty", file=sys.stderr)
        return 2
    method, path, body = _request(args)
    base = os.environ.get("CASTLINE_CONTROL_URL", DEFAULT_URL).rstrip("/")
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    try:
        with httpx.Client(timeout=TIMEOUT_SECONDS, transport=transport) as client:
            response = client.request(method, base + path, headers=headers, json=body)
    except httpx.TransportError:  # includes every timeout
        print("control did not answer within 10 s", file=sys.stderr)
        return 3
    if response.status_code in _REFUSED:
        print(_message(response), file=sys.stderr)
        return 2
    if not 200 <= response.status_code < 300:
        print("control answered unexpectedly; retrying", file=sys.stderr)
        return 3
    try:
        doc = response.json()
    except ValueError:
        print("control answered unexpectedly; retrying", file=sys.stderr)
        return 3
    match args.command:
        case "status":
            sys.stdout.write(response.text if args.json else render_status(doc))
            if args.json and not response.text.endswith("\n"):
                sys.stdout.write("\n")
        case "pause" | "resume":
            print(f"line: {doc.get('line_state')}")
        case "answer":
            print(f"answered: {doc.get('item_id', args.item_id)}")
        case _:
            sys.stdout.write(render_check(doc))
            return 0 if doc.get("passed") else 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
