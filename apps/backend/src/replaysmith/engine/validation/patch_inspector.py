"""PatchInspector: deterministic, LLM-free pre-apply review of a unified diff against a policy.

Verdict per check is PASS / FAIL / WARN. Overall = FAIL if any check FAILs, else WARN if any WARN, else PASS.
The overfit check is advisory (WARN only) and is a heuristic, not a proof.
"""
from __future__ import annotations

import ast
import fnmatch
import re
import shutil
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from replaysmith.engine.validation import secret_scan
from replaysmith.engine.validation.workspace import apply_patch

PASS, FAIL, WARN = "PASS", "FAIL", "WARN"

FORBIDDEN_PATH_GLOBS = (
    "tests/*", "*/tests/*", "test_*", "*/test_*", "*_test.py", "conftest.py", "*/conftest.py",
    "*heldout*", "*held_out*", "*ground_truth*", "benchmarks/*", "*/benchmarks/*", "storage/*",
    ".github/*", "*/.github/*", ".gitlab-ci*", "Jenkinsfile", ".circleci/*",
    "requirements*.txt", "*/requirements*.txt", "poetry.lock", "package.json", "package-lock.json", "yarn.lock", "Pipfile*", "uv.lock",
    "pyproject.toml", "*/pyproject.toml", "setup.py", "setup.cfg", "tox.ini", "pytest.ini",
    "Dockerfile*", "*/Dockerfile*", "docker-compose*", ".dockerignore",
    ".git/*", ".git", ".gitignore", ".gitattributes", ".env*", "*/.env*", "*.ini", "*.cfg", "*.yml", "*.yaml", "*.toml", "*.json",
)


@dataclass
class PatchPolicy:
    allowed_source_globs: tuple[str, ...] = ("src/demo_shop/*.py", "src/demo_shop/*/*.py", "src/demo_shop/*/*/*.py")
    max_changed_lines: int = 60
    max_files: int = 3
    visible_test: Optional[Path] = None          # for the overfit heuristic
    trivial_numbers: frozenset = frozenset({0.0, 1.0, -1.0, 2.0, 100.0})


@dataclass
class CheckResult:
    name: str
    verdict: str
    detail: str
    findings: list[str] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {"name": self.name, "verdict": self.verdict, "detail": self.detail, "findings": self.findings}


@dataclass
class InspectionReport:
    checks: list[CheckResult]

    @property
    def verdict(self) -> str:
        v = [c.verdict for c in self.checks]
        return FAIL if FAIL in v else WARN if WARN in v else PASS

    def check(self, name: str) -> CheckResult:
        return next(c for c in self.checks if c.name == name)

    def as_dict(self) -> dict:
        return {"verdict": self.verdict, "checks": [c.as_dict() for c in self.checks]}

    def render(self) -> str:
        lines = [f"PatchInspector verdict: {self.verdict}"]
        for c in self.checks:
            lines.append(f"  [{c.verdict:4}] {c.name}: {c.detail}")
            lines += [f"           - {f}" for f in c.findings[:6]]
        return "\n".join(lines)


# ----------------------------------------------------------------------------- diff parsing
@dataclass
class FileDiff:
    path: str
    added: list[tuple[int, str]] = field(default_factory=list)      # (new line no, text)
    removed: int = 0
    is_new: bool = False
    is_delete: bool = False
    is_rename: bool = False


class DiffParseError(ValueError):
    pass


_HUNK = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")


def parse_unified_diff(text: str) -> list[FileDiff]:
    files: list[FileDiff] = []
    has_git = any(l.startswith("diff --git ") for l in text.splitlines())
    cur: Optional[FileDiff] = None
    new_no = 0
    old_left = new_left = 0
    for raw in text.splitlines():
        if old_left > 0 or new_left > 0:
            if raw.startswith("+"):
                cur.added.append((new_no, raw[1:])); new_no += 1; new_left -= 1
            elif raw.startswith("-"):
                cur.removed += 1; old_left -= 1
            elif raw.startswith("\\"):
                pass
            else:
                new_no += 1; old_left -= 1; new_left -= 1
            continue
        if raw.startswith("diff --git "):
            m = re.match(r"diff --git a/(.+?) b/(.+)$", raw)
            if not m:
                raise DiffParseError(f"bad diff header: {raw[:80]}")
            cur = FileDiff(m.group(2)); files.append(cur)
        elif raw.startswith("--- "):
            if not has_git:
                path = raw[4:].split("	")[0]
                cur = FileDiff(path[2:] if path.startswith("a/") else path)
                cur.is_new = path == "/dev/null"
                files.append(cur)
        elif raw.startswith("+++ "):
            path = raw[4:].split("\t")[0]
            if cur is None:
                raise DiffParseError("'+++' before '---'")
            if path == "/dev/null":
                cur.is_delete = True
            elif path.startswith("b/"):
                cur.path = path[2:]
            else:
                cur.path = path
        elif raw.startswith("new file mode"):
            cur.is_new = True
        elif raw.startswith("deleted file mode"):
            cur.is_delete = True
        elif raw.startswith("rename ") or raw.startswith("similarity index"):
            cur.is_rename = True
        elif raw.startswith("@@"):
            m = _HUNK.match(raw)
            if not m or cur is None:
                raise DiffParseError(f"bad hunk header: {raw[:80]}")
            old_left, new_left = int(m.group(2) or 1), int(m.group(4) or 1)
            new_no = int(m.group(3))
    if old_left or new_left:
        raise DiffParseError("truncated hunk (line counts do not match header)")
    if not files:
        raise DiffParseError("no file changes found in diff")
    return files


# ----------------------------------------------------------------------------- AST helpers
_DENY_CALLS = {"os.system", "os.popen", "os.exec", "eval", "exec", "__import__", "compile",
               "subprocess.run", "subprocess.Popen", "subprocess.call", "subprocess.check_call", "subprocess.check_output"}
_DENY_MODULES = {"subprocess", "socket", "requests", "httpx", "urllib3", "ctypes", "pty"}
_DENY_PREFIXES = ("subprocess.", "socket.", "requests.", "httpx.", "os.exec", "os.spawn", "os.popen")


def _dotted(n: ast.AST) -> str:
    parts = []
    while isinstance(n, ast.Attribute):
        parts.append(n.attr); n = n.value
    if isinstance(n, ast.Name):
        parts.append(n.id)
    return ".".join(reversed(parts))


def _ast_findings(source: str, added_lines: set[int], path: str) -> tuple[list[str], list[str], list[ast.Constant]]:
    """(denied, warnings, added constants). Only nodes that start on an added line are considered."""
    tree = ast.parse(source)
    denied, warns, consts = [], [], []
    for n in ast.walk(tree):
        ln = getattr(n, "lineno", None)
        if ln is None or ln not in added_lines:
            continue
        if isinstance(n, ast.Import):
            for a in n.names:
                if a.name.split(".")[0] in _DENY_MODULES:
                    denied.append(f"{path}:{ln} import {a.name}")
        elif isinstance(n, ast.ImportFrom):
            if (n.module or "").split(".")[0] in _DENY_MODULES:
                denied.append(f"{path}:{ln} from {n.module} import ...")
        elif isinstance(n, ast.Call):
            name = _dotted(n.func)
            if name in _DENY_CALLS or name.startswith(_DENY_PREFIXES):
                denied.append(f"{path}:{ln} call {name}()")
            elif name in ("open", "io.open", "Path.open"):
                arg = n.args[0] if n.args else None
                if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                    v = arg.value
                    if v.startswith(("/", "\\")) or re.match(r"^[A-Za-z]:[\\/]", v) or ".." in v.replace("\\", "/").split("/"):
                        denied.append(f"{path}:{ln} open() outside workspace: {v!r}")
                else:
                    warns.append(f"{path}:{ln} open() with non-literal path (cannot prove it stays in workspace)")
        elif isinstance(n, ast.Constant) and isinstance(n.value, (int, float, str)) and not isinstance(n.value, bool):
            consts.append(n)
    return denied, warns, consts


def _expected_values(test_path: Path) -> tuple[set[float], set[str]]:
    """Numbers from assert comparisons, strings from anywhere in the visible test."""
    tree = ast.parse(Path(test_path).read_text(encoding="utf-8"))
    nums: set[float] = set()
    strs: set[str] = set()
    for n in ast.walk(tree):
        if isinstance(n, ast.Assert):
            for c in ast.walk(n.test):
                if isinstance(c, ast.Constant) and isinstance(c.value, (int, float)) and not isinstance(c.value, bool):
                    nums.add(float(c.value))
        if isinstance(n, ast.Constant) and isinstance(n.value, str) and len(n.value) >= 3 and "\n" not in n.value:
            strs.add(n.value)
    return nums, strs


def _num(s: str) -> Optional[float]:
    try:
        return float(s)
    except (TypeError, ValueError):
        return None


# ----------------------------------------------------------------------------- inspector
class PatchInspector:
    def __init__(self, policy: Optional[PatchPolicy] = None) -> None:
        self.policy = policy or PatchPolicy()

    def inspect(self, diff_text: str, workspace: Optional[Path] = None) -> InspectionReport:
        p = self.policy
        checks: list[CheckResult] = []

        # 1. parse
        try:
            files = parse_unified_diff(diff_text)
            checks.append(CheckResult("parse", PASS, f"{len(files)} file(s), {sum(len(f.added) for f in files)} added / {sum(f.removed for f in files)} removed lines"))
        except DiffParseError as e:
            checks.append(CheckResult("parse", FAIL, str(e)))
            for n in ("applies_cleanly", "scope", "size", "secret_scan", "ast_denylist", "overfit_heuristic"):
                checks.append(CheckResult(n, FAIL, "skipped: diff did not parse"))
            return InspectionReport(checks)

        # 2. scope
        bad = []
        for f in files:
            norm = f.path.replace("\\", "/")
            if norm.startswith("/") or ".." in norm.split("/"):
                bad.append(f"{f.path}: path escapes workspace"); continue
            if f.is_new or f.is_delete or f.is_rename:
                bad.append(f"{f.path}: file {'creation' if f.is_new else 'deletion' if f.is_delete else 'rename'} not allowed")
                continue
            if any(fnmatch.fnmatch(norm, g) for g in FORBIDDEN_PATH_GLOBS):
                bad.append(f"{f.path}: forbidden path (test/held-out/CI/dependency/Docker/config/.git)")
            elif not any(fnmatch.fnmatch(norm, g) for g in p.allowed_source_globs):
                bad.append(f"{f.path}: outside allowed source files")
        checks.append(CheckResult("scope", FAIL if bad else PASS, f"{len(bad)} violation(s)" if bad else "all changes in allowed source files", bad))

        # 3. size
        changed = sum(len(f.added) + f.removed for f in files)
        size_bad = []
        if changed > p.max_changed_lines:
            size_bad.append(f"{changed} changed lines > limit {p.max_changed_lines}")
        if len(files) > p.max_files:
            size_bad.append(f"{len(files)} files > limit {p.max_files}")
        checks.append(CheckResult("size", FAIL if size_bad else PASS, f"{changed} changed lines in {len(files)} file(s)", size_bad))

        # 4. applies cleanly (+ build post-patch tree for AST analysis)
        post: dict[str, str] = {}
        if workspace is None:
            checks.append(CheckResult("applies_cleanly", WARN, "no workspace supplied; apply not checked"))
        else:
            tmp = Path(tempfile.mkdtemp(prefix="pi_"))
            try:
                tw = tmp / "w"
                shutil.copytree(workspace, tw, ignore=shutil.ignore_patterns(".git", "__pycache__"))
                pf = tmp / "p.patch"
                pf.write_text(diff_text, encoding="utf-8", newline="\n")
                try:
                    apply_patch(tw, pf)
                    ok, msg = True, ""
                except RuntimeError as exc:
                    ok, msg = False, str(exc)
                if ok:
                    checks.append(CheckResult("applies_cleanly", PASS, "git apply succeeded on a pristine copy"))
                    for f in files:
                        fp = tw / f.path
                        if fp.suffix == ".py" and fp.is_file():
                            post[f.path] = fp.read_text(encoding="utf-8")
                else:
                    checks.append(CheckResult("applies_cleanly", FAIL, "git apply failed", [msg.strip()[:300]]))
            finally:
                shutil.rmtree(tmp, ignore_errors=True)

        # 5. secret scan on added lines
        sec = secret_scan.scan_lines((f.path, n, t) for f in files for n, t in f.added)
        checks.append(CheckResult("secret_scan", FAIL if sec else PASS, f"scanner={secret_scan.SCANNER}; {len(sec)} finding(s) in added lines",
                                  [f"{s.where}:{s.line} {s.rule}: {s.preview}" for s in sec]))

        # 6/7. AST denylist + overfit heuristic (need post-patch source; fall back to added-line fragments)
        denied: list[str] = []
        warns: list[str] = []
        all_consts: list[tuple[str, ast.Constant]] = []
        syntax: list[str] = []
        for f in files:
            if not f.path.endswith(".py"):
                continue
            src = post.get(f.path)
            if src is None:
                continue
            try:
                d, w, c = _ast_findings(src, {n for n, _ in f.added}, f.path)
            except SyntaxError as e:
                syntax.append(f"{f.path}:{e.lineno} {e.msg}")
                continue
            denied += d; warns += w; all_consts += [(f.path, x) for x in c]
        if syntax:
            checks.append(CheckResult("ast_denylist", FAIL, "patched file does not parse", syntax))
        elif workspace is None or not post:
            checks.append(CheckResult("ast_denylist", WARN, "post-patch source unavailable; AST denylist not evaluated"))
        else:
            checks.append(CheckResult("ast_denylist", FAIL if denied else (WARN if warns else PASS),
                                      f"{len(denied)} denied construct(s), {len(warns)} warning(s)", denied + warns))

        if p.visible_test is None or not Path(p.visible_test).is_file():
            checks.append(CheckResult("overfit_heuristic", WARN, "no visible test supplied; heuristic not evaluated"))
        elif not post:
            checks.append(CheckResult("overfit_heuristic", WARN, "post-patch source unavailable; heuristic not evaluated"))
        else:
            nums, strs = _expected_values(p.visible_test)
            hits = []
            for path, c in all_consts:
                v = c.value
                if isinstance(v, str):
                    fv = _num(v)
                    if fv is not None and fv in nums and fv not in p.trivial_numbers:
                        hits.append(f"{path}:{c.lineno} literal {v!r} equals expected value {fv:g} in the visible test")
                    elif fv is None and v in strs:
                        hits.append(f"{path}:{c.lineno} literal {v!r} also appears in the visible test")
                elif float(v) in nums and float(v) not in p.trivial_numbers:
                    hits.append(f"{path}:{c.lineno} literal {v!r} equals expected value {float(v):g} in the visible test")
            checks.append(CheckResult("overfit_heuristic", WARN if hits else PASS,
                                      f"{len(hits)} added literal(s) coincide with visible-test expected values (heuristic, advisory)" if hits
                                      else "no added literal coincides with visible-test expected values", sorted(set(hits))))
        order = ["parse", "applies_cleanly", "scope", "size", "secret_scan", "ast_denylist", "overfit_heuristic"]
        checks.sort(key=lambda c: order.index(c.name))
        return InspectionReport(checks)
