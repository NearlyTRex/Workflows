"""What a repo's pull request workflows run, as commands to run in its checkout.

Read from the repo's own workflow files, so the gates run before a push are the ones that will
judge it, with the same inputs. What needs GitHub, such as CodeQL, is named and left to it.
"""

import re
import shlex
import shutil
import subprocess
import sys
import tomllib
import typing
from pathlib import Path

from library_modules import LIBRARY_ROOT, load_module

CALLED = re.compile(r"(?:NearlyTRex/Workflows|\$)/\.github/workflows/([\w-]+)\.ya?ml(?:@|$)")
MAIN_REFS = ("origin/HEAD", "origin/main", "origin/master", "main", "master")

# When each kind of gate runs, the quickest first, so that a mistake is told soon
QUICK, AUDIT, TESTS, OWN, SLOW = range(5)

# Workflows that say something about a run rather than check the code
SILENT = ("checks-passed",)


class Gate(typing.NamedTuple):
    """One check: its name, when it runs, its command, and where; or why it can't run here.

    programs is a folder of programs its command finds before any other."""

    name: str
    rank: int
    command: tuple = ()
    directory: str = "."
    env: tuple = ()
    missing: str = ""
    programs: str = ""


class Repo(typing.NamedTuple):
    """The checkout to plan for, and the programs to check it with."""

    root: Path
    tools: Path
    base: str
    which: typing.Callable = shutil.which


class Python(typing.NamedTuple):
    """What a repo's Python tests need installed: the version, the folder, its lock, and whether node too."""

    version: str
    directory: str
    lock: str
    node: bool


def fork_ref(root):
    """The main branch a checkout can be compared with, or "" without one."""
    for ref in MAIN_REFS:
        if subprocess.run(["git", "-C", str(root), "merge-base", ref, "HEAD"], capture_output=True, check=False).returncode == 0:
            return ref
    return ""


def tracked(root, *patterns):
    """Whether git tracks a file matching any of the patterns."""
    listed = subprocess.run(["git", "-C", str(root), "ls-files", "--", *patterns], capture_output=True, text=True, check=True)
    return bool(listed.stdout)


# Reading the workflows


def triggers(workflow):
    """What starts a workflow; YAML reads the key "on" as true, which JSON then makes text."""
    return workflow.get("on", workflow.get("true"))


def resolved(value, default):
    """An input as GitHub would pass it, or its default when only GitHub can work it out."""
    if value is None:
        return ""
    text = str(value).lower() if isinstance(value, bool) else str(value)
    return default if "${{" in text else text


def job_inputs(job, called):
    """{input: text} for a job that calls a reusable workflow: what it passes, over the defaults."""
    options = triggers(called)["workflow_call"].get("inputs") or {}
    defaults = {name: resolved(option.get("default"), "") for name, option in options.items()}
    return defaults | {name: resolved(value, defaults.get(name, "")) for name, value in (job.get("with") or {}).items()}


def called_jobs(workflows):
    """(library workflow's name or "", job's name, job) for each job a pull request starts."""
    found = []
    for workflow in workflows.values():
        if "pull_request" not in triggers(workflow):
            continue
        for key, job in workflow["jobs"].items():
            match = CALLED.match(job.get("uses", ""))
            found.append((match[1] if match else "", job.get("name", key), job))
    return found


# The gates of each reusable workflow


def script(path, *arguments):
    """The command that runs one of the library's scripts."""
    return (sys.executable, str(LIBRARY_ROOT / path), *map(str, arguments))


def program_gate(repo, name, program, *arguments):
    """A gate run by a program this machine may not have."""
    if repo.which(program) is None:
        return Gate(name, QUICK, missing=f"{program} is not installed")
    return Gate(name, QUICK, (program, *arguments))


def lint_gates(repo, inputs):
    """What lint.yml checks."""
    find = LIBRARY_ROOT / "actions/shellcheck/find_shell_scripts.py"
    shellcheck = (f"{shlex.quote(sys.executable)} {shlex.quote(str(find))} | "
                  f"xargs -0 -r {shlex.quote(str(repo.tools / 'shellcheck'))} --format gcc")
    gates = {
        "shellcheck": Gate("shellcheck", QUICK, ("bash", "-o", "pipefail", "-c", shellcheck)),
        "json": Gate("JSON", QUICK, script("actions/check-json/check_json.py")),
        "toml": Gate("TOML", QUICK, script("actions/check-toml/check_toml.py")),
        "yaml": Gate("YAML", QUICK, script("actions/yamllint/run_yamllint.py", repo.tools / "yamllint")),
        "actionlint": program_gate(repo, "Workflows", "actionlint"),
        "pinned-runners": Gate("Runner labels", QUICK, script("actions/check-runner-labels/check_runner_labels.py")),
        "inline-scripts": Gate("Inline scripts", QUICK, script("actions/check-inline-scripts/check_inline_scripts.py")),
    }
    if tracked(repo.root, "*.ps1", "*.psm1", "*.psd1"):
        gates["powershell"] = program_gate(repo, "PowerShell", "pwsh", str(LIBRARY_ROOT / "actions/psscriptanalyzer/analyze.ps1"))
    if (repo.root / ".clang-format").is_file() or (repo.root / "_clang-format").is_file():
        gates["clang-format"] = Gate("C and C++ formatting", QUICK, script(
            "actions/clang-format/check_format.py", repo.tools / "clang-format"))
    found = [gate for name, gate in gates.items() if inputs.get(name) == "true"]
    if inputs.get("markdown") == "true":
        found += [Gate("Markdown", QUICK, (str(repo.tools / "rumdl"), "check", ".")),
                  Gate("Markdown fences", QUICK, script("actions/check-markdown-fences/check_markdown_fences.py"))]
    return found


def security_gates(repo, inputs):
    """What security.yml checks."""
    found = []
    if inputs.get("tracked-files") == "true":
        found.append(Gate("Tracked files", QUICK, script(
            "actions/check-tracked-files/check_tracked_files.py", *inputs.get("tracked-files-patterns", "").split())))
    if inputs.get("zizmor") == "true":
        config = LIBRARY_ROOT / "actions/zizmor/zizmor.yml"
        found.append(Gate("Zizmor", AUDIT, (str(repo.tools / "zizmor"), "--offline", "--quiet", "--config", str(config), ".")))
    if inputs.get("gitleaks") == "true" and repo.base:
        found.append(program_gate(repo, "Gitleaks", "gitleaks", "detect", "--redact", "--no-banner", "--exit-code", "1",
                                  f"--log-opts={repo.base}..HEAD")._replace(rank=AUDIT))
    if inputs.get("pip-audit-files"):
        found.append(Gate("Pip Audit", AUDIT, script("actions/pip-audit/audit_locks.py", repo.tools / "pip-audit"),
                          env=(("FILES", inputs["pip-audit-files"]),)))
    return found


def guard_gates(repo, inputs):
    """What gate-guard.yml checks."""
    if not repo.base:
        return [Gate("Gate Guard", QUICK, missing="there is no main branch to compare with")]
    return [Gate("Gate Guard", QUICK, script("actions/gate-guard/gate_guard.py", "--base", repo.base),
                 env=(("LABEL", inputs["label"]),))]


def coverage_options(inputs):
    """The pytest options for the shell and JavaScript coverage a python-ci job asks for."""
    options = []
    for language in ("shell", "js"):
        plugin = load_module(f"actions/{language}-coverage/pytest_options.py")
        options += plugin.build_options({name: inputs.get(f"{language}-coverage-{name.lower().replace('_', '-')}", "")
                                         for name in ("SOURCE", "EXCLUDE", "FAIL_UNDER", "BRANCH")})
    return shlex.join(options)


def python_of(inputs):
    """What a python-ci job's tests need installed."""
    return Python(inputs["python-version"], inputs["working-directory"], inputs["lock-file"], bool(inputs.get("node-version")))


def python_gates(repo, inputs, python):
    """What python-ci.yml checks, with the project's Python at a path."""
    directory, programs, found = inputs["working-directory"], str(Path(python).parent), []
    if inputs.get("ruff") == "true":
        found.append(Gate("Ruff", QUICK, script("actions/ruff/run_ruff.py", repo.tools / "ruff"), directory,
                          (("SELECT", inputs["ruff-select"]),)))
    if inputs.get("commands"):
        found.append(Gate("Commands", QUICK, missing="they may change this machine; put any that check the code in [tool.workflows.gates]"))
    command, env = ("bash", "-euo", "pipefail", "-c", inputs["test-command"]), [("PYTEST_ADDOPTS", coverage_options(inputs))]
    if inputs.get("coverage") == "true":
        command = (str(python), str(LIBRARY_ROOT / "actions/coverage/run_coverage.py"))
        env += [("TEST_COMMAND", inputs["test-command"]), ("FAIL_UNDER", inputs["coverage-fail-under"])]
    found.append(Gate("Tests", TESTS, command, directory, tuple(env), programs=programs))
    if inputs.get("integration-command"):
        found.append(Gate("Integration", TESTS, missing="its tests may start services or change this machine; GitHub runs them"))
    if inputs.get("mutation-source") and repo.base:
        sources = [f"--source={source}" for source in inputs["mutation-source"].split()]
        found.append(Gate("Mutation", SLOW, (
            str(python), str(LIBRARY_ROOT / "actions/build-env/ci_mutation.py"), "--base", repo.base, *sources,
            "--exclude", inputs["mutation-exclude"], "--allowed", inputs["mutation-allowed"],
            "--minutes", inputs["mutation-minutes"], "--", "bash", "-euo", "pipefail", "-c", inputs["mutation-test-command"]), directory, programs=programs))
    return found


def own_gates(root):
    """The commands a repo names itself in [tool.workflows.gates], such as a C++ build's."""
    path = root / "pyproject.toml"
    table = tomllib.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
    named = table.get("tool", {}).get("workflows", {}).get("gates", {})
    return [Gate(name, OWN, ("bash", "-euo", "pipefail", "-c", command)) for name, command in named.items()]


def plan(repo, workflows, library, install):
    """(gates in the order to run them, the names of the jobs only GitHub can run), from {file: parsed
    workflow} for the repo and this library. install gives a Python that has what a job's tests need."""
    planners = {"lint": lint_gates, "security": security_gates, "gate-guard": guard_gates,
                "python-ci": lambda repo, inputs: python_gates(repo, inputs, install(python_of(inputs)))}
    jobs = called_jobs(workflows)
    elsewhere = [name for called, name, _ in jobs if called not in planners and called not in SILENT]
    gates = own_gates(repo.root)
    for called, _, job in jobs:
        if called in planners:
            gates += planners[called](repo, job_inputs(job, library[f"{called}.yml"]))
    return sorted(dict.fromkeys(gates), key=lambda gate: gate.rank), elsewhere
