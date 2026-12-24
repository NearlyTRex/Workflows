"""Shared by both suites: the helpers at the top of tests/ are imported by name, as the files in scripts/ import each other."""

import os
import sys

TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
for directory in (os.path.join(os.path.dirname(TESTS_DIR), "scripts"), TESTS_DIR):
    if directory not in sys.path:
        sys.path.insert(0, directory)
