import library_modules


def test_a_script_is_loaded_from_the_librarys_root():
    module = library_modules.load_module("actions/version/version.py")
    assert module.__name__ == "version"
    assert issubclass(module.VersionError, Exception)
