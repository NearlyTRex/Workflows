import pytest

from script_helpers import load_script

guard = load_script("actions/gate-guard/gate_guard.py")


def change(path, old, new):
    return guard.Change(path, old, new)


def messages(findings):
    return [finding.message for finding in findings]


@pytest.fixture
def in_repo(tmp_path, monkeypatch):
    """An empty repository root holding src/, to look configured paths up in."""
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "turn.cpp").write_text("")
    monkeypatch.chdir(tmp_path)
    return tmp_path


@pytest.mark.parametrize("old,new,expected", [
    ({"standards": ["no-print"], "baseline": {"no-print": 3}}, {"standards": ["no-print"], "baseline": {"no-print": 4}},
     ["baseline no-print raised from 3 to 4"]),
    ({"standards": ["no-print"]}, {"standards": ["no-print"], "baseline": {"no-print": 1}},
     ["baseline no-print raised from 0 to 1"]),
    ({"architecture_sources": ["src"]}, {"architecture_sources": ["src"], "baseline": {"component-cycles": 2}},
     ["baseline component-cycles raised from 0 to 2"]),
    ({}, {"max_lines": 1000}, ["max_lines raised from 900 to 1000"]),
    ({"min_test_files": 20}, {"suites": []}, ["min_test_files lowered from 20 to 1"]),
    ({"doc_max_lines": 3}, {"doc_max_lines": 0}, ["doc_max_lines raised from 3 to inf"]),
    ({"doc_style": "comment"}, {"suites": ["unit"]}, ["doc_style turned off"]),
    ({}, {"ruff": False}, ["ruff turned off"]),
    ({"ruff_format": True}, {"suites": ["unit"]}, ["ruff_format turned off"]),
    ({"standards": ["no-print", "no-exit"]}, {"standards": ["no-exit"]}, ["standards no longer holds no-print"]),
    ({"library_targets": ["src", "gone"]}, {"library_targets": []}, ["library_targets no longer holds src"]),
    ({"require_tests_for": ["src/turn"]}, {"require_tests_for": []}, ["require_tests_for no longer holds src/turn"]),
    ({}, {"tests_not_required": ["src/a.py"]}, ["tests_not_required now also excuses src/a.py"]),
    ({"wrappers": {"open": "x"}}, {"wrappers": {}, "suites": []}, ["wrappers no longer covers open"]),
    ({"wrappers": {"open": "x"}}, {"wrappers": {"open": "x"}, "wrapper_modules": ["src/a.py"]},
     ["wrapper_modules now also excuses src/a.py"]),
    ({"max_lines": 5}, {}, ["[tool.testrex] removed, which turns every rule off"]),
])
def test_a_loosened_testrex_setting_is_found(in_repo, old, new, expected):
    assert guard.testrex_problems(old, new) == expected


@pytest.mark.parametrize("old,new", [
    ({"standards": ["no-print"], "baseline": {"no-print": 3}}, {"standards": ["no-print"], "baseline": {"no-print": 2}}),
    ({"suites": ["unit"]}, {"suites": ["unit"], "standards": ["no-print"], "baseline": {"no-print": 9}}),
    ({"suites": ["unit"]}, {"suites": ["unit"], "architecture_sources": ["src"], "baseline": {"god-modules": 9}}),
    ({"suites": ["unit"]}, {"suites": ["unit"], "wrappers": {"open": "x"}, "wrapper_modules": ["src/a.py"]}),
    ({"max_lines": 900}, {"max_lines": 500, "min_test_files": 3, "doc_max_lines": 3}),
    ({}, {"suites": ["unit"], "tests_not_required": []}),
])
def test_tightening_and_adopting_a_rule_are_fine(in_repo, old, new):
    assert guard.testrex_problems(old, new) == []


def test_a_layer_entry_dropped_or_a_dependency_newly_allowed_is_found(in_repo):
    old = {"layers": ["ui", "net | disk", "src"]}
    assert guard.layer_problems(old, {"layers": ["ui", "net", "disk", "src"]}) == ["layers now lets net depend on disk"]
    assert guard.layer_problems(old, {"layers": ["ui", "net | disk"]}) == ["layers no longer holds src"]
    assert guard.layer_problems(old, {"layers": ["ui", "net | disk", "new", "src"]}) == []


@pytest.mark.parametrize("old,new,expected", [
    ({"lint": {"select": ["E", "F"]}}, {"lint": {"select": ["F"]}}, ["ruff select no longer holds E"]),
    ({}, {"ignore": ["E501"]}, ["ruff ignore now also holds E501"]),
    ({}, {"lint": {"per-file-ignores": {"a.py": ["F401"]}}}, ["ruff per-file-ignores now also holds a.py: F401"]),
    ({"lint": {"select": ["E"]}}, {"lint": {"select": ["E", "B"]}}, []),
])
def test_a_ruff_rule_dropped_or_ignored_is_found(old, new, expected):
    assert guard.ruff_problems(old, new) == expected


def test_settings_are_read_from_each_file_that_holds_them():
    found = guard.settings_findings([
        change("pyproject.toml", "", '[tool.coverage.run]\nomit = ["a.py"]\n[tool.coverage.report]\nexclude_also = ["x"]\n'),
        change("sub/ruff.toml", "", 'extend-exclude = ["b"]\n'),
        change("other.toml", "", 'extend-exclude = ["b"]\n'),
        change("bad/pyproject.toml", "[tool.testrex]\n", "[tool.testrex\n")])
    assert [(finding.path, finding.message) for finding in found] == [
        ("pyproject.toml", "coverage omit now also holds a.py"), ("pyproject.toml", "coverage exclude_also now also holds x"),
        ("sub/ruff.toml", "ruff extend-exclude now also holds b")]


@pytest.mark.parametrize("path,old,new,expected", [
    ("gates.sh", "coverage_floor=32.1\n", "coverage_floor=30\n", ["coverage_floor lowered from 32.1 to 30"]),
    ("gates.sh", "x --cov-fail-under 100\n", "x\n", ["cov-fail-under removed; it was 100"]),
    ("ci.yml", 'coverage-fail-under: "95"\n', 'coverage-fail-under: "95"\nshell-coverage-fail-under: "10"\n', []),
    ("ci.yml", 'coverage-fail-under: "95"\n', 'coverage-fail-under: "99"\n', []),
    ("pyproject.toml", "fail_under = 90\n", "fail_under = 80\n", ["fail_under lowered from 90 to 80"]),
    ("notes.md", "floor: 9\n", "floor: 1\n", []),
    ("gates.sh", "floor=9\n", None, []),
])
def test_a_lowered_floor_is_found(path, old, new, expected):
    assert messages(guard.floor_findings([change(path, old, new)])) == expected


CI = """jobs:
  lint:
    uses: Some/Library/.github/workflows/lint.yml@aaa # v1
  tests:
    uses: Some/Library/.github/workflows/python-ci.yml@aaa # v1
    with:
      ruff: true
"""


def test_a_moved_pin_and_a_job_moved_between_workflows_are_fine():
    moved = CI.replace("aaa # v1", "bbb # v2")
    assert guard.workflow_findings([change(".github/workflows/ci.yml", CI, moved)]) == []
    first, second = moved.split("  tests:\n")
    assert guard.workflow_findings([change(".github/workflows/ci.yml", CI, first),
                                    change(".github/workflows/tests.yml", None, "jobs:\n  tests:\n" + second)]) == []


def test_a_workflow_that_checks_less_is_found():
    new = CI.replace("  lint:\n    uses: Some/Library/.github/workflows/lint.yml@aaa # v1\n", "").replace("ruff: true", "ruff: false")
    found = guard.workflow_findings([change(".github/workflows/ci.yml", CI, new + "      - run: pytest || true\n"),
                                     change("docs/ci.yml", CI, "")])
    assert [(finding.line, finding.message) for finding in found] == [
        (0, "no longer runs Some/Library/.github/workflows/lint.yml"),
        (5, "lets a check be skipped or fail: ruff: false"),
        (6, "lets a check be skipped or fail: - run: pytest || true")]


def test_a_changed_linter_config_and_a_longer_ignore_list_are_found():
    found = guard.config_findings([
        change(".clang-tidy", "Checks: a\n", "# why\nChecks: b\n"),
        change("Tests/pylintrc", "x\n", None),
        change(".yamllint", "a: 1\n", "# only a comment\na: 1\n"),
        change("eslint.config.mjs", None, "export default [];\n"),
        change(".trivyignore", None, "# accepted\nCVE-1\n")])
    assert [(finding.path, finding.line, finding.message) for finding in found] == [
        (".clang-tidy", 0, "linter config changed"), ("Tests/pylintrc", 0, "linter config deleted"),
        (".trivyignore", 2, "now also ignores: CVE-1")]


@pytest.mark.parametrize("path,line", [
    ("a.py", "x = 1  # noqa: E501"),
    ("a.py", "x = f()  # type: ignore[arg-type]"),
    ("a.py", "# pylint: disable=too-many-locals"),
    ("a.py", "x = 1  # pragma: no cover"),
    ("a.py", '@pytest.mark.skip(reason="later")'),
    ("a.cpp", "int X; // NOLINT(readability-*)"),
    ("a.cpp", "int x; // LCOV_EXCL_LINE"),
    ("a.test.cpp", "TEST(Greet, DISABLED_Works) {"),
    ("a.test.cpp", 'GTEST_SKIP() << "later";'),
    ("a.ts", "// @ts-ignore"),
    ("a.js", "/* eslint-disable no-console */"),
    ("a.test.js", 'it.skip("works", () => {});'),
    ("a.lua", "-- luacheck: ignore"),
    ("a.sh", "# shellcheck disable=SC2086"),
    ("ci.yml", "uses: a/b@c # zizmor: ignore[artipacked]"),
])
def test_a_new_suppression_is_found_with_its_line(path, line):
    code = "pass\n" if path.endswith(".py") else "\n"
    text = f"{code}{line}\n" + ("def test_a(): pass\n" if line.startswith("@") else "")
    finding, = guard.suppression_findings([change(path, code, text)])
    assert (finding.line, finding.message.split(":")[0]) == (2, "new suppression")


def test_a_suppression_that_moves_is_fine_and_one_more_is_not():
    silenced = "x = 1  # noqa: E501\n"
    moved = [change("a.py", silenced, ""), change("b.py", None, "y = 2  # noqa: E501\n")]
    assert guard.suppression_findings(moved) == []
    assert len(guard.suppression_findings([*moved, change("c.py", None, silenced)])) == 1


def test_a_python_string_silences_nothing_unless_the_file_does_not_parse():
    text = 'SAMPLE = "x  # noqa: E501"\n'
    assert guard.suppression_findings([change("a.py", None, text)]) == []
    assert len(guard.suppression_findings([change("a.py", None, text + "'''\n")])) == 1


def test_documentation_may_name_a_suppression():
    assert guard.suppression_findings([change("README.md", None, "Use // NOLINT(x) rarely\n")]) == []


TWO_TESTS = "def test_a():\n    pass\n\n\nasync def test_b():\n    pass\n"


def test_fewer_tests_are_found():
    found = guard.test_findings([change("tests/test_mod.py", TWO_TESTS, "def test_a():\n    pass\n"),
                                 change("tests/turn.test.cpp", "TEST(A, B) {}\nTEST_F(A, C) {}\n", None)])
    assert [(finding.path, finding.message) for finding in found] == [
        ("tests/test_mod.py", "1 fewer test(s)"), ("tests/turn.test.cpp", "2 fewer test(s)")]


@pytest.mark.parametrize("others", [
    [change("tests/test_other.py", None, TWO_TESTS)],
    [change("src/mod.py", "x = 1\n", None)],
])
def test_tests_that_move_or_go_with_their_source_are_fine(others):
    assert guard.test_findings([change("tests/test_mod.py", TWO_TESTS, None), *others]) == []


def test_a_split_test_directory_goes_with_its_source():
    assert guard.test_findings([change("tests/test_mod/test_area.py", TWO_TESTS, None),
                                change("src/mod.py", "x = 1\n", None)]) == []


def test_a_line_that_is_nowhere_is_line_0():
    assert guard.line_of("a\nb\n", "b") == 2
    assert guard.line_of("a\n", "c") == 0


@pytest.mark.parametrize("allowed,kind", [(False, "error"), (True, "warning")])
def test_findings_are_annotations_on_github(monkeypatch, capsys, allowed, kind):
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    guard.report([guard.Finding("a.py", 3, "bad"), guard.Finding("b.py", 0, "worse")], allowed, "gate-change")
    out = capsys.readouterr().out
    assert f"::{kind} file=a.py,line=3::bad\n::{kind} file=b.py::worse\n2 gate(s) loosened" in out
    assert ("'gate-change' label" in out) is not allowed
