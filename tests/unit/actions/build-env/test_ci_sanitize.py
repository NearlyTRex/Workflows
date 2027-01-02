"""ci_sanitize.py, with a script that stands in for a build, its programs and their tests."""

import subprocess
import sys

import pytest

from script_helpers import load_script

sanitize = load_script("actions/build-env/ci_sanitize.py")

# build DIR SYMBOLS: writes a program that names the runtimes; test DIR REPORT STATUS: writes a report where the options say
FAKE = """\
import os, pathlib, re, sys
step, folder, text, status = sys.argv[1:]
folder = pathlib.Path(folder)
if step == "build":
    folder.mkdir()
    (folder / "program").write_bytes(b"\\x7fELF" + text.encode() + os.environ["CXXFLAGS"].encode())
elif text:
    log = re.search("log_path=(.*)", os.environ["ASAN_OPTIONS"])[1]
    pathlib.Path(f"{log}.1").write_text(text)
print(step, folder, flush=True)
sys.exit(int(status))
"""
OVERFLOW = "=====\n==7==ERROR: AddressSanitizer: heap-buffer-overflow\n#0 main a.cpp:1\n"


@pytest.fixture
def run(tmp_path, monkeypatch):
    """A function that runs main over the stand-in's build and test."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    (tmp_path / "fake.py").write_text(FAKE)
    monkeypatch.setattr(sanitize, "fixed_addresses", lambda: [])

    def run_main(*options, symbols="__asan_init ubsan __tsan_init", report="", build=0, test=0):
        return sanitize.main([*options, "--build", f"{sys.executable} fake.py build {{build}} '{symbols}' {build}",
                              "--", sys.executable, "fake.py", "test", "{build}", report, str(test)])
    return run_main


def test_each_kind_gets_a_build_of_its_own(run, tmp_path, capfd):
    assert run() == 0
    out = capfd.readouterr().out
    for name in ("address", "undefined", "thread"):
        assert f"ci-sanitize: {name}: nothing found\n" in out
        assert f"-fsanitize={name} -fno-sanitize-recover=all".encode() in (tmp_path / f"build-sanitize-{name}" / "program").read_bytes()
    assert "To fix" not in out


def test_a_report_fails_even_when_the_tests_pass(run, capfd, monkeypatch):
    assert run("--with", "address", report=OVERFLOW) == 1
    out = capfd.readouterr().out
    assert OVERFLOW in out and "ci-sanitize: address: 1 sanitizer reports\n\nTo fix: " in out
    assert "::error" not in out


@pytest.mark.parametrize("report, annotation", [
    (OVERFLOW, "==7==ERROR: AddressSanitizer: heap-buffer-overflow"),
    ("==\nWARNING: ThreadSanitizer: data race (pid=1)\n", "WARNING: ThreadSanitizer: data race (pid=1)"),
    ("a.cpp:1:2: runtime error: signed integer overflow\n", "a.cpp:1:2: runtime error: signed integer overflow"), ("?\n", "a sanitizer wrote a report"),
])
def test_github_gets_each_reports_headline(run, capfd, monkeypatch, report, annotation):
    monkeypatch.setenv("GITHUB_ACTIONS", "true")

    assert run("--with", "address", report=report, test=1) == 1
    out = capfd.readouterr().out
    assert f"::error::{annotation}\n" in out and "1 sanitizer reports, and the tests failed" in out


def test_a_long_report_is_cut(run, capfd):
    assert run("--with", "address", report="x" * 7000) == 1
    assert "x" * 6000 + "\n[cut]" in capfd.readouterr().out


def test_every_run_is_tried_though_one_fails(run, capfd):
    assert run("--with", "address", "--with", "thread", symbols="__tsan_init") == 1
    out = capfd.readouterr().out
    assert "address: nothing in build-sanitize-address was built with address: does the build use CFLAGS" in out
    assert "ci-sanitize: thread: nothing found" in out


@pytest.mark.parametrize("options, failing, problem, unreached", [
    (("--setup", f"{sys.executable} -c 'raise SystemExit(1)'"), {}, "the setup failed", "build build-"), ((), {"build": 3}, "the build failed", "test build-"), ((), {"test": 3}, "the tests failed", "::error"),
])
def test_a_step_that_fails_is_named_and_ends_the_run(run, capfd, options, failing, problem, unreached):
    assert run("--with", "address", *options, **failing) == 1
    out = capfd.readouterr().out
    assert f"ci-sanitize: address: {problem}\n" in out and unreached not in out


def test_the_builds_own_flags_and_options_are_kept(monkeypatch):
    monkeypatch.setenv("CXXFLAGS", "-O1")
    monkeypatch.setenv("TSAN_OPTIONS", "history_size=7")
    monkeypatch.delenv("UBSAN_OPTIONS", raising=False)
    monkeypatch.delenv("ASAN_OPTIONS", raising=False)
    env = sanitize.environment("thread", "/r")

    assert env["CXXFLAGS"] == "-O1 -fsanitize=thread -fno-sanitize-recover=all -fno-omit-frame-pointer -g"
    assert (env["TSAN_OPTIONS"], env["UBSAN_OPTIONS"], env["ASAN_OPTIONS"]) == (
        "history_size=7:log_path=/r/report", "print_stacktrace=1:log_path=/r/report", "log_path=/r/report")


@pytest.mark.parametrize("found, status, expected", [(None, 0, []), ("/bin/setarch", 1, []), ("/bin/setarch", 0, ["/bin/setarch", "-R"])])
def test_addresses_are_fixed_where_that_is_allowed(monkeypatch, found, status, expected):
    monkeypatch.setattr(sanitize.shutil, "which", lambda name: found)

    assert sanitize.fixed_addresses(lambda command, **_: subprocess.CompletedProcess(command, status)) == expected


def test_only_programs_and_libraries_count_as_built(tmp_path):
    (tmp_path / "log.txt").write_text("__asan_init")
    (tmp_path / "a.o").write_bytes(b"\x7fELF __asan_init")
    (tmp_path / "link").symlink_to(tmp_path / "a.o")
    assert sanitize.missing_runtimes(tmp_path, "address,leak") == ["address", "leak"]

    (tmp_path / "lib.so").write_bytes(b"\x7fELF __asan_init")
    assert sanitize.missing_runtimes(tmp_path, "address,leak") == ["leak"]


@pytest.mark.parametrize("arguments, problem", [
    (["--build", "make {build}"], "no test command after --"), (["--build", "make", "--", "t", "{build}"], "must name {build}"), (["--build", "make {build}", "--", "t"], "must name {build}"),
    (["--with", "adress", "--build", "{build}", "--", "{build}"], "--with takes address, undefined, thread, leak, memory, not adress"),
    (["--with", "address,undefined", "--build", "{build}", "--", "{build}"], "undefined needs a --with of its own"),
    (["--with", "undefined,address", "--build", "{build}", "--", "{build}"], "undefined needs a --with of its own"),
])
def test_a_command_that_would_check_nothing_is_refused(capsys, arguments, problem):
    with pytest.raises(SystemExit, match="2"):
        sanitize.main(arguments)
    assert problem in capsys.readouterr().err
