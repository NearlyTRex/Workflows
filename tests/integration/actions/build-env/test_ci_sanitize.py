"""ci_sanitize.py with a real compiler, over programs whose own exit status hides what they did."""

import pytest

from script_helpers import load_script

sanitize = load_script("actions/build-env/ci_sanitize.py")

pytestmark = [pytest.mark.integration, pytest.mark.requires_binary("g++", "sh")]


@pytest.mark.parametrize("sanitizer, body, found", [
    ("address", "int* p = new int[2]; delete[] p; volatile int x = p[argc]; (void)x;", "heap-use-after-free"),
    ("undefined", "int most = 2147483647; volatile int x = most + argc; (void)x;", "signed integer overflow"),
    ("undefined", "volatile int x = argc + 1; (void)x;", None),
])
def test_what_a_test_swallows_still_fails(tmp_path, monkeypatch, capfd, sanitizer, body, found):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "a.cpp").write_text(f"int main(int argc, char**) {{ {body} return 0; }}\n")
    build = 'sh -c "mkdir {build} && g++ $CXXFLAGS $LDFLAGS a.cpp -o {build}/a"'

    status = sanitize.main(["--with", sanitizer, "--build", build, "--", "sh", "-c", "{build}/a 2>/dev/null || true"])

    out = capfd.readouterr().out
    assert status == (1 if found else 0)
    assert f"ci-sanitize: {sanitizer}: {'1 sanitizer reports' if found else 'nothing found'}" in out
    assert (found or "") in out
