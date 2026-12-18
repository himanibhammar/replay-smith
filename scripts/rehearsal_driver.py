"""Drive the full mock-model rehearsal (Prompt 30, Task 6): kill mid-run + resume, STOP file, manual rerun, report, budget stop.

    python scripts/rehearsal_driver.py --experiment rh1

All output goes to storage/rehearsal/<experiment>/ and storage/rehearsal/<experiment>-budget/. Every record is plumbing_only=true.
No hosted model is ever contacted: the only upstream is the local scripted mock.
"""
import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "apps" / "backend" / "src"
LOG = []


def log(msg):
    line = f"[{time.strftime('%H:%M:%S')}] {msg}"
    print(line, flush=True)
    LOG.append(line)


def rh(*args):
    env = {**os.environ, "PYTHONPATH": str(SRC)}
    return subprocess.Popen([sys.executable, "-m", "replaysmith.engine.experiment.rehearsal", *args], cwd=ROOT, env=env,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)


def kill_tree(p):
    subprocess.run(["taskkill", "/PID", str(p.pid), "/T", "/F"], capture_output=True)


def runs_dir(exp):
    return ROOT / "storage" / "rehearsal" / exp / "results" / "runs"


def done(exp):
    return [p for p in runs_dir(exp).glob("*.json") if ".rerun" not in p.name] if runs_dir(exp).exists() else []


def markers(exp):
    return list(runs_dir(exp).glob("*.incomplete")) if runs_dir(exp).exists() else []


def wait_for(cond, timeout, step=2.0):
    end = time.time() + timeout
    while time.time() < end:
        if cond():
            return True
        time.sleep(step)
    return False


def parse(out, err):
    return json.loads(out) if out.strip().startswith("{") else {"raw_stderr_tail": err[-300:]}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--experiment", default="rh1")
    ap.add_argument("--k", default="2")
    a = ap.parse_args()
    exp, base = a.experiment, ["run", "--experiment", a.experiment, "--k", a.k, "--validation-mode", "host"]
    summary = {"experiment": exp, "started": time.strftime("%Y-%m-%dT%H:%M:%S")}

    # A: run, then KILL the runner while the 4th attempt is in flight
    p = rh(*base)
    ok = wait_for(lambda: len(done(exp)) >= 3 and markers(exp), 2400)
    kill_tree(p)
    p.wait()
    summary["A_killed_with_records"] = len(done(exp))
    summary["A_markers_left"] = [m.stem for m in markers(exp)]
    log(f"A: killed runner mid-run (reached={ok}); completed records={len(done(exp))}; incomplete markers={summary['A_markers_left']}")

    # B: resume; after 2 more records place a STOP file; the runner must stop by itself
    before = len(done(exp))
    p = rh(*base)
    wait_for(lambda: len(done(exp)) >= before + 3, 2400)             # +1 is the settled INCOMPLETE record
    stop = ROOT / "storage" / "rehearsal" / exp / "results" / "STOP"
    stop.write_text("stop requested by rehearsal driver")
    out, err = p.communicate(timeout=1200)
    summary["B_exit_code"], summary["B_result"], summary["B_records_after_stop"] = p.returncode, parse(out, err), len(done(exp))
    log(f"B: resumed, STOP placed; runner exit={p.returncode}, result={summary['B_result']}; records={summary['B_records_after_stop']}")

    # C: remove STOP, run to completion
    stop.unlink()
    p = rh(*base)
    out, err = p.communicate(timeout=5400)
    summary["C_exit_code"], summary["C_result"] = p.returncode, parse(out, err)
    log(f"C: resumed to completion: exit={p.returncode} result={summary['C_result']}")

    # D: manual rerun of the INCOMPLETE run (original record kept)
    victim = summary["A_markers_left"][0] if summary["A_markers_left"] else None
    if victim:
        p = rh(*base, "--allow-rerun", victim, "--reason", "rehearsal: runner was killed by the driver mid-run")
        out, err = p.communicate(timeout=1800)
        summary["D_rerun"] = parse(out, err)
        log(f"D: manual rerun of {victim}: {summary['D_rerun']}")

    # E: report
    rep = subprocess.run([sys.executable, "-m", "replaysmith.engine.experiment.reporter", str(ROOT / "storage" / "rehearsal" / exp / "results"), "--rehearsal"],
                         cwd=ROOT, env={**os.environ, "PYTHONPATH": str(SRC)}, capture_output=True, text=True)
    summary["E_report"] = rep.stdout.strip() or rep.stderr.strip()[-300:]
    log(f"E: {summary['E_report']}")

    # F: budget stop with synthetic prices: tiny cap -> the runner must stop before the budget is exhausted
    bexp = exp + "-budget"
    p = rh("run", "--experiment", bexp, "--k", "1", "--cap-inr", "12", "--validation-mode", "host")
    out, err = p.communicate(timeout=3600)
    res = parse(out, err)
    summary["F_exit_code"], summary["F_result"], summary["F_records"] = p.returncode, res, len(done(bexp))
    log(f"F: budget rehearsal exit={p.returncode} stopped={res.get('stopped')} records={len(done(bexp))}")

    summary["finished"] = time.strftime("%Y-%m-%dT%H:%M:%S")
    out_dir = ROOT / "storage" / "rehearsal" / exp
    (out_dir / "driver_summary.json").write_text(json.dumps(summary, indent=1), encoding="utf-8")
    (out_dir / "driver.log").write_text("\n".join(LOG), encoding="utf-8")


if __name__ == "__main__":
    main()
