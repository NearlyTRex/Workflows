"""ci_apk.py, with the Android SDK's and NDK's tools stood in for by a recorder."""

import subprocess
import zipfile
from pathlib import Path

import pytest

from script_helpers import load_script

ci_apk = load_script("actions/build-env/ci_apk.py")

MANIFEST = """<manifest xmlns:android="http://schemas.android.com/apk/res/android" package="some.app">
  <application android:hasCode="false">
    <activity android:name="android.app.NativeActivity">
      <meta-data android:name="android.app.lib_name" android:value="app" />
    </activity>
    <activity android:name="some.other.Activity" />
  </application>
</manifest>
"""


def elf(needed=("libc.so",), machine="AArch64", align="0x4000", bits=64):
    """What llvm-readelf prints of a library."""
    return "\n".join([f"  Class:    ELF{bits}", f"  Machine:                           {machine}",
                      "  PHDR           0x000040 0x0000000000000040 0x000230 0x000230 R   0x8",
                      f"  LOAD           0x000000 0x0000000000000000 0x018a3c 0x018a3c R   {align}",
                      "  LOAD           0x018a40 0x000000000001ca40 0x051a50 0x051a50 R E 0x4000",
                      *(f"  0x0000000000000001 (NEEDED)       Shared library: [{name}]" for name in needed)])


class Tools:
    """Stands in for subprocess.run: records each command and answers as the real tools would."""

    def __init__(self, libraries=None, minimum="minSdkVersion:'24'", fail=()):
        self.commands, self.envs = [], []
        self.libraries = {"libapp.so": elf(), **(libraries or {})}
        self.minimum, self.fail = minimum, fail

    def __call__(self, command, env, **options):
        assert options == {"capture_output": True, "text": True, "check": False}
        name = Path(command[0]).name
        self.commands.append([name, *command[1:]])
        self.envs.append(env)
        if name in self.fail:
            return subprocess.CompletedProcess(command, 1, "it ", "broke")
        stdout = ""
        if name == "llvm-readelf":
            stdout = self.libraries[Path(command[-1]).name]
        elif command[1:3] == ["dump", "badging"]:
            stdout = f"package: name='some.app'\n{self.minimum}\ntargetSdkVersion:'36'\n"
        elif command[1] == "link":
            with zipfile.ZipFile(command[3], "w") as apk:
                apk.writestr("AndroidManifest.xml", "binary")
        elif name == "zipalign":
            Path(command[-1]).write_bytes(Path(command[-2]).read_bytes())
        return subprocess.CompletedProcess(command, 0, stdout, "")

    def named(self, *start):
        """The commands that begin with start, without it."""
        return [command[len(start):] for command in self.commands if command[:len(start)] == list(start)]


@pytest.fixture(name="app")
def fixture_app(tmp_path):
    """An SDK and NDK as the runner has them, and a library and manifest to package."""
    for directory in ("build-tools/34.0.0", "build-tools/36.1.0", "platforms/android-35", "platforms/android-36",
                      "platforms/android-9", "platforms/android-37.0-beta3"):
        (tmp_path / "sdk" / directory).mkdir(parents=True)
    libraries = tmp_path / "ndk/toolchains/llvm/prebuilt/linux-x86_64/sysroot/usr/lib/aarch64-linux-android"
    (libraries / "24").mkdir(parents=True)
    for name in ("24/libc.so", "24/libandroid.so", "24/libc++.so", "libc++_shared.so"):
        (libraries / name).write_bytes(b"stub")
    (tmp_path / "libapp.so").write_bytes(b"app")
    (tmp_path / "AndroidManifest.xml").write_text(MANIFEST, encoding="utf-8")
    return tmp_path


def run(app, *extra, tools=None, env=None):
    """main() over the app; its status, the tools' stand-in and the package's path."""
    tools, out = tools or Tools(), app / "out" / "release" / "app.apk"
    env = {"ANDROID_ABI": "arm64-v8a", "ANDROID_PLATFORM": "android-24", "ANDROID_HOME": str(app / "sdk"),
           "ANDROID_NDK_HOME": str(app / "ndk"), **(env or {})}
    argv = ["--manifest", str(app / "AndroidManifest.xml"), "--lib", str(app / "libapp.so"), "--out", str(out)]
    return ci_apk.main([*argv, *extra], tools, env), tools, out


def test_packages_the_library_stored_for_its_abi(app, capsys):
    status, tools, out = run(app)
    assert status == 0
    with zipfile.ZipFile(out) as apk:
        packaged = apk.getinfo("lib/arm64-v8a/libapp.so")
        assert packaged.compress_type == zipfile.ZIP_STORED
    assert capsys.readouterr().out == f"Package: {out} (arm64-v8a, API 24): libapp.so\n"
    (align,) = tools.named("zipalign")
    assert align[:4] == ["-f", "-P", "16", "4"]
    assert tools.named("apksigner", "verify") == [[str(out)]]


def test_targets_the_newest_released_platform(app):
    _, tools, _ = run(app)
    (link,) = tools.named("aapt2", "link")
    assert link[link.index("-I") + 1] == str(app / "sdk/platforms/android-36/android.jar")
    assert link[link.index("--min-sdk-version"):] == ["--min-sdk-version", "24", "--target-sdk-version", "36"]


def test_passes_the_target_version_assets_and_resources_on(app):
    _, tools, _ = run(app, "--target-api", "35", "--version-name", "1.2", "--version-code", "7",
                      "--assets", "assets", "--res", "res")
    (link,) = tools.named("aapt2", "link")
    (compiled,) = tools.named("aapt2", "compile")
    assert compiled[:3] == ["--dir", "res", "-o"]
    assert link[link.index("--target-sdk-version"):] == [
        "--target-sdk-version", "35", "-A", "assets", "--version-name", "1.2", "--version-code", "7", compiled[3]]


def test_adds_the_shared_cpp_library_when_it_is_needed(app, capsys):
    status, _, out = run(app, tools=Tools({"libapp.so": elf(["libc.so", "libc++_shared.so"])}))
    assert status == 0
    with zipfile.ZipFile(out) as apk:
        assert apk.read("lib/arm64-v8a/libc++_shared.so") == b"stub"
    assert "libapp.so, libc++_shared.so" in capsys.readouterr().out


def test_two_libraries_needing_the_shared_cpp_library_get_one(app):
    (app / "libhelper.so").write_bytes(b"helper")
    needing = elf(["libc++_shared.so"])
    status, _, out = run(app, "--lib", str(app / "libhelper.so"),
                         tools=Tools({"libapp.so": needing, "libhelper.so": needing}))
    assert status == 0
    with zipfile.ZipFile(out) as apk:
        assert apk.namelist().count("lib/arm64-v8a/libc++_shared.so") == 1


def test_libraries_packaged_together_provide_for_each_other(app):
    (app / "libhelper.so").write_bytes(b"helper")
    tools = Tools({"libapp.so": elf(["libhelper.so"]), "libhelper.so": elf(["libandroid.so"])})
    assert run(app, "--lib", str(app / "libhelper.so"), tools=tools)[0] == 0


@pytest.mark.parametrize("library, message", [
    (elf(machine="ARM"), "is built for ARM, not arm64-v8a"),
    (elf(align="0x1000"), "is aligned for 4 KB pages, not 16 KB: link it with -Wl,-z,max-page-size=16384"),
    (elf(["libvulkan.so", "libc.so"]), "needs libvulkan.so, which is neither packaged nor in Android 24"),
])
def test_a_library_android_would_not_load_fails(app, capsys, library, message):
    status, tools, out = run(app, tools=Tools({"libapp.so": library}))
    assert status == 1 and not out.exists() and tools.named("aapt2") == []
    assert capsys.readouterr().out == f"::error::ci-apk: {app}/libapp.so {message}\n"


def test_a_32_bit_library_may_have_4_kb_pages(app):
    libraries = app / "ndk/toolchains/llvm/prebuilt/linux-x86_64/sysroot/usr/lib"
    (libraries / "aarch64-linux-android").rename(libraries / "arm-linux-androideabi")
    tools = Tools({"libapp.so": elf(machine="ARM", align="0x1000", bits=32)})
    assert run(app, tools=tools, env={"ANDROID_ABI": "armeabi-v7a"})[0] == 0


@pytest.mark.parametrize("old, new, message", [
    (' android:hasCode="false"', "", 'needs android:hasCode="false"'),
    ("application", "app", 'needs android:hasCode="false"'),
    ('value="app"', 'value="game"', "NativeActivity loads libgame.so, which no --lib packages"),
    ("lib_name", "other", "NativeActivity loads libmain.so"),
    ("</manifest>", "", "is not XML"),
])
def test_a_manifest_that_could_not_start_the_app_fails(app, capsys, old, new, message):
    (app / "AndroidManifest.xml").write_text(MANIFEST.replace(old, new), encoding="utf-8")
    assert run(app)[0] == 1
    assert message in capsys.readouterr().out


def test_a_manifest_for_older_systems_than_the_library_fails(app, capsys):
    assert run(app, tools=Tools(minimum="sdkVersion:'21'"))[0] == 1
    assert "minSdkVersion is 21, but the libraries need 24" in capsys.readouterr().out


def test_signs_with_a_throwaway_key(app):
    _, tools, _ = run(app)
    (made,), (signed,) = tools.named("keytool"), tools.named("apksigner", "sign")
    store = made[made.index("-keystore") + 1]
    assert signed[:4] == ["--ks", store, "--ks-pass", "env:APK_KEYSTORE_PASSWORD"]
    passwords = [env["APK_KEYSTORE_PASSWORD"] for env in tools.envs if env]
    assert len(passwords) == 2 and len(set(passwords)) == 1
    assert passwords[0] not in str(tools.commands)


def test_signs_with_the_keystore_given(app):
    status, tools, _ = run(app, "--keystore", "release.jks", env={"APK_KEYSTORE_PASSWORD": "secret"})
    assert status == 0 and tools.named("keytool") == []
    assert tools.named("apksigner", "sign")[0][:2] == ["--ks", "release.jks"]


def test_a_keystore_without_its_password_fails(app, capsys):
    assert run(app, "--keystore", "release.jks")[0] == 1
    assert "needs its password in APK_KEYSTORE_PASSWORD" in capsys.readouterr().out


def test_a_failing_tool_is_named_on_one_line(app, capsys):
    assert run(app, tools=Tools(fail=("zipalign",)))[0] == 1
    assert capsys.readouterr().out == "::error::ci-apk: zipalign failed (1):%0Ait broke\n"


def test_output_without_what_is_looked_for_says_so():
    assert ci_apk.reported(r"^b:(.*)", "a\nb: 1 \n", "b") == "1"
    with pytest.raises(ci_apk.ToolError, match="no machine in:\nnonsense"):
        ci_apk.reported(r"Machine:(.*)", "nonsense", "machine")


def test_a_missing_tool_is_named(app, capsys):
    def missing(command, **_):
        raise FileNotFoundError(command[0])
    assert run(app, tools=missing)[0] == 1
    assert "llvm-readelf isn't installed" in capsys.readouterr().out


def test_a_missing_platform_is_named(app, capsys):
    assert run(app, "--target-api", "33")[0] == 1
    assert "no Android platform 33 is installed" in capsys.readouterr().out


def test_without_the_android_inputs_it_says_which_to_set(app, capsys, monkeypatch):
    monkeypatch.delenv("ANDROID_ABI", raising=False)
    monkeypatch.setattr("sys.argv", ["ci-apk", "--manifest", "m", "--lib", "l", "--out", str(app / "x.apk")])
    assert ci_apk.main() == 1
    assert capsys.readouterr().out == "::error::ci-apk: ANDROID_ABI isn't set; cpp-build's android-abi sets it\n"
