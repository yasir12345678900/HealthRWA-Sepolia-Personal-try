"""tools/measure_local_timing.py (Chapter 5, point 11; decision D27): every off-chain row of Table 5.8 from one script,
with the machine it ran on. The test runs the script with three trials of each operation and checks that the file holds
every row, as median, minimum and maximum, the request-path rows it measured before, and the environment. No timing is
asserted: the figures are what the script measures on the machine that runs it."""
import json
import os
import platform
import sqlite3
import subprocess
import sys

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

    # one environment for the whole table, in the form of Section 7.5.2
    e = r["environment"]
    assert all(name in e for name in ENVIRONMENT)
    assert isinstance(e["cores"], int) and e["cores"] >= 1
    assert e["python"] == platform.python_version()
    assert e["git_commit"] and len(e["git_commit"]) == 40
    assert " cores of " in e["statement"] and " GiB of memory, running " in e["statement"]
    assert f"Python {e['python']}" in e["statement"] and e["git_commit"][:7] in e["statement"]

    # nothing of the measurement is written to the store of the application
    with sqlite3.connect(store) as db:
        assert db.execute("SELECT COUNT(*) FROM consents").fetchone()[0] == 0
        assert db.execute("SELECT COUNT(*) FROM audit").fetchone()[0] == 0


def test_environment_names_the_machine_and_the_build():
    e = _tool().environment()
    assert e["processor"] is None or isinstance(e["processor"], str)
    assert e["memory_gib"] is None or e["memory_gib"] > 0
    assert e["operating_system"] and e["python"] == platform.python_version()
    assert e["statement"].startswith(f"{e['cores']} cores of ")
    assert e["date"] in e["statement"]
