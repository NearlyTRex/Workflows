"""How ci_mutation.py breaks a line, and which lines it leaves alone."""

import pytest

from script_helpers import load_script

ci_mutation = load_script("actions/build-env/ci_mutation.py")


def changed(path, source, numbers=None):
    return [mutant.new.strip() for mutant in ci_mutation.file_mutants(path, source, numbers)]


@pytest.mark.parametrize("line,expected", [
    ("a = b == c", ["a = b != c"]),
    ("a = b < c", ["a = b <= c"]),
    ("a = b >= c + 1", ["a = b > c + 1", "a = b >= c - 1"]),
    ("a = b and not c", ["a = b or not c", "a = b and c"]),
    ("a = b not in c", ["a = b in c"]),
    ("a = b is None", ["a = b is not None"]),
    ("a = b is not None", ["a = b is None"]),
    ("run(a, check=True, b=True)", ["run(a, check=True, b=False)", "pass"]),
    ("a.b(c)", ["pass"]),
    ("logger.info(c)", []),
    ("print(c)", []),
    ("a = 'b == c'  # d == e", []),
    ("a = f'b == {c == d}'", ["a = f'b == {c != d}'"]),
    ("a = b == c  # no-mutate: why", []),
    ("a = b", []),
])
def test_python_lines(line, expected):
    assert changed("a.py", line + "\n") == expected


def test_python_conditions_and_returns():
    source = "def f(a):\n    if a:\n        return a\n    elif a == 1:\n        return None\n    while a:\n        a(\n            1)\n"
    assert changed("a.py", source) == ["if not a:", "return None", "elif a != 1:", "while not a:"]


def test_code_after_a_string_over_several_lines_is_found_in_place():
    source = "a = '''b == c\nd == e\n'''; f = g == h  # i == j\nk = m == n\n"
    assert changed("a.py", source) == ["'''; f = g != h  # i == j", "k = m != n"]


def test_a_script_is_not_broken_where_it_starts():
    assert changed("a.py", "if __name__ == '__main__':\n    main()\n") == ["pass"]


def test_python_that_does_not_parse_is_left_alone():
    assert changed("a.py", "'''\n") == []
    assert changed("a.py", "a = (b == c\n\n") == []


def test_a_change_that_would_not_parse_is_dropped():
    assert changed("a.py", "a = [\n    b(1)\n]\n") == []


@pytest.mark.parametrize("path,line,expected", [
    ("a.cpp", "std::vector<int>&& a = b && c;", ["std::vector<int>&& a = b || c;"]),
    ("a.cpp", "if (a(b)) {", ["if (!(a(b))) {"]),
    ("a.cpp", "if (a != b) { // x == y", ["if (a == b) { // x == y"]),
    ("a.cpp", "return a;", ["return {};"]),
    ("a.js", "return a === b;", ["return a !== b;", "return undefined;"]),
    ("a.ts", "a.b(true);", ["a.b(false);", ";"]),
    ("a.js", "console.log(a);", []),
    ("a.js", "a(b)", []),
    ("a.h", 'const char* a = "b == c"; /* d == e */', []),
])
def test_lines_of_other_languages(path, line, expected):
    assert changed(path, line + "\n") == expected


def test_only_the_changed_lines_are_broken_each_once_before_any_twice():
    source = "a = b == c == d\ne = f == g\nh = i == j\n"
    assert changed("a.py", source, {1, 2}) == ["a = b != c == d", "e = f != g", "a = b == c != d"]


def test_files_take_turns():
    assert ci_mutation.interleaved([[1, 2, 3], [], [4]]) == [1, 4, 2, 3]
    assert ci_mutation.interleaved([]) == []


@pytest.mark.parametrize("path,sources,exclude,wanted", [
    ("src/a.py", ["."], None, True), ("src/a.py", ["src"], None, True), ("srcs/a.py", ["src"], None, False),
    ("src/a.py", ["src"], "a", False), ("src/a.md", ["."], None, False),
    ("tests/a.py", ["."], None, False), ("src/test_a.py", ["src"], None, False), ("src/a.test.js", ["src"], None, False),
    ("tests/a.py", ["tests/a.py"], None, True), ("src/contest_a.py", ["src"], None, True),
])
def test_which_files_are_broken(path, sources, exclude, wanted):
    assert ci_mutation.is_source(path, sources, exclude) is wanted


def test_an_unclosed_parenthesis_ends_with_the_line():
    assert ci_mutation.matching_parenthesis("(a", 1) == 2


def test_a_test_command_is_needed(capsys):
    with pytest.raises(SystemExit):
        ci_mutation.main(["--limit", "3"])
    assert "no test command after --" in capsys.readouterr().err
