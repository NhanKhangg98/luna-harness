"""Helper for scripts/verify_type1_gate.ps1 (Wave A, task 6).

Subcommands:
  setup-key <dir>          Create a throw-away approver key with a random test passphrase (Python API,
                           no console) and register it. Writes <dir>/test-key.json with the passphrase
                           and fingerprint. The key file and registry come from the environment variables
                           the .ps1 script sets.
  inject <text>            Write key events into this console's input buffer (WriteConsoleInputW).
                           Taken from the V1 prototype (ai-native-client/tmp/luna_passphrase_probe.py).
  typing-check <dir>       Read one line from the console like presign does and compare it with the test
                           passphrase (throw-away key only; prints what was received).
  check-session <id>       Print a JSON summary of a session's status and approval audit entries.
  check-cr <id>            Same for a Change Request.
"""
from __future__ import annotations

import json
import secrets
import sys
from pathlib import Path


def setup_key(out_dir: str) -> int:
    from luna.adapters.approval.signing_key import SigningKeyApprover
    from luna.settings import LunaSettings

    # Digits and dashes only: Vietnamese input methods (Telex/VNI) do not rewrite them, so what the
    # tester types is what the reader receives. Throw-away key, deleted with the work dir.
    passphrase = "-".join(f"{secrets.randbelow(10_000):04d}" for _ in range(4))

    class _Reader:
        def read_secret(self, prompt: str) -> str:
            return passphrase

    approver = SigningKeyApprover(
        secret_reader=_Reader(),
        key_file=LunaSettings().approver_key_file(),
        approvers_file=LunaSettings().approvers_file(),
        passphrase_env_present=lambda: False,
    )
    fingerprint = approver.generate_key("verify-script-owner", force=True)
    approver.register()
    info = {"passphrase": passphrase, "fingerprint": fingerprint, "label": "verify-script-owner"}
    Path(out_dir, "test-key.json").write_text(json.dumps(info), encoding="utf-8")
    print(json.dumps({"fingerprint": fingerprint}))
    return 0


def inject(text: str) -> int:
    import ctypes
    import os
    from ctypes import wintypes

    if os.name != "nt":
        print(json.dumps({"inject": "UNSUPPORTED_ON_THIS_OS"}))
        return 2

    class KeyEventRecord(ctypes.Structure):
        _fields_ = [
            ("bKeyDown", wintypes.BOOL),
            ("wRepeatCount", wintypes.WORD),
            ("wVirtualKeyCode", wintypes.WORD),
            ("wVirtualScanCode", wintypes.WORD),
            ("UnicodeChar", wintypes.WCHAR),
            ("dwControlKeyState", wintypes.DWORD),
        ]

    class EventUnion(ctypes.Union):
        _fields_ = [("KeyEvent", KeyEventRecord), ("_pad", ctypes.c_byte * 16)]

    class InputRecord(ctypes.Structure):
        _fields_ = [("EventType", wintypes.WORD), ("Event", EventUnion)]

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateFileW.restype = wintypes.HANDLE
    kernel32.CreateFileW.argtypes = [
        wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p,
        wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE,
    ]
    handle = kernel32.CreateFileW("CONIN$", 0x80000000 | 0x40000000, 0x1 | 0x2, None, 3, 0, None)
    if handle in (None, wintypes.HANDLE(-1).value):
        print(json.dumps({"inject": "NO_CONSOLE", "winerror": ctypes.get_last_error()}))
        return 3
    records = (InputRecord * (len(text) + 1))()
    for idx, ch in enumerate(text + "\r"):
        records[idx].EventType = 0x0001
        key = records[idx].Event.KeyEvent
        key.bKeyDown = True
        key.wRepeatCount = 1
        key.wVirtualKeyCode = 0x0D if ch == "\r" else 0
        key.UnicodeChar = ch
    written = wintypes.DWORD(0)
    kernel32.WriteConsoleInputW.argtypes = [
        wintypes.HANDLE, ctypes.POINTER(InputRecord), wintypes.DWORD, ctypes.POINTER(wintypes.DWORD),
    ]
    ok = kernel32.WriteConsoleInputW(handle, records, len(records), ctypes.byref(written))
    kernel32.CloseHandle(handle)
    print(json.dumps({"inject": "WRITTEN" if ok else "FAILED", "events": written.value}))
    return 0 if ok else 4


def typing_check(out_dir: str) -> int:
    """Reads one line exactly like `approver presign` does and compares it with the TEST passphrase.

    Only for the throw-away key of this script: it prints what was received so a typing problem
    (input method, pasted spaces, stray keys) can be told apart from a Luna problem.
    """
    from luna.adapters.approval.console_secret import ConsoleSecretReader
    from luna.core.ports.approver import ApproverUnavailableError

    expected = json.loads(Path(out_dir, "test-key.json").read_text(encoding="utf-8"))["passphrase"]
    try:
        typed = ConsoleSecretReader().read_secret("Typing check, type the test passphrase then Enter: ")
    except ApproverUnavailableError as err:
        print(json.dumps({"typing_check": "NO_INPUT", "reason": err.message}))
        return 1
    first_diff = next((i for i, (a, b) in enumerate(zip(typed, expected)) if a != b), None)
    if first_diff is None and len(typed) != len(expected):
        first_diff = min(len(typed), len(expected))
    print(json.dumps({
        "typing_check": "MATCH" if typed == expected else "MISMATCH",
        "typed_repr": repr(typed),
        "expected_repr": repr(expected),
        "typed_len": len(typed),
        "expected_len": len(expected),
        "first_diff_index": first_diff,
        "non_ascii_chars": [hex(ord(c)) for c in typed if ord(c) > 127 or ord(c) < 32],
    }, ensure_ascii=True))
    return 0 if typed == expected else 1


def _approval_entries(entries: list[dict]) -> list[dict]:
    out = []
    for e in entries:
        d = e.get("details") if isinstance(e.get("details"), dict) else e
        if "outcome" in d:
            out.append({k: d.get(k) for k in (
                "outcome", "identity", "identity_verification", "channel", "entry_point",
                "denial_reason", "key_fingerprint", "claimed_name",
            )} | {"actor": e.get("actor"), "action": e.get("action")})
    return out


def check_session(session_id: str) -> int:
    # cũ → mới (task 25.2): cũ `SessionStorage()` tự đọc LUNA_STORAGE_DIR; từ task 24.2 lớp lõi không đọc
    # môi trường nữa, nên thư mục lấy qua Luna_Settings như CLI.
    from luna.settings_context import session_storage

    session = session_storage().get(session_id)
    if session is None:
        print(json.dumps({"found": False}))
        return 1
    audit = [e.model_dump(mode="json") for e in session.audit_log]
    feedback = [e.model_dump(mode="json") for e in session.human_feedback_history]
    actors = [e.get("actor") for e in audit] + [e.get("actor") for e in feedback]
    print(json.dumps({
        "found": True,
        "status": session.status.value,
        "gate_type": session.pending_checkpoint.gate_type if session.pending_checkpoint else None,
        "audit": _approval_entries(audit),
        "feedback": _approval_entries(feedback),
        "all_actors": actors,
    }, ensure_ascii=False))
    return 0


def check_cr(ticket_id: str) -> int:
    from luna.settings_context import ticket_storage

    cr = ticket_storage().get_cr(ticket_id)
    if cr is None:
        print(json.dumps({"found": False}))
        return 1
    print(json.dumps({
        "found": True,
        "status": cr.status.value,
        "decision_actor": cr.decision_actor,
        "approval_channel": cr.approval_channel,
        "audit": _approval_entries(cr.history),
        "all_actors": [e.get("actor") for e in cr.history],
    }, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    arg = sys.argv[2] if len(sys.argv) > 2 else ""
    handlers = {
        "setup-key": setup_key,
        "inject": inject,
        "typing-check": typing_check,
        "check-session": check_session,
        "check-cr": check_cr,
    }
    if cmd not in handlers or not arg:
        print(__doc__, file=sys.stderr)
        raise SystemExit(64)
    raise SystemExit(handlers[cmd](arg))
