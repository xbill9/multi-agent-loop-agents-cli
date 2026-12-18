"""loopgen: generate the course-creator loop from specs with agents-cli.

    python3 -m loopgen plan       what generate and apply would change
    python3 -m loopgen generate   specs -> build/ (agents-cli create + render)
    python3 -m loopgen check      exit 1 if build/ is not what the specs generate
    python3 -m loopgen ask "..."  one prompt through the orchestrator, local or deployed
    python3 -m loopgen apply      generate, then deploy what changed to Cloud Run
    python3 -m loopgen up         run every agent locally (system python3)
    python3 -m loopgen eval       agents-cli eval run on each leaf, local or deployed
    python3 -m loopgen destroy    delete the Cloud Run services in state/
"""

from __future__ import annotations

import argparse
import difflib
import filecmp
import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path

import yaml

from loopgen import render

ROOT = Path(__file__).resolve().parent.parent
BUILD = ROOT / "build"
STAGING = ROOT / ".loopgen" / "staging"
STATE = ROOT / "state" / "deployed.json"
def _str_block(dumper, s):
    return dumper.represent_scalar("tag:yaml.org,2002:str", s, style="|" if "\n" in s else None)


yaml.SafeDumper.add_representer(str, _str_block)
VOLATILE = re.compile(r'^generated_at: ".*"$', re.MULTILINE)  # agents-cli stamps every create


# --------------------------------------------------------------------------- specs

def load_specs() -> dict:
    loop = yaml.safe_load((ROOT / "specs/loop.yaml").read_text())
    leaves = {}
    for rel in loop["agents"]:
        spec = yaml.safe_load((ROOT / rel).read_text())
        spec.setdefault("model", loop["model"])
        leaves[spec["name"]] = spec
    loop["leaves"] = leaves
    return loop


def project_dir(name: str) -> str:
    return name.replace("_", "-")


def service_name(loop: dict, name: str) -> str:
    return loop["service_prefix"] + project_dir(name)


# --------------------------------------------------------------------------- generate

def acli(loop: dict, *args: str, cwd: Path | None = None, capture=False) -> subprocess.CompletedProcess:
    cmd = ["uvx", loop["agents_cli"], *args]
    print("$ agents-cli " + " ".join(args), file=sys.stderr)
    res = subprocess.run(cmd, cwd=cwd, text=True, capture_output=capture, check=False)
    if res.returncode:
        if capture:
            sys.stderr.write((res.stdout or "")[-4000:] + (res.stderr or "")[-4000:])
        raise SystemExit(f"agents-cli {args[0]} failed (exit {res.returncode})")
    return res


def create(loop: dict, name: str, out: Path) -> Path:
    acli(
        loop, "create", project_dir(name),
        "-t", loop["template"], "-d", "cloud-run", "--cicd-runner", "skip",
        "-p", "-y", "-s", "--no-skills",
        "--root-agent-name", name, "--region", loop["region"],
        "--cloud-run-identity-default", loop.get("cloud_run_identity", "agent-identity"),
        "-o", str(out), capture=True,
    )
    return out / project_dir(name)


def write_env(loop: dict, pdir: Path) -> None:
    (pdir / ".env").write_text(
        "# Written by loopgen from specs/loop.yaml.\n"
        "GOOGLE_GENAI_USE_ENTERPRISE=true\n"
        f"GOOGLE_CLOUD_PROJECT={loop['project']}\n"
        "GOOGLE_CLOUD_LOCATION=global\n"
    )


def write_evals(spec: dict, pdir: Path) -> None:
    ev = spec.get("evals")
    ds_dir = pdir / "tests/eval/datasets"
    for f in ds_dir.glob("*.json"):
        f.unlink()
    if not ev:
        return
    data = json.loads((ROOT / ev["dataset"]).read_text())
    for case in data.get("eval_cases", []):
        case.setdefault("session_input", {})["app_name"] = "app"  # the template serves /apps/app
    (ds_dir / Path(ev["dataset"]).name).write_text(json.dumps(data, indent=2) + "\n")
    cfg = yaml.safe_load((pdir / "tests/eval/eval_config.yaml").read_text())
    if not ev.get("template_metrics", True):
        cfg["metrics_to_run"], cfg["custom_metrics"] = [], []
    for m in ev.get("metrics", []):
        cfg["metrics_to_run"].append(m["name"])
        cfg["custom_metrics"].append({"name": m["name"], "kind": "code", "custom_function": m["code"]})
        if "threshold" in m:
            cfg.setdefault("thresholds", {})[m["name"]] = m["threshold"]
    (pdir / "tests/eval/eval_config.yaml").write_text(
        "# Written by loopgen: the template's metrics plus the ones in the agent spec.\n"
        + yaml.safe_dump(cfg, sort_keys=False, width=100)
    )


def render_leaf(loop: dict, spec: dict, pdir: Path) -> None:
    p = pdir / "app/agent.py"
    p.write_text(render.patch_agent_py(p.read_text(), spec["model"], render.leaf_agent_block(spec)))
    write_env(loop, pdir)
    write_evals(spec, pdir)


def render_orchestrator(loop: dict, pdir: Path) -> None:
    orch = loop["orchestrator"]
    block = render.orchestrator_block(orch, loop["leaves"], loop["local_ports"])
    p = pdir / "app/agent.py"
    p.write_text(render.patch_agent_py(p.read_text(), loop["model"], block))
    shutil.copy(ROOT / "loopgen/loop_parts.py", pdir / "app/app_utils/loop_parts.py")
    write_env(loop, pdir)
    for f in (pdir / "tests/eval/datasets").glob("*.json"):
        f.unlink()


def keep_lock(new: Path, old: Path) -> None:
    """Keep the committed uv.lock while pyproject.toml is unchanged, so a plan
    shows spec changes rather than every new PyPI release."""
    if (old / "uv.lock").exists() and filecmp.cmp(new / "pyproject.toml", old / "pyproject.toml", shallow=False):
        shutil.copy(old / "uv.lock", new / "uv.lock")


def keep_stamp(new: Path, old: Path) -> None:
    """Carry the committed generated_at forward when nothing else changed."""
    nm, om = new / ".agents-cli/manifest.yaml", old / ".agents-cli/manifest.yaml"
    if om.exists():
        stamp = VOLATILE.search(om.read_text())
        if stamp:
            nm.write_text(VOLATILE.sub(lambda _: stamp.group(0), nm.read_text()))


def generate_into(loop: dict, out: Path) -> list[str]:
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    names = [*loop["leaves"], loop["orchestrator"]["name"]]
    for name in names:
        pdir = create(loop, name, out)
        if name in loop["leaves"]:
            render_leaf(loop, loop["leaves"][name], pdir)
        else:
            render_orchestrator(loop, pdir)
        old = BUILD / project_dir(name)
        if old.exists():
            keep_lock(pdir, old)
            keep_stamp(pdir, old)
    return names


# --------------------------------------------------------------------------- plan

IGNORED = {"__pycache__", ".venv", "artifacts", ".ruff_cache", ".pytest_cache"}


def source_files(d: Path) -> list[Path]:
    if not d.exists():
        return []
    return sorted(p for p in d.rglob("*") if p.is_file() and not IGNORED & set(p.relative_to(d).parts))


def tree_hash(pdir: Path) -> str:
    h = hashlib.sha256()
    for f in source_files(pdir):
        rel = f.relative_to(pdir).as_posix()
        data = f.read_bytes()
        if rel == ".agents-cli/manifest.yaml":
            data = VOLATILE.sub("", data.decode()).encode()
        h.update(rel.encode() + b"\0" + data + b"\0")
    return h.hexdigest()[:16]


def changed_files(new: Path, old: Path) -> list[str]:
    files = lambda d: {p.relative_to(d).as_posix() for p in source_files(d)}
    a, b = files(new), files(old)
    out = [f"+{f}" for f in sorted(a - b)] + [f"-{f}" for f in sorted(b - a)]
    for f in sorted(a & b):
        if (new / f).read_bytes() != (old / f).read_bytes():
            out.append(f"~{f}")
    return out


def load_state() -> dict:
    return json.loads(STATE.read_text()) if STATE.exists() else {}


def orchestrator_env(loop: dict, state: dict) -> dict[str, str]:
    env = {}
    for leaf in loop["leaves"]:
        url = state.get(leaf, {}).get("url")
        if url:
            env[leaf.upper() + "_AGENT_CARD_URL"] = f"{url}/a2a/app/.well-known/agent-card.json"
    return env


def desired_hash(loop: dict, name: str, pdir: Path, state: dict) -> str:
    h = tree_hash(pdir)
    h = hashlib.sha256((h + json.dumps(loop.get("deploy") or {}, sort_keys=True)).encode()).hexdigest()[:16]
    if name == loop["orchestrator"]["name"]:
        h = hashlib.sha256((h + json.dumps(orchestrator_env(loop, state), sort_keys=True)).encode()).hexdigest()[:16]
    return h


def cmd_plan(args) -> int:
    loop = load_specs()
    names = generate_into(loop, STAGING)
    state = load_state()
    print(f"\nloop {loop['name']} -> project {loop['project']}, {loop['region']}\n")
    adds = changes = 0
    for name in names:
        new, old = STAGING / project_dir(name), BUILD / project_dir(name)
        diff = changed_files(new, old)
        want = desired_hash(loop, name, new, state)
        have = state.get(name, {}).get("hash")
        if have is None:
            mark, adds = "+", adds + 1
            what = "create"
        elif have != want or diff:
            mark, changes = "~", changes + 1
            what = "update"
        else:
            mark, what = "=", "no change"
        print(f"  {mark} {service_name(loop, name):24} {what}")
        had = state.get(name, {})
        if had and had.get("deploy") != (loop.get("deploy") or {}):
            print(f"      deploy settings: {had.get('deploy')} -> {loop.get('deploy') or {}}")
        if had and name == loop["orchestrator"]["name"] and had.get("env") != orchestrator_env(loop, state):
            print("      leaf agent card URLs changed")
        for d in diff[:12]:
            print(f"      {d}")
        if len(diff) > 12:
            print(f"      ... {len(diff) - 12} more")
        if args.diff:
            for d in diff:
                if d.startswith("~") and not d.endswith("uv.lock"):
                    f = d[1:]
                    sys.stdout.writelines(difflib.unified_diff(
                        (old / f).read_text().splitlines(True), (new / f).read_text().splitlines(True),
                        f"build/{project_dir(name)}/{f}", f"staging/{project_dir(name)}/{f}"))
    gone = [n for n in state if n not in names]
    for n in gone:
        print(f"  - {state[n]['service']:24} destroy (no longer in specs)")
    print(f"\nPlan: {adds} to add, {changes} to change, {len(gone)} to destroy.")
    return 0


def cmd_check(args) -> int:
    """Exit 1 when build/ is not what the specs generate (like `terraform plan -detailed-exitcode`)."""
    loop = load_specs()
    names = generate_into(loop, STAGING)
    drift = {n: changed_files(STAGING / project_dir(n), BUILD / project_dir(n)) for n in names}
    drift = {n: d for n, d in drift.items() if d}
    for n, d in drift.items():
        print(f"{project_dir(n)}: " + ", ".join(d))
    print("build/ is current" if not drift else "build/ is stale: run `make generate`")
    return 1 if drift else 0


def cmd_ask(args) -> int:
    """Send one prompt to the orchestrator (local or deployed) and show each agent's turn."""
    import urllib.request

    loop = load_specs()
    orch = loop["orchestrator"]["name"]
    base = load_state()[orch]["url"] if args.target == "cloud" else f"http://127.0.0.1:{loop['local_ports'][orch]}"
    hdr = {"Content-Type": "application/json"}
    if args.target == "cloud":
        tok = subprocess.run(["gcloud", "auth", "print-identity-token", "-q"], check=True, text=True, capture_output=True).stdout.strip()
        hdr["Authorization"] = f"Bearer {tok}"
    sid = f"ask-{uuid.uuid4().hex[:12]}"

    def post(path, body):
        req = urllib.request.Request(base + path, json.dumps(body).encode(), hdr, method="POST")
        with urllib.request.urlopen(req, timeout=900) as r:
            return json.loads(r.read())

    post(f"/apps/app/users/loopgen/sessions/{sid}", {})
    t0 = time.time()
    events = post("/run", {"app_name": "app", "user_id": "loopgen", "session_id": sid,
                           "new_message": {"role": "user", "parts": [{"text": args.prompt}]}})
    secs = time.time() - t0
    final = ""
    for e in events:
        text = "".join(p.get("text") or "" for p in ((e.get("content") or {}).get("parts") or []))
        esc = (e.get("actions") or {}).get("escalate")
        if text or esc:
            print(f"[{e.get('author')}]{' escalate' if esc else ''} {text[:args.width].replace(chr(10), ' ')}")
            if e.get("author") == "content_builder" and text:
                final = text
    if args.save:
        Path(args.save).parent.mkdir(parents=True, exist_ok=True)
        Path(args.save).write_text(json.dumps({"target": args.target, "url": base, "prompt": args.prompt,
                                               "seconds": round(secs, 1), "events": events}, indent=1) + "\n")
    print(f"\n{len(events)} events in {secs:.1f} s from {base}; course {len(final)} chars")
    return 0 if final else 1


def cmd_generate(args) -> int:
    loop = load_specs()
    generate_into(loop, STAGING)
    if BUILD.exists():
        shutil.rmtree(BUILD)
    shutil.move(str(STAGING), str(BUILD))
    print(f"generated {', '.join(sorted(p.name for p in BUILD.iterdir()))} in build/")
    return 0


# --------------------------------------------------------------------------- apply

def deploy(loop: dict, name: str, env: dict[str, str] | None = None) -> dict:
    args = [
        "deploy", "-C", str(BUILD / project_dir(name)),
        "--project", loop["project"], "--region", loop["region"],
        "--service-name", service_name(loop, name), "-y", "--json",
    ]
    for key, val in (loop.get("deploy") or {}).items():
        args += ["--" + key.replace("_", "-"), str(val)]
    if env:
        args += ["--env-vars", ",".join(f"{k}={v}" for k, v in env.items())]
    res = acli(loop, *args, capture=True)
    sys.stderr.write(res.stderr[-3000:])
    return json.loads(res.stdout)


def gcloud_json(*args: str) -> dict:
    return json.loads(subprocess.run(["gcloud", *args, "--format=json"], check=True, text=True, capture_output=True).stdout)


def runtime_principal(loop: dict, name: str) -> str:
    """The IAM member the deployed service runs as (Agent Identity or a service account)."""
    svc = gcloud_json("run", "services", "describe", service_name(loop, name),
                      "--project", loop["project"], "--region", loop["region"])
    found = re.findall(r"principal://[^\"\s]+", json.dumps(svc))
    if found:
        return found[0]
    sa = svc["spec"]["template"]["spec"].get("serviceAccountName")
    if sa:
        return f"serviceAccount:{sa}"
    num = gcloud_json("projects", "describe", loop["project"])["projectNumber"]
    return f"serviceAccount:{num}-compute@developer.gserviceaccount.com"


def grant_invoker(loop: dict, leaf: str, member: str) -> None:
    subprocess.run([
        "gcloud", "run", "services", "add-iam-policy-binding", service_name(loop, leaf),
        "--project", loop["project"], "--region", loop["region"],
        "--member", member, "--role", "roles/run.invoker", "--quiet",
    ], check=True, capture_output=True, text=True)


def save_state(state: dict) -> None:
    STATE.parent.mkdir(exist_ok=True)
    STATE.write_text(json.dumps(state, indent=2, sort_keys=True) + "\n")


def cmd_apply(args) -> int:
    loop = load_specs()
    cmd_generate(args)
    state = load_state()
    orch = loop["orchestrator"]["name"]
    for name in [*loop["leaves"], orch]:
        env = orchestrator_env(loop, state) if name == orch else None
        want = desired_hash(loop, name, BUILD / project_dir(name), state)
        if state.get(name, {}).get("hash") == want and not args.force:
            print(f"= {service_name(loop, name)} up to date ({want})")
            continue
        print(f"~ deploying {service_name(loop, name)} ({want})", flush=True)
        t0 = time.time()
        res = deploy(loop, name, env)
        url = res.get("url") or res.get("service_url") or gcloud_json(
            "run", "services", "describe", service_name(loop, name),
            "--project", loop["project"], "--region", loop["region"])["status"]["url"]
        state[name] = {
            "service": service_name(loop, name), "url": url, "hash": want,
            "deployed_at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "seconds": round(time.time() - t0),
            "deploy": loop.get("deploy") or {},
            **({"env": env} if env else {}),
        }
        save_state(state)
        print(f"  {url}  ({state[name]['seconds']} s)")
    member = runtime_principal(loop, orch)
    for leaf in loop["leaves"]:
        grant_invoker(loop, leaf, member)
    state[orch]["identity"] = member
    save_state(state)
    print(f"granted roles/run.invoker on {len(loop['leaves'])} leaf services to {member}")
    return 0


def cmd_destroy(args) -> int:
    loop = load_specs()
    state = load_state()
    for name, s in list(state.items()):
        subprocess.run(["gcloud", "run", "services", "delete", s["service"], "--project", loop["project"],
                        "--region", loop["region"], "--quiet"], check=False)
        state.pop(name)
        save_state(state)
    return 0


# --------------------------------------------------------------------------- local

def dotenv(pdir: Path) -> dict[str, str]:
    out = {}
    for line in (pdir / ".env").read_text().splitlines():
        if line.strip() and not line.lstrip().startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            out[k.strip()] = v.strip()
    return out


def cmd_up(args) -> int:
    """Run every generated agent with the system python3; Ctrl+C stops them."""
    loop = load_specs()
    procs = []
    signal.signal(signal.SIGTERM, signal.default_int_handler)  # stop the servers on kill as on Ctrl+C
    logs = ROOT / ".loopgen/logs"
    logs.mkdir(parents=True, exist_ok=True)
    for name in [*loop["leaves"], loop["orchestrator"]["name"]]:
        port = loop["local_ports"][name]
        pdir = BUILD / project_dir(name)
        env = {**os.environ, **dotenv(pdir), "APP_URL": f"http://127.0.0.1:{port}"}
        log = open(logs / f"{name}.log", "w")  # noqa: SIM115 -- held open for the child for its whole life
        procs.append(subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "app.fast_api_app:app", "--host", "127.0.0.1", "--port", str(port)],
            cwd=pdir, env=env, stdout=log, stderr=subprocess.STDOUT))
        print(f"{name:16} http://127.0.0.1:{port}  log .loopgen/logs/{name}.log")
    try:
        while all(p.poll() is None for p in procs):
            time.sleep(1)
        print("an agent exited; see .loopgen/logs", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 0
    finally:
        for p in procs:
            p.send_signal(signal.SIGTERM)


# --------------------------------------------------------------------------- eval

def searched(bundle: Path) -> dict:
    """Google Search use per trial, counted from the bundle's raw ADK events."""
    per = {}
    for f in sorted((bundle / "raw").glob("*.events.jsonl")):
        queries = 0
        for line in f.read_text().splitlines():
            gm = (json.loads(line).get("groundingMetadata") or {})
            queries += len(gm.get("webSearchQueries") or [])
        per[f.name.removesuffix(".events.jsonl")] = queries
    return {"trials": len(per), "searched": sum(1 for q in per.values() if q), "queries": sum(per.values()), "per_trial": per}


def cmd_eval(args) -> int:
    loop = load_specs()
    state = load_state()
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    out = ROOT / "results" / f"{stamp}-{args.target}"
    out.mkdir(parents=True)
    summary, worst = {"target": args.target, "trials": args.trials, "agents": {}}, 0
    headers = []
    if args.target == "cloud":
        tok = subprocess.run(["gcloud", "auth", "print-identity-token", "-q"], check=True, text=True, capture_output=True).stdout.strip()
        headers = ["-H", f"Authorization: Bearer {tok}"]
    for name, spec in loop["leaves"].items():
        if args.agent and name not in args.agent:
            continue
        ev = spec.get("evals")
        if not ev:
            continue
        url = state[name]["url"] if args.target == "cloud" else f"http://127.0.0.1:{loop['local_ports'][name]}"
        pdir = BUILD / project_dir(name)
        res = subprocess.run(
            ["uvx", loop["agents_cli"], "eval", "run", "--url", url, "--app-name", "app",
             "-d", f"tests/eval/datasets/{Path(ev['dataset']).name}", "-c", "tests/eval/eval_config.yaml",
             "--trials", str(args.trials), "--concurrency", str(args.concurrency), "--no-publish", "-o", str(out / "runs"), "--json", *headers],
            check=False,
            cwd=pdir, text=True, capture_output=True)
        (out / f"{name}.log").write_text(res.stderr)
        doc = json.loads(res.stdout) if res.stdout.strip().startswith("{") else {"raw": res.stdout[-2000:]}
        entry = {"exit": res.returncode, "result": doc}
        if ((doc.get("run") or {}).get("counts") or {}).get("agent_errors"):
            entry["exit"] = max(entry["exit"], 1)  # a crashed trial is a failure even with no pass criteria
        bundle = Path((doc.get("run") or {}).get("source_path") or "/nonexistent")
        entry["bundle"] = str(bundle.relative_to(ROOT)) if bundle.is_dir() else None
        if "searched" in ev.get("bundle_checks", []) and bundle.is_dir():
            entry["searched"] = searched(bundle)
            if entry["searched"]["searched"] < entry["searched"]["trials"]:
                entry["exit"] = max(entry["exit"], 1)
        worst = max(worst, entry["exit"])
        summary["agents"][name] = entry
        run = doc.get("run") or {}
        c = run.get("counts") or {}
        print(f"== {name}: {run.get('verdict') or 'no pass criteria'} (exit {entry['exit']}), cases {c.get('cases_passed')}/{c.get('cases_total')}, "
              f"trials {c.get('passed')}/{c.get('total')}, agent errors {c.get('agent_errors')}, judge errors {c.get('judge_errors')}")
        for m in run.get("metrics") or []:
            pr = f", pass rate {m['pass_rate']:.3f}" if m.get("pass_rate") is not None else ""
            print(f"  {m['name']}: mean {m['mean']}{pr}")
        if "searched" in entry:
            s_ = entry["searched"]
            print(f"  searched: {s_['searched']} of {s_['trials']} trials, {s_['queries']} queries")
    (out / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    print(f"results in {out.relative_to(ROOT)}")
    return worst


def main() -> int:
    ap = argparse.ArgumentParser(prog="loopgen", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("plan")
    p.add_argument("--diff", action="store_true", help="print a unified diff of changed files")
    sub.add_parser("generate")
    sub.add_parser("check", help="exit 1 if build/ differs from what the specs generate")
    p = sub.add_parser("ask", help="one prompt through the orchestrator")
    p.add_argument("prompt")
    p.add_argument("--target", choices=["local", "cloud"], default="local")
    p.add_argument("--width", type=int, default=140)
    p.add_argument("--save", help="write the raw events to this JSON file")
    p = sub.add_parser("apply")
    p.add_argument("--force", action="store_true", help="deploy every service even if unchanged")
    sub.add_parser("up")
    p = sub.add_parser("eval", help="agents-cli eval run for every leaf agent that has evals")
    p.add_argument("--target", choices=["local", "cloud"], default="local")
    p.add_argument("--trials", type=int, default=1)
    p.add_argument("--concurrency", type=int, default=8, help="eval cases in flight at once")
    p.add_argument("--agent", action="append", help="only this agent (repeatable)")
    sub.add_parser("destroy")
    args = ap.parse_args()
    return {"plan": cmd_plan, "generate": cmd_generate, "check": cmd_check, "ask": cmd_ask, "apply": cmd_apply, "up": cmd_up, "eval": cmd_eval, "destroy": cmd_destroy}[args.cmd](args)


if __name__ == "__main__":
    sys.exit(main())
