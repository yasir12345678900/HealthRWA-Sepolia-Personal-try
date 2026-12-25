"""tools/measure_local_timing.py (Chapter 5, point 11; decision D27): every off-chain row of Table 5.10 from one script,
with the machine it ran on. The test runs the script with three trials of each operation and checks that the file holds
every row, as median, minimum and maximum, the request-path rows it measured before, and the environment. No timing is
asserted: the figures are what the script measures on the machine that runs it. The script stops with a sentence, and
writes nothing, when a row of Table 5.10 cannot be measured. The signature recovery row times the check that
threshold_check makes of one approval over c, never the approval over the consent identifier, and every row that names
its consent names it in the same words. The row of the request path with the decision-rule proof verified locally
(decisions D22 and D27) needs the build of the decision circuit in zk/build: without it the script stops with its
sentence, and the tests that run the script skip with that reason."""
import datetime
import hashlib
import json
import os
import platform
import sqlite3
import subprocess
import sys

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
                "identity_verification_algorithm_5_1_s", "eip712_recover_over_commitment_s", "request_path_without_chain_s",
                "request_path_with_decision_proof_s"]
# the row of the request path with the decision-rule proof needs the build of the decision circuit (decisions D22, D27)
NO_BUILD = "zk/build holds no build of the decision circuit, or node is not found: run bash zk/build_decision.sh"
# the rows of the consent of the store, which name it as consent_source does (decision D27)
STORE_CONSENT_ROWS = ["decision_rule_s", "decision_rule_with_credential_and_signature_checks_s",
                      "identity_verification_algorithm_5_1_s"]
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


def _decision_build():
    from services import zk_decision_service
    return zk_decision_service.decision_available()


def _measured(tmp_path, runs):
    """The script run as a command with `runs` trials of each operation, on an empty store and without a chain."""
    store, out = tmp_path / "store.db", tmp_path / "timing.json"
    env = {k: v for k, v in os.environ.items() if k not in CHAIN_SETTINGS}
    env["HALAH_DB_PATH"] = str(store)                  # an empty store: the script makes the consent it times
    done = subprocess.run([sys.executable, TOOL, "--runs", str(runs), "--out", str(out)], cwd=ROOT, env=env,
                          capture_output=True, text=True, timeout=600)
    return done, store, out


def test_the_request_path_with_the_decision_rule_proof_is_timed_with_one_run(tmp_path):
    """Decisions D22 and D27 (Section 7.6.2): the request path in the mode without a chain, with the decision-rule proof
    made on the keys of zk/build and verified locally, no transaction sent, and what the row includes. Without the build
    of the decision circuit the script stops with its sentence before anything is timed, and writes nothing."""
    tool = _tool()
    done, store, out = _measured(tmp_path, 1)
    if not _decision_build():
        assert done.returncode == 1 and done.stderr.strip() == f"The measurement stopped: {tool.NO_DECISION_BUILD}."
        assert not out.exists()
        pytest.skip(NO_BUILD)
    assert done.returncode == 0, done.stderr
    r = json.loads(out.read_text())
    row = r["timing_summary"]["request_path_with_decision_proof_s"]
    assert row["n"] == 1 and len(r["timing"]["request_path_with_decision_proof_s"]) == 1 and row["min_ms"] > 0
    includes = r["includes"]["request_path_with_decision_proof_s"]
    for words in ("submit_request of one signed request on the consent of the measurement",
                  "zk_decision_service.prove_decision", "on the keys of zk/build", "zk_decision_service.verify_decision_proof",
                  "No chain is read and no transaction is sent", "the first request is made before the timing; N trials"):
        assert words in includes, words
    assert "not the decision-rule proof" in r["includes"]["request_path_without_chain_s"]       # the row without it is kept
    with sqlite3.connect(store) as db:                 # nothing of the measurement is written to the store of the application
        assert db.execute("SELECT COUNT(*) FROM consents").fetchone()[0] == 0
        assert db.execute("SELECT COUNT(*) FROM audit").fetchone()[0] == 0


def test_the_decision_rule_proof_replaces_the_two_steps_of_the_request_path_for_its_row_only(monkeypatch):
    """The application has no request path without a chain with the decision-rule proof: the row replaces, for its
    duration only, the step that builds the statement (over the roots of two trees held in memory) and the step that
    makes the proof (prove_decision, verified with verify_decision_proof by the release); both are put back. Without the
    build of the decision circuit the measurement stops before anything is timed."""
    tool = _tool()
    from services import request_service, zk_decision_service
    statement, proof = request_service._request_statement, request_service._decision_proof
    consent = _consent_over_c(tool)
    with tool.decision_proof_on_trees(consent):
        assert request_service._request_statement is not statement and request_service._decision_proof is not proof
        now = {"unix": int(datetime.datetime.now().timestamp())}
        built = request_service._request_statement(consent, consent.requester_did, consent.purpose, "AU", ["Observation"], now)
        assert built["public"]["consentRoot"] != "0" and built["public"]["revocationRoot"] != "0"
        assert all(built["predicates"].values())        # the statement of the measurement holds every predicate of Algorithm 7.1
    assert request_service._request_statement is statement and request_service._decision_proof is proof
    with pytest.raises(RuntimeError):
        with tool.decision_proof_on_trees(consent):
            raise RuntimeError("a step of the measurement failed")
    assert request_service._request_statement is statement and request_service._decision_proof is proof
    monkeypatch.setattr(zk_decision_service, "decision_available", lambda depth=16: False)
    with pytest.raises(tool.Refused) as stopped:
        tool.check_decision_build()
    assert str(stopped.value) == tool.NO_DECISION_BUILD
    with pytest.raises(tool.Refused):
        tool.measure(1)                                 # before anything is timed


def test_three_runs_give_every_row_of_table_5_8_with_the_environment(tmp_path):
    if not _decision_build():                          # the script stops without it (test of the decision-rule proof row)
        pytest.skip(NO_BUILD)
    done, store, out = _measured(tmp_path, 3)
    assert done.returncode == 0, done.stderr
    r = json.loads(out.read_text())
    assert r["n_runs"] == 3

    # every off-chain row of Table 5.10, in the order of the table, as median, minimum and maximum over three trials,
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

    # the proving key of the row of the request path with the decision-rule proof, which zk/build holds (decision D27)
    with open(os.path.join(ROOT, "zk", "build", "halah_decision.zkey"), "rb") as f:
        assert r["decision_zkey_sha256"] == hashlib.sha256(f.read()).hexdigest()

    # the rows it measured before are kept (the decision rule over N x 50 trials)
    for key in REQUEST_ROWS:
        assert r["timing_summary"][key]["n"] == (150 if key == "decision_rule_s" else 3), key
        assert r["includes"][key]
    assert r["consent_source"] == "made for the measurement (the store holds no consent)"
    # the signature recovery is timed on an approval over c, on the consent made for the measurement that the request
    # path uses, as the store holds none, and says so; the rows of the store consent name theirs in the same words
    assert r["signature_consent_source"] == "made for the measurement and approved over c (the store holds no consent)"
    assert r["signature_consent_id"] != r["consent_id"]
    assert rows["eip712_recover_s"]["row"] == "EIP-712 signature recovery, one guardian approval over c"
    assert rows["eip712_recover_s"]["includes"] == r["includes"]["eip712_recover_s"]
    assert ("on the consent made for the measurement that the request path rows use, committed and approved over c, as "
            "the store holds no consent (signature_consent_source)") in rows["eip712_recover_s"]["includes"]
    assert "the check that threshold_check (Algorithm 5.2) makes" in rows["eip712_recover_s"]["includes"]
    for key in STORE_CONSENT_ROWS:
        assert ("a consent made for the measurement, as the store holds none, with its approvals over its consent "
                "identifier (consent_source)") in r["includes"][key], key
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


def _consent_over_c(tool, approvals=2):
    """A consent as the Patient screen leaves it, committed, with its first `approvals` guardians' approvals over c."""
    import datetime
    now = datetime.datetime.now()
    consent = tool.measurement_consent(tool.ward_of_every_guardian(), tool.GUARDIANS[:2], 2, now)
    return tool.approved(consent, approvals) if approvals else consent


def _consent_over_its_identifier(tool, monkeypatch):
    """A consent approved over its consent identifier, the form of a record made before the commitment, as the script
    makes it for an empty store."""
    from database import consent_db
    with monkeypatch.context() as m:
        m.setattr(consent_db, "CONSENTS", {})
        consent, source = tool.store_consent()
    assert source == tool.MADE_FOR_MEASUREMENT and not consent.commitment
    assert all("version" not in entry for entry in consent.signature_data.values())
    return consent


def test_the_signature_row_times_the_check_that_threshold_check_makes_of_an_approval_over_c(monkeypatch):
    # The row eip712_recover_s times the check the request path runs today (decisions D10, D11 and D27): the verifier
    # that threshold_check builds with identity_service.approval_verifier over the c of the count, called with the
    # signer, the consent identifier and the signature as threshold_check calls it, never verify_signature over the
    # consent identifier.
    tool = _tool()
    from services import access_service, identity_service
    consent = _consent_over_c(tool)
    real_verifier, real_v2 = identity_service.approval_verifier, identity_service.verify_signature_v2
    built, calls, v2_calls, older_form = [], [], [], []

    def approval_verifier(consent, commitment=None, chain_id=None, allow_demo_key=None):
        verify = real_verifier(consent, commitment=commitment, chain_id=chain_id, allow_demo_key=allow_demo_key)
        built.append((consent.consent_id, commitment, chain_id, allow_demo_key))

        def check(did, consent_id=None, signature=None):
            calls.append((did, consent_id, signature))
            return verify(did, consent_id, signature)
        return check

    def verify_signature_v2(*args, **kwargs):
        v2_calls.append((args, kwargs))
        return real_v2(*args, **kwargs)
    with monkeypatch.context() as m:
        m.setattr(identity_service, "approval_verifier", approval_verifier)
        m.setattr(identity_service, "verify_signature_v2", verify_signature_v2)
        m.setattr(identity_service, "verify_signature", lambda *a, **k: older_form.append(a) or True)
        count = access_service.threshold_check(consent)
        assert count["result"] == access_service.APPROVAL_THRESHOLD_MET
        by_count = (list(built), list(calls), list(v2_calls))
        del built[:], calls[:], v2_calls[:]
        (signed_consent, g, s, check), source = tool.signature_recovery(consent, tool.FROM_STORE, _consent_over_c(tool))
        assert source == tool.FROM_STORE and signed_consent is consent
        assert s == consent.signature_data[g]["signature"] and g in count["approvals_counted"]
        # the verifier is built as threshold_check builds it: the same function, over the same c, chain and key rule
        assert len(by_count[0]) == 1 and built[-1] == by_count[0][0] and built[-1][1] == count["commitment"] is not None
        del built[:], calls[:], v2_calls[:]
        assert check(g, signed_consent.consent_id, s) is True        # one trial of the row, as measure() times it
        assert calls == [(g, consent.consent_id, s)] and calls[0] in by_count[1]
        assert len(v2_calls) == 1 and v2_calls[0] in by_count[2]      # verify_signature_v2 exactly as in the count
        assert v2_calls[0][0][2] == count["commitment"]               # over c, with the version-2 typed data
        assert older_form == []                                       # never the approval over the consent identifier
    # without the spies: the timed check is the verifier of identity_service.approval_verifier itself, over the c of
    # the count
    (_, g, s, check), _ = tool.signature_recovery(consent, tool.FROM_STORE, consent)
    assert check.__code__ is identity_service.approval_verifier(consent).__code__
    bound = dict(zip(check.__code__.co_freevars, (cell.cell_contents for cell in check.__closure__)))
    assert bound["commitment"] == count["commitment"] and bound["consent"] is consent
    assert bound["chain_id"] is None and bound["allow_demo_key"] is None      # as threshold_check passes them
    assert check(g, consent.consent_id, s) is True


def test_the_signature_row_takes_the_consent_made_for_the_measurement_and_says_why(monkeypatch):
    tool = _tool()
    from database import consent_db
    probe = _consent_over_c(tool)
    # the store holds a consent with an approval over c that the count verifies: that consent
    store = _consent_over_c(tool)
    (signed_consent, *_), source = tool.signature_recovery(store, tool.FROM_STORE, probe)
    assert signed_consent is store and source == tool.FROM_STORE
    # a record made before the commitment, approved over its consent identifier: not timed as this row
    older = _consent_over_its_identifier(tool, monkeypatch)
    assert tool.approval_over_c(older) is None
    (signed_consent, *_), source = tool.signature_recovery(older, tool.FROM_STORE, probe)
    assert signed_consent is probe and source == tool.OVER_C_NO_APPROVAL
    # a consent with no approval at all
    (signed_consent, *_), source = tool.signature_recovery(_consent_over_c(tool, approvals=0), tool.FROM_STORE, probe)
    assert signed_consent is probe and source == tool.OVER_C_NO_APPROVAL
    # a committed field changed after the approvals: none verifies over the c of the count
    changed = _consent_over_c(tool)
    changed.purpose = "Research"
    (signed_consent, *_), source = tool.signature_recovery(changed, tool.FROM_STORE, probe)
    assert signed_consent is probe and source == tool.OVER_C_NOT_VERIFIED
    # the store holds no consent
    (signed_consent, *_), source = tool.signature_recovery(older, tool.MADE_FOR_MEASUREMENT, probe)
    assert signed_consent is probe and source == tool.OVER_C_NO_STORE
    # a consent made for the measurement whose approvals do not verify stops the measurement, nothing is timed
    broken = _consent_over_c(tool)
    broken.scope = ["Observation", "Condition"]
    with pytest.raises(tool.Refused, match="holds no approval over c that the count verifies"):
        tool.signature_recovery(older, tool.FROM_STORE, broken)
    assert consent_db.get(probe.consent_id) is None                   # nothing of the measurement is stored


def test_a_store_consent_approved_over_its_identifier_gives_the_row_from_the_consent_made_for_the_measurement(
        tmp_path, monkeypatch):
    # The consent of the store holds no approval over c (consent f050c29a was approved over its consent identifier on
    # 1 October): the row is timed on the consent made for the measurement and the output says so; the rows of the
    # store consent keep that consent and name it, and the decision rule keeps its N x 50 trials.
    tool = _tool()
    for name in tool.CHAIN_SETTINGS:                   # main takes them out of the process; restored after the test
        monkeypatch.delenv(name, raising=False)
    monkeypatch.chdir(ROOT)
    older = _consent_over_its_identifier(tool, monkeypatch)
    monkeypatch.setattr(tool, "store_consent", lambda: (older, tool.FROM_STORE))
    # the row of the request path with the decision-rule proof and its key (decision_zkey_sha256, decision D27) need
    # zk/build; their own test runs them, and they stand in here
    monkeypatch.setattr(tool, "check_decision_build", lambda: None)
    monkeypatch.setattr(tool, "request_path_with_decision_proof", lambda consent, signed_request, submit, n: [0.001] * n)
    monkeypatch.setattr(tool, "decision_zkey_sha256", lambda: "00" * 32)
    real, timed_calls = tool.signature_recovery, []

    def signature_recovery(cons, source, measurement):
        (signed_consent, g, s, check), why = real(cons, source, measurement)

        def counted(*args):
            timed_calls.append(args)
            return check(*args)
        return (signed_consent, g, s, counted), why
    monkeypatch.setattr(tool, "signature_recovery", signature_recovery)
    out = tmp_path / "timing.json"
    assert tool.main(["--runs", "2", "--out", str(out)]) == 0
    r = json.loads(out.read_text())
    assert r["decision_zkey_sha256"] == "00" * 32
    assert r["consent_source"] == tool.FROM_STORE and r["consent_id"] == older.consent_id[:8]
    assert r["signature_consent_source"] == ("made for the measurement and approved over c (the consent of the store "
                                             "holds no approval over c)")
    assert r["signature_consent_id"] != r["consent_id"]
    row = {row["key"]: row for row in r["table_5_8"]}["eip712_recover_s"]
    assert ("on the consent made for the measurement that the request path rows use, committed and approved over c, as "
            "the consent of the store holds no approval over c (signature_consent_source)") in row["includes"]
    assert row["n"] == 2 and len(timed_calls) == 2                # each trial is one call of the check of the count
    assert len(set(timed_calls)) == 1 and timed_calls[0][1].startswith(r["signature_consent_id"])
    for key in STORE_CONSENT_ROWS:
        assert "the consent of the store (consent_source)" in r["includes"][key], key
    assert r["timing_summary"]["decision_rule_s"]["n"] == 100


def test_every_row_that_names_its_consent_names_it_in_the_same_words_with_its_trial_count():
    tool = _tool()
    for source in (tool.FROM_STORE, tool.MADE_FOR_MEASUREMENT):
        for signature_source in (tool.FROM_STORE, tool.OVER_C_NO_STORE, tool.OVER_C_NO_APPROVAL,
                                 tool.OVER_C_NOT_VERIFIED):
            includes = {key: text for key, _, text in tool.described(source, signature_source)}
            assert "{consent}" not in json.dumps(includes)
            signature_consent = f"on {tool.CONSENT_NAMED[signature_source]} (signature_consent_source)"
            assert signature_consent in includes["eip712_recover_s"]
            for key in STORE_CONSENT_ROWS:
                assert f"{tool.CONSENT_NAMED[source]} (consent_source)" in includes[key], key
                assert ("the consent of the store" in includes[key]) == (source == tool.FROM_STORE), key
    # one consent of the store for every row: the same words in each
    includes = {key: text for key, _, text in tool.described(tool.FROM_STORE, tool.FROM_STORE)}
    assert all("the consent of the store (" in includes[key] for key in STORE_CONSENT_ROWS + ["eip712_recover_s"])
    # the trial counts are kept and stated: the decision rule N x 50, as tools/collect_metrics.py, every other row N
    assert "N x 50 trials" in includes["decision_rule_s"] and "tools/collect_metrics.py" in includes["decision_rule_s"]
    for key in ("decision_rule_with_credential_and_signature_checks_s", "identity_verification_algorithm_5_1_s",
                "eip712_recover_s"):
        assert "N trials" in includes[key], key


def test_a_row_of_table_5_8_that_was_not_measured_stops_the_measurement():
    tool = _tool()
    figures = {"n": 3, "mean_ms": 1.0, "median_ms": 1.0, "min_ms": 1.0, "max_ms": 1.0, "stdev_ms": 0.0}
    summary = {key: dict(figures) for key, _, _ in tool.TABLE_5_8 + tool.OTHER_ROWS}
    rows = tool.table_rows(summary, tool.FROM_STORE, tool.FROM_STORE)
    assert [row["key"] for row in rows] == TABLE_ROWS
    assert "on the consent of the store (signature_consent_source): the verifier of" in rows[2]["includes"]
    del summary["eip712_recover_s"]
    with pytest.raises(tool.Refused, match="eip712_recover_s of Table 5.10 were not measured"):
        tool.table_rows(summary, tool.MADE_FOR_MEASUREMENT, tool.OVER_C_NO_STORE)
