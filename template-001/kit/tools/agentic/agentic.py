#!/usr/bin/env python3
"""agentic.py - deterministic harness for the Agentic Engineering Playbook.

Everything the agent must not improvise lives here: running gates, counting
rounds, tracking findings, enforcing the review lock, and making tagged commits.
All behaviour is driven by agentic.config.toml at the repo root.

Run `python3 tools/agentic/agentic.py --help` for commands.
Requires Python 3.11+ (standard library only).
"""
from __future__ import annotations

import argparse
import datetime as dt
import fnmatch
import glob
import hashlib
import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET
from pathlib import Path

if sys.version_info < (3, 11):
    sys.exit("agentic.py needs Python 3.11 or newer (for tomllib).")
import tomllib  # noqa: E402

CONFIG_NAME = "agentic.config.toml"
STATE_FILE = ".review/state.local.json"
LAST_GATES_FILE = ".review/last-gates.json"
CURRENT_REVIEW_FILE = ".review/current-review.json"
CANDIDATES_DIR = ".review/candidates"
ARCHIVE_DIR = ".review/archive"
SEVERITIES = ("blocking", "nit", "pre_existing")
ACTIVE_STATUSES = ("open", "fixed")
GATE_NAMES = ("format", "lint", "typecheck", "secrets", "unit", "coverage", "e2e")
REPO_LEVEL_GATES = ("secrets", "coverage")

DEFAULTS: dict = {
    "project": {"name": "repo", "base_branch": "origin/main"},
    "workflow": {
        "max_task_rounds": 3,
        "commit_tag": "#AI-assisted",
        "commit_template": "{summary}\n\nTask: {task_title}\nKind: {kind} (review round {round})\n\n{tag}",
        "review_scope": "task",
        "lock_mode": "remind",
        "lock_allowed_prefixes": ["/code-review-pipeline", "/commit-task", "justify F-", "fix F-", "fix the rest",
                                  "status", "why F-", "F-"],
        "final_commit_allow_empty": True,
    },
    "coverage": {
        "min_percent": 90,
        "scope": "changed",
        "changed_command": "diff-cover {reports} --compare-branch={base} --fail-under={min} --include-untracked",
    },
    "findings": {
        "local_file": ".review/findings.local.json",
        "justified_file": ".review/justified-findings.json",
        "block_on": ["blocking", "nit"],
        "justification_min_chars": 20,
        "id_prefix": "F",
        "audit_unresolved_on_commit": True,
    },
    "gates": {
        "task": list(GATE_NAMES),
        "final": list(GATE_NAMES),
        "only_changed_components": True,
        "timeout_seconds": 1800,
        "secrets": {"command": "gitleaks dir {path} --redact --no-banner --exit-code 1 {config_args}", "config_file": ".gitleaks.toml"},
    },
    "sast": {"enabled": False, "command": "", "output": ".review/sast.sarif",
             "severity_map": {"error": "blocking", "warning": "blocking", "note": "nit", "none": "nit"}},
    "external_review": {"enabled": False, "required": False, "provider": "codex", "binary": "codex", "model": "", "command": "",
                        "schema": "tools/agentic/schemas/external-review.schema.json",
                        "prompt_template": "tools/agentic/prompts/external-review.md",
                        "output": ".review/external-review.json", "timeout_seconds": 900},
    "review": {"rules_file": "REVIEW.md", "small_diff_lines": 300,
               "specialists_always": ["correctness", "tests", "security", "data_handling"],
               "security_globs": [], "data_handling_globs": []},
    "components": [],
}


# --------------------------------------------------------------------------- basics

def now() -> str:
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat()


def deep_merge(base: dict, override: dict) -> dict:
    out = dict(base)
    for k, v in override.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = deep_merge(out[k], v)
        else:
            out[k] = v
    return out


def find_root() -> Path:
    try:
        out = subprocess.run(["git", "rev-parse", "--show-toplevel"], capture_output=True, text=True, check=True)
        return Path(out.stdout.strip())
    except (subprocess.CalledProcessError, FileNotFoundError):
        env = os.environ.get("CLAUDE_PROJECT_DIR")
        if env:
            return Path(env)
        sys.exit("agentic.py: not inside a git repository.")


ROOT: Path = Path(".")
CFG: dict = {}


def load_config() -> dict:
    path = ROOT / CONFIG_NAME
    if not path.exists():
        sys.exit(f"agentic.py: {CONFIG_NAME} not found at repo root ({ROOT}).")
    with path.open("rb") as fh:
        return deep_merge(DEFAULTS, tomllib.load(fh))


def rel(p: str) -> Path:
    return ROOT / p


def read_json(path: Path, default):
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        sys.exit(f"agentic.py: {path} is not valid JSON. Fix or delete it.")


def write_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    tmp.replace(path)


def git(*args: str, check: bool = True) -> str:
    res = subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True)
    if check and res.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} failed: {res.stderr.strip()}")
    return res.stdout.strip()


def ref_exists(ref: str) -> bool:
    return subprocess.run(["git", "rev-parse", "--verify", "--quiet", ref + "^{commit}"],
                          cwd=ROOT, capture_output=True).returncode == 0


def head_sha() -> str | None:
    return git("rev-parse", "HEAD", check=False) or None


def run_shell(cmd: str, cwd: Path, timeout: int, stdin: str | None = None) -> tuple[int, str, float]:
    start = time.time()
    try:
        res = subprocess.run(cmd, shell=True, cwd=cwd, capture_output=True, text=True, timeout=timeout, input=stdin)
        out = (res.stdout or "") + (res.stderr or "")
        return res.returncode, out, time.time() - start
    except subprocess.TimeoutExpired as exc:
        out = ((exc.stdout or b"").decode(errors="replace") if isinstance(exc.stdout, bytes) else (exc.stdout or ""))
        return 124, out + f"\n[agentic] timed out after {timeout}s", time.time() - start


def tail(text: str, limit: int = 4000) -> str:
    return text if len(text) <= limit else "...[truncated]...\n" + text[-limit:]


def emit(data, as_json: bool) -> None:
    if as_json:
        print(json.dumps(data, indent=2, ensure_ascii=False))
    elif isinstance(data, str):
        print(data)
    else:
        print(json.dumps(data, indent=2, ensure_ascii=False))


# --------------------------------------------------------------------------- state

def load_state() -> dict:
    return read_json(rel(STATE_FILE), {"current_task": None, "queue": [], "review_round": 0, "baseline_commits": []})


def save_state(state: dict) -> None:
    write_json(rel(STATE_FILE), state)


def task_base(state: dict) -> str:
    """Git ref the current task is measured from."""
    if CFG["workflow"]["review_scope"] == "task" and state.get("current_task") and state["current_task"].get("base_sha"):
        return state["current_task"]["base_sha"]
    base = CFG["project"]["base_branch"]
    if ref_exists(base):
        mb = git("merge-base", "HEAD", base, check=False)
        if mb:
            return mb
    return head_sha() or "HEAD"


def changed_files(since: str) -> list[str]:
    files: set[str] = set()
    if since and ref_exists(since):
        files |= set(filter(None, git("diff", "--name-only", since, check=False).splitlines()))
    files |= set(filter(None, git("ls-files", "--others", "--exclude-standard", check=False).splitlines()))
    return sorted(f for f in files if not f.startswith(".review/"))


def changed_line_count(since: str) -> int:
    if not since or not ref_exists(since):
        return 0
    total = 0
    for line in git("diff", "--numstat", since, check=False).splitlines():
        parts = line.split("\t")
        if len(parts) >= 2 and parts[0].isdigit() and parts[1].isdigit():
            total += int(parts[0]) + int(parts[1])
    return total


def tree_fingerprint() -> str:
    """Content hash of the working tree (tracked + untracked, gitignore respected, .review/ excluded).

    Independent of commits: a baseline commit does not change it, only file contents do.
    """
    with tempfile.TemporaryDirectory(prefix="agentic-fp-") as tmp:
        env = dict(os.environ, GIT_INDEX_FILE=str(Path(tmp) / "index"))
        if head_sha():
            subprocess.run(["git", "read-tree", "HEAD"], cwd=ROOT, env=env, capture_output=True)
        subprocess.run(["git", "add", "-A", "--", ".", ":(exclude).review"], cwd=ROOT, env=env, capture_output=True)
        tree = subprocess.run(["git", "write-tree"], cwd=ROOT, env=env, capture_output=True, text=True).stdout.strip()
    return tree or hashlib.sha256(b"empty").hexdigest()


# --------------------------------------------------------------------------- components

def components() -> list[dict]:
    return CFG.get("components", [])


def component_for(path: str) -> dict | None:
    best = None
    for comp in components():
        cpath = comp["path"].strip("/")
        if cpath in ("", ".") or path == cpath or path.startswith(cpath + "/"):
            if best is None or len(cpath) > len(best["path"].strip("/")):
                best = comp
    return best


def selected_components(files: list[str]) -> list[dict]:
    if not CFG["gates"]["only_changed_components"]:
        return components()
    names = {c["name"] for f in files if (c := component_for(f))}
    for c in components():
        if glob_hit(files, c.get("trigger_paths", [])):
            names.add(c["name"])
    return [c for c in components() if c["name"] in names]


def resolve_report(comp: dict) -> Path | None:
    pattern = comp.get("coverage_report") or ""
    if not pattern:
        return None
    matches = glob.glob(str(ROOT / comp["path"] / pattern))
    if not matches:
        return None
    return Path(max(matches, key=os.path.getmtime))


def fmt(template: str, **kw) -> str:
    out = template
    for k, v in kw.items():
        out = out.replace("{" + k + "}", str(v))
    return out


# --------------------------------------------------------------------------- gates

def gate_secrets(files: list[str], timeout: int) -> dict:
    sc = CFG["gates"]["secrets"]
    existing = [f for f in files if (ROOT / f).is_file()]
    if not existing:
        return {"status": "pass", "command": "(no changed files)", "exit_code": 0, "output_tail": ""}
    with tempfile.TemporaryDirectory(prefix="agentic-secrets-") as tmp:
        for f in existing:
            dest = Path(tmp) / f
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(ROOT / f, dest)
        cfg_file = ROOT / sc.get("config_file", "")
        config_args = f"--config {shlex.quote(str(cfg_file))}" if sc.get("config_file") and cfg_file.is_file() else ""
        cmd = fmt(sc["command"], path=shlex.quote(tmp), config_args=config_args, repo=ROOT)
        code, out, dur = run_shell(cmd, ROOT, timeout)
    return {"status": "pass" if code == 0 else "fail", "command": cmd, "exit_code": code,
            "duration_s": round(dur, 1), "output_tail": tail(out)}


def gate_coverage(comps: list[dict], base: str, timeout: int) -> dict:
    cov = CFG["coverage"]
    minimum = cov["min_percent"]
    reports, missing = [], []
    for c in comps:
        if not c.get("coverage_report"):
            continue
        r = resolve_report(c)
        (reports.append(r) if r else missing.append(c["name"]))
    if missing:
        return {"status": "fail", "command": "(resolve coverage reports)", "exit_code": 1,
                "output_tail": f"No coverage report found for: {', '.join(missing)}. Did the unit gate run and produce Cobertura XML?"}
    if not reports:
        return {"status": "skip", "command": "(no components with coverage_report)", "exit_code": 0, "output_tail": ""}
    if cov["scope"] == "total":
        lines, ok = [], True
        for r in reports:
            try:
                rate = float(ET.parse(r).getroot().get("line-rate", "0")) * 100
            except (ET.ParseError, ValueError) as exc:
                return {"status": "fail", "command": f"parse {r}", "exit_code": 1, "output_tail": f"Cannot parse {r}: {exc}"}
            ok &= rate >= minimum
            lines.append(f"{r.relative_to(ROOT)}: {rate:.1f}% (min {minimum}%)")
        return {"status": "pass" if ok else "fail", "command": "total line-rate from Cobertura", "exit_code": 0 if ok else 1,
                "output_tail": "\n".join(lines)}
    cmd = fmt(cov["changed_command"], reports=" ".join(shlex.quote(str(r)) for r in reports), base=base, min=minimum, repo=ROOT)
    code, out, dur = run_shell(cmd, ROOT, timeout)
    return {"status": "pass" if code == 0 else "fail", "command": cmd, "exit_code": code,
            "duration_s": round(dur, 1), "output_tail": tail(out)}


def run_gates(gate_set: str) -> dict:
    gates = CFG["gates"].get(gate_set)
    if not gates:
        sys.exit(f"agentic.py: unknown gate set '{gate_set}'.")
    state = load_state()
    base = task_base(state)
    files = changed_files(base)
    comps = selected_components(files)
    timeout = int(CFG["gates"]["timeout_seconds"])
    results = []
    for gate in gates:
        if gate == "secrets":
            results.append({"gate": gate, "component": "(repo)", **gate_secrets(files, timeout)})
        elif gate == "coverage":
            results.append({"gate": gate, "component": "(repo)", **gate_coverage(comps, base, timeout)})
        else:
            for c in comps:
                cmd = (c.get(gate) or "").strip()
                if not cmd:
                    results.append({"gate": gate, "component": c["name"], "status": "skip", "command": "", "exit_code": 0, "output_tail": ""})
                    continue
                code, out, dur = run_shell(fmt(cmd, repo=ROOT, base=base), ROOT / c["path"], timeout)
                results.append({"gate": gate, "component": c["name"], "status": "pass" if code == 0 else "fail",
                                "command": cmd, "exit_code": code, "duration_s": round(dur, 1), "output_tail": tail(out)})
    passed = all(r["status"] != "fail" for r in results)
    report = {"set": gate_set, "at": now(), "base": base, "passed": passed,
              "changed_files": files, "components": [c["name"] for c in comps],
              "fingerprint": tree_fingerprint(), "results": results}
    write_json(rel(LAST_GATES_FILE), report)
    return report


def summarize_gates(report: dict) -> str:
    lines = [f"Gates '{report['set']}': {'PASSED' if report['passed'] else 'FAILED'}  (components: {', '.join(report['components']) or 'none changed'})"]
    for r in report["results"]:
        mark = {"pass": "PASS", "fail": "FAIL", "skip": "skip"}[r["status"]]
        lines.append(f"  [{mark}] {r['gate']:<10} {r['component']}")
    for r in report["results"]:
        if r["status"] == "fail":
            lines.append(f"\n--- {r['gate']} / {r['component']} : {r['command']}\n{r['output_tail']}")
    return "\n".join(lines)


def cmd_gates(args) -> int:
    state = load_state()
    task = state.get("current_task")
    if args.count_round:
        if not task:
            sys.exit("agentic.py: no active task. Run `task start \"<title>\"` first.")
        if task.get("status") == "needs_human":
            print("Round budget used up. Get the engineer's input, then run `task resume`.")
            return 1
        # A new loop starts after a passing run (change request in step 2, or fixes in step 5).
        if task.get("status") in ("gates_passed", "in_review"):
            task["round"] = 0
        task["round"] = task.get("round", 0) + 1
        save_state(state)
    report = run_gates(args.set)
    max_rounds = int(CFG["workflow"]["max_task_rounds"])
    if task and args.count_round:
        if report["passed"]:
            task["status"] = "gates_passed"
            nxt = "done: tell the engineer the task is ready for /code-review-pipeline"
        elif task["round"] >= max_rounds:
            task["status"] = "needs_human"
            nxt = f"stop: {max_rounds} rounds used. Summarize what fails and ask the engineer for input, then run `task resume`."
        else:
            nxt = f"fix: address the failures and run gates again (round {task['round']} of {max_rounds})"
        save_state(state)
        report["round"], report["max_rounds"], report["next_action"] = task["round"], max_rounds, nxt
        write_json(rel(LAST_GATES_FILE), report)
    if args.json:
        emit(report, True)
    else:
        print(summarize_gates(report))
        if "next_action" in report:
            print(f"\nNEXT: {report['next_action']}")
    return 0 if report["passed"] else 1


# --------------------------------------------------------------------------- tasks

def new_task(title: str) -> dict:
    return {"id": f"T{int(time.time())}", "title": title, "base_sha": head_sha(), "started_at": now(),
            "round": 0, "status": "in_progress"}


def cmd_task(args) -> int:
    state = load_state()
    if args.action == "start":
        title = " ".join(args.title).strip()
        if not title:
            sys.exit("agentic.py: task title required.")
        blockers = active_blockers()
        if blockers:
            print(lock_message(blockers))
            return 2
        cur = state.get("current_task")
        if cur and cur.get("status") not in ("done", None) and not args.force:
            print(f"Task '{cur['title']}' is not finished ({cur['status']}). Finish it with /commit-task, "
                  "or abandon it with `task done --force` (archives its findings), then start the new task.")
            return 2
        archive_findings()
        task = new_task(title)
        for q in state["queue"]:
            if q["title"] == title and q["status"] == "pending":
                q["status"], task["id"] = "in_progress", q["id"]
        state["current_task"], state["review_round"], state["baseline_commits"] = task, 0, []
        save_state(state)
        print(f"Started task {task['id']}: {title}\nBase commit: {task['base_sha']}")
    elif args.action == "plan":
        for i, t in enumerate(args.title, 1):
            state["queue"].append({"id": f"Q{len(state['queue']) + 1}", "title": t, "status": "pending"})
        save_state(state)
        print(queue_text(state))
    elif args.action == "queue":
        print(queue_text(state))
    elif args.action == "resume":
        cur = state.get("current_task") or sys.exit("agentic.py: no active task.")
        cur["round"], cur["status"] = 0, "in_progress"
        save_state(state)
        print(f"Task '{cur['title']}' resumed with a fresh {CFG['workflow']['max_task_rounds']}-round budget.")
    elif args.action == "status":
        emit(status_data(state), args.json) if args.json else print(status_text(state))
    elif args.action == "done":
        if not args.force:
            print("`task done` abandons the current task without the final gates and commit. "
                  "Use /commit-task to finish normally, or `task done --force` to abandon it.")
            return 2
        if active_blockers():
            print("Warning: abandoning a task with open findings; they are archived locally, not justified.")
        finish_task(state)
        save_state(state)
        archive_findings()
        print(next_task_text(state))
    return 0


def queue_text(state: dict) -> str:
    if not state["queue"]:
        return "Task queue is empty."
    return "Task queue:\n" + "\n".join(f"  {q['id']} [{q['status']}] {q['title']}" for q in state["queue"])


def finish_task(state: dict) -> None:
    cur = state.get("current_task")
    if cur:
        cur["status"] = "done"
        for q in state["queue"]:
            if q["id"] == cur["id"] or (q["title"] == cur["title"] and q["status"] == "in_progress"):
                q["status"] = "done"


def next_task_text(state: dict) -> str:
    pending = [q for q in state["queue"] if q["status"] == "pending"]
    if not pending:
        return "All planned tasks are done."
    q = pending[0]
    return (f"NEXT TASK: {q['id']} - {q['title']}\n"
            f"({len(pending)} pending). Start it with: python3 tools/agentic/agentic.py task start \"{q['title']}\"")


def status_data(state: dict) -> dict:
    data = load_findings()
    counts: dict[str, int] = {}
    for f in data["findings"]:
        counts[f["status"]] = counts.get(f["status"], 0) + 1
    last = read_json(rel(LAST_GATES_FILE), None)
    return {"task": state.get("current_task"), "review_round": state.get("review_round", 0),
            "findings": counts, "blockers": [f["id"] for f in active_blockers()],
            "last_gates": {"set": last["set"], "passed": last["passed"], "at": last["at"]} if last else None,
            "queue": state["queue"]}


def status_text(state: dict) -> str:
    d = status_data(state)
    t = d["task"]
    lines = [f"Task: {t['title']} [{t['status']}] round {t.get('round', 0)}/{CFG['workflow']['max_task_rounds']}" if t else "Task: none"]
    lines.append(f"Review round: {d['review_round']}")
    lines.append(f"Findings: {d['findings'] or 'none'}")
    if d["blockers"]:
        lines.append(f"LOCKED by open findings: {', '.join(d['blockers'])}")
    if d["last_gates"]:
        lines.append(f"Last gates: {d['last_gates']['set']} {'passed' if d['last_gates']['passed'] else 'FAILED'} at {d['last_gates']['at']}")
    pending = [q for q in d["queue"] if q["status"] == "pending"]
    if pending:
        lines.append(f"Next planned task: {pending[0]['title']} ({len(pending)} pending)")
    return "\n".join(lines)


# --------------------------------------------------------------------------- findings

def load_findings() -> dict:
    return read_json(rel(CFG["findings"]["local_file"]), {"findings": [], "next_seq": 1})


def save_findings(data: dict) -> None:
    write_json(rel(CFG["findings"]["local_file"]), data)


def active_blockers() -> list[dict]:
    block_on = set(CFG["findings"]["block_on"])
    return [f for f in load_findings()["findings"] if f["status"] in ACTIVE_STATUSES and f["severity"] in block_on]


def lock_message(blockers: list[dict]) -> str:
    ids = ", ".join(f"{f['id']}({f['status']})" for f in blockers)
    return (f"REVIEW LOCK: {len(blockers)} finding(s) still open or awaiting re-review: {ids}.\n"
            "Do not start new work. Allowed: fixing these findings, recording the engineer's justifications, "
            "/code-review-pipeline for a findings round, or answering questions about them.")


def validate_finding(raw: dict, idx: int) -> dict:
    missing = [k for k in ("file", "severity", "summary", "failure_scenario") if not raw.get(k)]
    if missing:
        raise ValueError(f"finding #{idx}: missing {missing}")
    if raw["severity"] not in SEVERITIES:
        raise ValueError(f"finding #{idx}: severity must be one of {SEVERITIES}")
    try:
        line = int(raw.get("line") or 0)
    except (TypeError, ValueError):
        raise ValueError(f"finding #{idx}: line must be an integer")
    return {
        "file": str(raw["file"]), "line": line, "severity": raw["severity"],
        "category": str(raw.get("category", "general")), "summary": str(raw["summary"]),
        "failure_scenario": str(raw["failure_scenario"]), "evidence": str(raw.get("evidence", "")),
        "suggested_fix": str(raw.get("suggested_fix", "")), "specialist": str(raw.get("specialist", "")),
        "verdict": raw.get("verdict"),
    }


def add_findings(items: list[dict], source: str) -> list[dict]:
    data = load_findings()
    state = load_state()
    prefix = CFG["findings"]["id_prefix"]
    existing = {(f["file"], f["line"], f["summary"].strip().lower()) for f in data["findings"] if f["status"] in ACTIVE_STATUSES}
    added = []
    for i, raw in enumerate(items, 1):
        f = validate_finding(raw, i)
        key = (f["file"], f["line"], f["summary"].strip().lower())
        if key in existing:
            continue
        f.update({"id": f"{prefix}-{data['next_seq']:03d}", "source": raw.get("source", source),
                  "status": "open", "review_round": state.get("review_round", 0),
                  "task": (state.get("current_task") or {}).get("title", ""),
                  "created_at": now(), "history": [{"at": now(), "status": "open", "note": f"added by {source}"}]})
        data["next_seq"] += 1
        data["findings"].append(f)
        existing.add(key)
        added.append(f)
    save_findings(data)
    return added


def get_finding(data: dict, fid: str) -> dict:
    for f in data["findings"]:
        if f["id"] == fid:
            return f
    sys.exit(f"agentic.py: finding {fid} not found.")


def set_status(fid: str, status: str, note: str, allowed_from: tuple[str, ...]) -> dict:
    data = load_findings()
    f = get_finding(data, fid)
    if f["status"] not in allowed_from:
        sys.exit(f"agentic.py: {fid} is '{f['status']}'; cannot move to '{status}' (allowed from {allowed_from}).")
    f["status"] = status
    f["history"].append({"at": now(), "status": status, "note": note})
    save_findings(data)
    return f


def git_user() -> str:
    name = git("config", "user.name", check=False)
    email = git("config", "user.email", check=False)
    return f"{name} <{email}>" if email else (name or "unknown")


def cmd_findings(args) -> int:
    if args.action == "add":
        raw = sys.stdin.read() if args.file == "-" else Path(args.file).read_text(encoding="utf-8")
        payload = json.loads(raw)
        items = payload.get("findings", payload) if isinstance(payload, dict) else payload
        try:
            added = add_findings(items, args.source)
        except ValueError as exc:
            sys.exit(f"agentic.py: {exc}")
        print(f"Added {len(added)} finding(s): {', '.join(f['id'] for f in added) or 'none (all duplicates)'}")
        return 0
    if args.action == "list":
        data = load_findings()
        rows = [f for f in data["findings"] if not args.status or f["status"] in args.status]
        if args.json:
            emit(rows, True)
        else:
            print(findings_table(rows))
        return 0
    if args.action == "fix":
        f = set_status(args.id, "fixed", args.note or "fixed by agent", ("open",))
        print(f"{f['id']} marked fixed; it will be re-verified in the next /code-review-pipeline round.")
        return 0
    if args.action == "close":
        f = set_status(args.id, "closed", args.note or "verified fixed", ("fixed",))
        print(f"{f['id']} closed.")
        return 0
    if args.action == "reopen":
        f = set_status(args.id, "open", args.note or "fix did not resolve it", ("fixed", "closed"))
        print(f"{f['id']} reopened.")
        return 0
    if args.action == "justify":
        reason = (args.reason or "").strip()
        if len(reason) < int(CFG["findings"]["justification_min_chars"]):
            sys.exit(f"agentic.py: justification must be at least {CFG['findings']['justification_min_chars']} characters.")
        f = set_status(args.id, "justified", reason, ("open", "fixed"))
        state = load_state()
        entry = {k: f.get(k) for k in ("id", "file", "line", "severity", "category", "summary", "failure_scenario", "source", "review_round", "task")}
        entry.update({"justification": reason, "justified_by": args.by or git_user(), "justified_at": now(),
                      "baseline_commit": (state.get("baseline_commits") or [None])[-1], "repo": CFG["project"]["name"]})
        audit_path = rel(CFG["findings"]["justified_file"])
        audit = read_json(audit_path, {"justified_findings": []})
        audit["justified_findings"].append(entry)
        write_json(audit_path, audit)
        print(f"{f['id']} justified and recorded in {CFG['findings']['justified_file']} (committed with the task).")
        return 0
    if args.action == "gate":
        blockers = active_blockers()
        if blockers:
            print(lock_message(blockers))
            return 1
        print("No open findings. The task can be committed with /commit-task.")
        return 0
    if args.action == "report":
        data = load_findings()
        print(findings_report(data["findings"]))
        return 0
    if args.action == "archive":
        archive_findings()
        print("Local findings archived.")
        return 0
    return 0


def findings_table(rows: list[dict]) -> str:
    if not rows:
        return "No findings."
    out = ["ID     STATUS     SEV           SOURCE              LOCATION                         SUMMARY"]
    for f in rows:
        loc = f"{f['file']}:{f['line']}"
        out.append(f"{f['id']:<6} {f['status']:<10} {f['severity']:<13} {f['source'][:19]:<19} {loc[:32]:<32} {f['summary'][:80]}")
    return "\n".join(out)


def findings_report(rows: list[dict]) -> str:
    if not rows:
        return "No findings recorded for this task."
    order = {"open": 0, "fixed": 1, "justified": 2, "closed": 3}
    sev = {"blocking": 0, "nit": 1, "pre_existing": 2}
    rows = sorted(rows, key=lambda f: (order.get(f["status"], 9), sev.get(f["severity"], 9), f["id"]))
    lines = ["| ID | Status | Severity | Source | Location | Summary | Failure scenario | Suggested fix |",
             "|---|---|---|---|---|---|---|---|"]
    for f in rows:
        cells = [f["id"], f["status"], f["severity"], f["source"], f"`{f['file']}:{f['line']}`", f["summary"],
                 f["failure_scenario"], f.get("suggested_fix", "")]
        lines.append("| " + " | ".join(str(c).replace("|", "\\|").replace("\n", " ") for c in cells) + " |")
    return "\n".join(lines)


def archive_findings() -> None:
    src = rel(CFG["findings"]["local_file"])
    if src.exists():
        dest = rel(ARCHIVE_DIR) / f"findings-{dt.datetime.now().strftime('%Y%m%d-%H%M%S')}.json"
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(src), dest)
    for p in (rel(CURRENT_REVIEW_FILE), rel(CANDIDATES_DIR)):
        if p.is_dir():
            shutil.rmtree(p)
        elif p.exists():
            p.unlink()


# --------------------------------------------------------------------------- commits

def make_commit(kind: str, summary: str, allow_empty: bool = False, review_round: int | None = None) -> str | None:
    state = load_state()
    wf = CFG["workflow"]
    git("add", "-A")
    nothing_staged = not git("diff", "--cached", "--name-only", check=False)
    if nothing_staged and not allow_empty:
        return None
    msg = fmt(wf["commit_template"].replace("\\n", "\n"), summary=summary, kind=kind,
              task_title=(state.get("current_task") or {}).get("title", "n/a"),
              round=state.get("review_round", 0) if review_round is None else review_round, tag=wf["commit_tag"])
    if wf["commit_tag"] not in msg:
        msg += f"\n\n{wf['commit_tag']}"
    cmd = ["git", "commit", "-F", "-"] + (["--allow-empty"] if nothing_staged else [])
    res = subprocess.run(cmd, cwd=ROOT, input=msg, capture_output=True, text=True)
    if res.returncode != 0:
        raise RuntimeError(f"git commit failed (pre-commit hooks may have blocked it):\n{res.stdout}\n{res.stderr}")
    return head_sha()


def cmd_commit(args) -> int:
    try:
        sha = make_commit(args.kind, args.summary)
    except RuntimeError as exc:
        print(str(exc))
        return 1
    print(f"Committed {sha}" if sha else "Nothing to commit.")
    return 0


# --------------------------------------------------------------------------- review

def glob_hit(files: list[str], patterns: list[str]) -> bool:
    return any(fnmatch.fnmatch(f, p) or fnmatch.fnmatch("/" + f, p) for f in files for p in patterns)


def cmd_review_begin(args) -> int:
    state = load_state()
    task = state.get("current_task")
    if not task:
        sys.exit("agentic.py: no active task. Finish workflow step 1 first.")
    last = read_json(rel(LAST_GATES_FILE), None)
    if not last or not last.get("passed"):
        print("Cannot start review: the last gate run did not pass. Run the task loop until gates pass.")
        return 1
    if last.get("fingerprint") != tree_fingerprint():
        print("Cannot start review: code changed since the last passing gate run. Run gates again first:\n"
              "  python3 tools/agentic/agentic.py gates run --set task --count-round")
        return 1
    data = load_findings()
    fixed = [f for f in data["findings"] if f["status"] == "fixed"]
    still_open = [f for f in active_blockers() if f["status"] == "open"]
    if still_open and not args.allow_open:
        print("Cannot start a findings round: these findings are still open (neither fixed nor justified): "
              + ", ".join(f["id"] for f in still_open))
        return 1
    mode = "findings" if fixed or data["findings"] else "full"
    prev_baseline = (state.get("baseline_commits") or [None])[-1]
    new_round = state.get("review_round", 0) + 1
    try:
        sha = make_commit("baseline", f"review baseline r{new_round}: {task['title']}", review_round=new_round)
    except RuntimeError as exc:
        print(str(exc))
        return 1
    sha = sha or head_sha()
    state = load_state()
    state["review_round"] = new_round
    state["baseline_commits"].append(sha)
    task["status"] = "in_review"
    state["current_task"] = task
    save_state(state)
    range_from = prev_baseline if mode == "findings" and prev_baseline else task_base(state)
    files = [f for f in changed_files(range_from)] if range_from != sha else []
    lines = changed_line_count(range_from)
    review_globs = CFG["review"]
    specialists = list(review_globs["specialists_always"])
    if glob_hit(files, review_globs["security_globs"]):
        specialists.append("security")
    if glob_hit(files, review_globs["data_handling_globs"]):
        specialists.append("data_handling")
    current = {"round": state["review_round"], "mode": mode, "range_from": range_from, "range_to": sha,
               "diff_command": f"git diff {range_from} {sha}", "changed_files": files, "changed_lines": lines,
               "size": "LARGE" if lines > int(review_globs["small_diff_lines"]) else "SMALL",
               "suggested_specialists": specialists, "fixed_findings_to_verify": [f["id"] for f in fixed],
               "rules_file": review_globs["rules_file"] if rel(review_globs["rules_file"]).exists() else None,
               "started_at": now()}
    write_json(rel(CURRENT_REVIEW_FILE), current)
    emit(current, True)
    return 0


def cmd_review_status(args) -> int:
    emit(read_json(rel(CURRENT_REVIEW_FILE), {"message": "no review in progress"}), True)
    return 0


# --------------------------------------------------------------------------- SAST

def cmd_sast(args) -> int:
    sc = CFG["sast"]
    cur = read_json(rel(CURRENT_REVIEW_FILE), None)
    out_path = rel(CANDIDATES_DIR) / "sast.json"
    if not sc.get("enabled") or not sc.get("command"):
        write_json(out_path, {"skipped": "sast disabled in config", "findings": []})
        print("SAST skipped (disabled in config).")
        return 0
    binary = shlex.split(sc["command"])[0]
    if not shutil.which(binary):
        write_json(out_path, {"skipped": f"{binary} not installed", "findings": []})
        print(f"SAST skipped: {binary} not installed. Run tools/agentic/bootstrap.sh.")
        return 0
    files = cur["changed_files"] if cur else changed_files(task_base(load_state()))
    targets = [f for f in files if (ROOT / f).is_file()]
    if not targets:
        write_json(out_path, {"skipped": "no changed files", "findings": []})
        print("SAST skipped: no changed files.")
        return 0
    sarif = rel(sc["output"])
    sarif.parent.mkdir(parents=True, exist_ok=True)
    cmd = fmt(sc["command"], out=shlex.quote(str(sarif)), targets=" ".join(shlex.quote(t) for t in targets), repo=ROOT)
    code, out, _ = run_shell(cmd, ROOT, int(CFG["gates"]["timeout_seconds"]))
    if code not in (0, 1) or not sarif.exists():
        write_json(out_path, {"error": tail(out), "findings": []})
        print(f"SAST tool error (exit {code}). Treat as a gap and report it:\n{tail(out, 2000)}")
        return 2
    sev_map = sc["severity_map"]
    findings = []
    for run in read_json(sarif, {}).get("runs", []):
        for r in run.get("results", []):
            loc = (r.get("locations") or [{}])[0].get("physicalLocation", {})
            findings.append({
                "file": loc.get("artifactLocation", {}).get("uri", "?"),
                "line": loc.get("region", {}).get("startLine", 0),
                "severity": sev_map.get(r.get("level", "warning"), "blocking"),
                "category": f"sast-{r.get('ruleId', 'rule')}",
                "summary": (r.get("message", {}).get("text") or r.get("ruleId", "SAST finding"))[:300],
                "failure_scenario": "Reported by static analysis; verifier must confirm reachability.",
                "evidence": f"rule {r.get('ruleId')}", "source": "sast", "specialist": "sast"})
    write_json(out_path, {"findings": findings})
    print(f"SAST: {len(findings)} candidate finding(s) written to {out_path.relative_to(ROOT)}")
    return 0


# --------------------------------------------------------------------------- external review

def cmd_external(args) -> int:
    ec = CFG["external_review"]
    required = bool(ec.get("required"))
    out_path = rel(CANDIDATES_DIR) / "external.json"
    cur = read_json(rel(CURRENT_REVIEW_FILE), None)
    stamp = {"round": cur.get("round"), "range_to": cur.get("range_to")} if cur else {}

    def gap(kind: str, detail: str, code: int) -> int:
        write_json(out_path, {**stamp, kind: detail, "findings": []})
        if required:
            print(f"External review is REQUIRED (external_review.required = true) but did not complete ({kind}: {detail.strip()}).\n"
                  "Fix it before continuing: `npm install -g @openai/codex`, `codex login`, then re-run the Codex "
                  "smoke test (PLAYBOOK section 4.3). /commit-task will refuse until the external review succeeds.")
            return code or 1
        return code

    if not ec.get("enabled") or not ec.get("command"):
        rc = gap("skipped", "external review disabled in config", 0)
        if not required:
            print("External review skipped (disabled in config).")
        return rc
    if not shutil.which(ec["binary"]):
        rc = gap("skipped", f"{ec['binary']} not installed or not on PATH", 0)
        if not required:
            print(f"External review skipped: {ec['binary']} not installed or not on PATH. Report it as a gap.")
        return rc
    if not cur:
        sys.exit("agentic.py: no review in progress. Run `review begin` first.")
    rules = rel(CFG["review"]["rules_file"])
    template = rel(ec["prompt_template"]).read_text(encoding="utf-8")
    prompt = fmt(template, diff_command=cur["diff_command"], mode=cur["mode"],
                 changed_files="\n".join(f"- {f}" for f in cur["changed_files"]) or "- (none)",
                 rules=rules.read_text(encoding="utf-8") if rules.exists() else "(no REVIEW.md)",
                 fixed_findings=json.dumps([f for f in load_findings()["findings"] if f["status"] == "fixed"], indent=2))
    raw_out = rel(ec["output"])
    raw_out.parent.mkdir(parents=True, exist_ok=True)
    if raw_out.exists():
        raw_out.unlink()  # never read a previous round's output as this round's result
    model_args = f"-m {shlex.quote(ec['model'])}" if ec.get("model") else ""
    cmd = fmt(ec["command"], schema=shlex.quote(str(rel(ec["schema"]))), out=shlex.quote(str(raw_out)),
              model_args=model_args, repo=ROOT)
    code, out, dur = run_shell(cmd, ROOT, int(ec["timeout_seconds"]), stdin=prompt)
    if code != 0 or not raw_out.exists():
        print(f"External review failed (exit {code}). Report it as a gap:\n{tail(out, 2000)}")
        return gap("error", tail(out), 2)
    try:
        result = json.loads(raw_out.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        print("External review returned non-JSON output; see " + str(raw_out))
        return gap("error", "external reviewer did not return JSON", 2)
    findings = []
    for f in result.get("findings", []):
        f = dict(f)
        f["source"], f["specialist"] = f"external:{ec['provider']}", "external"
        findings.append(f)
    write_json(out_path, {**stamp, "provider": ec["provider"], "model": ec.get("model") or "(codex default)",
                          "completed_at": now(), "overall": result.get("overall", ""), "findings": findings})
    print(f"External review ({ec['provider']}, {dur:.0f}s): {len(findings)} candidate finding(s) in {out_path.relative_to(ROOT)}")
    return 0


def external_review_gap(state: dict) -> str | None:
    """When external review is required, why the latest review baseline lacks a successful one (else None)."""
    if not CFG["external_review"].get("required"):
        return None
    baseline = (state.get("baseline_commits") or [None])[-1]
    result = read_json(rel(CANDIDATES_DIR) / "external.json", None)
    if not result:
        return "the external review has not run for this task"
    if result.get("skipped") or result.get("error"):
        return f"the last external review did not complete ({result.get('skipped') or result.get('error')})"
    if result.get("range_to") != baseline:
        return "the last successful external review was for an earlier review baseline, not the latest one"
    return None


# --------------------------------------------------------------------------- commit-task

def cmd_commit_task(args) -> int:
    state = load_state()
    task = state.get("current_task")
    if not task:
        sys.exit("agentic.py: no active task.")
    blockers = active_blockers()
    if blockers:
        print(lock_message(blockers))
        return 1
    if not state.get("baseline_commits"):
        print("Cannot commit: this task has not been through /code-review-pipeline yet.")
        return 1
    justified = CFG["findings"]["justified_file"]
    porcelain = subprocess.run(["git", "status", "--porcelain", "-z", "--untracked-files=all"], cwd=ROOT,
                               capture_output=True, text=True).stdout
    paths = [entry[3:] for entry in porcelain.split("\0") if len(entry) > 3]
    dirty = [p for p in paths if p != justified and not p.startswith(".review/")]
    if dirty:
        print("Cannot commit: these files changed after the last review baseline and have not been reviewed:\n  "
              + "\n  ".join(dirty[:20]) + "\nRun the task-loop gates, then /code-review-pipeline, then /commit-task.")
        return 1
    ext_gap = external_review_gap(state)
    if ext_gap:
        print(f"Cannot commit: external review is required (external_review.required = true), but {ext_gap}.\n"
              "Fix Codex (`codex login`, smoke test in PLAYBOOK section 4.3), then run "
              "`python3 tools/agentic/agentic.py external-review run` and verify its findings "
              "(or re-run /code-review-pipeline).")
        return 1
    report = run_gates("final")
    print(summarize_gates(report))
    if not report["passed"]:
        items = [{"file": r["component"], "line": 0, "severity": "blocking", "category": f"gate-{r['gate']}",
                  "summary": f"Final gate '{r['gate']}' failed for {r['component']}",
                  "failure_scenario": f"`{r['command']}` exited {r['exit_code']}",
                  "evidence": r["output_tail"][-1500:], "source": "gates", "specialist": "gates"}
                 for r in report["results"] if r["status"] == "fail"]
        added = add_findings(items, "gates")
        print(f"\nFinal gates failed. Recorded findings: {', '.join(f['id'] for f in added)}.\n"
              "NEXT: engineer reviews them (step 4), agent fixes (step 5), then run /code-review-pipeline (step 6).")
        return 1
    if CFG["findings"].get("audit_unresolved_on_commit", True):
        leftovers = [f for f in load_findings()["findings"] if f["status"] == "open"]
        if leftovers:
            audit_path = rel(CFG["findings"]["justified_file"])
            audit = read_json(audit_path, {"justified_findings": []})
            for f in leftovers:
                entry = {k: f.get(k) for k in ("id", "file", "line", "severity", "category", "summary",
                                               "failure_scenario", "source", "review_round", "task")}
                entry.update({"justification": f"Not addressed in this task (severity '{f['severity']}' does not block commits).",
                              "justified_by": "policy:findings.block_on", "justified_at": now(),
                              "baseline_commit": (state.get("baseline_commits") or [None])[-1], "repo": CFG["project"]["name"]})
                audit["justified_findings"].append(entry)
            write_json(audit_path, audit)
            print(f"Recorded {len(leftovers)} non-blocking unresolved finding(s) in {CFG['findings']['justified_file']}.")
    try:
        sha = make_commit("final", args.summary or f"{task['title']}",
                          allow_empty=bool(CFG["workflow"].get("final_commit_allow_empty", True)))
    except RuntimeError as exc:
        print(str(exc))
        return 1
    finish_task(state)
    save_state(state)
    archive_findings()
    print(f"\nTask committed: {sha or 'nothing new to commit (already in baseline commits)'}")
    print(next_task_text(load_state()))
    return 0


# --------------------------------------------------------------------------- hooks

def read_hook_input() -> dict:
    try:
        return json.loads(sys.stdin.read() or "{}")
    except json.JSONDecodeError:
        return {}


def hook_post_edit() -> int:
    payload = read_hook_input()
    fpath = (payload.get("tool_input") or {}).get("file_path") or ""
    if not fpath:
        return 0
    p = Path(fpath)
    try:
        relp = str(p.resolve().relative_to(ROOT.resolve())) if p.is_absolute() else fpath
    except ValueError:
        return 0
    comp = component_for(relp)
    if not comp:
        return 0
    cpath = comp["path"].strip("/")
    in_comp = relp[len(cpath) + 1:] if cpath not in ("", ".") else relp
    problems = []
    for key in ("format_file", "lint_file"):
        cmd = (comp.get(key) or "").strip()
        if not cmd:
            continue
        code, out, _ = run_shell(fmt(cmd, file=shlex.quote(in_comp), repo=ROOT), ROOT / comp["path"], 120)
        if code != 0 and key == "lint_file":
            problems.append(tail(out, 3000))
    if problems:
        print(json.dumps({"decision": "block", "reason": f"Lint failed for {relp}. Fix before continuing:\n" + "\n".join(problems)}))
    return 0


def hook_prompt_submit() -> int:
    payload = read_hook_input()
    blockers = active_blockers()
    if not blockers:
        return 0
    prompt = (payload.get("prompt") or "").strip()
    wf = CFG["workflow"]
    if wf["lock_mode"] == "block" and not any(prompt.lower().startswith(p.lower()) for p in wf["lock_allowed_prefixes"]):
        print(json.dumps({"decision": "block", "reason": lock_message(blockers) +
                          "\nStart your message with one of: " + ", ".join(wf["lock_allowed_prefixes"])}))
        return 0
    print(lock_message(blockers))
    return 0


def hook_session_start() -> int:
    state = load_state()
    if state.get("current_task") or state["queue"] or load_findings()["findings"]:
        print("[agentic harness status]\n" + status_text(state))
    return 0


def cmd_hook(args) -> int:
    try:
        return {"post-edit": hook_post_edit, "prompt-submit": hook_prompt_submit, "session-start": hook_session_start}[args.name]()
    except SystemExit:
        return 0
    except Exception as exc:  # hooks must never break the session
        print(f"[agentic hook {args.name}] internal error: {exc}", file=sys.stderr)
        return 0


# --------------------------------------------------------------------------- doctor / setup / config

def cmd_doctor(args) -> int:
    needed = {"git": True, "python3": True, "claude": True, "gitleaks": True, "diff-cover": CFG["coverage"]["scope"] == "changed",
              "pre-commit": True, "semgrep": bool(CFG["sast"].get("enabled")),
              CFG["external_review"]["binary"]: bool(CFG["external_review"].get("enabled"))}
    kinds = {c.get("kind") for c in components()}
    if kinds & {"react-ts", "node"}:
        needed.update({"node": True, "npm": True, "npx": True})
    if "dotnet" in kinds:
        needed["dotnet"] = True
    if "python" in kinds:
        needed["uv"] = True
    bad = 0
    for tool, required in needed.items():
        path = shutil.which(tool)
        mark = "ok  " if path else ("MISSING" if required else "optional")
        if not path and required:
            bad += 1
        print(f"  {mark:<8} {tool:<12} {path or ''}")
    for c in components():
        if not (ROOT / c["path"]).is_dir():
            print(f"  MISSING  component path: {c['path']} ({c['name']})")
            bad += 1
    print("\nAll required tools found." if not bad else f"\n{bad} problem(s). Run tools/agentic/bootstrap.sh.")
    return 0 if not bad else 1


def cmd_setup(args) -> int:
    rc = 0
    for c in components():
        if args.component and c["name"] != args.component:
            continue
        for cmd in c.get("setup", []):
            print(f"[{c['name']}] $ {cmd}")
            code = subprocess.run(cmd, shell=True, cwd=ROOT / c["path"]).returncode
            if code != 0:
                print(f"[{c['name']}] setup step failed (exit {code})")
                rc = 1
                break
    return rc


def cmd_config(args) -> int:
    if args.action == "show":
        emit(CFG, True)
        return 0
    if args.action == "get":
        node = CFG
        for part in args.key.split("."):
            if not isinstance(node, dict) or part not in node:
                sys.exit(f"agentic.py: config key '{args.key}' not found.")
            node = node[part]
        print(node if not isinstance(node, (dict, list)) else json.dumps(node))
        return 0
    errors = []
    for set_name in ("task", "final"):
        for g in CFG["gates"].get(set_name, []):
            if g not in GATE_NAMES:
                errors.append(f"gates.{set_name}: unknown gate '{g}'")
        gs = CFG["gates"].get(set_name, [])
        if "coverage" in gs and "unit" in gs and gs.index("coverage") < gs.index("unit"):
            errors.append(f"gates.{set_name}: 'coverage' must come after 'unit'")
    names = set()
    for c in components():
        for k in ("name", "path"):
            if not c.get(k):
                errors.append(f"component missing '{k}': {c}")
        if c.get("name") in names:
            errors.append(f"duplicate component name: {c.get('name')}")
        names.add(c.get("name"))
    if CFG["coverage"]["scope"] not in ("changed", "total"):
        errors.append("coverage.scope must be 'changed' or 'total'")
    if CFG["workflow"]["lock_mode"] not in ("remind", "block"):
        errors.append("workflow.lock_mode must be 'remind' or 'block'")
    if CFG["external_review"].get("required") and not CFG["external_review"].get("enabled"):
        errors.append("external_review.required = true needs external_review.enabled = true")
    for s in CFG["findings"]["block_on"]:
        if s not in SEVERITIES:
            errors.append(f"findings.block_on: unknown severity '{s}'")
    print("\n".join(errors) if errors else "Config OK.")
    return 1 if errors else 0


# --------------------------------------------------------------------------- CLI

def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="agentic.py", description="Agentic Engineering Playbook harness")
    sub = p.add_subparsers(dest="cmd", required=True)

    g = sub.add_parser("gates", help="run quality gates")
    g.add_argument("action", choices=["run"])
    g.add_argument("--set", default="task", help="gate set from config: task | final")
    g.add_argument("--count-round", action="store_true", help="count this run against the task's round budget")
    g.add_argument("--json", action="store_true")
    g.set_defaults(func=cmd_gates)

    t = sub.add_parser("task", help="task lifecycle and planned-task queue")
    t.add_argument("action", choices=["start", "plan", "queue", "resume", "status", "done"])
    t.add_argument("title", nargs="*")
    t.add_argument("--json", action="store_true")
    t.add_argument("--force", action="store_true", help="start: replace an unfinished task; done: abandon it")
    t.set_defaults(func=cmd_task)

    f = sub.add_parser("findings", help="track review findings")
    f.add_argument("action", choices=["add", "list", "fix", "close", "reopen", "justify", "gate", "report", "archive"])
    f.add_argument("id", nargs="?", help="finding ID, or JSON file path for 'add' ('-' for stdin)")
    f.add_argument("--source", default="review")
    f.add_argument("--status", nargs="*")
    f.add_argument("--note", default="")
    f.add_argument("--reason", default="")
    f.add_argument("--by", default="")
    f.add_argument("--json", action="store_true")
    f.set_defaults(func=lambda a: cmd_findings(argparse.Namespace(**{**vars(a), "file": a.id})))

    c = sub.add_parser("commit", help="make a tagged commit")
    c.add_argument("--kind", choices=["baseline", "final", "manual"], default="manual")
    c.add_argument("--summary", required=True)
    c.set_defaults(func=cmd_commit)

    r = sub.add_parser("review", help="review round bookkeeping")
    r.add_argument("action", choices=["begin", "status"])
    r.add_argument("--allow-open", action="store_true", help="start even if some findings are still open")
    r.set_defaults(func=lambda a: cmd_review_begin(a) if a.action == "begin" else cmd_review_status(a))

    s = sub.add_parser("sast", help="run SAST on changed files and write candidate findings")
    s.add_argument("action", choices=["run"])
    s.set_defaults(func=cmd_sast)

    e = sub.add_parser("external-review", help="run the external model review and write candidate findings")
    e.add_argument("action", choices=["run"])
    e.set_defaults(func=cmd_external)

    ct = sub.add_parser("commit-task", help="final gates + tagged commit + close task")
    ct.add_argument("--summary", default="")
    ct.set_defaults(func=cmd_commit_task)

    h = sub.add_parser("hook", help="Claude Code hook entry points")
    h.add_argument("name", choices=["post-edit", "prompt-submit", "session-start"])
    h.set_defaults(func=cmd_hook)

    d = sub.add_parser("doctor", help="check required tools")
    d.set_defaults(func=cmd_doctor)

    su = sub.add_parser("setup", help="run component setup commands")
    su.add_argument("--component", default="")
    su.set_defaults(func=cmd_setup)

    cf = sub.add_parser("config", help="show, get or validate config")
    cf.add_argument("action", choices=["show", "get", "validate"])
    cf.add_argument("key", nargs="?", default="")
    cf.set_defaults(func=cmd_config)
    return p


def main(argv: list[str] | None = None) -> int:
    global ROOT, CFG
    args = build_parser().parse_args(argv)
    ROOT = find_root()
    CFG = load_config()
    return int(args.func(args) or 0)


if __name__ == "__main__":
    sys.exit(main())
