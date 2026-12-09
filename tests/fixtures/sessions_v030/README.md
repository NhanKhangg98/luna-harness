# Session files written by Luna v0.3.0 (commit `9ed70d2`)

Task 26.2 (Requirement 21.4). Not hand-written: every file here was produced by the code of commit
`9ed70d2`, run from `git archive --format=zip 9ed70d2` unpacked outside the repository, in its own venv
(`pip install -e .`, Python 3.14.3, pydantic 2.14.4, typer 0.29.3), on 2026-12-05, Windows.
`LUNA_STORAGE_DIR` and `LUNA_TICKETS_DIR` pointed at a scratch directory; no API key was set.
Each `.json` is a copy of `sessions/<session_id>.json` taken right after the listed command. The file
name is the state; the session id is inside the file.

| File | Session id | Commands (in order, v0.3.0 CLI) |
|---|---|---|
| `run_offline_demo_type1_hitl_pending.json` | `v030-run-demo` | `run "Xây API thanh toán VietQR: ..." --offline-demo --session-id v030-run-demo` (exit 2, `type1_door`) |
| `run_type1_approved_no_resume.json` | `v030-run-demo` | then `approve v030-run-demo --reason "..." --no-resume` |
| `run_tasks_and_cr_applied.json` | `v030-run-demo` | then `task init`, `task start TASK-01`, `task done TASK-01 --evidence`, `task add --id TASK-03 --dep TASK-01`, `cr create --door type_2` (CR-001), `cr assess CR-001 --impact`, `cr approve CR-001`, `cr apply CR-001` (spec 1.1), `cr create --door type_1` (CR-002), `cr assess CR-002` (exit 2), `bug create --severity HIGH` (BUG-001), `task block TASK-03 --ticket CR-002`, `task start TASK-02` |
| `evaluate_pass.json` | `v030-eval-pass` | `evaluate pass.json --session-id v030-eval-pass` (six dimensions at 4.2, exit 2) |
| `evaluate_pass_approved.json` | `v030-eval-pass` | then `approve v030-eval-pass --reason "..." --no-resume` |
| `evaluate_fail.json` | `v030-eval-fail` | `evaluate fail.json` (six dimensions at 1.5 with a gap, exit 1) |
| `evaluate_warn.json` | `v030-eval-warn` | `evaluate warn.json` (six dimensions at 3.0 with a gap, exit 0) |
| `evaluate_warn_break_and_baseline.json` | `v030-eval-warn` | then `break vietqr_service.py --session-id`, `verify-tests snapshot suite --session-id`, `verify-tests verify suite --session-id` |
| `run_rejected.json` | `v030-run-reject` | `run "Đổi schema bảng orders ..." --offline-demo`, then `reject --reason "..."` |
| `run_feedback_resumed.json` | `v030-run-feedback` | `run "Thêm báo cáo doanh thu ..." --offline-demo`, then `feedback "<bổ sung>"` (resumes, exit 2) |

`tickets/` holds the Ticket_Store of the same run (`CR-001` applied, `CR-002` Type-1 HITL_PENDING,
`BUG-001` open), for the ticket tests of task 26.5.

Not covered (needs a live server): `test-live --session-id` (`live_execution_report`). v0.3.0 had no
`baseline_test_dir` or `baseline_test_signature` artifact.

Do not edit these files. To regenerate, repeat the procedure above with the same commit.
