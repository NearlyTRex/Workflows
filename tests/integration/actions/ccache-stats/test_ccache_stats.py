"""ccache_stats.py, with a fake ccache on PATH."""

import os
import subprocess
import sys

import pytest

from script_helpers import ROOT, load_script, written

SCRIPT = ROOT / "actions" / "ccache-stats" / "ccache_stats.py"
ccache_stats = load_script("actions/ccache-stats/ccache_stats.py")

# The fake ccache is a shell script
pytestmark = [pytest.mark.integration, pytest.mark.requires_binary("sh")]


def run(tmp_path, monkeypatch, capfd, print_stats, maxsize=None):
    fake = tmp_path / "bin" / "ccache"
    fake.parent.mkdir()
    fake.write_text(f"""#!/bin/sh
if [ "$1" = --print-stats ]; then printf '{print_stats}'; else echo "stats: $*"; fi
""")
    fake.chmod(0o755)
    monkeypatch.setenv("PATH", f"{fake.parent}{os.pathsep}{os.environ['PATH']}")
    if maxsize is None:
        monkeypatch.delenv("CCACHE_MAXSIZE", raising=False)
    else:
        monkeypatch.setenv("CCACHE_MAXSIZE", maxsize)
    monkeypatch.setenv("GITHUB_OUTPUT", str(tmp_path / "output"))
    assert ccache_stats.main() == 0
    return capfd.readouterr().out


@pytest.mark.parametrize("print_stats", ["cache_size_kibibyte\\t100\\ncleanups_performed\\t0\\n",
                                         "cache_size_kibibyte\\t100\\n"])
def test_prints_the_stats_without_a_warning(tmp_path, monkeypatch, capfd, print_stats):
    assert run(tmp_path, monkeypatch, capfd, print_stats) == "stats: --show-stats --verbose\n"


def test_warns_when_the_cache_filled_up(tmp_path, monkeypatch, capfd):
    out = run(tmp_path, monkeypatch, capfd, "direct_cache_hit\\t87\\ncleanups_performed\\t300\\n", "500M")
    assert out.startswith("stats: --show-stats --verbose\n")
    assert "::warning title=ccache is too small::" in out
    assert "cleaned up 300 times" in out and "Raise ccache-max-size (now 500M)" in out


def test_names_the_default_size_when_none_was_set(tmp_path, monkeypatch, capfd):
    assert "(now ccache's default)" in run(tmp_path, monkeypatch, capfd, "cleanups_performed\\t2\\n")


@pytest.mark.parametrize("hits,misses,changed", [
    (0, 0, "false"),
    (0, 1, "true"),
    (7000, 2, "false"),
    (990, 10, "true"),
    (991, 9, "false"),
])
def test_a_cache_that_gained_almost_nothing_is_unchanged(tmp_path, monkeypatch, capfd, hits, misses, changed):
    run(tmp_path, monkeypatch, capfd,
        f"cache_miss\\t{misses}\\ndirect_cache_hit\\t{hits // 2}\\npreprocessed_cache_hit\\t{hits - hits // 2}\\n")
    assert written(tmp_path / "output") == {"changed": changed}


def test_runs_as_a_script(tmp_path, monkeypatch):
    fake = tmp_path / "ccache"
    fake.write_text("#!/bin/sh\n")
    fake.chmod(0o755)
    result = subprocess.run([sys.executable, str(SCRIPT)], capture_output=True, text=True, check=False,
                            env={**os.environ, "GITHUB_OUTPUT": str(tmp_path / "output"), "PATH": f"{tmp_path}{os.pathsep}{os.environ['PATH']}"})
    assert result.returncode == 0, result.stderr
