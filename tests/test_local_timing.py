"""tools/measure_local_timing.py (Chapter 5, point 11; decision D27): every off-chain row of Table 5.8 from one script,
with the machine it ran on. The test runs the script with three trials of each operation and checks that the file holds
every row, as median, minimum and maximum, the request-path rows it measured before, and the environment. No timing is
asserted: the figures are what the script measures on the machine that runs it. The script stops with a sentence, and
writes nothing, when a row of Table 5.8 cannot be measured."""
import json
import os
import platform
import sqlite3
import subprocess
import sys
import types

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOL = os.path.join(ROOT, "tools", "measure_local_timing.py")
CHAIN_SETTINGS = ("PRIVATE_KEY", "RPC_URL", "CONTRACT_ADDRESS", "CONTRACT_V4_ADDRESS", "VERIFIER_ADDRESS",
                  "POSEIDON_ADDRESS", "GROTH16_VERIFIER_ADDRESS", "CONTRACT_V4_DEPLOY_BLOCK", "CHAIN_ID")
TABLE_ROWS = ["vc_verify_one_credential_s", "identity_verification_guardian_algorithm_5_1_s", "eip712_recover_s",
              "approval_signature_verification_s", "commitment_computation_2_of_2_s", "commitment_computation_2_of_3_s",
              "commitment_computation_3_of_5_s", "threshold_check_2_of_2_s", "threshold_check_2_of_3_s",
              "threshold_check_3_of_5_s", "local_record_of_issuance_s", "issuance_off_chain_2_of_2_s",
              "issuance_off_chain_2_of_3_s", "issuance_off_chain_3_of_5_s"]
REQUEST_ROWS = ["decision_rule_s", "decision_rule_with_credential_and_signature_checks_s",
                "identity_verification_algorithm_5_1_s", "eip712_recover_over_commitment_s", "request_path_without_chain_s"]
ENVIRONMENT = ["processor", "cores", "memory_gib", "operating_system", "python", "node", "git_commit", "date", "statement"]


def _git_checkout():
    """True when the source is a git checkout, so that the build can be named by its commit."""
    try:
        done = subprocess.run(["git", "rev-parse", "--verify", "HEAD"], cwd=ROOT, capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.SubprocessError):
        return False
    return done.returncode == 0 and len(done.stdout.strip()) == 40


def _tool():
    import importlib.util
    spec = importlib.util.spec_from_file_location("measure_local_timing", TOOL)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)                    # nothing is measured on import
    return module


def test_three_runs_give_every_row_of_table_5_8_with_the_environment(tmp_path):
    store, out = tmp_path / "store.db", tmp_path / "timing.json"
    env = {k: v for k, v in os.environ.items() if k not in CHAIN_SETTINGS}
    env["HALAH_DB_PATH"] = str(store)                  # an empty store: the script makes the consent it times
    done = subprocess.run([sys.executable, TOOL, "--runs", "3", "--out", str(out)], cwd=ROOT, env=env,
                          capture_output=True, text=True, timeout=600)
    assert done.returncode == 0, done.stderr
    r = json.loads(out.read_text())
    assert r["n_runs"] == 3

    # every off-chain row of Table 5.8, in the order of the table, as median, minimum and maximum over three trials,
    # with what it includes
    rows = {row["key"]: row for row in r["table_5_8"]}
    assert [row["key"] for row in r["table_5_8"]] == TABLE_ROWS
    for key in TABLE_ROWS:
        row = rows[key]
        assert row["n"] == 3 and row["row"] and row["includes"], key
        assert 0 < row["min_ms"] <= row["median_ms"] <= row["max_ms"], key
        assert len(r["timing"][key]) == 3
    assert [rows[f"issuance_off_chain_{c}_s"]["row"] for c in ("2_of_2", "2_of_3", "3_of_5")] == [
        "Issuance off chain, 2-of-2 (two approvals)", "Issuance off chain, 2-of-3 (two approvals)",
        "Issuance off chain, 3-of-5 (three approvals)"]
    assert r["issuance_guardians"]["3_of_5"] == ["did:parent:A", "did:parent:B", "did:parent:C", "did:parent:D", "did:parent:E"]

    # the rows it measured before are kept (the decision rule over N x 50 trials)
    for key in REQUEST_ROWS:
        assert r["timing_summary"][key]["n"] == (150 if key == "decision_rule_s" else 3), key
        assert r["includes"][key]
    assert r["consent_source"].startswith("made for the measurement")
    # the signature recovery names the consent it used as consent_source does; the request path re-verifies the
    # approvals at each request (VA, decision D11)
    assert rows["eip712_recover_s"]["includes"] == r["includes"]["eip712_recover_s"]
    assert "of a consent made for the measurement, as the store holds none (consent_source)" in rows["eip712_recover_s"]["includes"]
    assert "{consent}" not in json.dumps(r["includes"])
    assert "At each request VA verifies every recorded approval again over the current c" in r["includes"]["request_path_without_chain_s"]

    # one environment for the whole table, in the form of Section 7.5.2
    e = r["environment"]
    assert all(name in e for name in ENVIRONMENT)
    assert isinstance(e["cores"], int) and e["cores"] >= 1
    assert e["python"] == platform.python_version()
    assert " cores of " in e["statement"] and " GiB of memory, running " in e["statement"]
    assert f"Python {e['python']}" in e["statement"]

    # nothing of the measurement is written to the store of the application
    with sqlite3.connect(store) as db:
        assert db.execute("SELECT COUNT(*) FROM consents").fetchone()[0] == 0
        assert db.execute("SELECT COUNT(*) FROM audit").fetchone()[0] == 0

    # the build, named by its commit, with the tracked files changed from it if any
    if not _git_checkout():
        pytest.skip("the source is not a git checkout, so the build has no 40-character commit to name")
    assert e["git_commit"] and len(e["git_commit"]) == 40
    assert f"build {e['git_commit'][:7]}" in e["statement"]
    changed = e["git_tracked_files_changed"]
    assert (f"with {changed} tracked file" in e["statement"]) == bool(changed)


def test_environment_names_the_machine_and_the_build():
    e = _tool().environment()
    assert e["processor"] is None or isinstance(e["processor"], str)
    assert e["memory_gib"] is None or e["memory_gib"] > 0
    assert e["operating_system"] and e["python"] == platform.python_version()
    assert e["statement"].startswith(f"{e['cores']} cores of ")
    assert e["date"] in e["statement"]


def test_the_sentence_says_how_many_tracked_files_changed_from_the_commit():
    statement = _tool().statement
    env = {"cores": 4, "processor": "a processor", "memory_gib": 16.0, "operating_system": "Ubuntu 24.04",
           "node": "20.11.1", "python": "3.11.4", "git_commit": "0123456789abcdef0123456789abcdef01234567",
           "date": "2026-12-16"}
    assert statement(dict(env, git_tracked_files_changed=0)).endswith("; build 0123456, measured on 2026-12-16")
    assert statement(dict(env, git_tracked_files_changed=None)).endswith("; build 0123456, measured on 2026-12-16")
    assert statement(dict(env, git_tracked_files_changed=1)).endswith(
        "; build 0123456 with 1 tracked file changed, measured on 2026-12-16")
    assert statement(dict(env, git_tracked_files_changed=3)).endswith(
        "; build 0123456 with 3 tracked files changed, measured on 2026-12-16")


def test_a_consent_without_approval_signatures_stops_the_measurement(tmp_path, monkeypatch, capsys):
    # Fail closed (decision D27): the row eip712_recover_s of Table 5.8 is not left out without notice.
    tool = _tool()
    for name in tool.CHAIN_SETTINGS:                   # main takes them out of the process; restored after the test
        monkeypatch.delenv(name, raising=False)
    monkeypatch.chdir(ROOT)
    unsigned = types.SimpleNamespace(consent_id="0f050c29-without-approvals", signature_data={})
    monkeypatch.setattr(tool, "store_consent", lambda: (unsigned, tool.FROM_STORE))
    out = tmp_path / "timing.json"
    assert tool.main(["--runs", "1", "--out", str(out)]) == 1
    err = capsys.readouterr().err
    assert "The measurement stopped: consent 0f050c29 (the store) holds no approval signature" in err
    assert "eip712_recover_s of Table 5.8 cannot be measured; nothing is written." in err
    assert not out.exists()


def test_a_row_of_table_5_8_that_was_not_measured_stops_the_measurement():
    tool = _tool()
    figures = {"n": 3, "mean_ms": 1.0, "median_ms": 1.0, "min_ms": 1.0, "max_ms": 1.0, "stdev_ms": 0.0}
    summary = {key: dict(figures) for key, _, _ in tool.TABLE_5_8 + tool.OTHER_ROWS}
    rows = tool.table_rows(summary, tool.FROM_STORE)
    assert [row["key"] for row in rows] == TABLE_ROWS
    assert "of the consent of the store (consent_source) over its consent identifier" in rows[2]["includes"]
    del summary["eip712_recover_s"]
    with pytest.raises(tool.Refused, match="eip712_recover_s of Table 5.8 were not measured"):
        tool.table_rows(summary, tool.MADE_FOR_MEASUREMENT)
