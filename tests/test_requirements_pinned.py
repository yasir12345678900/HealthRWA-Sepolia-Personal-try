"""requirements.txt of the final build (Chapter 5, point 9; Chapter 7, point 9): every line pins one release with ==,
the release with which the whole test suite passed, so that the archived build installs the same packages wherever
pip install -r requirements.txt is run (the development container runs it at its creation)."""
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# a package name, an optional extra in brackets, ==, one release, and nothing after it
PINNED = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*(\[[A-Za-z0-9._,-]+\])?==[A-Za-z0-9][A-Za-z0-9.+!-]*$")


def test_every_line_of_requirements_pins_one_release_with_two_equal_signs():
    with open(os.path.join(ROOT, "requirements.txt"), encoding="utf-8") as f:
        lines = [line.strip() for line in f if line.strip()]
    assert lines, "requirements.txt holds no line"
    assert [line for line in lines if not PINNED.match(line)] == []
    names = [re.split(r"[\[=]", line)[0].lower() for line in lines]
    assert len(names) == len(set(names)), "a package is listed twice"
    # websockets: the live origin tests of tests/test_server_settings.py skip below release 15; py-evm: the in-memory
    # chain of the contract tests, which eth-tester[py-evm] asks for as a range of releases only
    assert {"websockets", "eth-tester", "py-evm"} <= set(names)
