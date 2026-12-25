"""The final-run tool (tools/final_run.py), as far as it runs without the chain of a run and without a browser: the
scenario list and its order, the comparison of observed with expected, the summary table, the messages when a setting is
missing, the environment of the child processes, the stores it may only read, and the request path on a copy with a
ledger of the tool. The three dishonest-witness scenarios of Chapter 7 (S7-11 to S7-13) run alone on the in-memory chain
(no network) with the circuit of zk/build, and are skipped without it; so are the refused verifications of S7-07 to
S7-10, CS-09 and CS-12, sent as transactions of the Refusals account to ConsentDecisionVerifier wired to the Groth16
verifier generated from the key of zk/build (decision D20). The run itself needs the application, a chain and a
browser, and is made outside the test suite."""
import copy
import csv
import dataclasses
import functools
import json
import os
import re
import sqlite3
from datetime import date, datetime, timedelta
from types import SimpleNamespace
import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CLINICIAN = "did:hospital:001"
G = ["did:parent:A", "did:parent:B"]


@pytest.fixture()
def tool():
    from tools import final_run
    return final_run


@pytest.fixture()
def listed(tool):
    about, scenarios = tool.load_scenarios()
    return SimpleNamespace(about=about, scenarios=scenarios, by_id={s["id"]: s for s in scenarios})


def _run(tool, listed, folder):
    """A run of the tool on `folder`, with the test wallets of its parties created in its private folder."""
    run = tool.Run(str(folder), listed.about, listed.scenarios, say=lambda line: None)
    run.parties.load()
    return run


# ---- the scenario list and the order of the run ---------------------------------------------------------------------------

def test_scenario_list_is_complete_and_every_deny_code_is_one_of_the_table(tool, listed):
    from services import access_service
    ids = [s["id"] for s in listed.scenarios]
    assert len(ids) == 68 and len(set(ids)) == 68
    counts = {c: sum(1 for s in listed.scenarios if s["class"] == c) for c in ("valid", "negative", "adversarial", "case study")}
    assert counts == {"valid": 9, "negative": 18, "adversarial": 28, "case study": 13}
    assert dict(counts, total=68) == listed.about["count"]
    # the three dishonest-witness scenarios of Chapter 7 (decision D1): no attack number, NO PROOF from the circuit at the
    # constraint that each test_dishonest_prover_* test of tests/test_zk_decision.py names, which is their evidence
    dishonest = {"S7-11": ("for_a_revoked_consent_from_a_revocation_path_at_another_position",
                           ["revocationRoot === live.root;", "consentRoot === issued.root;", "consentRoot === issued.root;"]),
                 "S7-12": ("for_a_window_altered_under_the_original_commitment", ["consentRoot === issued.root;"]),
                 "S7-13": ("for_a_tag_that_opens_to_another_requester", ["tag === opened.out;", "consentRoot === issued.root;"])}
    for sid, (test, refused_at) in dishonest.items():
        s = listed.by_id[sid]
        assert (s["chapter"], s["class"], s["attack"], s["deny_code"]) == ("7", "adversarial", None, None)
        assert s["expected_check"] == {"outcome": "NO PROOF", "circuit_refused": True, "refused_at": refused_at}
        assert s["evidence"] == [f"service/{sid}.json", f"test: tests/test_zk_decision.py::test_dishonest_prover_gets_no_proof_{test}"]
    assert "A10" not in json.dumps(listed.scenarios) and "test_circuit_gives_no_proof" not in json.dumps(listed.by_id["S7-11"])
    # the further scenarios of Chapter 6 with an adversary are reported in Section 6.6.2 (decision D24), with no attack
    # number of their own, and all run in stage 1 but S6-24, which the closing judges from the test suite
    added = [listed.by_id[f"S6-{n}"] for n in range(24, 31)]
    assert {(s["chapter"], s["section"], s["class"], s["attack"]) for s in added} == {("6", "6.6.2", "adversarial", None)}
    assert [s["stage"] for s in added] == [3, 1, 1, 1, 1, 1, 1] and listed.by_id["S6-24"]["runs_in"] == ["test suite"]
    # decision D8: K35 names did:hospital:004, whose credential is issued for US, and S6-06 and S6-18 request on it
    assert listed.about["consents"]["K35"]["clinician"] == "did:hospital:004"
    for sid in ("S6-06", "S6-18", "S6-30"):
        assert listed.by_id[sid]["expected_check"]["deny_codes"] == ["CONTEXT-MISMATCH"] and "K35" in listed.by_id[sid]["steps"][0]
        assert listed.by_id[sid]["expected_check"]["context"] == "US"
    # decisions D11 and D12: the first code is shown, the others are recorded beside it
    assert listed.by_id["S6-09"]["expected_check"]["state"] == "EXPIRED"
    assert listed.by_id["S6-07"]["expected"].startswith("DENIED with NOT-STARTED (PRE-VALIDITY beside it).")
    assert listed.by_id["S6-16"]["expected"].startswith("DENIED with NOT-STARTED (PRE-VALIDITY beside it).")
    assert "precedence" not in json.dumps(listed.by_id["S6-08"])
    for s in listed.scenarios:
        assert s["deny_code"] is None or s["deny_code"] in access_service.DENY_CODES      # the first code of the table (D11)
        assert s["expected_check"].get("outcome") and s["steps"] and s["evidence"] and s["runs_in"]
    reached = {s["deny_code"] for s in listed.scenarios if s["deny_code"]}
    # the codes a scenario expects as the first code: every code of the five predicates that can stand first, and the
    # two window codes stand second in their scenarios (S6-07 and S6-16 behind NOT-STARTED, S6-08 and S6-17 behind EXPIRED)
    assert reached == {"OUT-OF-SCOPE", "PURPOSE-MISMATCH", "CONTEXT-MISMATCH", "AWAITING-TRIGGER", "TRANSITION-PENDING",
                       "EXPIRED", "REVOKED", "APPROVAL-PENDING", "IDENTITY-INVALID", "REQUESTER-NOT-NAMED", "NOT-STARTED",
                       "TOKEN-PENDING"}
    assert {listed.by_id[s]["deny_code"] for s in ("S5-04", "S5-05", "S5-06", "S6-09")} == {"APPROVAL-PENDING"}
    assert listed.by_id["S5-11"]["deny_code"] == "IDENTITY-INVALID" and listed.by_id["CS-06"]["deny_code"] == "REQUESTER-NOT-NAMED"
    assert listed.by_id["S6-07"]["deny_code"] == listed.by_id["S6-16"]["deny_code"] == "NOT-STARTED"
    assert listed.by_id["S5-06"]["expected_check"]["failed_checks_include"] == ["VA"]    # the re-check of an approval sits in VA
    # the tool and the header of the list hold the one table of decision D11, in its order
    assert tool.deny_codes() == tuple(listed.about["deny_codes"]) == tuple(access_service.DENY_CODES)
    # CS-06: a registrar the consent does not name is refused with REQUESTER-NOT-NAMED first, and the expected outcome,
    # the code and the evidence line agree (D11, order VI, VA, VL, VT, VP)
    cs06 = listed.by_id["CS-06"]
    assert cs06["expected_check"]["deny_codes"] == ["REQUESTER-NOT-NAMED", "PURPOSE-MISMATCH"]
    assert cs06["expected"].startswith("DENIED with REQUESTER-NOT-NAMED") and "deny_code REQUESTER-NOT-NAMED" in cs06["evidence"][-1]
    assert "PURPOSE-MISMATCH" not in cs06["expected"].split(".")[0]
    # S5-12, the request in the interval between THRESHOLD-MET and the receipt (decision D9)
    s512 = listed.by_id["S5-12"]
    assert (s512["deny_code"], s512["expected_check"]) == ("TOKEN-PENDING", {"outcome": "DENIED", "failed_checks": ["VL"],
                                                                            "state": "PENDING_TOKEN", "in_the_interval": True})
    # S5-01 to S5-12 are tabulated for Table 5.5, and S5-08 to S5-10 run as transactions of the Refusals account (D20)
    table = listed.about["section_5_5"]
    assert [row["id"] for row in table["rows"]] == [f"S5-{n:02d}" for n in range(1, 13)]
    assert all(r["runs_as"].startswith("transaction from the Refusals account") for r in table["rows"] if r["id"] in ("S5-08", "S5-09", "S5-10"))
    # decision D20: the refused verifications are transactions of the Refusals account too, eleven refused transactions in
    # all, and the calls that send nothing are the transfer by the holder of a token and S6-19
    sent = listed.about["transactions_of_the_run"]
    assert sent["refused_transactions_from_the_refusals_account"] == [
        "S5-08", "S5-09", "S5-10", "S7-07 (the purpose signal changed)", "S7-07 (one coordinate of the first point changed)",
        "S7-08", "S7-09", "S7-10", "CS-09", "CS-12 (the accepted proof of CS-08 again)", "CS-12 (one public signal changed)"]
    assert len(sent["refused_transactions_from_the_refusals_account"]) == len(tool.REFUSALS_SENT) == 11
    assert sent["calls_that_send_nothing"] == ["S5-10 (the transfer by the holder)", "S6-19"]
    # each refused verification is a transaction with the reason it expects and the real-verifier tests as its tests
    real = "test: tests/test_contract_v4_groth16.py::"
    reasons = {"S7-07": ("proof is not valid", 2), "S7-08": ("tag already seen", 1), "S7-09": ("time is too old", 1),
               "S7-10": ("revocation root is not current", 1), "CS-12": ("tag already seen", 2)}
    for sid, (reason, n) in reasons.items():
        s = listed.by_id[sid]
        assert "transaction" in s["runs_in"] and any(e.startswith("chain/refusals.json") for e in s["evidence"])
        assert {k: s["expected_check"][k] for k in ("outcome", "reason_text", "transactions_refused")} == \
            {"outcome": "REJECTED", "reason_text": reason, "transactions_refused": n}
        assert "eth_call" not in json.dumps(s) and "calls_refused" not in s["expected_check"]
        assert all(e.startswith(real) or "test_contract_v4.py" not in e for e in s["evidence"])
    assert listed.by_id["CS-09"]["expected_check"]["outcome"] == "REVOKED" and listed.by_id["CS-09"]["expected_check"]["transactions_refused"] == 1
    assert "transaction" in listed.by_id["CS-09"]["runs_in"] and "chain/refusals.json (entry CS-09)" in listed.by_id["CS-09"]["evidence"]
    assert [e for e in listed.by_id["S7-07"]["evidence"] if e.startswith("test: ")] == [
        real + "test_A9_real_proof_with_a_changed_public_signal_is_rejected",
        real + "test_A9_real_proof_with_a_changed_point_is_rejected_with_its_reason_within_600000_gas",
        "test: tests/test_zk_decision.py::test_tampered_public_input_or_proof_is_rejected"]
    assert real + "test_replayed_real_proof_is_rejected_on_its_tag" in listed.by_id["S7-08"]["evidence"]
    assert real + "test_back_dated_real_proof_is_rejected_on_its_time" in listed.by_id["S7-09"]["evidence"]
    stale = real + "test_real_proof_against_the_revocation_root_from_before_a_revocation_is_rejected"
    assert stale in listed.by_id["S7-10"]["evidence"] and stale in listed.by_id["CS-12"]["evidence"]
    assert real + "test_real_proof_against_a_consent_root_nine_mints_old_is_rejected" in listed.by_id["S7-10"]["evidence"]
    assert real + "test_replayed_real_proof_is_rejected_on_its_tag" in listed.by_id["CS-12"]["evidence"]
    assert [e for e in listed.by_id["S7-01"]["evidence"] if e.startswith(real)] == [
        real + "test_real_proof_is_accepted_on_chain_and_its_event_carries_the_public_inputs",
        real + "test_real_proof_is_verified_again_from_the_chain_alone"]
    with pytest.raises(tool.Stop):
        tool.load_scenarios(os.path.join(ROOT, "tools", "no_such_list.json"))


def test_every_scenario_has_its_place_in_the_run_and_every_step_a_function(tool, listed):
    stages = tool.Run.STAGES
    planned = [sid for steps in stages.values() for sid, _, _ in steps]
    assert set(planned) == set(listed.by_id)                          # no scenario of the list is left out of the run
    for stage, steps in stages.items():
        for sid, part, function in steps:
            assert callable(getattr(tool.Run, function)), function
            listed_stage = listed.by_id[sid]["stage"]
            # a scenario runs in its own stage. Three of them begin in stage 1, the auditor's review closes the run, and
            # S6-24 is judged from the test suite of the closing
            assert stage == listed_stage or (stage == 1 and sid in ("S6-11", "S6-08", "S6-09")) or \
                (stage == "close" and sid in ("CS-13", "S6-24"))
    parts = [(sid, part) for steps in stages.values() for sid, part, _ in steps]
    assert len(parts) == len(set(parts))
    # the guardian's revocation of S6-02 stands between the two parts of S7-10, and K22 is revoked late
    first = [sid for sid, _, _ in stages[1]]
    assert first.index("S7-10") < first.index("S6-02", first.index("S7-10")) < len(first) - 1 - first[::-1].index("S7-10")
    assert first.index("S6-20") > max(first.index(s) for s in ("S6-01", "S7-01", "S6-03", "S6-06", "S7-04", "S7-07", "S7-09", "S5-09", "S5-10"))
    assert first.index("S6-19") > first.index("S6-20") and first.index("S5-11") > first.index("S5-03")
    # S5-12 stands between the two parts of S5-01 (the request in the interval before the receipt), and Stage 3 of the
    # case study (CS-04) between Mr Faisal's approval (CS-02) and Mrs Huda's (CS-03), as decisions D9 and D21 ask
    assert first.index("S5-01") < first.index("S5-12") < len(first) - 1 - first[::-1].index("S5-01")
    assert first.index("CS-02") < first.index("CS-04") < first.index("CS-03") < first.index("CS-05")
    # the further scenarios of Chapter 6 with an adversary: the attestations after the trigger run of S6-10 and before
    # the revocation of K22 (S6-20), Dr Mitchell's identifier after CS-06, and S6-24 at the closing after CS-13
    assert first.index("S6-10") < min(first.index(s) for s in ("S6-25", "S6-26", "S6-27")) and \
        max(first.index(s) for s in ("S6-25", "S6-26", "S6-27")) < first.index("S6-20")
    assert first.index("S6-29") > first.index("CS-06") and first.index("S6-30") > first.index("S5-03")
    assert stages["close"] == [("CS-13", "", "cs_13"), ("S6-24", "", "s6_24")]
    # the three dishonest-witness scenarios follow S7-03, after the revocation of K22 (S6-20) and the expiry of KEXP
    at = first.index("S7-03")
    assert first[at:at + 4] == ["S7-03", "S7-11", "S7-12", "S7-13"] and at > max(first.index("S6-20"), first.index("S7-02"))
    assert [(sid, function) for sid, _, function in stages[1][at + 1:at + 4]] == [("S7-11", "s7_11"), ("S7-12", "s7_12"), ("S7-13", "s7_13")]
    order = listed.about["run_order"]["stage 1"]
    assert order[order.index("S7-03"):order.index("S7-03") + 4] == ["S7-03", "S7-11", "S7-12", "S7-13"]
    assert [s for s in listed.about["run_order"]["stage 1"] if s in ("S6-10", "S6-25", "S6-26", "S6-27", "S6-28", "S6-20")] == \
        ["S6-10", "S6-25", "S6-26", "S6-27", "S6-28", "S6-20"]


def test_every_screenshot_of_the_list_is_taken_by_the_tool(listed):
    with open(os.path.join(ROOT, "tools", "final_run.py"), encoding="utf-8") as f:
        source = f.read()
    named = [e[8:-4] for s in listed.scenarios for e in s["evidence"] if e.startswith("screens/")]
    assert len(named) > 80 and len(named) == len(set(named))
    missing = [name for name in named if f'"{name}"' not in source]
    assert missing == []


def test_figures_5_6_and_5_9_are_screenshots_that_the_run_takes_of_the_same_screens(listed):
    """Approved run-tool choice 10: the about section maps Figures 5.6 and 5.9 to screenshots that the run already takes
    on Layan's consent, the patient screen after its creation (CS-01) and the guardian screen once the consent is
    anchored (CS-03); Figures 5.7 and 5.8 are the MetaMask requests in the evidence of CS-02 and CS-03."""
    figures = listed.about["chapter_5_figures"]
    mapped = {figure: text.split(":")[0] for figure, text in figures.items() if figure.startswith("Figure")}
    assert mapped == {"Figure 5.6": "screens/CS-01_02_patient_created.png", "Figure 5.9": "screens/CS-03_02_guardian_anchored.png"}
    assert mapped["Figure 5.6"] in listed.by_id["CS-01"]["evidence"] and mapped["Figure 5.9"] in listed.by_id["CS-03"]["evidence"]
    assert any("Figure 5.7" in e for e in listed.by_id["CS-02"]["evidence"])
    assert any("Figure 5.8" in e for e in listed.by_id["CS-03"]["evidence"])


# ---- observed against expected ---------------------------------------------------------------------------------------------

def test_scenario_passes_only_when_decision_deny_code_and_failed_checks_are_the_expected_ones(tool, listed):
    s = listed.by_id["S6-03"]                                         # over-scope: DENIED, VP, ACTIVE, OUT-OF-SCOPE
    good = {"outcome": "DENIED", "failed_checks": ["VP"], "state": "ACTIVE", "deny_code": "OUT-OF-SCOPE"}
    assert tool.compare(s, good) == ("PASS", [])
    result, why = tool.compare(s, dict(good, deny_code="PURPOSE-MISMATCH"))
    assert result == "FAIL" and why == ["deny code: observed 'PURPOSE-MISMATCH', expected 'OUT-OF-SCOPE'"]
    assert tool.compare(s, dict(good, outcome="GRANTED"))[0] == "FAIL"
    assert tool.compare(s, dict(good, failed_checks=["VP", "VL"]))[0] == "FAIL"
    assert tool.compare(s, {})[0] == "FAIL"                           # nothing observed is not a pass
    # the request before the threshold expects the first code of the table (decision D11), and fails on another or on none
    a = listed.by_id["S5-04"]
    seen = {"outcome": "DENIED", "failed_checks": ["VA", "VL"], "state": "PENDING_SIGNATURE", "deny_code": "APPROVAL-PENDING"}
    assert tool.compare(a, seen)[0] == "PASS" and tool.compare(a, dict(seen, deny_code="REVOKED"))[0] == "FAIL"
    assert tool.compare(a, dict(seen, deny_code=None))[0] == "FAIL"
    # "failed_checks_include" asks for these checks among the failed ones (the replayed approval fails VA, decision D11)
    r = listed.by_id["S5-06"]
    seen = {"outcome": "REFUSED", "signature_verifies": False, "failed_checks": ["VA", "VL"], "deny_code": "APPROVAL-PENDING"}
    assert tool.compare(r, seen)[0] == "PASS" and tool.compare(r, dict(seen, failed_checks=["VI", "VL"]))[0] == "FAIL"
    # a further check of the scenario that is false fails it, and is named
    result, why = tool.compare(s, dict(good, checks={"nothing is released": True, "the row has the scope": False}))
    assert result == "FAIL" and why == ["check failed: the row has the scope"]
    # the request of CS-08 made on the day of the transition (with --same-day) is a failed scenario
    d = listed.by_id["CS-08"]
    seen = {"outcome": "GRANTED", "failed_checks": [], "modules_released": ["Observation", "Medication"], "deny_code": None}
    assert tool.compare(d, dict(seen, following_day=True)) == ("PASS", [])
    assert tool.compare(d, dict(seen, following_day=False)) == ("FAIL", ["following_day: observed False, expected True"])


def test_failed_scenario_does_not_hide_the_others_in_the_run_or_in_the_summary(tool, listed, tmp_path):
    run = _run(tool, listed, tmp_path)
    run.ledger = lambda: []                                           # no application behind this run
    run.screens = SimpleNamespace(p=SimpleNamespace(screenshot=lambda **kw: None))
    done = []

    def good():
        done.append(run.current)
        run.note(outcome="DENIED", failed_checks=["VP"], state="ACTIVE", deny_code={"S6-03": "OUT-OF-SCOPE", "S6-05": "PURPOSE-MISMATCH"}[run.current])

    def broken():
        raise RuntimeError("the page did not answer")

    def missing():
        raise tool.NotRun("the consent K22 was not created in this run")
    run.s6_03, run.s6_04, run.s6_05, run.s6_06 = good, broken, good, missing
    for sid in ("S6-03", "S6-04", "S6-05", "S6-06"):
        run.run_part(1, sid, "", "s" + sid[1:].lower().replace("-", "_"))
    assert done == ["S6-03", "S6-05"]                                 # the scenario after the failed one ran
    results = run.state["results"]
    assert [results[s]["result"] for s in ("S6-03", "S6-04", "S6-05", "S6-06")] == ["PASS", "ERROR", "PASS", "NOT RUN"]
    assert results["S6-04"]["message"] == "RuntimeError: the page did not answer"
    assert results["S6-06"]["message"] == "the consent K22 was not created in this run"
    assert "the page did not answer" in open(tmp_path / "errors.log").read()
    # the summary holds every scenario of the list: the four that ran, and the others as NOT RUN
    with open(tmp_path / "summary" / "summary.json") as f:
        summary = json.load(f)
    assert summary["counts"] == {"PASS": 2, "FAIL": 0, "ERROR": 1, "NOT RUN": 65} and len(summary["rows"]) == 68
    row = {r["scenario"]: r for r in summary["rows"]}
    assert (row["S6-03"]["expected deny code"], row["S6-03"]["observed deny code"], row["S6-03"]["result"]) == ("OUT-OF-SCOPE", "OUT-OF-SCOPE", "PASS")
    assert row["S6-04"]["result"] == "ERROR" and "the page did not answer" in row["S6-04"]["remark"]
    assert row["S7-01"]["result"] == "NOT RUN" and row["S7-01"]["remark"] == "not reached in this run"
    text = open(tmp_path / "summary" / "summary.md").read()
    assert "68 scenarios: 2 PASS, 0 FAIL, 1 ERROR, 65 NOT RUN." in text and "| S6-05 | negative |" in text
    assert open(tmp_path / "summary" / "summary.csv").read().count("\n") == 69
    # a second start continues: what passed is not run again, and the failed scenario is tried again
    again = _run(tool, listed, tmp_path)
    again.ledger = lambda: []
    again.s6_03 = broken
    again.s6_04 = lambda: again.note(outcome="DENIED", failed_checks=["VP"], state="ACTIVE", deny_code="OUT-OF-SCOPE")
    again.run_part(1, "S6-03", "", "s6_03")
    again.run_part(1, "S6-04", "", "s6_04")
    assert again.state["results"]["S6-03"]["result"] == "PASS" and again.state["results"]["S6-04"]["result"] == "PASS"


def test_failed_mint_is_submitted_once_more_after_the_lookup_and_a_second_failure_is_an_error(tool, listed, tmp_path):
    """Decisions D9 and ADD2: a failed or missing receipt is submitted once more from the Guardian screen, where the
    application asks the chain for the token of the commitment first (ONCHAIN_LOOKUP); the scenario checks that the
    lookup stands between the failure and the mint that follows, and the token is then checked at its mint."""
    run = _run(tool, listed, tmp_path)
    run.current = "S5-01"
    run.state["consents"]["K22"] = "c-1"
    clicked, ledger, checked = [], [], []
    row = lambda action, result, **more: dict({"event_id": f"e{len(ledger) + 1}", "action": action, "result": result,
                                               "consent_id": "c-1", "tx_hash": None, "block_number": None,
                                               "metadata": {"error": "the node did not answer"}}, **more)

    def anchor_again(consent_id):                                     # the lookup finds nothing, and the mint is sent again
        clicked.append(consent_id)
        ledger.append(row("ONCHAIN_LOOKUP", "NOT_FOUND", metadata={"before": "resubmission"}))
        ledger.append(row("ONCHAIN_MINT", "SUCCESS", tx_hash="0x" + "cd" * 32, block_number=7, metadata={"token_id": 3}))
    run.screens = SimpleNamespace(anchor_again=anchor_again)
    run.rows = lambda consent_id, action=None, result=None: [e for e in ledger if (action is None or e["action"] == action)
                                                            and (result is None or e["result"] == result)]
    run.mint_done = lambda key, consent_id, mint, predecessor=None: checked.append((key, mint["tx_hash"]))
    ledger.append(row("ONCHAIN_MINT", "FAILED"))
    done = run.anchored("K22")
    assert clicked == ["c-1"] and done["result"] == "SUCCESS" and run.token_of("K22") == 3
    assert checked == [("K22", "0x" + "cd" * 32)]                     # the token is checked at its mint (decision D25)
    assert run.state["results"]["S5-01"]["transactions"] == ["0x" + "cd" * 32] and run.state["results"]["S5-01"]["blocks"] == [7]
    observed = run.state["observed"]["S5-01"]
    assert observed["onchain_lookup"] == "NOT_FOUND" and list(observed["checks"].values()) == [True]
    # a resubmission that no lookup preceded is a failed check of the scenario
    ledger[:] = [row("ONCHAIN_MINT", "FAILED")]
    run.screens = SimpleNamespace(anchor_again=lambda consent_id: ledger.append(
        row("ONCHAIN_MINT", "SUCCESS", tx_hash="0x" + "ef" * 32, block_number=8, metadata={"token_id": 3})))
    run.state["observed"].clear()
    run.anchored("K22")
    assert list(run.state["observed"]["S5-01"]["checks"].values()) == [False]
    # a mint that fails again after the second submission is an error of the scenario, with the reason of the ledger
    ledger[:] = [row("ONCHAIN_MINT", "FAILED")]
    run.screens = SimpleNamespace(anchor_again=lambda consent_id: ledger.append(row("ONCHAIN_MINT", "FAILED")))
    with pytest.raises(RuntimeError) as failure:
        run.anchored("K22")
    assert str(failure.value) == "the mint of K22 failed twice: the node did not answer"
    # the row of a re-issue holds the token as "SBT-<n>": both forms are read
    ledger[:] = [row("ONCHAIN_MINT", "SUCCESS", metadata={"token_id": "SBT-14"})]
    assert run.token_of("K22") == 14


def test_summary_shows_an_observed_deny_code_of_the_table_of_decision_d11(tool, listed):
    from services import access_service
    results = {"S5-04": {"result": "PASS", "observed": {"outcome": "DENIED", "deny_code": "APPROVAL-PENDING", "failed_checks": ["VA", "VL"]},
                         "differences": [], "consents": ["6c2f5410-b128"],
                         "transactions": ["0x" + "ab" * 32], "blocks": [12], "evidence": ["screens/S5-04_04_clinician_denied.png"]},
               "S5-12": {"result": "FAIL", "observed": {"outcome": "DENIED", "deny_code": "NO-SUCH-CODE", "failed_checks": ["VL"]}}}
    rows = {r["scenario"]: r for r in tool.summary_rows(listed.scenarios, results)}
    row = rows["S5-04"]
    assert row["observed deny code"] == "APPROVAL-PENDING" in access_service.DENY_CODES
    assert row["observed failed checks"] == "VA, VL" and row["result"] == "PASS"
    assert row["consent"] == "6c2f5410" and row["transactions"] == "0xababababab..." and row["blocks"] == "12"
    assert rows["S5-12"]["observed deny code"] == "" and rows["S5-12"]["expected deny code"] == "TOKEN-PENDING"
    assert set(row) == set(tool.SUMMARY_COLUMNS)


def test_results_of_the_automated_tests_are_taken_from_the_junit_file(tool, listed, tmp_path):
    junit = tmp_path / "junit.xml"
    junit.write_text('<testsuites><testsuite>'
                     '<testcase classname="tests.test_adversarial" name="test_A1_signer_outside_G_is_not_counted"/>'
                     '<testcase classname="tests.test_identity_v2" name="test_A1_v2_signer_outside_G_is_not_counted"><failure/></testcase>'
                     '<testcase classname="tests.test_zk" name="test_real_groth16_proof_verifies"><skipped/></testcase>'
                     '<testcase classname="tests.test_core_v2" name="test_a"/><testcase classname="tests.test_core_v2" name="test_b"/>'
                     '</testsuite></testsuites>')
    results = tool.test_results(str(junit))
    assert results["tests/test_adversarial.py::test_A1_signer_outside_G_is_not_counted"] == "passed"
    assert results["tests/test_identity_v2.py::test_A1_v2_signer_outside_G_is_not_counted"] == "failed"
    assert results["tests/test_zk.py::test_real_groth16_proof_verifies"] == "skipped"
    assert tool.tests_of(listed.by_id["S5-05"], results) == ["test_A1_signer_outside_G_is_not_counted: passed",
                                                             "test_A1_v2_signer_outside_G_is_not_counted: failed"]
    assert tool.tests_of(listed.by_id["S6-03"], results) == ["tests/test_core_v2.py: 2 passed, 0 failed"]
    assert tool.test_results(str(tmp_path / "none.xml")) == {}
    assert tool.tests_of(listed.by_id["S5-05"], {})[0].endswith("not in this run")


# ---- the configuration ---------------------------------------------------------------------------------------------------

def test_each_missing_setting_stops_the_tool_with_a_plain_sentence(tool, monkeypatch, tmp_path):
    full = {"RPC_URL": "http://127.0.0.1:1", "CONTRACT_V4_ADDRESS": "0x" + "11" * 20, "VERIFIER_ADDRESS": "0x" + "22" * 20,
            "POSEIDON_ADDRESS": "0x" + "33" * 20, "GROTH16_VERIFIER_ADDRESS": "0x" + "44" * 20, "PRIVATE_KEY": "0x" + "55" * 32}
    assert tool.missing_settings(full) == []
    for name in full:
        (sentence,) = tool.missing_settings({k: v for k, v in full.items() if k != name})
        assert sentence.startswith(f"{name} is not set: ") and sentence.endswith(".")
    assert len(tool.missing_settings({"RPC_URL": "  "})) == 6         # an empty value is a missing value
    # the command stops before it starts anything, and names what is missing
    monkeypatch.setenv("FINAL_RUN_OUT", str(tmp_path / "run"))
    with pytest.raises(tool.Stop) as stopped:
        tool.main([])
    assert "CONTRACT_V4_ADDRESS is not set" in str(stopped.value) and "PRIVATE_KEY is not set" in str(stopped.value)
    assert not (tmp_path / "run").exists()
    with pytest.raises(tool.Stop) as stopped:
        tool.main(["--only", "S9-99"])
    assert str(stopped.value) == "No scenario of the list is called S9-99."
    # a key that is not a key, and a chain that does not answer
    for name, value in full.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setenv("PRIVATE_KEY", "not a key")
    with pytest.raises(tool.Stop) as stopped:
        tool.main([])
    assert str(stopped.value) == "PRIVATE_KEY is not a usable key."
    monkeypatch.setenv("PRIVATE_KEY", full["PRIVATE_KEY"])
    refusals = "0x" + "66" * 32                                       # a test key of the Refusals account, typed in the shell
    monkeypatch.setenv(tool.REFUSALS_ENV, refusals)
    with pytest.raises(tool.Stop) as stopped:
        tool.main([])
    assert str(stopped.value).startswith("The chain could not be reached at RPC_URL")
    assert full["PRIVATE_KEY"] not in str(stopped.value) and not (tmp_path / "run").exists()
    assert os.environ.get("PRIVATE_KEY") is None                      # the tool itself keeps no key of the owner
    assert os.environ.get(tool.REFUSALS_ENV) is None                  # and the key of the Refusals account leaves the environment
    assert refusals not in str(stopped.value)


def test_real_run_refuses_to_start_without_the_refusals_key_and_never_shows_it(tool, monkeypatch, tmp_path, capsys):
    """Decision D20: the run does not start without the key of the Refusals account, which is typed by hand (the
    variable of the shell, or a prompt that does not show it) and is never read from a file of the repository. A
    rehearsal needs none: a test wallet stands in for the account."""
    full = {"RPC_URL": "http://127.0.0.1:1", "CONTRACT_V4_ADDRESS": "0x" + "11" * 20, "VERIFIER_ADDRESS": "0x" + "22" * 20,
            "POSEIDON_ADDRESS": "0x" + "33" * 20, "GROTH16_VERIFIER_ADDRESS": "0x" + "44" * 20, "PRIVATE_KEY": "0x" + "55" * 32,
            "FINAL_RUN_OUT": str(tmp_path / "run")}
    for name, value in full.items():
        monkeypatch.setenv(name, value)
    monkeypatch.delenv(tool.REFUSALS_ENV, raising=False)
    with pytest.raises(tool.Stop) as stopped:                         # no key, and no terminal to ask in
        tool.main([])
    assert str(stopped.value).startswith("The run does not start without the key of the Refusals account (decision D20)")
    assert not (tmp_path / "run").exists() and os.environ.get("PRIVATE_KEY") == full["PRIVATE_KEY"]   # nothing was started
    # the prompt of a terminal does not show the key, and a key that is not a key is refused without being printed
    asked = []
    monkeypatch.setattr(tool.getpass, "getpass", lambda prompt: asked.append(prompt) or "0x" + "77" * 32)
    account = tool.refusals_key(None, rehearsal=False, interactive=True)
    assert asked == ["Key of the Refusals account (not shown): "] and account.address.startswith("0x")
    with pytest.raises(tool.Stop) as stopped:
        tool.refusals_key("not a key at all", rehearsal=False)
    assert str(stopped.value) == "The key of the Refusals account is not a usable key." and "not a key at all" not in capsys.readouterr().out
    assert tool.refusals_key(None, rehearsal=True) is None
    # a key that a settings file gives is refused: the key is never kept in a file of the repository
    monkeypatch.setenv(tool.REFUSALS_ENV, "0x" + "88" * 32)
    assert tool.settings_without_refusals_key(lambda: None) == "0x" + "88" * 32 and os.environ.get(tool.REFUSALS_ENV) is None
    with pytest.raises(tool.Stop) as stopped:                         # stands for a .env file that holds the key
        tool.settings_without_refusals_key(lambda: os.environ.__setitem__(tool.REFUSALS_ENV, "0x" + "99" * 32))
    assert str(stopped.value).startswith(f"{tool.REFUSALS_ENV} is in a settings file")
    assert os.environ.get(tool.REFUSALS_ENV) is None and "99" * 32 not in str(stopped.value)


def test_rehearsal_is_allowed_on_a_local_test_chain_only(tool):
    """Decision D4: test wallets of the tool sign in place of MetaMask only in tests and in an explicit rehearsal on a
    local test chain, never on Sepolia and never through an endpoint of another machine."""
    assert tool.rehearsal_allowed(31337, "http://127.0.0.1:8545") and tool.rehearsal_allowed(1337, "http://localhost:7545")
    assert not tool.rehearsal_allowed(tool.SEPOLIA, "http://127.0.0.1:8545")
    assert not tool.rehearsal_allowed(31337, "https://node.example.org/v3/k")
    assert not tool.rehearsal_allowed(1, "http://127.0.0.1:8545") and not tool.rehearsal_allowed(31337, None)


def test_preflight_names_a_missing_or_unreadable_block_of_the_token_deployment(tool, monkeypatch):
    """A request reads the events of ConsentSBTv4 from CONTRACT_V4_DEPLOY_BLOCK (services/blockchain_service.deploy_block),
    and from block 0 when it is not set or not a block number: the preflight says so, and names how to set it."""
    from services import blockchain_service as bc
    assert tool.deploy_block_words("9663102") == tool.deploy_block_words(" 9663102 ") == "9663102"
    for value, what in ((None, "not set"), ("  ", "not set"), ("not a block", "not a block number"),
                        ("-3", "not a block number"), ("0", "0")):
        words = tool.deploy_block_words(value)
        assert words.startswith(f"{what}: a request reads the events of ConsentSBTv4 from block 0"), words
        assert "--deploy-block" in words and "CONTRACT_V4_DEPLOY_BLOCK" in words
    # the block the preflight names is the block the request path reads from
    for value in ("9663102", "not a block", "-3", ""):
        monkeypatch.setenv("CONTRACT_V4_DEPLOY_BLOCK", value)
        said = tool.deploy_block_words(value)
        assert bc.deploy_block() == (int(said) if said.isdigit() else 0)


def test_child_process_of_the_test_suite_knows_neither_the_database_nor_the_chain_of_the_run(tool):
    env = {"PATH": "/usr/bin", "HOME": "/root", "HALAH_DB_PATH": "/run/app/halah_final.db", "PRIVATE_KEY": "0xkey",
           "RPC_URL": "https://node", "CONTRACT_ADDRESS": "0x1", "CONTRACT_V4_ADDRESS": "0x2", "VERIFIER_ADDRESS": "0x3",
           "POSEIDON_ADDRESS": "0x4", "GROTH16_VERIFIER_ADDRESS": "0x5", "CONTRACT_V4_DEPLOY_BLOCK": "9", "CHAIN_ID": "11155111",
           "HALAH_STATUS_LIST_PATH": "/run/app/credential_status.json", "HALAH_VAULT_PATH": ":memory:", "HALAH_KEYSTORE_PATH": ":memory:",
           "FINAL_RUN_OUT": "/run", "HALAH_CREDENTIALS_PATH": "/run/app/credentials/run_credentials.json",
           "FINAL_RUN_REFUSALS_KEY": "0xkey2"}
    assert tool.child_environment(env) == {"PATH": "/usr/bin", "HOME": "/root"}
    assert env["PRIVATE_KEY"] == "0xkey"                              # the environment given is not changed


def test_evidence_folder_is_the_named_one_or_an_open_run_of_the_same_network(tool, monkeypatch, tmp_path):
    monkeypatch.setattr(tool, "REPO", str(tmp_path))
    monkeypatch.delenv("FINAL_RUN_OUT", raising=False)
    args = SimpleNamespace(out=None)
    today = datetime.now().strftime("%Y-%m-%d")
    assert tool.evidence_folder(args, "sepolia") == str(tmp_path / "evidence" / f"final_run_{today}_sepolia")
    for name, closed in (("final_run_2026-11-18_sepolia", True), ("final_run_2026-11-19_sepolia", False), ("final_run_2026-11-20_chain5", False)):
        (tmp_path / "evidence" / name).mkdir(parents=True)
        (tmp_path / "evidence" / name / "run_state.json").write_text(json.dumps({"closed": closed}))
    # a run of this network that is not closed is continued, also on a later day
    assert tool.evidence_folder(args, "sepolia") == str(tmp_path / "evidence" / "final_run_2026-11-19_sepolia")
    assert tool.evidence_folder(args, "chain5") == str(tmp_path / "evidence" / "final_run_2026-11-20_chain5")
    assert tool.evidence_folder(args, "chain7") == str(tmp_path / "evidence" / f"final_run_{today}_chain7")
    monkeypatch.setenv("FINAL_RUN_OUT", str(tmp_path / "elsewhere"))
    assert tool.evidence_folder(args, "sepolia") == str(tmp_path / "elsewhere")
    assert tool.evidence_folder(SimpleNamespace(out=str(tmp_path / "named")), "sepolia") == str(tmp_path / "named")


def test_a_run_start_never_takes_the_open_folder_of_a_trial_or_of_a_rehearsal_nor_the_reverse(tool, monkeypatch, tmp_path):
    """Decision D19 (choice 5): the trial is made before the final run, and its folder, final_run_<date>_trial_sepolia,
    can stay open (a start with --only does not reach the closing). Its name ends with _sepolia, and a start of the run
    takes a new final_run_<date>_sepolia; a start of the trial does not take an open folder of the run, also when both
    are of the same day; and a rehearsal and a run of the same local test chain do not take each other's folder."""
    monkeypatch.setattr(tool, "REPO", str(tmp_path))
    monkeypatch.delenv("FINAL_RUN_OUT", raising=False)
    args = SimpleNamespace(out=None)
    today = datetime.now().strftime("%Y-%m-%d")

    def folder(name):
        (tmp_path / "evidence" / name).mkdir(parents=True)
        (tmp_path / "evidence" / name / "run_state.json").write_text(json.dumps({"closed": False}))
        return str(tmp_path / "evidence" / name)
    trial = folder("final_run_2026-12-20_trial_sepolia")
    assert tool.evidence_folder(args, "sepolia") == str(tmp_path / "evidence" / f"final_run_{today}_sepolia")
    assert tool.evidence_folder(args, "trial_sepolia") == trial
    run = folder("final_run_2026-12-21_sepolia")
    assert tool.evidence_folder(args, "sepolia") == run and tool.evidence_folder(args, "trial_sepolia") == trial
    folder("final_run_2026-12-22_sepolia_trial")                      # a name of another form is no folder of the tool
    assert tool.evidence_folder(args, "sepolia") == run
    for name in ("final_run_2026-12-21_trial_sepolia", "final_run_2026-12-21_rehearsal_chain31337"):
        folder(name)
    assert tool.evidence_folder(args, "sepolia") == run                # the same day: still the folder of the run
    assert tool.evidence_folder(args, "trial_sepolia") == str(tmp_path / "evidence" / "final_run_2026-12-21_trial_sepolia")
    assert tool.evidence_folder(args, "chain31337") == str(tmp_path / "evidence" / f"final_run_{today}_chain31337")
    local = folder("final_run_2026-12-20_chain31337")
    assert tool.evidence_folder(args, "chain31337") == local
    assert tool.evidence_folder(args, "rehearsal_chain31337") == str(tmp_path / "evidence" / "final_run_2026-12-21_rehearsal_chain31337")


def test_run_is_continued_only_on_the_contracts_it_was_started_on(tool, listed, tmp_path):
    run = _run(tool, listed, tmp_path)
    run.token, run.verifier = SimpleNamespace(address="0x" + "11" * 20), SimpleNamespace(address="0x" + "22" * 20)
    run.same_contracts()                                              # the first start notes the contracts of the run
    run.save()
    again = _run(tool, listed, tmp_path)
    again.token, again.verifier = run.token, run.verifier
    again.same_contracts()                                            # the same contracts: the run is continued
    again.token = SimpleNamespace(address="0x" + "33" * 20)           # a new deployment of the token contract
    with pytest.raises(tool.Stop) as stopped:
        again.same_contracts()
    assert "started on other contracts" in str(stopped.value) and "--out" in str(stopped.value)
    assert "0x" + "11" * 20 in str(stopped.value) and "0x" + "33" * 20 in str(stopped.value)


# ---- the times the form is given ------------------------------------------------------------------------------------------

def test_windows_and_dates_of_birth_follow_the_time_of_the_chain(tool, listed):
    now = datetime(2026, 11, 17, 21, 15, 0)
    start, expiry = tool.window("now to now + 30 days", now)
    assert start == now - timedelta(seconds=60) and expiry == start + timedelta(days=30)   # started a minute before the block time
    start, expiry = tool.window("now to now + 290 seconds", now)
    assert (expiry - start).total_seconds() == 290 and start < now < expiry
    start, expiry = tool.window("now + 2 days to now + 30 days", now)
    assert start == now + timedelta(days=2) and expiry == now + timedelta(days=30)
    assert {c.get("window") for c in listed.about["consents"].values()} == {
        "now to now + 30 days", "now to now + 290 seconds", "now + 2 days to now + 30 days"}
    assert tool.eighteen_tomorrow(now) == date(2008, 11, 18)          # eighteen on the day after
    assert tool.eighteen_tomorrow(datetime(2028, 2, 28, 12, 0)) == date(2010, 3, 1)      # 29 February in a year that has none
    assert tool.next_midnight(now) == datetime(2026, 11, 18, 0, 0, 0)


def test_stage_two_and_three_wait_for_their_day_on_sepolia_and_say_when(tool, listed, tmp_path):
    run = _run(tool, listed, tmp_path)
    run.sepolia = True
    run.state["consents"] = {"KTR": "c-1", "L": "c-2"}
    run.record = lambda cid: {"transitions": [{"kind": "majority", "due": "2026-11-18T00:00:00", "done": False}]}
    run.trusted = lambda: {"time": datetime(2026, 11, 17, 23, 0, 0)}
    with pytest.raises(tool.Stop) as stopped:
        run.prepare_stage(2)
    assert str(stopped.value).startswith("Stage 2 is due after 2026-11-18 00:00")
    with pytest.raises(tool.Stop) as stopped:                         # stage 1 does not start an hour before midnight
        run.prepare_stage(1)
    assert str(stopped.value).startswith("Less than 90 minutes remain before midnight")
    run.trusted = lambda: {"time": datetime(2026, 11, 18, 0, 30, 0)}
    run.prepare_stage(2)                                              # after midnight the stage is due
    run.state["kept"]["transition_day"] = "2026-11-18"
    with pytest.raises(tool.Stop) as stopped:
        run.prepare_stage(3)
    assert "Stage 3 is due after 2026-11-19 00:00" in str(stopped.value) and "--same-day" in str(stopped.value)
    run.prepare_stage(3, same_day=True)
    run.trusted = lambda: {"time": datetime(2026, 11, 19, 0, 10, 0)}
    run.prepare_stage(3)
    assert run.state["time_moves"] == []                              # on Sepolia the time is never moved
    assert run.due_stage() == 1
    run.state["stages"] = {"1": {"ended": "x"}, "2": {"ended": "x"}}
    assert run.due_stage() == 3


def test_a_local_test_chain_mines_a_block_that_carries_the_moved_time(tool, listed, tmp_path):
    """A local test chain moves the time of its next block only (evm_increaseTime mines none): move_time mines one block
    at once (evm_mine), so that the latest block, whose time the application and the tool read, carries the moved time."""
    run = _run(tool, listed, tmp_path)
    run.sepolia, asked = False, []
    run.trusted = lambda: {"time": datetime(2026, 11, 17, 23, 0, 0)}

    def make_request(method, params):
        asked.append((method, params))
        return {"jsonrpc": "2.0", "id": 0, "result": None}
    run.w3 = SimpleNamespace(provider=SimpleNamespace(make_request=make_request))
    run.move_time(datetime(2026, 11, 18, 0, 5, 0), "the day of majority begins")
    assert asked == [("evm_increaseTime", [3902]), ("evm_mine", [])]
    assert [(m["seconds"], m["why"]) for m in run.state["time_moves"]] == [(3902, "the day of majority begins")]


# ---- the stores of the run are read, never written --------------------------------------------------------------------------

def test_tool_reads_the_vault_and_the_key_store_of_the_run_and_cannot_write_them(tool, listed, tmp_path):
    from services import data_vault, key_store
    from services.consent_service import create_consent
    app = tmp_path / "app"
    keys = key_store.KeyStore(str(app / "keystore" / "halah_keys.db"))
    vault = data_vault.DataVault(keys, str(app / "vault" / "halah_vault.db"))
    c = create_consent("did:patient:x", CLINICIAN, G, ["Observation", "Medication"], "Treatment",
                       (datetime.now() - timedelta(days=1)).isoformat(), (datetime.now() + timedelta(days=30)).isoformat())
    vault.seal(c, {"Observation": [{"value": 1}], "Medication": [{"value": 2}]})
    run = _run(tool, listed, tmp_path)
    kept = run.sealed_copy(c.consent_id)                              # the ciphertext as the file holds it, and no key
    assert sorted(kept) == ["Medication", "Observation"] and set(kept["Observation"]) >= {"ciphertext", "nonce", "key_id"}
    assert "key" not in kept["Observation"] and run.key_references(c.consent_id) == keys.key_ids(c.consent_id)
    assert run.destruction_record(c.consent_id) is None
    reader = run.read_only_vault()
    assert reader.modules(c.consent_id) == ["Medication", "Observation"] and reader.key_store.has_key(c.consent_id)
    with pytest.raises(sqlite3.OperationalError):                     # the connection is read-only: nothing can be deleted
        reader.delete(c.consent_id)
    with pytest.raises(sqlite3.OperationalError):
        reader.key_store.destroy(c.consent_id)
    assert vault.has_copy(c.consent_id) and keys.has_key(c.consent_id)
    # after the application has shredded the consent, the reader sees it and no kept blob opens
    vault.delete(c.consent_id)
    keys.destroy(c.consent_id)
    assert run.sealed_copy(c.consent_id) == {} and run.key_references(c.consent_id) == {}
    assert sorted(run.destruction_record(c.consent_id)["modules"]) == ["Medication", "Observation"]
    reader = run.read_only_vault()
    with pytest.raises(key_store.KeyDestroyedError):
        reader.key_store.decrypt(c.consent_id, "Observation", bytes.fromhex(kept["Observation"]["nonce"]), bytes.fromhex(kept["Observation"]["ciphertext"]))
    # a run without stores yet is read as an empty one
    assert _run(tool, listed, tmp_path / "new").read_only_vault().modules(c.consent_id) == []
    assert _run(tool, listed, tmp_path / "new").sealed_copy(c.consent_id) == {}


def test_request_path_on_a_copy_writes_to_the_ledger_of_the_tool_and_to_no_store(tool, treating_clinician_of):
    from database import audit_db, consent_db
    from services import commitment_service, data_vault, identity_service as ids, trigger_service
    from services.consent_service import create_consent
    from request_signing import submit_signed
    treating_clinician_of("did:patient:x")                            # Treatment needs the treating-clinician claim (D8)
    c = create_consent("did:patient:x", CLINICIAN, G, ["Observation"], "Treatment", (datetime.now() - timedelta(days=1)).isoformat(),
                       (datetime.now() + timedelta(days=30)).isoformat(), threshold=2, context="AU")
    commitment_service.commit_consent(c)
    for g in G:
        signature, address = ids.sign_consent_v2(g, c.consent_id, c.commitment)
        c.signatures.append(g)
        c.signature_data[g] = {"scheme": "EIP-712", "version": 2, "signer": address, "signature": signature}
    c.token_id = f"SBT-LOCAL-{c.consent_id[:8]}"
    ledger = tool.ToolLedger()
    trigger_service.add_trigger(c, "Hospital admission confirmed", attester_role="doctor", actor_did=c.patient_did,
                                actor_role="Patient", audit=ledger.log, save=tool.keep_nothing)
    before = len(audit_db.get())
    out = submit_signed(c, CLINICIAN, ["Observation"], "Treatment", audit=ledger, save=tool.keep_nothing)
    assert out["outcome"] == "DENIED" and out["deny_code"] == "AWAITING-TRIGGER" and out["failed_checks"] == ["VL"]
    # the rows of the request, the move into SUSPENDED included, are in the ledger of the tool
    assert [e["action"] for e in ledger.get()] == ["ADD_TRIGGER", "IDENTITY_VERIFICATION", "CONDITION_CHECK", "STATE_CHECK", "DATA_ACCESS"]
    assert all(e["ledger"] == "of the tool" for e in ledger.get())
    # and nothing reached the ledger, the consent store or the vault of the application
    assert len(audit_db.get()) == before and consent_db.get(c.consent_id) is None
    assert not data_vault.default_vault().has_copy(c.consent_id)


# ---- the application of the run, the parametrized tests in the summary ------------------------------------------------------

def test_application_of_the_run_is_started_without_the_file_watcher(tool, listed, tmp_path, monkeypatch):
    command = tool.application_command(18999)
    assert command[command.index("--server.fileWatcherType") + 1] == "none"
    assert command[command.index("--server.port") + 1] == "18999" and command[1:5] == ["-m", "streamlit", "run", "app.py"]
    started = []

    def process(args, **options):                                     # stands for the process of the application
        started.append(list(args))
        return SimpleNamespace(poll=lambda: None)
    monkeypatch.setattr(tool.subprocess, "Popen", process)
    monkeypatch.setattr(tool.urllib.request, "urlopen", lambda url, timeout=3: SimpleNamespace(status=200))
    url = _run(tool, listed, tmp_path).start_application({})
    (used,) = started                                                 # the run starts the application with that command
    assert used[used.index("--server.fileWatcherType") + 1] == "none" and url.endswith(used[used.index("--server.port") + 1])
    # --port: the application answers at the port that was named, so that a forwarded port stays the same at every start
    import socket
    with socket.socket() as free:
        free.bind(("127.0.0.1", 0))
        port = free.getsockname()[1]
    assert _run(tool, listed, tmp_path / "named").start_application({}, port) == f"http://127.0.0.1:{port}"
    assert started[-1][started[-1].index("--server.port") + 1] == str(port)
    with socket.socket() as taken:                                    # a port in use stops the start with a plain sentence
        taken.bind(("127.0.0.1", 0))
        with pytest.raises(tool.Stop, match="is in use: name another one with --port"):
            _run(tool, listed, tmp_path / "taken").start_application({}, taken.getsockname()[1])


FORWARDED = {"CODESPACES": "true", "CODESPACE_NAME": "sample-machine-0000",
             "GITHUB_CODESPACES_PORT_FORWARDING_DOMAIN": "app.github.dev"}


def test_on_a_cloud_machine_the_application_accepts_its_forwarded_address_and_the_tool_prints_it(tool, monkeypatch):
    """Decision Q7: on a cloud machine the command of the application adds exactly the address at which it forwards
    its port to server.corsAllowedOrigins, and nothing else (it still listens on 127.0.0.1, and the checks of the origin
    and of the XSRF token are not touched), and the text printed at every start names that address. On another machine
    neither appears, and the text is the one of localhost."""
    for name in FORWARDED:
        monkeypatch.delenv(name, raising=False)
    outside = tool.application_command(18999)
    assert tool.forwarded_origin(18999) is None and "--server.corsAllowedOrigins" not in outside
    assert tool.hand_reach(18999) == tool.HAND_REACH and "localhost" in tool.HAND_REACH
    assert not any("app.github.dev" in part for part in outside + [tool.HAND_REACH])

    for name, value in FORWARDED.items():
        monkeypatch.setenv(name, value)
    origin = "https://sample-machine-0000-18999.app.github.dev"
    command = tool.application_command(18999)
    assert tool.forwarded_origin(18999) == origin
    assert command == outside + ["--server.corsAllowedOrigins", origin]
    assert command[command.index("--server.address") + 1] == "127.0.0.1"
    assert not any(part.startswith(("--server.enableCORS", "--server.enableXsrfProtection")) for part in command)
    printed = tool.hand_reach(18999)
    assert origin in printed and "private" in printed and "--port 18999" in printed and "refused" not in printed

    for name in FORWARDED:                                            # one variable missing: no origin, the text of localhost
        monkeypatch.delenv(name)
        assert tool.forwarded_origin(18999) is None and tool.application_command(18999) == outside
        assert tool.hand_reach(18999) == tool.HAND_REACH
        monkeypatch.setenv(name, FORWARDED[name])
    # a name or a domain that is not a host name gives no origin: Streamlit compares the host name of an origin alone,
    # and in these two it would be attacker.example
    for name, value in (("CODESPACE_NAME", "attacker.example/x"), ("GITHUB_CODESPACES_PORT_FORWARDING_DOMAIN", "app.github.dev@attacker.example")):
        monkeypatch.setenv(name, value)
        assert tool.forwarded_origin(18999) is None and tool.application_command(18999) == outside
        monkeypatch.setenv(name, FORWARDED[name])


def test_parametrized_test_is_counted_by_its_cases_in_the_summary(tool, listed, tmp_path):
    name = "test_circuit_gives_no_proof_for_a_request_outside_the_consent"
    junit = tmp_path / "junit.xml"
    junit.write_text('<testsuites><testsuite>'
                     + "".join(f'<testcase classname="tests.test_zk_decision" name="{name}[{case}]"/>' for case in ("expired", "revoked", "role"))
                     + '<testcase classname="tests.test_zk_decision" name="test_request_outside_the_consent_is_refused_before_the_prover[expired]">'
                       '<failure/></testcase>'
                       '<testcase classname="tests.test_zk_decision" name="test_request_outside_the_consent_is_refused_before_the_prover[role]"/>'
                       '<testcase classname="tests.test_zk_decision" name="test_unknown_policy_terms_and_modules_are_refused"/>'
                       '</testsuite></testsuites>')
    results = tool.test_results(str(junit))
    assert tool.tests_of(listed.by_id["S7-02"], results) == [
        f"{name}: 3 passed, 0 failed", "test_request_outside_the_consent_is_refused_before_the_prover: 1 passed, 1 failed"]
    assert tool.tests_of(listed.by_id["S7-04"], results) == [f"{name}: 3 passed, 0 failed",
                                                             "test_unknown_policy_terms_and_modules_are_refused: passed"]
    # a test that has no case in the run is still named as missing, and a name that only begins alike is not counted
    assert tool.tests_of(listed.by_id["S7-02"], {f"tests/test_zk_decision.py::{name}_again[x]": "passed"})[0] == f"{name}: not in this run"
    row = [r for r in tool.summary_rows(listed.scenarios, {}, results) if r["scenario"] == "S7-02"][0]
    assert "not in this run" not in row["automated tests"]


# ---- a run that is continued ---------------------------------------------------------------------------------------------

class _Screens:
    """Stands for the screens of the application: each action adds the rows the application would add to the ledger
    `rows`, and a screenshot is an empty file. `fail` names the action after which the page does not come to rest."""

    def __init__(self, rows, folder, waiting=None, fail=None, error=TimeoutError):
        self.rows, self.folder, self.fail, self.error = rows, folder, fail, error
        self.waiting = {} if waiting is None else waiting             # consent -> its trigger still waits
        self.clicks = []
        self.p = SimpleNamespace(screenshot=lambda **kw: None)
        os.makedirs(folder, exist_ok=True)

    def row(self, consent_id, action, result, actor="did:hospital:001", scope=None, purpose=None, **metadata):
        self.rows.append({"event_id": f"e{len(self.rows) + 1}", "consent_id": consent_id, "action": action, "result": result,
                          "actor_did": actor, "scope": scope, "purpose": purpose, "metadata": metadata, "tx_hash": metadata.get("tx"),
                          "block_number": metadata.get("block"),
                          "timestamp": (datetime(2026, 11, 17, 10, 0, 0) + timedelta(seconds=len(self.rows))).isoformat()})

    def shot(self, name):
        if name:
            open(os.path.join(self.folder, f"{name}.png"), "w").close()

    def done(self, action):
        self.clicks.append(action)
        if self.fail == action:
            raise self.error("the page did not come to rest")

    def create(self, spec, shot_form=None, shot_done=None):
        consent_id = f"consent-{len(self.waiting) + 1}"
        self.waiting[consent_id] = bool(spec.get("trigger"))
        self.shot(shot_done)
        self.done("create")
        return consent_id

    def approve(self, consent_id, guardian, shot=None, signature=None, shot_request=None):
        self.row(consent_id, "SIGN_CONSENT", "SUCCESS", actor=guardian)
        if len([e for e in self.rows if e["consent_id"] == consent_id and e["action"] == "SIGN_CONSENT"]) == 2:
            self.row(consent_id, "MINT_SBT", "SUCCESS", actor="Blockchain", token_id=f"SBT-LOCAL-{consent_id[:8]}")
            # the times of the client of the chain, which the application keeps in the row of a confirmed mint (D27)
            self.row(consent_id, "ONCHAIN_MINT", "SUCCESS", actor="Blockchain", token_id=7, tx="0x" + "aa" * 32, block=9,
                     times={"submitted_at": 1794909601.0, "confirmed_at": 1794909613.0})
        self.done("approve")

    def request(self, consent_id, requester, scope, purpose, context, shot_before=None, shot_after=None):
        waits = self.waiting.get(consent_id, False)
        state = "SUSPENDED" if waits else "ACTIVE"
        self.row(consent_id, "CONDITION_CHECK", state, actor="System")
        self.row(consent_id, "STATE_CHECK", state, actor="System", lifecycle={"operation": "ACCESS"})
        if waits:
            self.row(consent_id, "DATA_ACCESS", "DENIED", actor=requester, scope=scope, purpose=purpose, context=context,
                     deny_code="AWAITING-TRIGGER", failed_checks=["VL"], modules_released=[], time_source="block-timestamp")
        else:
            self.row(consent_id, "DATA_ACCESS", "GRANTED", actor=requester, scope=scope, purpose=purpose, context=context,
                     deny_code=None, failed_checks=[], modules_released=list(scope), time_source="block-timestamp",
                     zk_proof_verified=True, proof_reference={"tx_hash": "0x" + "bb" * 32, "block_number": 11})
        self.shot(shot_after)
        self.done("request")

    def attest(self, consent_id, clinician, shot=None):
        if not self.waiting.get(consent_id):
            raise TimeoutError("no button 'Attest this event' on the page")     # the trigger is satisfied: the button is gone
        self.row(consent_id, "PRESENT_ATTESTATION", "SUCCESS", actor=clinician)
        self.waiting[consent_id] = False
        self.done("attest")
        self.shot(shot)


def _continued(tool, listed, folder, rows, **screens):
    """A start of the tool on the folder of a run, with the ledger `rows` and stand-in screens."""
    run = _run(tool, listed, folder)
    run.ledger = lambda: list(rows)
    run.trusted = lambda: {"time": datetime(2026, 11, 17, 10, 0, 0), "unix": 1794909600, "source": "block-timestamp"}
    run.screens = _Screens(rows, str(folder / "screens"), **screens)
    run.w3 = None                                                     # no chain: the stand-in mints have no receipt
    run.mint_receipt = lambda row: (None, "no chain in this test")    # nothing to read, and no pause between attempts
    run.verify_at_mint = lambda key, consent_id, row, receipt, name, unread=None: True   # stands for the check at the mint
    return run


def test_trigger_scenario_that_broke_off_after_the_attestation_is_completed_at_the_next_start(tool, listed, tmp_path):
    rows, waiting = [], {}
    first = _continued(tool, listed, tmp_path, rows, waiting=waiting, fail="attest")
    first.run_part(1, "S6-10", "", "s6_10")
    result = first.state["results"]["S6-10"]
    assert result["result"] == "ERROR" and result["message"] == "TimeoutError: the page did not come to rest"
    assert [(e["action"], e["result"]) for e in rows][-2:] == [("DATA_ACCESS", "DENIED"), ("PRESENT_ATTESTATION", "SUCCESS")]
    consent_id = first.state["consents"]["KTRG"]
    # the next start: nothing is edited by hand. The refused request and the attestation are read from the ledger
    again = _continued(tool, listed, tmp_path, rows, waiting=waiting)
    again.run_part(1, "S6-10", "", "s6_10")
    assert again.screens.clicks == ["request"]                        # one click: the request after the attestation
    result = again.state["results"]["S6-10"]
    assert result["result"] == "PASS" and result["differences"] == [] and again.state["consents"]["KTRG"] == consent_id
    assert result["observed"]["outcome"] == "DENIED then GRANTED" and result["observed"]["deny_code"] == "AWAITING-TRIGGER"
    assert result["observed"]["state"] == "SUSPENDED" and result["observed"]["second_outcome"] == "GRANTED"
    assert [e["result"] for e in rows if e["action"] == "DATA_ACCESS"] == ["DENIED", "GRANTED"]
    assert len([e for e in rows if e["action"] == "PRESENT_ATTESTATION"]) == 1 and "replaced" not in again.state
    # the picture of the refused request is the one of the first attempt, and no picture carries a wrong name
    assert "screens/S6-10_02_clinician_denied_awaiting_trigger.png" in result["evidence"]
    assert "screens/S6-10_04_clinician_granted_after_attestation.png" in result["evidence"]
    assert not [name for name in os.listdir(tmp_path / "screens") if "unexpected" in name]
    # the remark column says that the scenario was continued, and what was taken from the ledger
    row = [r for r in tool.summary_rows(listed.scenarios, again.state["results"]) if r["scenario"] == "S6-10"][0]
    assert row["result"] == "PASS" and "was run again after an attempt that broke off (TimeoutError: the page did not come to rest)" in row["remark"]
    assert "the request on KTRG was not made a second time" in row["remark"] and "the attestation was not made a second time" in row["remark"]


def test_trigger_scenario_issues_a_new_consent_when_the_old_one_cannot_show_it_any_more(tool, listed, tmp_path):
    rows, waiting = [], {}
    first = _continued(tool, listed, tmp_path, rows, waiting=waiting, fail="attest")
    first.run_part(1, "S6-10", "", "s6_10")
    old = first.state["consents"]["KTRG"]
    first.screens.request(old, "did:hospital:001", ["Observation"], "Treatment", "AU")     # two requests after the attestation,
    first.screens.request(old, "did:hospital:001", ["Observation"], "Treatment", "AU")     # made outside the scenario
    again = _continued(tool, listed, tmp_path, rows, waiting=waiting)
    again.run_part(1, "S6-10", "", "s6_10")
    result = again.state["results"]["S6-10"]
    new = again.state["consents"]["KTRG"]
    assert result["result"] == "PASS" and new != old and again.state["replaced"] == {"KTRG": [old]}
    assert again.screens.clicks == ["create", "approve", "approve", "request", "attest", "request"]
    assert [e["result"] for e in rows if e["action"] == "DATA_ACCESS" and e["consent_id"] == new] == ["DENIED", "GRANTED"]
    assert any(f"a new consent KTRG was issued in place of {old[:8]}" in note for note in result["notes"])


def test_screenshot_keeps_the_name_of_its_step_only_when_the_ledger_shows_that_outcome(tool, listed, tmp_path):
    rows = []
    run = _continued(tool, listed, tmp_path, rows)
    run.screens.create = lambda spec, shot_form=None, shot_done=None: "consent-1"       # a consent whose trigger does not wait
    run.run_part(1, "S6-10", "", "s6_10")
    result = run.state["results"]["S6-10"]
    assert result["result"] == "FAIL" and "message" not in result     # a wrong answer, not a step that broke off
    assert result["differences"] == ["the request on KTRG was GRANTED and the step S6-10_02_clinician_denied_awaiting_trigger "
                                     "expects DENIED. The screenshot is kept as screens/S6-10_02_clinician_denied_awaiting_trigger_unexpected.png."]
    names = os.listdir(tmp_path / "screens")
    assert "S6-10_02_clinician_denied_awaiting_trigger_unexpected.png" in names
    assert "S6-10_02_clinician_denied_awaiting_trigger.png" not in names
    assert "screens/S6-10_02_clinician_denied_awaiting_trigger_unexpected.png" in result["evidence"]
    assert "screens/S6-10_02_clinician_denied_awaiting_trigger.png" not in result["evidence"]
    assert result["observed"]["outcome"] == "GRANTED" and run.screens.clicks[-1] == "request"   # the scenario went no further
    # no later start makes the scenario again or issues another consent for it
    again = _continued(tool, listed, tmp_path, rows)
    again.run_part(1, "S6-10", "", "s6_10")
    assert again.state["results"]["S6-10"] == result and again.screens.clicks == [] and "replaced" not in again.state


def test_a_wrong_answer_that_an_attempt_left_behind_is_the_outcome_and_no_new_consent_hides_it(tool, listed, tmp_path):
    """S6-10 was stopped right after a request that was answered otherwise than expected: the next start reads that row and
    fails the scenario; it does not issue a new consent in its place."""
    rows = []
    run = _continued(tool, listed, tmp_path, rows)
    run.screens.create = lambda spec, shot_form=None, shot_done=None: "consent-1"       # a consent whose trigger does not wait
    run.issue("KTRG")
    run.screens.request("consent-1", run.did("did:hospital:001"), ["Observation"], "Treatment", "AU")
    run.screens.clicks.clear()
    run.run_part(1, "S6-10", "", "s6_10")
    result = run.state["results"]["S6-10"]
    assert result["result"] == "FAIL" and "was GRANTED (None)" in result["differences"][0], result
    assert run.screens.clicks == [] and "replaced" not in run.state and run.state["consents"]["KTRG"] == "consent-1"


def test_request_of_an_attempt_that_broke_off_is_not_made_a_second_time(tool, listed, tmp_path):
    for error in (TimeoutError, KeyboardInterrupt):                   # the page did not answer, or the tool was stopped
        folder = tmp_path / error.__name__
        rows = []
        first = _continued(tool, listed, folder, rows, fail="request", error=error)
        first.state["consents"]["K22"] = "consent-9"
        if error is KeyboardInterrupt:
            with pytest.raises(KeyboardInterrupt):
                first.run_part(1, "S6-01", "", "s6_01")
        else:
            first.run_part(1, "S6-01", "", "s6_01")
            assert first.state["results"]["S6-01"]["result"] == "ERROR"
        assert [e["result"] for e in rows if e["action"] == "DATA_ACCESS"] == ["GRANTED"]       # the release was made and recorded
        again = _continued(tool, listed, folder, rows)
        again.run_part(1, "S6-01", "", "s6_01")
        result = again.state["results"]["S6-01"]
        assert again.screens.clicks == [] and len([e for e in rows if e["action"] == "DATA_ACCESS"]) == 1    # one release, not two
        assert result["result"] == "PASS" and result["transactions"] == ["0x" + "bb" * 32] and result["blocks"] == [11]
        assert any("the request on K22 was not made a second time" in note for note in result["notes"])
        assert any("the tool was stopped while it ran" in note for note in result["notes"]) == (error is KeyboardInterrupt)
        assert set(again.state["added"]["S6-01"]) == {e["event_id"] for e in rows} and "running" not in again.state
        # a later part with the same request is a new request: it is clicked
        again.run_part(1, "S6-16", "", "s6_01")
        assert again.screens.clicks == ["request"]


# ---- the transition and the revocation of the case study (decision D15) ---------------------------------------------------

def _blob(consent_id, module):
    """The sealed copy of one module as the vault file holds it: ciphertext, nonce and key reference, and no key."""
    return {"consent_id": consent_id, "module": module, "ciphertext": "ab" * 16, "nonce": "cd" * 12, "key_id": f"{consent_id}-{module}"}


class _CaseStudy:
    """The stores and the ledger of a run as CS-07 and CS-09 read them. `copies` (consent -> module -> blob) stands for
    the vault file, `keys` (consent -> module -> key reference) for the key store file, `rows` for the ledger, and
    `successor` for the record of L once the take-over has re-issued it."""

    def __init__(self, layan):
        self.layan, self.rows, self.successor, self.retained = layan, [], None, []
        self.copies = {"c-L": {m: _blob("c-L", m) for m in ("Medication", "Observation")}}
        self.keys = {"c-L": {m: f"c-L-{m}" for m in ("Medication", "Observation")}}

    def start(self, tool, listed, folder, take_over=None, read=None):
        run = _continued(tool, listed, folder, self.rows)
        if not self.rows:
            run.screens.row("c-L", "ONCHAIN_MINT", "SUCCESS", actor="Blockchain", token_id=7, tx="0x" + "c0" * 32, block=5)
        run.state["consents"]["L"] = "c-L"
        run.sealed_copy = lambda consent_id: dict(self.copies.get(consent_id, {}))
        run.key_references = lambda consent_id: dict(self.keys.get(consent_id, {}))
        run.record = lambda consent_id: {"consent_id": consent_id, "revoked": False}       # as before CS-09 revokes
        run.consent = lambda consent_id: SimpleNamespace(consent_id=consent_id, successor_id=self.successor if consent_id == "c-L" else None)
        keep = run.retain
        run.retain = lambda key: self.retained.append(key) or keep(key)
        run.take_over = take_over or self.take_over(run)
        run.token = SimpleNamespace(contract=SimpleNamespace(functions=SimpleNamespace(checkValid=lambda number: number == 9)),
                                    check_valid=lambda number: False)
        run.read = read or (lambda label, function, **more: function)
        return run

    def take_over(self, run, destroys=True):
        """What the take-over of the application leaves in the ledger and in the stores (execute_transition). With
        `destroys`, a first call whose revoke failed (REVOKE-PENDING) and a second call that closes the transition and
        destroys no key, since the first destroyed them all; else a destruction that failed and a seal that failed."""
        def take_over(key, shot_before, shot_after):
            if self.successor is None:
                self.successor = "c-L2"
                run.screens.row("c-L2", "ONCHAIN_MINT", "SUCCESS", actor="Blockchain", token_id="SBT-9", tx="0x" + "c2" * 32, block=20)
                if destroys:
                    shredded = {"consent_id": "c-L", "modules_deleted": sorted(self.copies.pop("c-L")), "copies_remaining": 0,
                                "keys_destroyed": 2, "key_ids": sorted(self.keys.pop("c-L").values()), "keys_remaining": 0,
                                "shredded": True}
                    self.copies["c-L2"] = {m: _blob("c-L2", m) for m in ("Medication", "Observation")}
                    run.screens.row("c-L", "CAPACITY_TRANSITION", "REVOKE-PENDING", actor="System", reason="REVOKE-FAILED", shredded=shredded)
                    run.screens.row("c-L", "ONCHAIN_REVOKE", "SUCCESS", actor="Blockchain", tx="0x" + "c1" * 32, block=21)
                    run.screens.row("c-L", "CAPACITY_TRANSITION", "SUCCESS", actor="System",
                                    shredded=dict(shredded, modules_deleted=[], keys_destroyed=0))
                else:
                    run.screens.row("c-L", "CAPACITY_TRANSITION", "REVOKE-PENDING", actor="System", reason="SHRED-FAILED",
                                    shredded={"consent_id": "c-L", "shredded": False, "error": "the vault does not answer"})
            run.state["consents"]["L2"] = self.successor
            mine = lambda consent_id, action: [e for e in self.rows if (e["consent_id"], e["action"], e["result"]) == (consent_id, action, "SUCCESS")]
            old = SimpleNamespace(consent_id="c-L", successor_id=self.successor, revoked=True)
            new = SimpleNamespace(consent_id=self.successor, patient_did=self.layan, guardian_dids=[self.layan], threshold=1,
                                  commitment="0x" + "11" * 32, signature_data={self.layan: {"version": 2}})
            revoke = mine("c-L", "ONCHAIN_REVOKE")
            transition = [e for e in self.rows if (e["consent_id"], e["action"]) == ("c-L", "CAPACITY_TRANSITION")]
            return old, new, mine("c-L2", "ONCHAIN_MINT")[-1], (revoke[-1] if revoke else None), transition[-1]
        return take_over

    def revocation(self, tool, listed, folder):
        """A start of the tool for CS-09: Layan's revocation of L2, and the proof and the chain around it, stand in."""
        run = self.start(tool, listed, folder)
        run.state["consents"]["L2"] = "c-L2"
        run.kept_record = lambda key: SimpleNamespace(consent_id="c-L2")
        run.tolerance = lambda: 264
        run.prove = lambda consent, **request: {"proof": "kept before the revocation", "publicSignals": ["0"] * 7}
        run.root_changed = lambda proof: {"waited_s": 0, "revocation_root_on_chain": "2"}
        run.refused_proof = lambda label, proof, expect, signals=None: {          # the refused verification of decision D20
            "sent": True, "status": 0, "tx_hash": "0x" + "c9" * 32, "reason": expect, "reason_at_block": expect}

        def patient_revoke(key, shot_before, shot_after, while_waiting=None, limit=None):
            self.copies.pop("c-L2", None)
            self.keys.pop("c-L2", None)
            return ({"result": "SUCCESS", "metadata": {"revocation": "REVOKED", "revoker_role": "Patient"}}, {"result": "SUCCESS"}, "1", "2", 9)
        run.patient_revoke = patient_revoke
        run.revocation_evidence = lambda key, retained=None: {      # counts the blobs as revocation_service does
            "deletion": True, "unintelligibility": True, "link_deleted": True,
            "retained_blobs_tested": len(retained or {}), "retained_blobs_opened": []}
        return run


def _kept(folder, key):
    with open(folder / "app" / "retained" / f"{key}.json", encoding="utf-8") as f:
        return json.load(f)


def test_copy_of_l_is_kept_once_before_the_transition_and_its_rows_record_the_destruction(tool, listed, tmp_path, monkeypatch):
    """CS-07 (decision D15): the ciphertext of L is kept before the take-over only while L has no successor and nothing
    of it is kept yet, so a continued run never writes over it. The CAPACITY_TRANSITION rows of the transition together
    record the destruction: a second call after REVOKE-PENDING that destroys no key is part of it."""
    from services import state_service
    monkeypatch.setattr(state_service, "lifecycle_state", lambda consent, now: "ACTIVE")
    case = _CaseStudy(listed.by_id["CS-07"]["expected_check"]["successor_guardians"][0])
    before = dict(case.copies["c-L"])
    os.makedirs(tmp_path / "app" / "retained")
    with open(tmp_path / "app" / "retained" / "L.json", "w") as f:  # an empty copy, as the tool once wrote over it
        f.write("{}")

    def no_page(key, shot_before, shot_after):
        raise TimeoutError("the page did not come to rest")
    # the first start keeps the copy, since the file holds nothing, and breaks off before the take-over
    case.start(tool, listed, tmp_path, take_over=no_page).run_part(2, "CS-07", "", "cs_07")
    assert case.retained == ["L"] and _kept(tmp_path, "L") == before and case.successor is None

    def no_chain(label, function, **more):
        raise TimeoutError("the chain did not answer")
    # the next start: the copy is kept already and is not taken again; the take-over is made and the read breaks off
    run = case.start(tool, listed, tmp_path, read=no_chain)
    run.run_part(2, "CS-07", "", "cs_07")
    assert run.state["results"]["CS-07"]["result"] == "ERROR" and case.retained == ["L"] and case.successor == "c-L2"
    assert "c-L" not in case.copies and "c-L" not in case.keys
    # the start after it: L has its successor, so nothing is kept again, and the copy kept before the transition stays
    run = case.start(tool, listed, tmp_path)
    run.run_part(2, "CS-07", "", "cs_07")
    result = run.state["results"]["CS-07"]
    assert case.retained == ["L"] and _kept(tmp_path, "L") == before
    assert result["result"] == "PASS" and result["differences"] == []
    assert [e["metadata"]["shredded"]["keys_destroyed"] for e in case.rows if e["action"] == "CAPACITY_TRANSITION"] == [2, 0]
    checks = result["observed"]["checks"]
    assert checks["the transition records the destruction of the copy of L and its keys"] is True
    assert checks["no copy and no key of L remain right after"] is True and checks["L2 is sealed from the source record"] is True


def test_transition_that_did_not_destroy_the_copy_of_l_or_seal_l2_fails_cs_07(tool, listed, tmp_path, monkeypatch):
    from services import state_service
    monkeypatch.setattr(state_service, "lifecycle_state", lambda consent, now: "ACTIVE")
    case = _CaseStudy(listed.by_id["CS-07"]["expected_check"]["successor_guardians"][0])
    run = case.start(tool, listed, tmp_path)
    run.take_over = case.take_over(run, destroys=False)
    run.run_part(2, "CS-07", "", "cs_07")
    result = run.state["results"]["CS-07"]
    assert result["result"] == "FAIL" and _kept(tmp_path, "L") == case.copies["c-L"]
    assert {"check failed: the transition records the destruction of the copy of L and its keys",
            "check failed: no copy and no key of L remain right after",
            "check failed: L2 is sealed from the source record"} <= set(result["differences"])


@pytest.mark.parametrize("closing", ["REVOKE-PENDING", "SUCCESS"])
def test_take_over_by_hand_waits_for_the_row_that_closes_the_transition_not_for_the_successor_alone(tool, listed, tmp_path,
                                                                                                    closing):
    """CS-07 by hand (decision D15, approved review fix): execute_transition stores the successor of L before it seals L2,
    destroys the copy of L and its keys, revokes the old token and writes the CAPACITY_TRANSITION row that closes the
    call. The wait of the hand step ends at that row (SUCCESS, or REVOKE-PENDING while the revoke is outstanding), never
    at the successor alone, so CS-07 does not read the ledger before the transition is recorded. The tool looks at the
    application after each of its steps, in the order of execute_transition."""
    rows, record = [], {"successor_id": None}
    run = _continued(tool, listed, tmp_path, rows)
    run.state["consents"]["L"] = "c-L"
    layan = listed.about["consents"]["L"]["patient"]
    assert run.parties.by_hand(layan)                                 # Layan signs by hand in the run
    run.url, run.current = "http://127.0.0.1:8501", "CS-07"
    run.consent = lambda consent_id: SimpleNamespace(consent_id=consent_id,
                                                     successor_id=record["successor_id"] if consent_id == "c-L" else None)
    run.screens.my_consents = lambda patient, shot=None: run.screens.shot(shot)
    run.screens.row("c-L", "ONCHAIN_MINT", "SUCCESS", actor="Blockchain", token_id=7)
    run.token = SimpleNamespace(check_valid=lambda number: False)     # the chain shows the old token revoked
    said, looks, second = [], [], []
    run.say = said.append

    def completed(patient, shot_before=None, shot_after=None):        # the second click, which the application offers for it
        second.append((patient, shot_before))
        run.screens.row("c-L", "ONCHAIN_REVOKE", "SUCCESS", actor="Blockchain")
        run.screens.row("c-L", "CAPACITY_TRANSITION", "SUCCESS", actor="System")
        run.screens.shot(shot_after)
    run.screens.take_over = completed
    steps = [lambda: run.screens.row("c-L", "CAPACITY_TRANSITION", "REJECTED", actor="System", reason="PATIENT-SIGNATURE-INVALID"),
             lambda: record.update(successor_id="c-L2"),             # the successor is stored with L: not the end yet
             lambda: run.screens.row("c-L2", "SIGN_CONSENT", "SUCCESS", actor=layan),
             lambda: run.screens.row("c-L", "ONCHAIN_REVOKE", "SUCCESS" if closing == "SUCCESS" else "FAILED", actor="Blockchain"),
             lambda: run.screens.row("c-L", "CAPACITY_TRANSITION", closing, actor="System",
                                     **({} if closing == "SUCCESS" else {"reason": "REVOKE-FAILED", "error": "nonce too low"}))]

    def wait(what, read, seconds):                                    # the application takes one step between two looks
        for step in steps:
            step()
            looks.append(bool(read()))
            if looks[-1]:
                return True
        raise RuntimeError(f"waited {seconds} seconds for {what}")
    run.wait = wait
    old, new, mint, revoke, transition = run.take_over("L", "CS-07_01_patient_majority_reached", "CS-07_02_patient_reissued_on_chain")
    assert looks == [False, False, False, False, True]               # the successor alone did not end the wait
    assert old.successor_id == "c-L2" and transition["result"] == "SUCCESS" and run.state["consents"]["L2"] == "c-L2"
    # a transition left at REVOKE-PENDING is completed by one more click without a signature, its row stays, and a remark says so
    assert second == ([] if closing == "SUCCESS" else [(layan, None)])
    assert [e["result"] for e in rows if e["action"] == "CAPACITY_TRANSITION"] == (
        ["REJECTED", "SUCCESS"] if closing == "SUCCESS" else ["REJECTED", "REVOKE-PENDING", "SUCCESS"])
    notes = run.state["results"]["CS-07"]["notes"]
    assert any("was refused or failed before it was recorded" in n and "CAPACITY_TRANSITION REJECTED PATIENT-SIGNATURE-INVALID (row e2)" in n
               for n in notes)                                        # the first click, which was refused, is named as well
    assert not run.state["observed"].get("CS-07")                     # a click before the signature is no wrong answer
    assert len([n for n in notes if "the take-over of L was left at REVOKE-PENDING (REVOKE-FAILED: nonce too low)" in n]) == len(second)
    assert run.state["hand_steps"][-1]["party"] == layan and run.state["hand_steps"][-1]["recorded_at"]
    assert any("recorded the end of the transition (its CAPACITY_TRANSITION row SUCCESS, or REVOKE-PENDING" in line
               for line in said)


# what the application writes for L2 after its record says revoked, by the second at which it comes
REVOKED_ROW = ("REVOKE_CONSENT", "SUCCESS", {"revocation": "REVOKED"})
FAILED_FIRST = [("ONCHAIN_REVOKE", "FAILED", {"error": "no receipt"}), REVOKED_ROW]
REVOKE_ROWS = {"confirmed": {6: [("ONCHAIN_REVOKE", "SUCCESS", {}), REVOKED_ROW]},
               "retried": {6: FAILED_FIRST, 20: [("ONCHAIN_REVOKE", "SUCCESS", {})]},
               "no token": {2: [("REVOKE_CONSENT", "SUCCESS", {"revocation": "REVOKED", "onchain": {"status": "NOT_APPLICABLE"}})]},
               "no row": {}, "failed": {6: FAILED_FIRST}}


@pytest.mark.parametrize("continued", [False, True])
@pytest.mark.parametrize("case, ends, missing", [
    ("confirmed", 6, None), ("retried", 20, None), ("no token", 2, None),
    ("no row", None, "the ledger holds no REVOKE_CONSENT row SUCCESS and no ONCHAIN_REVOKE row"),
    ("failed", None, "the ledger holds no confirmed ONCHAIN_REVOKE row (the last one is FAILED: no receipt)")])
def test_revocation_by_hand_is_read_once_its_rows_are_written_and_the_bound_names_what_is_missing(
        tool, listed, tmp_path, monkeypatch, case, ends, missing, continued):
    """A revocation by hand: the record says revoked before the on-chain revoke is submitted, and its rows come after the
    receipt, or after a retry. The tool waits for them, on a continued run whose record is revoked already as well, and
    reads the root after them. A revocation without a token has no ONCHAIN_REVOKE row, and none is waited for. After
    REVOKE_WAIT seconds the step ends with what the ledger still misses. A clock of the test stands in for the time."""
    rows, clock, said, record = [], {"now": 0}, [], {"revoked": continued}
    run = _continued(tool, listed, tmp_path, rows)
    layan = listed.about["consents"]["L"]["patient"]
    assert run.parties.by_hand(layan)                                 # Layan signs by hand in the run
    run.state["consents"]["L2"], run.url, run.current, run.say = "c-L2", "http://127.0.0.1:8501", "CS-09", said.append
    run.state["kept"].update({"root_before_L2": "111"} if continued else {})
    run.screens.row("c-L2", "ONCHAIN_MINT", "SUCCESS", actor="Blockchain", token_id="SBT-9")
    run.screens.row("c-L2", "REVOKE_CONSENT", "DENIED", actor=layan)  # a first request that was refused does not count
    run.screens.my_consents = lambda patient, shot=None: run.screens.shot(shot)
    run.record = lambda consent_id: dict(record)
    confirmed = lambda: any((e["action"], e["result"]) == ("ONCHAIN_REVOKE", "SUCCESS") for e in rows)
    run.token = SimpleNamespace(revocation_root=lambda: 222 if confirmed() else 111)

    def sleep(seconds):
        clock["now"] += seconds
        record.update(revoked=True)                                   # Layan has clicked Revoke
        for action, result, metadata in REVOKE_ROWS[case].get(clock["now"], []):
            run.screens.row("c-L2", action, result, **metadata)
    monkeypatch.setattr(tool, "time", SimpleNamespace(time=lambda: clock["now"], sleep=sleep))
    if missing:
        with pytest.raises(RuntimeError, match=re.escape(missing)):
            run.patient_revoke("L2", None, None)
        assert clock["now"] == tool.REVOKE_WAIT + (0 if continued else 1)       # Layan's click came at the first second
    else:
        revoke, onchain, before, after, number = run.patient_revoke("L2", None, None)
        assert clock["now"] == ends and (before, number) == ("111", 9) and revoke["result"] == "SUCCESS"
        assert (onchain, after) == (None, "111") if case == "no token" else (onchain["result"], after) == ("SUCCESS", "222")
    assert len([line for line in said if f"waits at most {tool.REVOKE_WAIT} seconds for its confirmed on-chain revoke" in line]) == 1


@pytest.mark.parametrize("missing", ["L", "L2", None])
def test_revocation_of_l2_passes_only_with_copies_of_both_consents_kept_from_before(tool, listed, tmp_path, missing):
    """CS-09 (decision D15): the copy of L kept at CS-07 and the copy of L2 kept before its revocation are both needed.
    An empty copy of L, as the tool once wrote over it at CS-09, gave a PASS on the blobs of L2 alone."""
    case = _CaseStudy("did:patient:layan")
    case.successor = "c-L2"
    held = case.copies.pop("c-L")                                     # destroyed at the transition, with its keys
    case.keys.pop("c-L")
    kept_l = {} if missing == "L" else held
    case.copies["c-L2"] = {} if missing == "L2" else {m: _blob("c-L2", m) for m in ("Medication", "Observation")}
    os.makedirs(tmp_path / "app" / "retained")
    with open(tmp_path / "app" / "retained" / "L.json", "w") as f:
        json.dump(kept_l, f)
    run = case.revocation(tool, listed, tmp_path)
    run.run_part(3, "CS-09", "", "cs_09")
    result = run.state["results"]["CS-09"]
    assert case.retained == ["L2"] and _kept(tmp_path, "L") == kept_l          # the copy of L is read, never written
    with open(tmp_path / "service" / "CS-09.json") as f:
        service = json.load(f)
    if missing is None:
        assert result["result"] == "PASS" and result["differences"] == []
        assert service["blobs_kept"] == ["L2:Medication", "L2:Observation", "L:Medication", "L:Observation"]
    else:
        assert result["result"] == "FAIL" and result["differences"] == ["check failed: copies of both consents were kept from before"]


def test_copy_of_k22_kept_before_its_revocation_is_not_written_over_by_a_continued_run(tool, listed, tmp_path):
    """S6-20 (decision D15, approved review fix): the sealed copy and the record of K22 are kept before the patient's revocation
    only while nothing of them is kept yet (the file is absent or empty), as CS-07 keeps L. A continued run after the
    revocation, which finds no copy and no opening any more, never writes them over those kept before it."""
    rows, retained = [], []
    copies = {"c-K22": {m: _blob("c-K22", m) for m in ("Medication", "Observation")}}
    records = {"c-K22": {"consent_id": "c-K22", "revoked": False, "commitment_opening": {"blinding": "7"}}}
    before = copy.deepcopy(copies["c-K22"])

    def snapshot():                                                   # the record of K22 kept before its revocation
        with open(tmp_path / "app" / "snapshots" / "K22_record_before_revocation.json", encoding="utf-8") as f:
            return json.load(f)

    def start(revocation):
        run = _continued(tool, listed, tmp_path, rows)
        run.state["consents"]["K22"] = "c-K22"
        run.sealed_copy = lambda consent_id: dict(copies.get(consent_id, {}))
        run.record = lambda consent_id: dict(records[consent_id])
        keep = run.retain
        run.retain = lambda key: retained.append(key) or keep(key)
        run.patient_revoke = revocation
        run.token = SimpleNamespace(contract=SimpleNamespace(functions=SimpleNamespace(checkValid=lambda number: False)))
        run.read = lambda label, function, **more: function
        return run

    def revoked_then_broke_off(key, shot_before, shot_after, while_waiting=None, limit=None):
        copies.pop("c-K22")                                            # the revocation deletes the copy and the opening
        records["c-K22"].update(revoked=True, commitment_opening=None)
        raise TimeoutError("the page did not come to rest")

    def revoked_before(key, shot_before, shot_after, while_waiting=None, limit=None):
        assert records["c-K22"]["revoked"]                            # a continued run does not revoke a second time
        return {"result": "SUCCESS", "metadata": {"revocation": "REVOKED", "revoker_role": "Patient"}}, {"result": "SUCCESS"}, "1", "2", 7
    os.makedirs(tmp_path / "app" / "retained")
    with open(tmp_path / "app" / "retained" / "K22.json", "w") as f:  # an empty copy: nothing is kept yet
        f.write("{}")
    first = start(revoked_then_broke_off)
    first.run_part(1, "S6-20", "", "s6_20")
    assert first.state["results"]["S6-20"]["result"] == "ERROR" and retained == ["K22"] and _kept(tmp_path, "K22") == before
    assert snapshot()["commitment_opening"] == {"blinding": "7"}
    # the next start: K22 is revoked, the vault holds no copy of it and its record no opening; nothing is kept again
    again = start(revoked_before)
    again.run_part(1, "S6-20", "", "s6_20")
    assert again.state["results"]["S6-20"]["result"] != "ERROR" and retained == ["K22"]      # the attempt runs to its end
    assert _kept(tmp_path, "K22") == before and snapshot()["commitment_opening"] == {"blinding": "7"}


# ---- the closing evidence --------------------------------------------------------------------------------------------------

def test_closing_makes_the_verification_again_when_the_ledger_has_grown_since_the_last_one(tool, listed, tmp_path):
    rows = [{"event_id": "e1", "consent_id": "c-1", "action": "CREATE_CONSENT", "result": "SUCCESS", "timestamp": "2026-11-17T10:00:00"}]
    verified = []

    def start():
        run = _continued(tool, listed, tmp_path, rows)
        run.state["consents"].update({"L": "c-1", "L2": "c-2"})
        run.screens.audit = lambda consent_id, shot=None: run.screens.shot(shot)
        run.screens.p = SimpleNamespace(get_by_text=lambda text, exact=False: SimpleNamespace(scroll_into_view_if_needed=lambda: None),
                                        screenshot=lambda **kw: None)

        def verify_poc():                                             # stands for the verification tool: it reports what it read
            verified.append(len(rows))
            text = f"Audit ledger: {len(rows)} events\nRESULT: ALL CHECKS PASSED\n"
            with open(run.path("verification", "verify_poc.txt"), "w") as f:
                f.write(text)
            return 0, text
        run.verify_poc = verify_poc
        run.export_chain = lambda ledger: []
        # no chain in this test, nor its events, which the linkage reads
        run.check_mints = run.measure_submit_confirmation = run.measure_linkage = run.measure_gas = lambda *a: None
        run.export_request_path = lambda ledger: None                 # nor its events
        run.write_readme = lambda *a, **kw: None
        return run
    run = start()
    run.close(with_tests=False)
    assert verified == [1] and run.state["results"]["CS-13"]["result"] == "PASS" and run.state["verified_rows"] == 1
    # a scenario is run after the closing, and the closing is made again: the verification covers the new rows
    rows.append({"event_id": "e2", "consent_id": "c-9", "action": "ONCHAIN_MINT", "result": "SUCCESS", "timestamp": "2026-11-17T10:05:00"})
    run = start()
    run.close(with_tests=False)
    assert verified == [1, 2] and run.state["verified_rows"] == 2 and run.state["results"]["CS-13"]["result"] == "PASS"
    assert "Audit ledger: 2 events" in open(tmp_path / "verification" / "verify_poc.txt").read()
    with open(tmp_path / "ledger" / "audit_ledger.json") as f:
        assert len(json.load(f)) == 2                                 # the export and the verification are of the same ledger
    assert any("made again: the ledger holds 2 rows, and the verification before covered 1" in note
               for note in run.state["results"]["CS-13"]["notes"])
    # a closing over the same ledger does not run it a second time
    run = start()
    run.close(with_tests=False)
    assert verified == [1, 2]
    # a verification that fails over the grown ledger is the result of CS-13
    rows.append({"event_id": "e3", "consent_id": "c-9", "action": "ONCHAIN_REVOKE", "result": "SUCCESS", "timestamp": "2026-11-17T10:06:00"})
    run = start()
    run.verify_poc = lambda: (1, "RESULT: SOME CHECKS FAILED\n")
    run.close(with_tests=False)
    assert run.state["results"]["CS-13"]["result"] == "FAIL" and run.state["verified_rows"] == 3


# ---- the end of a start: the test suite, the time source of the decisions -----------------------------------------------

def _closing(tool, listed, folder, rows, suite="467 passed, 4 skipped, 7 warnings in 404.12s (0:06:44) | 404 s"):
    """A start of the tool that makes the closing evidence over the ledger `rows`, with stand-ins for the screens, the
    verification tool, the chain and the test suite (`suite` is its one line)."""
    run = _continued(tool, listed, folder, rows)
    run.state["consents"].update({"L": "c-1", "L2": "c-2"})
    run.screens.audit = lambda consent_id, shot=None: run.screens.shot(shot)
    run.screens.p = SimpleNamespace(get_by_text=lambda text, exact=False: SimpleNamespace(scroll_into_view_if_needed=lambda: None),
                                    screenshot=lambda **kw: None)
    run.verify_poc = lambda: (0, "RESULT: ALL CHECKS PASSED\n")
    run.export_chain = lambda ledger: []
    # no chain in these tests, nor its events, which the linkage reads
    run.check_mints = run.measure_submit_confirmation = run.measure_linkage = run.measure_gas = lambda *a: None
    run.export_request_path = lambda ledger: None                     # nor its events
    run.run_tests = lambda: (suite, {})
    run.chain_id, run.sepolia = 5, False
    run.token, run.verifier = SimpleNamespace(address="0x" + "11" * 20), SimpleNamespace(address="0x" + "22" * 20)
    for stage in ("1", "2", "3"):
        run.state["stages"][stage] = {"started": "2026-11-17T10:00:00", "ended": "2026-11-17T11:00:00"}
    return run


def _decision(event_id, action, source, consent_id="c-1"):
    metadata = {"time_source": source} if action == "DATA_ACCESS" else {"time": {"source": source, "unix": 1794909600}}
    return {"event_id": event_id, "consent_id": consent_id, "action": action, "result": "DENIED" if action == "DATA_ACCESS" else "ACTIVE",
            "timestamp": "2026-11-17T10:00:00", "metadata": metadata}


def test_end_of_a_start_names_a_failed_test_suite_and_returns_one(tool, listed, tmp_path):
    assert tool.suite_failed("467 passed, 4 skipped, 7 warnings in 404.12s (0:06:44) | 404 s") is False
    for line in ("1 failed, 466 passed, 4 skipped, 7 warnings in 404.31s (0:06:44) | 405 s", "5 failed, 383 passed, 92 skipped in 211.02s | 211 s",
                 "3 passed, 1 error in 2.11s | 2 s", "2 errors in 1.50s | 2 s", "no result line (exit code 2) | 3 s", "", None):
        assert tool.suite_failed(line) is True
    rows = [_decision("e1", "STATE_CHECK", "block-timestamp"), _decision("e2", "DATA_ACCESS", "block-timestamp")]
    # every scenario passed and one test of the suite failed: the last lines say so, and the exit code is 1
    run = _closing(tool, listed, tmp_path / "failed", rows, suite="1 failed, 466 passed, 4 skipped, 7 warnings in 404.31s (0:06:44) | 405 s")
    counts = dict(run.close(), **{"FAIL": 0, "ERROR": 0})
    said = []
    assert tool.end_of_run(run, counts, 58, closing=True, say=said.append) == 1
    assert said[0].startswith("Scenarios: ") and said[-1] == f"Summary: {tmp_path / 'failed' / 'summary' / 'summary.md'}"
    assert said[1] == ("Automated test suite: 1 failed, 466 passed, 4 skipped, 7 warnings in 404.31s (0:06:44) | 405 s. "
                       "THE SUITE DID NOT PASS: see tests/pytest.txt in the evidence folder.")
    # a suite that gave no result line fails the start as well
    run.state["tests"] = "no result line (exit code 2) | 3 s"
    assert tool.end_of_run(run, counts, 58, closing=True, say=said.append) == 1
    # the same closing with a suite that passed: 0, and the line of the suite is printed
    run = _closing(tool, listed, tmp_path / "passed", rows)
    counts = dict(run.close(), **{"FAIL": 0, "ERROR": 0})
    said = []
    assert tool.end_of_run(run, counts, 58, closing=True, say=said.append) == 0
    assert said[1] == "Automated test suite: 467 passed, 4 skipped, 7 warnings in 404.12s (0:06:44) | 404 s."
    assert said[2] == "Time source of the decisions: the 2 STATE_CHECK and DATA_ACCESS rows of the ledger name the block timestamp."
    # a start that made no closing does not judge the suite, and a failed scenario still gives 1
    said = []
    assert tool.end_of_run(run, counts, 58, closing=False, say=said.append) == 0 and not any("test suite" in line for line in said)
    assert tool.end_of_run(run, dict(counts, FAIL=1), 58, closing=False, say=said.append) == 1


def test_closing_fails_the_run_when_a_decision_was_not_taken_at_the_block_timestamp(tool, listed, tmp_path):
    rows = [_decision("e1aaaaaaaa", "STATE_CHECK", "block-timestamp"), _decision("e2bbbbbbbb", "DATA_ACCESS", "block-timestamp"),
            _decision("e3cccccccc", "STATE_CHECK", "system-clock-fallback", "c-9"), _decision("e4dddddddd", "DATA_ACCESS", "system-clock-fallback", "c-9"),
            _decision("e5eeeeeeee", "DATA_ACCESS", "unavailable", "c-9"),          # refused: the chain could not be read
            {"event_id": "e6", "consent_id": "c-9", "action": "ONCHAIN_MINT", "result": "SUCCESS", "timestamp": "2026-11-17T10:05:00"}]
    run = _closing(tool, listed, tmp_path, rows)
    run.state["added"]["S6-10"] = ["e3cccccccc", "e4dddddddd"]        # the scenario whose steps wrote the two rows
    counts = dict(run.close(), **{"FAIL": 0, "ERROR": 0})
    checked = run.state["time_sources"]
    assert checked["rows"] == 5
    assert [(o["event_id"], o["action"], o["time_source"], o["scenario"]) for o in checked["other"]] == [
        ("e3cccccccc", "STATE_CHECK", "system-clock-fallback", "S6-10"), ("e4dddddddd", "DATA_ACCESS", "system-clock-fallback", "S6-10")]
    line = ("Time source of the decisions: FAILED. 2 of 5 STATE_CHECK and DATA_ACCESS rows name another source than the block "
            "timestamp: STATE_CHECK e3cccccc (S6-10, system-clock-fallback); DATA_ACCESS e4dddddd (S6-10, system-clock-fallback).")
    said = []
    assert tool.end_of_run(run, counts, 58, closing=True, say=said.append) == 1 and line in said     # the suite passed: this alone fails the start
    assert line in open(tmp_path / "README.md").read().splitlines()
    with open(tmp_path / "run_state.json") as f:
        assert json.load(f)["time_sources"] == checked
    # with every decision at the block timestamp the same closing ends with 0
    rows[2:4] = [_decision("e3cccccccc", "STATE_CHECK", "block-timestamp", "c-9"), _decision("e4dddddddd", "DATA_ACCESS", "block-timestamp", "c-9")]
    run = _closing(tool, listed, tmp_path, rows)
    counts = dict(run.close(), **{"FAIL": 0, "ERROR": 0})
    assert run.state["time_sources"] == {"rows": 5, "other": []} and tool.end_of_run(run, counts, 58, closing=True, say=said.append) == 0
    assert "Time source of the decisions: the 5 STATE_CHECK and DATA_ACCESS rows of the ledger name the block timestamp." in open(tmp_path / "README.md").read()


def test_closing_writes_the_linkage_of_the_run_and_its_rates_are_no_pass_or_fail(tool, listed, tmp_path):
    """Decisions D2 and D33: the closing runs tools/linkage_rate.py on the evidence after export_chain and writes
    linkage_rate.json. Its check 'linkage measured' passes when the file is written, whatever the rates (the chapter
    reports the linkage scenario as failed), and fails when it cannot be written. Two tokens, a proof on each by another
    clinician: task 1 matches the second only (the guess is token 2 for both), and task 2 judges its one pair wrong (the
    same guess, two clinicians)."""
    granted = lambda event_id, consent_id, actor, tx: {
        "event_id": event_id, "consent_id": consent_id, "action": "DATA_ACCESS", "result": "GRANTED", "actor_did": actor,
        "timestamp": "2026-11-17T10:00:00", "metadata": {"time_source": "block-timestamp", "proof_reference": {"tx_hash": tx}}}
    mint = lambda event_id, consent_id, tx, token: {"event_id": event_id, "consent_id": consent_id, "action": "ONCHAIN_MINT",
                                                    "result": "SUCCESS", "tx_hash": tx, "timestamp": "2026-11-17T10:00:00",
                                                    "metadata": {"token_id": token}}
    rows = [_decision("e1", "STATE_CHECK", "block-timestamp"), mint("m1", "c-1", "0xm1", 1), mint("m2", "c-2", "0xm2", 2),
            granted("a1", "c-1", "did:key:zFirst", "0xv1"), granted("a2", "c-2", "did:key:zSecond", "0xv2")]
    events = [{"tx_hash": "0xm1", "block_number": 10, "event": "ConsentIssued", "arguments": {"tokenId": "1"}},
              {"tx_hash": "0xm2", "block_number": 11, "event": "ConsentIssued", "arguments": {"tokenId": "2"}},
              {"tx_hash": "0xv1", "block_number": 12, "event": "ConsentVerified", "arguments": {"result": True}},
              {"tx_hash": "0xv2", "block_number": 13, "event": "ConsentVerified", "arguments": {"result": True}}]

    def closing(folder, written):
        run = _closing(tool, listed, folder, rows)
        del run.measure_linkage                                       # the closing's own step, on the files of the folder

        def export_chain(ledger):                                     # stands for the export: it writes the events only
            if written:
                with open(run.path("chain", "events.json"), "w", encoding="utf-8") as f:
                    json.dump(events, f)
            return []
        run.export_chain = export_chain
        counts = dict(run.close(), **{"FAIL": 0, "ERROR": 0})
        said = []
        return run, tool.end_of_run(run, counts, 58, closing=True, say=said.append), said

    run, code, said = closing(tmp_path / "run", True)
    with open(tmp_path / "run" / "linkage_rate.json", encoding="utf-8") as f:
        linkage = json.load(f)
    one, two = linkage["task_1"], linkage["task_2"]
    assert (one["correct"], one["with_ground_truth"], one["rate"], one["chance_level"]) == (1, 2, 0.5, 0.5)
    assert (two["pairs"], two["correct"], two["rate"], two["chance_level"], two["clinicians"]) == (1, 0, 0.0, 0.5, 2)
    assert two["share_of_same_clinician_pairs"] == 0.0
    check = run.state["closing_checks"]["linkage measured"]
    assert check["passed"] is True and check["detail"].startswith("linkage_rate.json written. Task 1: 1 of 2 proofs")
    assert "Task 2: 0 of 1 pairs of proofs judged right (rate 0.0000), chance level 0.5" in check["detail"]
    assert code == 0 and not any(line.startswith("FAILED") for line in said)      # a rate of 0 does not fail the run
    readme = (tmp_path / "run" / "README.md").read_text()
    assert "Check of the closing, linkage measured: passed (linkage_rate.json written. " in readme
    assert "| linkage_rate.json | the linkage scenario of Section 7.6.4, measured at the closing by tools/linkage_rate.py" in readme
    # without the events of the chain the file is not written: the check fails, and so does the run
    run, code, said = closing(tmp_path / "unwritten", False)
    check = run.state["closing_checks"]["linkage measured"]
    assert check["passed"] is False and check["detail"].startswith("linkage_rate.json not written: chain/events.json")
    assert code == 1 and any(line.startswith("FAILED: linkage measured: linkage_rate.json not written") for line in said)
    assert not (tmp_path / "unwritten" / "linkage_rate.json").exists()


# ---- the machine and the build -------------------------------------------------------------------------------------------

def test_preflight_stops_without_eth_tester_and_when_node_cannot_load_snarkjs(tool, monkeypatch):
    import importlib.metadata
    import sys
    from services import zk_decision_service
    asked = []

    def node(answer):
        def process(args, **options):                                 # stands for node
            asked.append((list(args), options.get("cwd")))
            return SimpleNamespace(returncode=answer, stdout="v20.11.0\n", stderr="Error: Cannot find module 'snarkjs'" if answer else "")
        return process
    monkeypatch.setattr(tool.subprocess, "run", node(0))
    monkeypatch.setitem(sys.modules, "eth_tester", SimpleNamespace())  # stands for the installed package
    installed = {"snarkjs": "0.7.4", "solc": "0.8.24"}                # stands for zk/node_modules as zk/build_decision.sh installs it
    monkeypatch.setattr(tool, "node_package", lambda name: installed.get(name))
    tool.check_machine()                                              # all three are there: nothing is said
    assert asked == [(["node", "-e", "require('snarkjs')"], os.path.join(ROOT, "zk"))]
    found = tool.versions()
    assert list(found) == ["streamlit", "web3", "playwright", "eth-tester", "node", "snarkjs", "solc"] and found["node"] == "v20.11.0"
    assert found["streamlit"] == importlib.metadata.version("streamlit") and tool.MADE_WITH_STREAMLIT == "1.68.0"
    assert (found["snarkjs"], found["solc"]) == ("0.7.4", "0.8.24")
    # without solc 0.8.24 the tests on the generated Groth16 verifier that Table 7.4 cites would skip (decision D26)
    for other in (None, "0.8.26"):
        installed["solc"] = other
        with pytest.raises(tool.Stop) as stopped:
            tool.check_machine()
        assert str(stopped.value) == (f"solc 0.8.24 is not in zk/node_modules (found: {other or 'none'}), so the tests of the "
                                      "closing evidence on the generated Groth16 verifier, which Table 7.4 cites, would skip "
                                      "(decision D26): cd zk && npm install solc@0.8.24.")
    assert tool.versions()["solc"] == "0.8.26"
    installed["solc"] = "0.8.24"
    # node cannot load snarkjs: the three files of the circuit are there, and still no proof could be made
    monkeypatch.setattr(tool.subprocess, "run", node(1))
    with pytest.raises(tool.Stop) as stopped:
        tool.check_machine()
    assert str(stopped.value) == ("node cannot load snarkjs in zk/ (zk/node_modules is not in the repository): "
                                  "cd zk && npm install snarkjs@0.7.4.")
    # eth-tester is not installed
    monkeypatch.setattr(tool.subprocess, "run", node(0))
    monkeypatch.setitem(sys.modules, "eth_tester", None)              # the import fails, as without the package
    with pytest.raises(tool.Stop) as stopped:
        tool.check_machine()
    assert str(stopped.value) == ("eth-tester is not installed: the suite of the closing evidence would skip most on-chain tests "
                                  'and fail five. pip install "eth-tester[py-evm]".')
    # the preflight makes this check after it has found the circuit and before it reads the contracts, and its
    # first line names the versions
    monkeypatch.setattr(zk_decision_service, "decision_available", lambda depth=16: True)
    for name in ("CONTRACT_V4_ADDRESS", "VERIFIER_ADDRESS", "POSEIDON_ADDRESS", "GROTH16_VERIFIER_ADDRESS"):
        monkeypatch.setenv(name, "0x" + "11" * 20)
    monkeypatch.setenv("CHAIN_ID", "5")
    run = SimpleNamespace(chain_id=5, sepolia=False, w3=SimpleNamespace(eth=SimpleNamespace(block_number=7)))
    with pytest.raises(tool.Stop, match="eth-tester is not installed"):
        tool.preflight(run, "0x" + "22" * 20, 1)
    monkeypatch.setitem(sys.modules, "eth_tester", SimpleNamespace())
    monkeypatch.setattr(tool, "check_machine", lambda: (_ for _ in ()).throw(tool.Stop("the machine was checked")))
    said = []
    monkeypatch.setattr(tool, "versions", lambda: said.append("versions") or {"streamlit": "1.68.0", "node": "v20.11.0"})
    with pytest.raises(tool.Stop, match="the machine was checked"):
        tool.preflight(run, "0x" + "22" * 20, 1)
    assert said == ["versions"]


def test_the_versions_of_zk_node_modules_are_read_from_their_package_files_and_the_build_installs_solc(tool, monkeypatch, tmp_path):
    """versions() names snarkjs and solc as zk/node_modules holds them, and zk/build_decision.sh installs solc 0.8.24 with
    the other four packages unless it is there in that version (decision D26)."""
    monkeypatch.setattr(tool, "REPO", str(tmp_path))
    assert tool.node_package("solc") is None
    (tmp_path / "zk" / "node_modules" / "solc").mkdir(parents=True)
    (tmp_path / "zk" / "node_modules" / "solc" / "package.json").write_text('{"name": "solc", "version": "0.8.24"}')
    assert tool.node_package("solc") == "0.8.24"
    (tmp_path / "zk" / "node_modules" / "solc" / "package.json").write_text("not a package file")
    assert tool.node_package("solc") is None
    with open(os.path.join(ROOT, "zk", "build_decision.sh")) as f:
        script = f.read()
    assert ("npm install --silent snarkjs@0.7.4 circomlib@2.0.5 circomlibjs@0.1.7 circom2@0.2.23 solc@0.8.24" in script
            and "require('./node_modules/solc/package.json').version\" 2>/dev/null)\" = 0.8.24 ]" in script)


def test_the_timings_readme_names_the_commands_of_table_7_5_and_of_the_request_path_with_the_proof(tool, listed, tmp_path):
    """Decision D27 and Section 7.6.2: timings/README.md names the command of Table 7.5 and the row of the request path
    with the decision-rule proof, and its state line says whether the proving key measured is the key of the run
    (setup/zkey.sha256), on which build, and on a clean tree."""
    run = _run(tool, listed, tmp_path)
    run.state["build"] = {"commit": "a" * 40}
    run.write_timings_readme()
    text = (tmp_path / "timings" / "README.md").read_text()
    evidence = os.path.relpath(str(tmp_path), ROOT)
    assert f"    python3 tools/measure_proof_timing.py --out {os.path.join(evidence, 'timings', 'proof_timing.json')}\n" in text
    assert "request_path_with_decision_proof_s" in text and f"python3 tools/measure_local_timing.py --out " in text
    # the row of the request path with the proof is measured on the key of the run, as Table 7.5 (decision D27)
    assert ("It is measured with the key of the run in zk/build, whose sha256 is that of ../setup/zkey.sha256, as Table 7.5 "
            "below." in " ".join(text.split()))
    assert run.proof_timing_words() == "not measured yet: run the command above on the machine of the measurement"
    measured = {"environment": {"git_commit": "a" * 40, "git_tracked_files_changed": 0},
                "circuits": [{"key": "one_predicate", "zkey_sha256": "11" * 32}, {"key": "decision_depth_16", "zkey_sha256": "22" * 32}]}
    (tmp_path / "timings" / "proof_timing.json").write_text(json.dumps(measured))
    assert run.proof_timing_words() == (f"measured on build {'a' * 12} on a clean tree; this folder holds no setup/zkey.sha256 (no "
                                        "ceremony record was checked), so the key it measured is not compared with the key of the run")
    (tmp_path / "setup").mkdir()
    (tmp_path / "setup" / "zkey.sha256").write_text(f"{'22' * 32}  halah_decision.zkey\n")
    assert run.proof_timing_words() == f"measured on build {'a' * 12} on a clean tree, on the key of the run (the sha256 of setup/zkey.sha256)"
    (tmp_path / "setup" / "zkey.sha256").write_text(f"{'33' * 32}  halah_decision.zkey\n")
    measured["environment"]["git_tracked_files_changed"] = 2
    (tmp_path / "timings" / "proof_timing.json").write_text(json.dumps(measured))
    assert run.proof_timing_words() == (f"measured on build {'a' * 12} WITH 2 TRACKED FILES CHANGED: measure again on a clean tree, "
                                        f"ON ANOTHER KEY THAN THE KEY OF THE RUN (sha256 {'22' * 32}, and setup/zkey.sha256 names "
                                        f"{'33' * 32}): measure again on the key of the run")
    run.write_timings_readme()
    assert f"State of this folder: {run.proof_timing_words()}." in (tmp_path / "timings" / "README.md").read_text()


def test_the_state_line_of_table_5_8_says_whether_the_request_path_with_the_proof_was_measured_on_the_key_of_the_run(tool, listed, tmp_path):
    """Decision D27: tools/measure_local_timing.py records the sha256 of the proving key with which the row
    request_path_with_decision_proof_s was proved (decision_zkey_sha256), and the state line of Table 5.10 in
    timings/README.md ends, as that of Table 7.5, with whether it is the key of the run (setup/zkey.sha256). A file that
    does not record its key says so."""
    run = _run(tool, listed, tmp_path)
    run.state["build"] = {"commit": "a" * 40}
    measured = {"environment": {"git_commit": "a" * 40, "git_tracked_files_changed": 0}, "decision_zkey_sha256": "22" * 32}
    with open(run.path("timings", "metrics_local.json"), "w", encoding="utf-8") as f:
        json.dump(measured, f)
    (tmp_path / "setup").mkdir()
    (tmp_path / "setup" / "zkey.sha256").write_text(f"{'22' * 32}  halah_decision.zkey\n")
    assert run.local_timing_words() == f"measured on build {'a' * 12} on a clean tree, on the key of the run (the sha256 of setup/zkey.sha256)"
    (tmp_path / "setup" / "zkey.sha256").write_text(f"{'33' * 32}  halah_decision.zkey\n")
    assert run.local_timing_words() == (f"measured on build {'a' * 12} on a clean tree, ON ANOTHER KEY THAN THE KEY OF THE RUN "
                                        f"(sha256 {'22' * 32}, and setup/zkey.sha256 names {'33' * 32}): measure again on the key "
                                        "of the run")
    del measured["decision_zkey_sha256"]
    with open(run.path("timings", "metrics_local.json"), "w", encoding="utf-8") as f:
        json.dump(measured, f)
    assert run.local_timing_words() == (f"measured on build {'a' * 12} on a clean tree; the file does not record its key "
                                        "(decision_zkey_sha256): measure again on the key of the run")
    run.write_timings_readme()
    assert f"State of this folder: {run.local_timing_words()}." in (tmp_path / "timings" / "README.md").read_text()


def test_multiselect_of_another_streamlit_stops_the_run_and_names_the_version(tool, listed, tmp_path, monkeypatch):
    from tools.final_run_screens import Screens
    asked = []

    def page(found):                                                  # stands for the page of the browser
        return SimpleNamespace(locator=lambda selector: asked.append(selector) or SimpleNamespace(count=lambda: found))
    screens = Screens(page(1), "http://127.0.0.1:1", str(tmp_path))
    screens.open = lambda role="Patient": asked.append(role)
    # the first page is the Patient screen, and the element looked for is the one the scope fields are read through
    assert screens.drives_multiselect() is True and asked == ["Patient", '[data-testid="stMultiSelect"] .react-aria-ComboBox']
    screens.p = page(0)
    assert screens.drives_multiselect() is False
    run = _run(tool, listed, tmp_path)
    run.screens = screens
    monkeypatch.setattr(tool, "versions", lambda: {"streamlit": "1.70.2"})
    with pytest.raises(tool.Stop) as stopped:
        run.check_screens()
    assert str(stopped.value) == ("The multiselect of Streamlit 1.70.2 is not the one this tool drives (made with 1.68.0): "
                                  "pip install streamlit==1.68.0.")
    screens.p = page(1)
    run.check_screens()                                               # the multiselect of the rehearsal: the run goes on


def test_build_is_noted_at_the_first_start_and_a_later_start_on_changed_files_stops(tool, listed, tmp_path):
    root = tmp_path / "repository"
    for name, text in (("app.py", "page = 1\n"), ("services/request_service.py", "a = 1\n"), ("blockchain/abi/ConsentSBTv4.json", "{}\n"),
                       ("tools/final_run.py", "b = 1\n"), ("services/__pycache__/request_service.cpython-311.pyc", "x"),
                       ("tests/test_a.py", "c = 1\n"), ("README.md", "notes\n")):
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text)
    first = tool.build_identity(str(root))
    assert sorted(first["files"]) == ["app.py", "blockchain/abi/ConsentSBTv4.json", "services/request_service.py", "tools/final_run.py"]
    assert len(first["checksum"]) == 64 and tool.build_identity(str(root))["checksum"] == first["checksum"]
    run = _run(tool, listed, tmp_path / "run")
    assert run.check_build("start of stage 1", root=str(root)) == [] and run.state["build"] == first
    with open(tmp_path / "run" / "run_state.json") as f:
        assert json.load(f)["build"]["files"] == first["files"]       # kept with the run
    # a later start on the same files, and files outside the build that changed: nothing to say
    (root / "README.md").write_text("other notes\n")
    (root / "services" / "__pycache__" / "request_service.cpython-311.pyc").write_text("y")
    again = _run(tool, listed, tmp_path / "run")
    assert again.check_build("start of stage 2", root=str(root)) == [] and "build_changes" not in again.state
    # an edit of the application and a new service file between two stages: the next start stops and names them
    (root / "app.py").write_text("page = 2\n")
    (root / "services" / "new_service.py").write_text("d = 1\n")
    with pytest.raises(tool.Stop) as stopped:
        again.check_build("start of stage 2", root=str(root))
    assert "The files of the build have changed since the first start of this run (app.py (changed), services/new_service.py (new))" in str(stopped.value)
    assert "--accept-build-change" in str(stopped.value) and not again.state.get("build_changes")
    # accepted: the run goes on, and the difference is kept for README.md
    assert again.check_build("start of stage 2", accept=True, root=str(root)) == ["app.py (changed)", "services/new_service.py (new)"]
    (change,) = again.state["build_changes"]
    assert (change["when"], change["files"], change["accepted"]) == ("start of stage 2", ["app.py (changed)", "services/new_service.py (new)"], True)
    assert change["checksum"] != first["checksum"] and again.state["build"] == first
    third = _run(tool, listed, tmp_path / "run")
    assert third.check_build("start of stage 3", root=str(root)) and len(third.state["build_changes"]) == 1    # the accepted build is not asked for again
    # files that change while a stage runs are found at the closing, which does not stop: README.md names them
    (root / "tools" / "final_run.py").write_text("b = 2\n")
    assert third.check_build("closing", root=str(root)) == ["app.py (changed)", "services/new_service.py (new)", "tools/final_run.py (changed)"]
    assert [(c["when"], c["accepted"]) for c in third.state["build_changes"]] == [("start of stage 2", True), ("closing", False)]
    third.chain_id, third.sepolia = 5, False
    third.token, third.verifier = SimpleNamespace(address="0x" + "11" * 20), SimpleNamespace(address="0x" + "22" * 20)
    third.write_readme()
    text = open(tmp_path / "run" / "README.md").read()
    assert f"Build at the first start: commit {first['commit']}, checksum {first['checksum'][:12]} of 4 files" in text
    assert "THE BUILD CHANGED DURING THE RUN. This folder holds the work of more than one build:" in text
    assert "(start of stage 2): " in text and "Files that differ from the first start: app.py (changed), services/new_service.py (new). Accepted at that start." in text
    assert "(closing): " in text and "tools/final_run.py (changed)." in text
    said = []
    tool.end_of_run(third, {"PASS": 58, "FAIL": 0, "ERROR": 0, "NOT RUN": 0}, 58, say=said.append)
    assert sum(line.startswith("The build changed during the run (") for line in said) == 2
    # a start after the closing found the change stops again: that build was never accepted
    with pytest.raises(tool.Stop):
        _run(tool, listed, tmp_path / "run").check_build("start of stage close", root=str(root))
    # a run whose files never changed says so
    clean = _run(tool, listed, tmp_path / "clean")
    clean.check_build("start of stage 1", root=str(root))
    clean.chain_id, clean.sepolia, clean.token, clean.verifier = 5, False, third.token, third.verifier
    clean.write_readme()
    assert "The files of the build were the same at every start so far." in open(tmp_path / "clean" / "README.md").read()


def test_build_of_this_repository_covers_the_files_the_application_and_the_tool_execute(tool, tmp_path):
    build = tool.build_identity()
    for name in ("app.py", "halah_theme.py", "services/request_service.py", "services/revocation_service.py", "blockchain/deploy_v4.py",
                 "blockchain/abi/ConsentSBTv4.json", "blockchain/abi/HalahDecisionVerifier.json", "database/consent_db.py", "models/consent.py",
                 "zk/prove_decision.js", "zk/time_proof.js", "data/credentials/demo_credentials.json", "tools/final_run.py",
                 "tools/final_run_screens.py", "tools/final_run_scenarios.json", "tools/verify_poc.py", "tools/issue_demo_credentials.py",
                 "tools/measure_local_timing.py", "tools/measure_proof_timing.py", "tools/submit_confirmation.py",
                 "tools/measure_gas_depth.py", "tools/linkage_rate.py"):
        assert name in build["files"], name
    assert not [name for name in build["files"] if "__pycache__" in name or name.startswith(("tests/", "zk/build", "zk/node_modules", "evidence/"))]
    # the record of the ceremony and its verification key, once zk/verify_ceremony.js has written them into zk/ceremony,
    # are files of the build (decision D17); the text of the commands is not executed
    assert "zk/ceremony" in tool.BUILD_FILES
    root = tmp_path / "repository"
    for name in ("zk/ceremony/halah_decision_ceremony.json", "zk/ceremony/halah_decision_verification_key.json", "zk/ceremony/commands.txt"):
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text("{}\n")
    assert sorted(tool.build_identity(str(root))["files"]) == ["zk/ceremony/halah_decision_ceremony.json",
                                                              "zk/ceremony/halah_decision_verification_key.json"]


def test_an_untracked_file_does_not_mark_the_build_changed_and_an_edited_tracked_file_does(tool, tmp_path):
    """The evidence folder of the run is made inside the repository before the build is noted, and is not tracked: only
    changes of tracked files mark the working tree (git status --untracked-files=no). A file of the build that is new
    and untracked still changes the checksum."""
    import shutil
    import subprocess
    if shutil.which("git") is None:
        pytest.skip("git is not installed")
    root = tmp_path / "repository"
    for name, text in (("app.py", "page = 1\n"), ("services/request_service.py", "a = 1\n")):
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text)
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}

    def git(*args):
        subprocess.run(["git", "-c", "user.name=build", "-c", "user.email=build@example.org", "-c", "commit.gpgsign=false", *args],
                       cwd=root, env=env, capture_output=True, text=True, check=True)
    git("init", "-q")
    git("add", "-A")
    git("commit", "-q", "-m", "the build")
    first = tool.build_identity(str(root))
    assert first["working_tree_changed"] is False and len(first["commit"]) == 40
    (root / "evidence" / "final_run_2026-12-18_sepolia").mkdir(parents=True)   # the evidence folder of the run, untracked
    (root / "evidence" / "final_run_2026-12-18_sepolia" / "run_state.json").write_text("{}\n")
    untracked = tool.build_identity(str(root))
    assert untracked["working_tree_changed"] is False and untracked["checksum"] == first["checksum"]
    assert "with changes in the working tree" not in tool.build_words(untracked)
    (root / "app.py").write_text("page = 2\n")                     # an edited tracked file
    edited = tool.build_identity(str(root))
    assert edited["working_tree_changed"] is True and edited["checksum"] != first["checksum"]
    assert tool.build_words(edited).startswith(f"commit {first['commit']} with changes in the working tree, checksum ")
    (root / "app.py").write_text("page = 1\n")
    (root / "services" / "new_service.py").write_text("b = 1\n")   # a new file of the build, untracked
    new = tool.build_identity(str(root))
    assert new["working_tree_changed"] is False and new["checksum"] != first["checksum"]
    assert tool.build_difference(first, new) == ["services/new_service.py (new)"]


# ---- the summary: the reason of a refusal ---------------------------------------------------------------------------------

def test_summary_names_the_reason_of_a_refusal_in_the_decision_columns(tool, listed, tmp_path):
    results = {"S7-08": {"result": "PASS", "observed": {"outcome": "REJECTED", "reason_text": "tag already seen"}},
               "S7-09": {"result": "FAIL", "observed": {"outcome": "REJECTED", "reason_text": "proof is not valid"},
                         "differences": ["reason_text: observed 'proof is not valid', expected 'time is too old'"]},
               "S7-02": {"result": "PASS", "observed": {"outcome": "NO PROOF", "failed_predicates": ["WINDOW"], "circuit_refused": True}},
               "S6-13": {"result": "PASS", "observed": {"outcome": "REFUSED", "reason": "GUARDIAN-AFTER-MAJORITY", "reason_on_reissue": "FORMER-GUARDIAN",
                                                        "successor_state": "ACTIVE"}},
               "S6-03": {"result": "PASS", "observed": {"outcome": "DENIED", "deny_code": "OUT-OF-SCOPE", "failed_checks": ["VP"], "state": "ACTIVE"}}}
    row = {r["scenario"]: r for r in tool.summary_rows(listed.scenarios, results)}
    # the four refusals of the verifier contract no longer look alike: each row expects another reason
    assert [row[s]["expected decision"] for s in ("S7-07", "S7-08", "S7-09", "S7-10")] == [
        "REJECTED (proof is not valid)", "REJECTED (tag already seen)", "REJECTED (time is too old)", "REJECTED (revocation root is not current)"]
    assert row["S7-08"]["observed decision"] == "REJECTED (tag already seen)" == row["S7-08"]["expected decision"]
    assert row["S7-09"]["observed decision"] == "REJECTED (proof is not valid)" != row["S7-09"]["expected decision"]
    assert row["S7-02"]["expected decision"] == row["S7-02"]["observed decision"] == "NO PROOF (WINDOW)"
    assert row["S6-13"]["expected decision"] == row["S6-13"]["observed decision"] == "REFUSED (GUARDIAN-AFTER-MAJORITY; on the re-issue: FORMER-GUARDIAN)"
    # S5-08 to S5-10 are transactions of the Refusals account (decision D20): S5-10 is a transfer attempted by that account
    assert row["S5-08"]["expected decision"] == "REFUSED (Ownable: caller is not the owner)"
    assert row["S5-10"]["expected decision"] == "REFUSED (ERC721: caller is not token owner or approved)"
    assert listed.by_id["S5-10"]["expected_check"]["holder_reason"] == "Soulbound Token"      # the holder's refusal stays a call
    assert row["S5-11"]["expected decision"] == "REFUSED (CREDENTIAL_REVOKED)"
    assert row["CS-12"]["expected decision"] == "REJECTED (tag already seen; new proof: NO PROOF)"
    assert row["CS-09"]["expected decision"] == "REVOKED"           # its refused verification is a check, not its decision
    # a request that is denied keeps its plain decision: its code has its own column, which holds a code of the table or nothing
    assert (row["S6-03"]["expected decision"], row["S6-03"]["observed decision"], row["S6-03"]["observed deny code"]) == ("DENIED", "DENIED", "OUT-OF-SCOPE")
    from services import access_service
    # the expected code and the observed code are codes of the one table of decision D11
    assert all(r["expected deny code"] in access_service.DENY_CODES + ("",) and r["observed deny code"] in access_service.DENY_CODES + ("",)
               for r in row.values())
    assert row["S7-01"]["observed decision"] == "" and row["S6-01"]["expected decision"] == "GRANTED"
    # every scenario that expects a reason which is not a deny code shows it
    reasoned = [s["id"] for s in listed.scenarios if any(k in s["expected_check"] for k in ("reason_text", "failed_predicates", "reason", "approval_reason", "new_proof"))]
    assert len(reasoned) == 19 and all("(" in row[i]["expected decision"] for i in reasoned)
    # the refused attestations and the refused revocation of the further scenarios of Chapter 6 (S6-25 to S6-28)
    assert [row[i]["expected decision"] for i in ("S6-25", "S6-26", "S6-27", "S6-28")] == [
        "REJECTED (ATTESTATION-SIGNATURE-INVALID)", "REJECTED (ATTESTATION-SIGNATURE-INVALID)", "REJECTED (ATTESTER-NOT-AUTHORISED)",
        "DENIED (NOT-A-PARTY)"]
    tool.write_summary(str(tmp_path), listed.scenarios, results)
    text = open(tmp_path / "summary.md").read()
    assert "| REJECTED (tag already seen) |  | REJECTED (tag already seen) |" in text and "REJECTED (time is too old)" in open(tmp_path / "summary.csv").read()


# ---- the preflight, the parties of a continued run and the signing of a test wallet --------------------------------------

SEPOLIA_SETTINGS = {"CONTRACT_V4_ADDRESS": "0x" + "11" * 20, "VERIFIER_ADDRESS": "0x" + "22" * 20, "POSEIDON_ADDRESS": "0x" + "33" * 20,
                    "GROTH16_VERIFIER_ADDRESS": "0x" + "44" * 20, "CHAIN_ID": "11155111"}


def _preflight_run(tool, listed, folder, monkeypatch, owner, consent_count=0, balances=None, refusals=None, chain_id=11155111,
                   ceremony=False, trial=False):
    """A run before its first start whose chain answers through stubs: the contracts read back `owner` and
    `consent_count`, and each address holds its balance of `balances` (one ether when it is not named). The key of
    zk/build stands for the key that the record of the ceremony names, unless `ceremony` asks for the real check of the
    files below tool.REPO. `trial` is a start with --trial."""
    from blockchain import deploy_v4
    from services import identity_service, zk_decision_service
    for name, value in SEPOLIA_SETTINGS.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr(identity_service, "CHAIN_ID", 11155111)
    monkeypatch.setattr(zk_decision_service, "decision_available", lambda depth=16: True)
    monkeypatch.setattr(tool, "check_machine", lambda: None)
    monkeypatch.setattr(tool, "versions", lambda: {"streamlit": tool.MADE_WITH_STREAMLIT})
    monkeypatch.setattr(deploy_v4, "verification_key_constants", lambda: {})
    monkeypatch.setattr(deploy_v4, "check_deployment", lambda w3, addresses, signer=None, key_constants=None:
                        {"owner": owner, "consent_count": consent_count})
    if not ceremony:
        monkeypatch.setattr(tool, "ceremony_key", lambda root=None: ({}, "00" * 32))
    run = tool.Run(str(folder), listed.about, listed.scenarios, say=lambda line: None, trial=trial)
    run.parties.load()
    held = dict(balances or {})
    run.w3 = SimpleNamespace(eth=SimpleNamespace(block_number=1, gas_price=10 ** 9, get_balance=lambda a: held.get(a, 10 ** 18)),
                             from_wei=lambda value, unit: value / (10 ** 18 if unit == "ether" else 10 ** 9))
    run.chain_id, run.sepolia, run.refusals = chain_id, chain_id == tool.SEPOLIA, refusals
    run.network = "sepolia" if run.sepolia else f"chain{chain_id}"
    run.trusted = lambda: {"time": datetime.now(), "block_number": 1}
    return run


def test_preflight_refuses_a_refusals_account_that_is_missing_another_unfunded_or_the_owner(tool, listed, monkeypatch, tmp_path):
    """Decision D20 and package W15: the run does not start without the key of the Refusals account, with the key of
    another address than the one of the scenario list, with the owner of the contracts as that account or as a party,
    when that account cannot pay its eleven refused transactions, on contracts that already hold tokens at the first
    start, or on another chain than CHAIN_ID names. Nothing is sent: the chain is read through stubs."""
    from eth_account import Account
    from services import identity_service
    signer, owner = "0x" + "99" * 20, Account.create().address
    listed_refusals = listed.about["accounts"]["Refusals"]["address"]
    typed = Account.create()                                          # stands for the key Yasir types in the shell
    run = _preflight_run(tool, listed, tmp_path / "a", monkeypatch, owner)
    with pytest.raises(tool.Stop, match=r"does not start without the key of the Refusals account \(decision D20\)"):
        tool.preflight(run, signer, 1)
    run = _preflight_run(tool, listed, tmp_path / "b", monkeypatch, owner, refusals=typed)
    with pytest.raises(tool.Stop) as stopped:                         # the key of another address than the listed one
        tool.preflight(run, signer, 1)
    assert str(stopped.value) == (f"The key typed is the key of {typed.address}, and the Refusals account of the scenario list "
                                  f"is {listed_refusals}.")
    run = _preflight_run(tool, listed, tmp_path / "c", monkeypatch, listed_refusals, refusals=typed)
    with pytest.raises(tool.Stop, match="application's account only, and the scenario list gives its address to the Refusals account"):
        tool.preflight(run, signer, 1)
    faisal = listed.about["identities"]["Faisal"]["address"]
    run = _preflight_run(tool, listed, tmp_path / "d", monkeypatch, faisal, refusals=typed)
    with pytest.raises(tool.Stop, match="application's account only, and the scenario list gives its address to Faisal"):
        tool.preflight(run, signer, 1)
    run = _preflight_run(tool, listed, tmp_path / "e", monkeypatch, owner, refusals=typed)
    parent = run.parties.address("did:parent:A")
    run = _preflight_run(tool, listed, tmp_path / "e", monkeypatch, parent, refusals=typed)
    with pytest.raises(tool.Stop, match="gives its address to did:parent:A"):        # a test wallet of the run
        tool.preflight(run, signer, 1)
    run = _preflight_run(tool, listed, tmp_path / "f", monkeypatch, typed.address, refusals=typed)
    with pytest.raises(tool.Stop, match="The Refusals account is the owner of the contracts"):
        tool.preflight(run, signer, 1)
    run = _preflight_run(tool, listed, tmp_path / "g", monkeypatch, owner, consent_count=3, refusals=typed)
    with pytest.raises(tool.Stop, match=r"holds 3 tokens before the first start of the run: the run is made on fresh contracts"):
        tool.preflight(run, signer, 1)
    # the Refusals account must pay its eleven refused transactions at stage 1 (decision D20): three at REFUSAL_GAS and the
    # eight refused verifications at VERIFY_REFUSAL_GAS, 5,700,000 gas at the price
    assert tool.REFUSALS_SENT == (300_000,) * 3 + (600_000,) * 8 and sum(tool.REFUSALS_SENT) == 5_700_000
    assert tool.VERIFY_REFUSAL_GAS == 600_000
    need = 5_700_000 * 10 ** 9
    run = _preflight_run(tool, listed, tmp_path / "h", monkeypatch, owner, refusals=typed, balances={typed.address: need - 1})
    run.parties.refusals_address = typed.address                      # the key typed is the key of the listed account
    with pytest.raises(tool.Stop, match=re.escape(f"The Refusals account {typed.address} holds 0.005700 ETH, below the 0.005700 ETH "
                                                  "(5,700,000 gas at this price) that the 11 refused transactions may need.")):
        tool.preflight(run, signer, 1)
    lines, facts = tool.preflight(run, signer, 2)                     # a later stage sends no refused transaction
    assert facts["Refusals account"].startswith(typed.address)
    # the balances are asked for a whole run at the first start only: a stage 1 that is continued has paid for a part of it
    poor = {typed.address: need - 1, signer: tool.ESTIMATED_GAS * 10 ** 9 - 1}
    for folder, held in (("h2", poor), ("h3", dict(poor, **{typed.address: need}))):
        run = _preflight_run(tool, listed, tmp_path / folder, monkeypatch, owner, refusals=typed, balances=held)
        run.parties.refusals_address = typed.address
        with pytest.raises(tool.Stop, match="refused transactions may need|below the estimated cost of the run"):
            tool.preflight(run, signer, 1)
        run.state["stages"]["1"] = {"started": "2026-11-17T10:00:00"}
        lines, facts = tool.preflight(run, signer, 1)
        assert facts["Refusals account"].startswith(typed.address) and "ETH" in facts["Balance of the signer"]     # still named
    run = _preflight_run(tool, listed, tmp_path / "i", monkeypatch, owner, refusals=typed, balances={typed.address: need})
    run.parties.refusals_address = typed.address
    lines, facts = tool.preflight(run, signer, 1)
    assert facts["Tokens issued so far"] == 0 and facts["Owner of ConsentSBTv4"].startswith(owner)
    assert facts["Refusals account"] == (f"{typed.address}, 0.005700 ETH (the 11 refused transactions need at most 5,700,000 "
                                         "gas = 0.005700 ETH at this price)")
    assert not [line for line in lines if typed.key.hex()[-64:] in line]          # the key is never printed
    # the chain of the endpoint, CHAIN_ID and the chain the signatures are made for must be one chain
    run = _preflight_run(tool, listed, tmp_path / "j", monkeypatch, owner, refusals=typed, chain_id=31337)
    with pytest.raises(tool.Stop, match=r"answers for chain 31337 and chain 11155111 is expected \(CHAIN_ID\)"):
        tool.preflight(run, signer, 1)
    run = _preflight_run(tool, listed, tmp_path / "k", monkeypatch, owner, refusals=typed)
    monkeypatch.setattr(identity_service, "CHAIN_ID", 31337)
    with pytest.raises(tool.Stop, match="The signatures of the run are made for chain 31337 .* set CHAIN_ID=11155111"):
        tool.preflight(run, signer, 1)


def test_main_refuses_a_rehearsal_on_sepolia_or_through_an_endpoint_of_another_machine(tool, monkeypatch, tmp_path):
    """Decision D4, end to end: python3 tools/final_run.py --rehearsal stops before it creates anything when the chain
    is Sepolia, a chain that is not a local test chain, or a local test chain reached through another machine. The
    chain answers through a stub; no settings file is read."""
    import web3
    settings = {"RPC_URL": "http://127.0.0.1:8545", "CONTRACT_V4_ADDRESS": "0x" + "11" * 20, "VERIFIER_ADDRESS": "0x" + "22" * 20,
                "POSEIDON_ADDRESS": "0x" + "33" * 20, "GROTH16_VERIFIER_ADDRESS": "0x" + "44" * 20, "PRIVATE_KEY": "0x" + "55" * 32,
                "FINAL_RUN_OUT": str(tmp_path / "run")}
    monkeypatch.chdir(ROOT)
    monkeypatch.delenv(tool.REFUSALS_ENV, raising=False)
    monkeypatch.setattr(tool, "settings_without_refusals_key", lambda load: None)
    for endpoint, chain_id in (("http://127.0.0.1:8545", tool.SEPOLIA), ("https://node.example.org/v3/a-provider-key", 31337),
                               ("http://127.0.0.1:8545", 1)):
        for name, value in dict(settings, RPC_URL=endpoint).items():
            monkeypatch.setenv(name, value)

        class Answers:                                                # the endpoint answers for `chain_id`
            HTTPProvider = staticmethod(lambda url, request_kwargs=None: url)

            def __init__(self, provider, answer=chain_id):
                self.eth = SimpleNamespace(chain_id=answer)
        monkeypatch.setattr(web3, "Web3", Answers)
        with pytest.raises(tool.Stop) as stopped:
            tool.main(["--rehearsal"])
        assert str(stopped.value).startswith("A rehearsal runs on a local test chain only") and str(stopped.value).endswith(
            f"never sign in place of MetaMask on chain {chain_id}.")
        assert "a-provider-key" not in str(stopped.value) and not (tmp_path / "run").exists()


def _key_files(root, zkey=b"the proving key of zk/build", verification_key=b'{"protocol": "groth16", "nPublic": 7}\n',
               named_zkey=None, named_verification_key=None):
    """The key of a repository root `root` in zk/build and, unless both named sha256 are False, the record of the ceremony
    that names it (or the sha256 given), as zk/verify_ceremony.js writes it."""
    import hashlib
    build, record = root / "zk" / "build", root / "zk" / "ceremony" / "halah_decision_ceremony.json"
    build.mkdir(parents=True, exist_ok=True)
    record.parent.mkdir(parents=True, exist_ok=True)
    (build / "halah_decision.zkey").write_bytes(zkey)
    (build / "halah_decision_verification_key.json").write_bytes(verification_key)
    (build / "halah_decision_setup.txt").write_text(              # its sha256 lines, as zk/build_decision.sh writes them
        f"HALAH decision circuit, setup record\nsha256:\n{hashlib.sha256(zkey).hexdigest()}  halah_decision.zkey\n"
        f"{hashlib.sha256(verification_key).hexdigest()}  halah_decision_verification_key.json\n")
    if named_zkey is False:
        record.unlink(missing_ok=True)
        return None
    record.write_text(json.dumps({
        "ceremony": "trusted setup of the decision circuit (Chapter 7, point 8; decision D17)",
        "final_zkey": {"file": "halah_decision_final.zkey", "sha256": named_zkey or hashlib.sha256(zkey).hexdigest()},
        "verification_key": {"file": "halah_decision_verification_key.json",
                             "sha256": named_verification_key or hashlib.sha256(verification_key).hexdigest()}}, indent=1))
    return hashlib.sha256(zkey).hexdigest()


def test_on_sepolia_the_preflight_stops_unless_the_record_of_the_ceremony_names_the_key_of_zk_build(tool, listed, monkeypatch, tmp_path):
    """Decisions D17 and D19: on chain 11155111 the start stops without the record of the ceremony, or when the record
    names another proving key or another verification key than those of zk/build; with a record that names them the
    'Verification key' line names the record. The trial (--trial) checks no record and says that its folder is not the
    final run, and a local test chain reports the development key. The chain answers through stubs; the files of the key
    are temporary."""
    from eth_account import Account
    from services import identity_service
    root = tmp_path / "repository"
    monkeypatch.setattr(tool, "REPO", str(root))                      # the key and the record are read below this root
    signer, owner, typed = "0x" + "99" * 20, Account.create().address, Account.create()

    def start(folder, **more):
        run = _preflight_run(tool, listed, tmp_path / folder, monkeypatch, owner, refusals=typed, ceremony=True, **more)
        run.parties.refusals_address = typed.address                  # the key typed is the key of the listed account
        return run
    _key_files(root, named_zkey=False)                                # no record
    with pytest.raises(tool.Stop) as stopped:
        tool.preflight(start("a"), signer, 1)
    assert str(stopped.value).startswith("zk/ceremony/halah_decision_ceremony.json is not there: the final run on Sepolia is "
                                         "made with the key of the ceremony (decision D17)")
    assert str(stopped.value).endswith("only the trial of decision D19, with the development key, starts without it (--trial).")
    zkey = _key_files(root, named_zkey="ab" * 32)                     # a record of another proving key
    with pytest.raises(tool.Stop) as stopped:
        tool.preflight(start("b"), signer, 1)
    assert str(stopped.value) == (f"zk/build/halah_decision.zkey is not the key of the ceremony: its sha256 is {zkey}, and "
                                  f"zk/ceremony/halah_decision_ceremony.json names {'ab' * 32}; install the key of the ceremony "
                                  "as step 8 of zk/ceremony/commands.txt says.")
    _key_files(root, named_verification_key="cd" * 32)                # a record of another verification key
    with pytest.raises(tool.Stop, match="zk/build/halah_decision_verification_key.json is not the key of the ceremony"):
        tool.preflight(start("c"), signer, 1)
    (root / "zk" / "ceremony" / "halah_decision_ceremony.json").write_text("not a record")
    with pytest.raises(tool.Stop, match="cannot be read as the record of the ceremony"):
        tool.preflight(start("d"), signer, 1)
    _key_files(root)                                                  # the record names the key of zk/build
    lines, facts = tool.preflight(start("e"), signer, 1)
    assert facts["Verification key"] == ("zk/build matches the deployed Groth16 verifier and the ceremony record "
                                         "zk/ceremony/halah_decision_ceremony.json (the sha256 of zk/build/halah_decision.zkey "
                                         "and of zk/build/halah_decision_verification_key.json)")
    # the trial of decision D19: no record is checked, also when there is none
    _key_files(root, named_zkey=False)
    lines, facts = tool.preflight(start("f", trial=True), signer, 1)
    assert facts["Verification key"] == ("zk/build matches the deployed Groth16 verifier; trial with the development key: no "
                                         "ceremony record checked; this folder is not the final run")
    assert tool.preflight_line("Verification key", facts["Verification key"]) in lines
    # a local test chain reports the development key
    local = start("g", chain_id=31337)
    monkeypatch.setenv("CHAIN_ID", "31337")
    monkeypatch.setattr(identity_service, "CHAIN_ID", 31337)
    lines, facts = tool.preflight(local, signer, 1)
    assert facts["Verification key"] == "zk/build matches the deployed Groth16 verifier; development key, no ceremony record checked"


def test_the_first_start_keeps_the_setup_of_the_key_the_record_of_the_deployment_and_the_machine(tool, listed, monkeypatch, tmp_path):
    """Decisions D17, D18 and D27: at the first start of a run whose key passed the check of the record, setup/ holds the
    record, the verification key, halah_decision_setup.txt and zkey.sha256; chain/deployment.txt is the record of the
    deployment, beside the env file, whose lines name CONTRACT_V4_ADDRESS, and preflight.txt says when there is none;
    preflight.json holds the machine of the run from the first start on. The folder of a trial has no setup/, and its
    preflight.txt and README.md open with the sentence that it is not the final run. All files are temporary."""
    from eth_account import Account
    root, env_folder = tmp_path / "repository", tmp_path / "settings"
    monkeypatch.setattr(tool, "REPO", str(root))
    zkey = _key_files(root)
    signer, owner, typed = "0x" + "99" * 20, Account.create().address, Account.create()
    token = SEPOLIA_SETTINGS["CONTRACT_V4_ADDRESS"]
    env_folder.mkdir()
    (env_folder / "deployment_sepolia_block100.txt").write_text(f"Deployment of 2026-12-01\nConsentSBTv4  {'0x' + 'ee' * 20}  tx 0x{'01' * 32}\n")
    (env_folder / "deployment_chain31337_block7.txt").write_text(f"ConsentSBTv4  {token}\n")
    # the record as blockchain/deploy_v4 writes it beside the env file: named by the block of the first of the four
    # contracts (120), not by the block of ConsentSBTv4 (122, CONTRACT_V4_DEPLOY_BLOCK)
    from blockchain import deploy_v4
    receipts = {"groth16": {"block_number": 120}, "poseidon": {"block_number": 121}, "token": {"block_number": 122},
                "verifier": {"block_number": 123}}
    written = deploy_v4.write_record(str(env_folder / ".env"), 11155111, receipts,
                                     [f"{'ConsentSBTv4':<24} {token}  tx 0x{'02' * 32}  block 122  gas 4,000,000",
                                      f"  CONTRACT_V4_ADDRESS={token}", "  CONTRACT_V4_DEPLOY_BLOCK=122"])
    assert os.path.basename(written) == "deployment_sepolia_block120.txt"
    machine = {"processor": "a processor", "cores": 4, "statement": "4 cores of a processor and 16.0 GiB of memory"}
    import tools.measure_local_timing as timing
    monkeypatch.setattr(timing, "environment", lambda: dict(machine))

    def first_start(folder, **more):
        run = _preflight_run(tool, listed, tmp_path / folder, monkeypatch, owner, refusals=typed, ceremony=True, **more)
        run.parties.refusals_address = typed.address
        lines, facts = tool.preflight(run, signer, 1)
        tool.write_preflight(run, "1", lines, facts, "build" not in run.state, str(env_folder))
        return run, lines
    run, lines = first_start("run")
    out = tmp_path / "run"
    assert sorted(os.listdir(out / "setup")) == ["halah_decision_ceremony.json", "halah_decision_setup.txt",
                                                 "halah_decision_verification_key.json", "zkey.sha256"]
    assert (out / "setup" / "zkey.sha256").read_text() == f"{zkey}  halah_decision.zkey\n"
    for name in ("zk/ceremony/halah_decision_ceremony.json", "zk/build/halah_decision_verification_key.json", "zk/build/halah_decision_setup.txt"):
        assert (out / "setup" / os.path.basename(name)).read_bytes() == (root / name).read_bytes()
    assert (out / "chain" / "deployment.txt").read_bytes() == (env_folder / "deployment_sepolia_block120.txt").read_bytes()
    text = (out / "preflight.txt").read_text()
    assert text.startswith("--- ") and "chain/deployment.txt, a copy of deployment_sepolia_block120.txt" in text
    assert tool.preflight_line("Machine of the run", machine["statement"]) in text
    assert json.loads((out / "preflight.json").read_text())["Machine of the run"] == machine
    # a later start keeps the machine of the first start and copies nothing again
    run.check_build("start of stage 1", root=str(root))
    machine["statement"] = "another machine"
    lines, facts = tool.preflight(run, signer, 2)
    tool.write_preflight(run, "2", lines, facts, "build" not in run.state, str(env_folder))
    assert json.loads((out / "preflight.json").read_text())["Machine of the run"]["statement"] == "4 cores of a processor and 16.0 GiB of memory"
    assert (out / "preflight.txt").read_text().count("Deployment record") == 1
    run.token, run.verifier = SimpleNamespace(address=token), SimpleNamespace(address="0x" + "22" * 20)
    run.write_readme()
    readme = (out / "README.md").read_text()
    assert readme.startswith("# Evidence of the final run of the HALAH prototype")
    assert ("Machine of the run, recorded at its first start (preflight.json, \"Machine of the run\"): 4 cores of a processor "
            "and 16.0 GiB of memory.") in readme
    for row in ("| setup/ |", "| chain/deployment.txt |", "| timings/proof_timing.json |"):
        assert row in readme, row
    # a deployment the tool did not see: preflight.txt says that its record is missing, and the run goes on
    (env_folder / "deployment_sepolia_block120.txt").unlink()
    run, lines = first_start("unseen")
    assert not (tmp_path / "unseen" / "chain" / "deployment.txt").exists()
    assert (tool.preflight_line("Deployment record", f"missing: no deployment_sepolia_block*.txt beside the env file names "
                                f"CONTRACT_V4_ADDRESS {token}, so this is a deployment the tool did not see; the run goes on "
                                "without its record") in (tmp_path / "unseen" / "preflight.txt").read_text())
    # the trial: no setup/, and preflight.txt and README.md open with the sentence that the folder is not the final run
    (root / "zk" / "ceremony" / "halah_decision_ceremony.json").unlink()
    run, lines = first_start("trial", trial=True)
    trial = tmp_path / "trial"
    assert not (trial / "setup").exists()
    assert (trial / "preflight.txt").read_text().splitlines()[0] == tool.TRIAL_LINE == (
        "Trial with the development key: no ceremony record checked; this folder is not the final run.")
    run.check_build("start of stage 1", root=str(root))
    run.token, run.verifier = SimpleNamespace(address=token), SimpleNamespace(address="0x" + "22" * 20)
    run.write_readme()
    assert (trial / "README.md").read_text().splitlines()[0] == tool.TRIAL_LINE
    assert json.loads((trial / "run_state.json").read_text())["trial"] is True


def test_setup_keeps_the_setup_record_of_the_key_checked_only_and_the_deployment_record_written_last_redacted(tool, listed, monkeypatch, tmp_path):
    """Decisions D17 and D18: setup/ keeps zk/build/halah_decision_setup.txt only when one of its lines names the sha256
    of the proving key checked against the record of the ceremony, and its line says so otherwise, also when the file is
    not there; of two records of the deployment that name CONTRACT_V4_ADDRESS (a local test chain deployed again after a
    reset) the one written last is kept, then the one of the larger block; and chain/deployment.txt is the record
    through safe_text.redact. All files are temporary."""
    root = tmp_path / "repository"
    zkey = _key_files(root)
    setup = root / "zk" / "build" / "halah_decision_setup.txt"
    kept = "setup/: halah_decision_ceremony.json, halah_decision_verification_key.json"
    setup.write_text(f"HALAH decision circuit, setup record\nsha256:\n{'ab' * 32}  halah_decision.r1cs\n{zkey}  halah_decision.zkey\n")
    assert tool.keep_setup(str(tmp_path / "a"), root=str(root)) == f"{kept}, halah_decision_setup.txt and zkey.sha256"
    assert (tmp_path / "a" / "setup" / "halah_decision_setup.txt").read_bytes() == setup.read_bytes()
    # the setup record of another key, left in zk/build beside the key of the ceremony, is not kept
    setup.write_text(f"HALAH decision circuit, setup record\nsha256:\n{'cd' * 32}  halah_decision.zkey\n{zkey}  halah_decision.r1cs\n")
    assert tool.keep_setup(str(tmp_path / "b"), root=str(root)) == (
        f"{kept} and zkey.sha256; zk/build/halah_decision_setup.txt does not match: none of its lines names the sha256 of "
        "zk/build/halah_decision.zkey checked, so it is the setup record of another key and was not kept")
    assert sorted(os.listdir(tmp_path / "b" / "setup")) == ["halah_decision_ceremony.json", "halah_decision_verification_key.json",
                                                             "zkey.sha256"]
    # no setup record: the start goes on, and its line says so
    setup.unlink()
    assert tool.keep_setup(str(tmp_path / "c"), root=str(root)) == (
        f"{kept} and zkey.sha256; zk/build/halah_decision_setup.txt is not there and was not kept")
    assert not (tmp_path / "c" / "setup" / "halah_decision_setup.txt").exists()
    # two records name the same address: the one written last, by the time on its first line, then the larger block
    folder, address = tmp_path / "settings", SEPOLIA_SETTINGS["CONTRACT_V4_ADDRESS"]
    folder.mkdir()
    first = "Deployment of 2026-12-0{} 10:00:00 (UTC), python3 -m blockchain.deploy_v4\n"
    (folder / "deployment_chain31337_block100.txt").write_text(first.format(1) + f"ConsentSBTv4  {address}\n")
    (folder / "deployment_chain31337_block9.txt").write_text(first.format(2) + f"ConsentSBTv4  {address}\n")
    assert os.path.basename(tool.deployment_record(str(folder), "chain31337", address)) == "deployment_chain31337_block9.txt"
    (folder / "deployment_chain31337_block100.txt").write_text(first.format(2) + f"ConsentSBTv4  {address}\n")
    assert os.path.basename(tool.deployment_record(str(folder), "chain31337", address)) == "deployment_chain31337_block100.txt"
    # the copy goes through safe_text.redact: no RPC endpoint reaches the evidence, whatever the record holds
    endpoint = "https://node.example.org/v3/a-provider-key"
    monkeypatch.setenv("RPC_URL", endpoint)
    monkeypatch.setenv("CONTRACT_V4_ADDRESS", address)
    (folder / "deployment_chain31337_block100.txt").write_text(first.format(2) + f"ConsentSBTv4  {address}  tx 0x{'02' * 32}\n"
                                                               f"Chain 31337 at {endpoint}\n")
    import tools.measure_local_timing as timing
    monkeypatch.setattr(timing, "environment", lambda: {"statement": "a machine"})
    run = _run(tool, listed, tmp_path / "local")
    run.sepolia, run.network = False, "chain31337"
    lines, machine = run.keep_at_first_start(str(folder))
    copy = (tmp_path / "local" / "chain" / "deployment.txt").read_text()
    assert "a-provider-key" not in copy and "/v3/" not in copy and "Chain 31337 at https://node.example.org" in copy
    assert f"ConsentSBTv4  {address}  tx 0x{'02' * 32}" in copy
    assert tool.preflight_line("Deployment record", "chain/deployment.txt, a copy of deployment_chain31337_block100.txt "
                               "(safe_text.redact)") in lines
    assert not (tmp_path / "local" / "setup").exists() and machine == {"statement": "a machine"}
    # a file that the first start cannot write stops the start with one sentence, before its build is recorded

    def full(env_folder):
        raise OSError(28, "No space left on device")
    run.keep_at_first_start = full
    with pytest.raises(tool.Stop) as stopped:
        tool.write_preflight(run, "1", [], {}, True, str(folder))
    assert str(stopped.value) == (f"What the first start keeps in {run.out} (setup/, chain/deployment.txt) could not be written "
                                  "(No space left on device); the next start keeps it again.")
    assert "build" not in run.state


def test_main_on_sepolia_starts_a_trial_in_its_own_folder_and_the_run_beside_an_open_trial(tool, monkeypatch, tmp_path, capsys):
    """Decision D19 (choice 5), end to end through main(): on Sepolia, python3 tools/final_run.py --trial starts a Run with
    trial set in evidence/final_run_<date>_trial_sepolia; the plain start that follows, while the trial folder is still
    open, starts the run in evidence/final_run_<date>_sepolia, and a later --trial continues the trial folder. main gives
    write_preflight the folder of the env file of blockchain/deploy_v4, and prints the lines of the preflight before the
    first start keeps its files, so a start stopped there has shown them. The chain answers through stubs; nothing is
    sent, and the evidence folders are temporary."""
    import web3
    from blockchain import deploy_v4
    settings = {"RPC_URL": "http://127.0.0.1:8545", "CONTRACT_V4_ADDRESS": "0x" + "11" * 20, "VERIFIER_ADDRESS": "0x" + "22" * 20,
                "POSEIDON_ADDRESS": "0x" + "33" * 20, "GROTH16_VERIFIER_ADDRESS": "0x" + "44" * 20, "PRIVATE_KEY": "0x" + "55" * 32,
                "CHAIN_ID": "11155111", "HALAH_DB_PATH": "", "HALAH_VAULT_PATH": "", "HALAH_KEYSTORE_PATH": "",
                "HALAH_STATUS_LIST_PATH": ""}
    monkeypatch.chdir(ROOT)
    monkeypatch.setattr(tool, "REPO", str(tmp_path))
    monkeypatch.delenv("FINAL_RUN_OUT", raising=False)
    monkeypatch.delenv(tool.REFUSALS_ENV, raising=False)
    monkeypatch.setattr(tool, "settings_without_refusals_key", lambda load: None)
    monkeypatch.setattr(tool, "refusals_key", lambda typed, rehearsal, interactive=None: None)   # stands for the key typed

    class Answers:                                                    # the endpoint answers for Sepolia
        HTTPProvider = staticmethod(lambda url, request_kwargs=None: url)

        def __init__(self, provider):
            self.eth = SimpleNamespace(chain_id=tool.SEPOLIA)
    monkeypatch.setattr(web3, "Web3", Answers)

    class Started(tool.Run):                                          # what main reads of the chain, from stubs
        def connect(self):
            self.chain_id, self.sepolia, self.network = tool.SEPOLIA, True, "sepolia"

        def same_contracts(self):
            pass

        def use_credentials(self):
            pass

        def due_stage(self):
            return 1
    started = []

    def write_preflight(run, stage, lines, facts, first_start, env_folder):
        started.append({"out": run.out, "trial": run.trial, "env_folder": env_folder, "first_start": first_start})
        run.save()                                                    # the folder is now a started run that is not closed
        raise tool.Stop("the first start could not keep its files")
    monkeypatch.setattr(tool, "Run", Started)
    monkeypatch.setattr(tool, "preflight", lambda run, signer, stage: (["Chain                              11155111 (Sepolia)"], {}))
    monkeypatch.setattr(tool, "write_preflight", write_preflight)
    today = datetime.now().strftime("%Y-%m-%d")
    for argv, folder, trial in ((["--trial"], f"final_run_{today}_trial_sepolia", True), ([], f"final_run_{today}_sepolia", False),
                                (["--trial"], f"final_run_{today}_trial_sepolia", True)):
        for name, value in settings.items():                         # main takes PRIVATE_KEY out of its environment
            monkeypatch.setenv(name, value)
        with pytest.raises(tool.Stop, match="the first start could not keep its files"):
            tool.main(argv)
        assert started.pop() == {"out": str(tmp_path / "evidence" / folder), "trial": trial,
                                 "env_folder": os.path.dirname(deploy_v4.ENV_FILE), "first_start": True}
        assert json.loads((tmp_path / "evidence" / folder / "run_state.json").read_text())["trial"] is trial
        assert "Chain                              11155111 (Sepolia)" in capsys.readouterr().out
    assert sorted(os.listdir(tmp_path / "evidence")) == [f"final_run_{today}_sepolia", f"final_run_{today}_trial_sepolia"]


def test_a_trial_and_the_run_never_share_a_folder_and_a_trial_runs_on_sepolia_only(tool, listed, monkeypatch, tmp_path, capsys):
    """Decision D19 (choice 5): the folder of a trial is never continued as the run, nor the reverse, as for a rehearsal;
    a state that does not say trial is not a trial; and python3 tools/final_run.py --trial stops before it creates anything
    on any other chain than Sepolia."""
    import web3
    trial = tool.Run(str(tmp_path / "trial"), listed.about, listed.scenarios, say=lambda line: None, trial=True)
    trial.save()
    for start in ({}, {"rehearsal": True}):
        with pytest.raises(tool.Stop) as stopped:
            tool.Run(str(tmp_path / "trial"), listed.about, listed.scenarios, say=lambda line: None, **start)
        assert str(stopped.value).startswith(f"The folder {tmp_path / 'trial'} holds a trial, and this start is ")
    assert tool.Run(str(tmp_path / "trial"), listed.about, listed.scenarios, say=lambda line: None, trial=True).trial is True
    run = tool.Run(str(tmp_path / "run"), listed.about, listed.scenarios, say=lambda line: None)
    run.save()
    with pytest.raises(tool.Stop) as stopped:
        tool.Run(str(tmp_path / "run"), listed.about, listed.scenarios, say=lambda line: None, trial=True)
    assert str(stopped.value) == (f"The folder {tmp_path / 'run'} holds the run, and this start is a trial: the two never share a "
                                  "folder. Name a new folder with --out or FINAL_RUN_OUT.")
    older = json.loads((tmp_path / "run" / "run_state.json").read_text())
    older.pop("trial")                                                # the state of a run made before the trial existed
    (tmp_path / "run" / "run_state.json").write_text(json.dumps(older))
    with pytest.raises(tool.Stop, match="holds the run, and this start is a trial"):
        tool.Run(str(tmp_path / "run"), listed.about, listed.scenarios, say=lambda line: None, trial=True)
    # --trial on a local test chain
    settings = {"RPC_URL": "http://127.0.0.1:8545", "CONTRACT_V4_ADDRESS": "0x" + "11" * 20, "VERIFIER_ADDRESS": "0x" + "22" * 20,
                "POSEIDON_ADDRESS": "0x" + "33" * 20, "GROTH16_VERIFIER_ADDRESS": "0x" + "44" * 20, "PRIVATE_KEY": "0x" + "55" * 32,
                "FINAL_RUN_OUT": str(tmp_path / "local")}
    monkeypatch.chdir(ROOT)
    monkeypatch.delenv(tool.REFUSALS_ENV, raising=False)
    monkeypatch.setattr(tool, "settings_without_refusals_key", lambda load: None)
    monkeypatch.setattr(tool, "refusals_key", lambda typed, rehearsal, interactive=None: None)   # stands for the key typed
    for name, value in settings.items():
        monkeypatch.setenv(name, value)

    class Answers:                                                    # the endpoint answers for a local test chain
        HTTPProvider = staticmethod(lambda url, request_kwargs=None: url)

        def __init__(self, provider):
            self.eth = SimpleNamespace(chain_id=31337)
    monkeypatch.setattr(web3, "Web3", Answers)
    with pytest.raises(tool.Stop) as stopped:
        tool.main(["--trial"])
    assert str(stopped.value) == "The trial of decision D19 (--trial) runs on Sepolia only, and the endpoint answers for chain 31337."
    assert not (tmp_path / "local").exists()
    # the help of --trial and the docstring name the start that makes Dr Mitchell's request signed by hand (CS-05) with
    # what it needs before it, in the order of stage 1
    with pytest.raises(SystemExit):
        tool.main(["--help"])
    assert "--trial--onlyCS-01,CS-02,CS-03,CS-05" in "".join(capsys.readouterr().out.split())
    assert "python3 tools/final_run.py --trial --only CS-01,CS-02,CS-03,CS-05" in tool.__doc__
    order = [sid for sid, _, _ in tool.Run.STAGES[1]]
    assert [order.index(s) for s in ("CS-01", "CS-02", "CS-03", "CS-05")] == sorted(order.index(s) for s in ("CS-01", "CS-02", "CS-03", "CS-05"))


def test_a_continued_run_checks_again_the_did_key_of_each_metamask_account(tool, listed, tmp_path):
    """parties.json is a file of the evidence: at a later start the did:key it holds for a MetaMask account is checked
    again against the public address of the account, as at the first start, before any credential is issued to it."""
    from eth_account import Account
    about = json.loads(json.dumps(listed.about))
    accounts = {name: Account.create() for name in ("Faisal", "Huda")}
    for name, account in accounts.items():                             # MetaMask accounts of this test, by public address
        about["identities"][name]["address"] = account.address
    first = tool.Run(str(tmp_path), about, [], say=lambda line: None)
    first.parties.load()
    faisal = first.parties.set_did_key("Faisal", tool.did_key_of(accounts["Faisal"]))
    assert tool.Run(str(tmp_path), about, [], say=lambda line: None).parties.load().did("Faisal") == faisal
    path = tmp_path / "parties.json"
    kept = path.read_text()
    layan = [label for label in about["patients"] if label.startswith("did:patient:") and about["patients"][label]["signs_with"] != tool.TEST_WALLET][0]
    for label, did in (("Faisal", tool.did_key_of(accounts["Huda"])), ("Faisal", "did:key:z" + "1" * 40), (layan, "did:patient:another")):
        changed = json.loads(kept)
        changed["parties"][label]["did"] = did
        path.write_text(json.dumps(changed))
        with pytest.raises(tool.Stop) as stopped:
            tool.Run(str(tmp_path), about, [], say=lambda line: None).parties.load()
        assert str(stopped.value).startswith(f"parties.json names {did} for {label}, which is not the identifier of the account")
    path.write_text(kept)
    assert tool.Run(str(tmp_path), about, [], say=lambda line: None).parties.load().did("Faisal") == faisal


def test_a_test_wallet_signs_no_approval_of_a_consent_that_E_does_not_hold(tool, listed, tmp_path, monkeypatch):
    """Like a careful wallet, a test wallet of the tool signs an approval only for a consent of E, over its c, or for
    the re-issue at majority of a consent of E whose patient takes it over (the screen shows the typed data of the
    prepared successor before it is stored, Algorithm 6.3)."""
    from services import identity_service as ids
    run = _run(tool, listed, tmp_path)
    run.chain_id = ids.CHAIN_ID
    guardian = run.did("did:parent:A")
    patient = [label for label, e in listed.about["patients"].items() if label.startswith("did:patient:")
               and e["signs_with"] == tool.TEST_WALLET and "transition" in e["who"]][0]
    with pytest.raises(RuntimeError, match="which E does not hold, and it is not the re-issue"):
        run.sign_for(ids.approval_typed_data(guardian, "a-consent-not-in-E", 7))
    run.trusted = lambda: {"time": datetime(2027, 1, 2, 9, 0)}
    records = [{"consent_id": "c-due", "patient_did": patient}, {"consent_id": "c-done", "patient_did": patient, "successor_id": "c-new"},
               {"consent_id": "c-other", "patient_did": "did:patient:another"}]
    due = {"c-due": "2027-01-02T00:00:00", "c-done": "2027-01-02T00:00:00", "c-other": "2027-01-02T00:00:00"}
    monkeypatch.setattr(run, "_read", lambda query, args=(): [r for r in records if not args or r["consent_id"] in args])
    monkeypatch.setattr(run, "consent", lambda cid: SimpleNamespace(transitions=[{"type": "majority", "due": due[cid]}]))
    assert run.awaiting_take_over(patient) == ["c-due"] and run.awaiting_take_over(guardian) == []
    signature = run.sign_for(ids.approval_typed_data(patient, "the-prepared-successor", 7))
    assert signature.startswith("0x")
    with pytest.raises(RuntimeError, match="which E does not hold"):  # a guardian signs no approval of a successor
        run.sign_for(ids.approval_typed_data(guardian, "the-prepared-successor", 7))
    due["c-due"] = "2027-01-03T00:00:00"                              # before the transition falls due: nothing is signed
    with pytest.raises(RuntimeError, match="which E does not hold"):
        run.sign_for(ids.approval_typed_data(patient, "the-prepared-successor", 7))


# ---- the times of the request path and of each transaction (decisions D19, D22 and D27) ------------------------------------

T0 = 1795000000                                                       # Unix seconds, 2026-11-18T11:06:40 UTC


def _path_times(start, received=0.0, identity=0.25, decision=0.5, proof=3.5, sent=3.75, receipt=15.75):
    """The times a proof reference keeps for a request (services/request_service.proof_times), from `start`."""
    return {"request_received_at": start + received, "identity_checked_at": start + identity,
            "decision_made_at": start + decision, "statement_ms": 41.5, "trees_ms": 820.25, "proving_ms": 2104.5,
            "proof_made_at": start + proof, "submitted_at": start + sent, "confirmed_at": start + receipt}


def _granted(event_id, consent_id, actor, tx_hash, times, **reference):
    return {"event_id": event_id, "consent_id": consent_id, "action": "DATA_ACCESS", "result": "GRANTED", "actor_did": actor,
            "timestamp": "2026-11-18T22:07:00", "tx_hash": None,
            "metadata": {"deny_code": None, "proof_reference": {"tx_hash": tx_hash, "block_number": 20,
                                                                 "reference": dict(reference, times=times)}}}


def _path_ledger_and_events():
    """A ledger and the events of its chain: two granted requests with their proofs, one of them copied and sent first
    by another account, a granted request of a ledger without times, a refused request with a proof, and a granted
    request without a transaction (no chain)."""
    copied = {"note": "...", "transaction": "0xv2", "submitted_by": "0x" + "77" * 20, "own_tx_hash": "0xown"}
    ledger = [
        {"event_id": "e1", "consent_id": "c-1", "action": "STATE_CHECK", "result": "ACTIVE", "metadata": {}},
        _granted("e2", "c-1", "did:key:zMitchell", "0xv1", _path_times(T0 + 0.5)),
        _granted("e3", "c-2", "did:hospital:001", "0xv2", _path_times(T0 + 100, receipt=9.75), verified_by_another_transaction=copied),
        _granted("e4", "c-2", "did:hospital:001", "0xv3", {}),       # a row written before the times were recorded
        dict(_granted("e5", "c-1", "did:hospital:001", None, _path_times(T0 + 200)), result="DENIED"),
        dict(_granted("e6", "c-1", "did:hospital:001", None, {}), metadata={"proof_reference": {"digest": "0x01"}})]
    events = [{"tx_hash": "0xv1", "block_number": 20, "block_timestamp": T0 + 16, "event": "ConsentVerified",
               "arguments": {"tag": "5", "t": str(T0 - 120), "result": True}},
              {"tx_hash": "0xv2", "block_number": 21, "block_timestamp": T0 + 108, "event": "ConsentVerified",
               "arguments": {"tag": "6", "t": str(T0 - 40), "result": True}},
              {"tx_hash": "0xv3", "block_number": 22, "block_timestamp": T0 + 300, "event": "ConsentVerified",
               "arguments": {"tag": "7", "t": str(T0 + 290), "result": True}}]
    return ledger, events


def test_request_path_breaks_each_granted_request_into_the_five_stages_and_the_age_of_t_in_one_unit(tool):
    """Decisions D22 and D19: from a ledger and the events of the chain alone, one row for each granted request with its
    proof: the five stages in seconds, the trees and the prover beside the proof generation, the total and the stage that
    dominates, and t of the ConsentVerified event with the age of t at the block that included it, in seconds as well."""
    ledger, events = _path_ledger_and_events()
    out = tool.request_path(ledger, events, {"e2": "CS-05", "e3": "S6-01"}, {"c-1": "L", "c-2": "K22"},
                            lambda did: {"did:key:zMitchell": "Mitchell"}.get(did, did))
    assert out["unit"] == "seconds for the stages, the total and the age of t; milliseconds for trees_ms and proving_ms"
    assert [s["stage"] for s in out["stages"]] == ["identity check", "decision", "proof generation", "submission", "confirmation"]
    first, copied, old = out["rows"]                                  # the refused request and the one without a chain are not rows
    assert {k: first[k] for k in ("scenario", "consent", "requester", "tx_hash")} == {
        "scenario": "CS-05", "consent": "L", "requester": "Mitchell", "tx_hash": "0xv1"}
    assert [first[c] for c in ("identity_check_s", "decision_s", "proof_generation_s", "submission_s", "confirmation_s")] == [
        0.25, 0.25, 3.0, 0.25, 12.0]
    assert (first["trees_ms"], first["proving_ms"]) == (820.25, 2104.5)  # beside the proof generation, as the reference keeps them
    assert first["total_s"] == 15.75 == sum(first[c] for c in ("identity_check_s", "decision_s", "proof_generation_s",
                                                                "submission_s", "confirmation_s"))
    assert first["dominant_stage"] == "confirmation"
    # t from the event and the age of t at the block that included it, in seconds like the stages: 136 s
    assert (first["t"], first["block_number"], first["block_time_utc"], first["age_of_t_s"]) == (
        T0 - 120, 20, "2026-11-18T11:06:56+00:00", 136)
    assert first["own_tx_hash"] is None
    # a verification copied by another account: the stages are those of the server's own transaction, named beside them,
    # and t and its block are those of the transaction of the reference
    assert (copied["tx_hash"], copied["own_tx_hash"], copied["confirmation_s"], copied["age_of_t_s"]) == ("0xv2", "0xown", 6.0, 148)
    # a row without the times: no stage, total or dominant stage is guessed, and its age of t is still read from the chain
    assert [old[c] for c in ("identity_check_s", "proof_generation_s", "total_s", "dominant_stage", "proving_ms")] == [None] * 5
    assert old["age_of_t_s"] == 10
    # the largest age at the foot, with twice its value (decision D19)
    assert (out["largest_age_of_t_s"], out["twice_the_largest_age_of_t_s"]) == (148, 296)
    # the same file from the same inputs, whoever computes it (the D19 trial folder), and nothing without a granted request
    assert tool.request_path(ledger, events, {"e2": "CS-05", "e3": "S6-01"}, {"c-1": "L", "c-2": "K22"},
                             lambda did: {"did:key:zMitchell": "Mitchell"}.get(did, did)) == out
    assert tool.request_path(ledger[4:], events)["rows"] == [] and tool.request_path([], [])["largest_age_of_t_s"] is None


class _Chain:
    """Stands for the chain of the run in export_chain: the receipt, the block and the decoded events of each transaction
    (no network). A transaction it does not hold is NOT FOUND."""

    def __init__(self, transactions):
        self.transactions = transactions                              # tx hash -> (block, block timestamp, [(event, args)])
        self.eth = SimpleNamespace(get_code=lambda address: b"\x60", get_transaction=lambda tx_hash: {"gasPrice": 1},
                                   get_transaction_receipt=self.receipt,
                                   get_block=lambda n: {"timestamp": {b: t for b, t, _ in transactions.values()}[n]})

    def receipt(self, tx_hash):
        block, _, _ = self.transactions[tx_hash]
        return {"transactionHash": tx_hash, "blockNumber": block, "status": 1, "gasUsed": 60000, "effectiveGasPrice": 2,
                "to": "0x" + "33" * 20, "from": "0x" + "44" * 20}

    @staticmethod
    def from_wei(value, unit):
        return value / 10 ** 18

    def decoder(self, name):
        return lambda: SimpleNamespace(process_receipt=lambda receipt, errors=None: [
            {"args": args} for event, args in self.transactions[receipt["transactionHash"]][2] if event == name])

    def contracts(self):
        call = lambda value: lambda *a: SimpleNamespace(call=lambda: value)
        token = SimpleNamespace(address="0x" + "11" * 20, consent_count=lambda: 4, contract=SimpleNamespace(
            functions=SimpleNamespace(owner=call("0x" + "55" * 20), hasher=call("0x" + "66" * 20)),
            events=SimpleNamespace(ConsentIssued=self.decoder("ConsentIssued"), ConsentRevoked=self.decoder("ConsentRevoked"))))
        verifier = SimpleNamespace(address="0x" + "22" * 20, contract=SimpleNamespace(
            functions=SimpleNamespace(proofVerifier=call("0x" + "77" * 20), consentToken=call(token.address)),
            events=SimpleNamespace(ConsentVerified=self.decoder("ConsentVerified"))))
        return token, verifier


def _times(sent, receipt):
    return {"submitted_at": T0 + sent, "confirmed_at": T0 + receipt}


def test_receipts_and_submit_confirmation_take_one_definition_from_the_client_times_and_agree(tool, listed, tmp_path):
    """Decisions D22 and D27: the submit-to-confirmation time of every mint, revoke and verification is that of the client,
    from the send of the signed transaction to its receipt, which its row keeps; export_chain and
    tools/submit_confirmation.py pair each transaction with its row the same way, so chain/receipts.csv and
    timings/submit_confirmation.json agree. A verification copied by another account keeps its own times beside its own
    transaction and its reference has no latency; a revoke the chain already held, and a row of a ledger without the
    client times, have none; the mint and the revoke of a transition at majority have the times of their own receipts."""
    import csv
    from tools import submit_confirmation
    run = _run(tool, listed, tmp_path)
    run.state["consents"].update({"K22": "c-1", "KTR": "c-2", "KTR2": "c-3", "KOLD": "c-4"})
    run.state["added"] = {"S5-01": ["e2"], "S6-01": ["e4"], "S6-13": ["e7", "e8"], "S6-20": ["e9", "e10"], "S7-07": ["e11"]}
    copied = {"note": "...", "transaction": "0xv2", "submitted_by": "0x" + "77" * 20, "own_tx_hash": "0xown"}
    transition = {"lifecycle": {"operation": "TRANSITION"}}
    rows = [
        {"event_id": "e1", "consent_id": "c-1", "action": "MINT_SBT", "result": "SUCCESS", "timestamp": "2026-11-18T22:00:00"},
        {"event_id": "e2", "consent_id": "c-1", "action": "ONCHAIN_MINT", "result": "SUCCESS", "tx_hash": "0xm1", "block_number": 10,
         "timestamp": "2026-11-18T22:05:00", "metadata": {"token_id": 1, "times": _times(0, 12.5)}},
        {"event_id": "e3", "consent_id": "c-1", "action": "STATE_CHECK", "result": "ACTIVE", "timestamp": "2026-11-18T22:06:00",
         "metadata": {"lifecycle": {"operation": "ACCESS"}}},
        _granted("e4", "c-1", "did:hospital:001", "0xv1", _path_times(T0 + 30)),
        _granted("e5", "c-1", "did:hospital:001", "0xv2", _path_times(T0 + 60), verified_by_another_transaction=copied),
        {"event_id": "e6", "consent_id": "c-2", "action": "STATE_CHECK", "result": "ACTIVE", "timestamp": "2026-11-18T22:08:00",
         "metadata": transition},
        # the transition at majority written by capacity_service: the times passed through from the two receipts
        {"event_id": "e7", "consent_id": "c-3", "action": "ONCHAIN_MINT", "result": "SUCCESS", "tx_hash": "0xm2", "block_number": 13,
         "timestamp": "2026-11-18T22:09:00", "metadata": {"token_id": 2, "predecessor_id": "c-2", "capacity_transition": "tr",
                                                         "times": _times(100, 110.5)}},
        {"event_id": "e8", "consent_id": "c-2", "action": "ONCHAIN_REVOKE", "result": "SUCCESS", "tx_hash": "0xr1", "block_number": 14,
         "timestamp": "2026-11-18T22:09:30", "metadata": {"token_id": "SBT-9", "capacity_transition": "tr", "times": _times(111, 123)}},
        {"event_id": "e9", "consent_id": "c-1", "action": "ONCHAIN_REVOKE", "result": "FAILED", "tx_hash": None,
         "timestamp": "2026-11-18T22:10:00", "metadata": {"attempt": 1, "times": None}},
        {"event_id": "e10", "consent_id": "c-1", "action": "ONCHAIN_REVOKE", "result": "SUCCESS", "tx_hash": "0xr2", "block_number": 15,
         "timestamp": "2026-11-18T22:10:05", "metadata": {"attempt": 2, "already_revoked": True, "times": None}},
        {"event_id": "e11", "consent_id": "c-4", "action": "ONCHAIN_MINT", "result": "SUCCESS", "tx_hash": "0xm3", "block_number": 16,
         "timestamp": "2026-11-18T22:11:00", "metadata": {"token_id": 4}}]        # a ledger without the client times
    chain = _Chain({"0xm1": (10, T0 + 13, [("ConsentIssued", {"tokenId": 1, "commitment": 7})]),
                    "0xv1": (11, T0 + 46, [("ConsentVerified", {"tag": 5, "t": T0 + 20, "result": True})]),
                    "0xv2": (12, T0 + 70, [("ConsentVerified", {"tag": 6, "t": T0 + 50, "result": True})]),
                    "0xm2": (13, T0 + 111, [("ConsentIssued", {"tokenId": 2, "commitment": 8})]),
                    "0xr1": (14, T0 + 124, [("ConsentRevoked", {"tokenId": 9})]),
                    "0xr2": (15, T0 + 130, [("ConsentRevoked", {"tokenId": 1})]),
                    "0xm3": (16, T0 + 140, [("ConsentIssued", {"tokenId": 4, "commitment": 9})])})
    run.w3, run.chain_id, run.sepolia = chain, 31337, False
    run.token, run.verifier = chain.contracts()
    run.ledger = lambda: list(rows)
    ledger = run.export_ledger()
    receipts = run.export_chain(ledger)
    with open(tmp_path / "chain" / "receipts.csv", encoding="utf-8") as f:
        written = {r["tx_hash"]: r for r in csv.DictReader(f)}
    latency = {tx: written[tx]["latency_s"] for tx in written}
    assert latency == {"0xm1": "12.5", "0xv1": "12.0", "0xv2": "", "0xm2": "10.5", "0xr1": "12.0", "0xr2": "", "0xm3": ""}
    assert {r["tx_hash"]: r["action"] for r in receipts} == {"0xm1": "mint", "0xv1": "verification", "0xv2": "verification",
                                                             "0xm2": "mint", "0xr1": "revoke", "0xr2": "revoke", "0xm3": "mint"}
    # the client times in ISO form (UTC), not the timestamps of the ledger rows (MINT_SBT, STATE_CHECK) that started each step
    assert (written["0xm1"]["submitted_at"], written["0xm1"]["confirmed_at"]) == ("2026-11-18T11:06:40.000000+00:00",
                                                                                  "2026-11-18T11:06:52.500000+00:00")
    assert written["0xr1"]["submitted_at"] > written["0xm2"]["confirmed_at"]       # the transition revoke after the mint receipt
    own = next(r for r in receipts if r["tx_hash"] == "0xv2")["own_transaction"]
    assert own == {"tx_hash": "0xown", "submitted_at": "2026-11-18T11:07:43.750000+00:00",
                   "confirmed_at": "2026-11-18T11:07:55.750000+00:00"}
    assert all("own_transaction" not in r for r in receipts if r["tx_hash"] != "0xv2")
    # submit_confirmation agrees with receipts.csv, transaction for transaction
    measured = submit_confirmation.measure(str(tmp_path))
    assert measured["ledger_transactions_without_event"] == []
    for t in measured["transactions"]:
        row = written[t["tx_hash"]]
        assert (row["submitted_at"] or None, row["confirmed_at"] or None) == (t["submitted_at"], t["confirmed_at"])
        assert (float(row["latency_s"]) if row["latency_s"] else None) == t["seconds"]
    assert [(x["tx_hash"], x["why"]) for x in measured["left_out"]] == [
        ("0xv2", submit_confirmation.COPIED), ("0xr2", submit_confirmation.ALREADY_REVOKED), ("0xm3", submit_confirmation.NO_CLIENT_TIMES)]
    assert measured["summary"]["mint"] == {"n": 2, "median_s": 11.5, "min_s": 10.5, "max_s": 12.5}
    # the events keep the timestamp of their block, and the request path is written from them at the closing
    with open(tmp_path / "chain" / "events.json", encoding="utf-8") as f:
        assert [e["block_timestamp"] for e in json.load(f)] == [T0 + 13, T0 + 46, T0 + 70, T0 + 111, T0 + 124, T0 + 130, T0 + 140]
    path = run.export_request_path(ledger)
    assert [(r["scenario"], r["consent"], r["tx_hash"], r["age_of_t_s"], r["own_tx_hash"]) for r in path["rows"]] == [
        ("S6-01", "K22", "0xv1", 26, None), ("", "K22", "0xv2", 20, "0xown")]
    with open(tmp_path / "chain" / "request_path.csv", encoding="utf-8") as f:
        table = list(csv.DictReader(f))
    assert list(table[0]) == tool.REQUEST_PATH_COLUMNS and len(table) == 4
    assert [(r["scenario"], r["age_of_t_s"]) for r in table[2:]] == [("largest age of t at inclusion", "26"),
                                                                     ("twice the largest age of t (decision D19)", "52")]
    assert json.loads((tmp_path / "chain" / "request_path.json").read_text())["twice_the_largest_age_of_t_s"] == 52


def test_mint_done_keeps_the_times_of_the_client_and_names_a_mint_found_on_chain_later(tool, listed, tmp_path):
    """chain/mints.json keeps the submit and confirm times that the client took for each mint, those of its ONCHAIN_MINT
    row (the one definition, decisions D22 and D27). A row written from the chain after ONCHAIN_LOOKUP FOUND holds none:
    the scenario is not given a check of its times, and the closing names it and leaves it out of the figures."""
    run = _continued(tool, listed, tmp_path, [])
    run.current = "S5-01"
    row = {"event_id": "e2", "consent_id": "c-1", "action": "ONCHAIN_MINT", "result": "SUCCESS", "tx_hash": "0xm1",
           "block_number": 10, "timestamp": "2026-11-18T22:05:00", "metadata": {"token_id": 1, "times": _times(0, 12.5)}}
    known = run.mint_done("K22", "c-1", row)
    assert (known["submitted_at"], known["confirmed_at"], known["seconds"], known["no_time"]) == (
        "2026-11-18T11:06:40.000000+00:00", "2026-11-18T11:06:52.500000+00:00", 12.5, None)
    assert "submitted_row" not in known
    assert run.state["observed"]["S5-01"]["checks"]["the mint of K22 has its submit and confirm times"] is True
    found = dict(row, event_id="e3", tx_hash="0xm9", metadata={"token_id": 2, "reconciled_from_chain": True})
    run.current = "S5-02"
    known = run.mint_done("K23", "c-2", found)
    assert known["seconds"] is None and known["reconciled_from_chain"] is True
    assert "the mint of K23 has its submit and confirm times" not in run.state["observed"]["S5-02"]["checks"]
    run.state["closing_checks"] = {}
    run.check_mints([{"action": "mint", "tx_hash": "0xm1", "submitted_at": "x", "confirmed_at": "y"},
                     {"action": "mint", "tx_hash": "0xm9", "submitted_at": "", "confirmed_at": ""}])
    check = run.state["closing_checks"]["every mint has its submit and confirm times"]
    assert check["passed"] is True and check["detail"].endswith("(no times of the client; not in the submit-to-confirmation "
                                                                "figures): K23")


class _Requests:
    """Stands for the Clinician screen in the request of the run: each request adds the DATA_ACCESS row of the next
    outcome of `outcomes` to the ledger `rows`: its result, its deny code and the reason text of the verifier contract, or
    in place of the reason text the fields that its metadata holds."""

    def __init__(self, rows, folder, outcomes):
        self.rows, self.folder, self.outcomes, self.clicks = rows, folder, list(outcomes), []
        os.makedirs(folder, exist_ok=True)

    def shot(self, name):
        if name:
            open(os.path.join(self.folder, f"{name}.png"), "w").close()

    def add(self, consent_id, requester, scope, purpose):
        result, deny_code, reason_text = self.outcomes.pop(0)
        reference = {"digest": "0x01", "reference": {"times": _path_times(T0)}}
        if result == "GRANTED":
            reference.update(tx_hash="0x" + f"{len(self.rows):064x}", block_number=20)
        elif not isinstance(reason_text, dict):
            reference["reference"]["reason_text"] = reason_text
        self.rows.append({"event_id": f"e{len(self.rows) + 1}", "consent_id": consent_id, "action": "DATA_ACCESS", "result": result,
                          "actor_did": requester, "scope": list(scope), "purpose": purpose, "timestamp": "2026-11-18T22:07:00",
                          "metadata": {"deny_code": deny_code, "deny_codes": [deny_code] if deny_code else [],
                                       "failed_checks": ["proof"] if deny_code == "PROOF-FAILED" else [],
                                       "modules_released": list(scope) if result == "GRANTED" else [],
                                       "time_source": "block-timestamp", "proof_reference": reference,
                                       **(reason_text if isinstance(reason_text, dict) else {})}})

    def request(self, consent_id, requester, scope, purpose, context, shot_before=None, shot_after=None):
        self.clicks.append("request")
        self.add(consent_id, requester, scope, purpose)
        self.shot(shot_after)

    def view_clinician(self, consent_id, requester, scope, purpose, shot=None):
        self.shot(shot)


TOO_OLD = ("DENIED", "PROOF-FAILED", "time is too old")
GRANTED = ("GRANTED", None, None)


def _requesting(tool, listed, folder, outcomes):
    rows = []
    run = _continued(tool, listed, folder, rows)
    run.screens = _Requests(rows, str(folder / "screens"), outcomes)
    run.state["consents"].update({"K22": "c-1", "L": "c-2"})
    run.current = "S6-01"
    return run, rows


def test_a_request_refused_because_its_time_is_too_old_is_made_once_more_with_a_new_t(tool, listed, tmp_path):
    """Decision D19: a request that a step expects GRANTED, refused with PROOF-FAILED because the verifier contract found
    its time t too old, is made once more at once by a test wallet; the refused row stays in E, a remark says so, and the
    proof time of the request that was granted is returned (proving_ms, decision D22)."""
    run, rows = _requesting(tool, listed, tmp_path, [TOO_OLD, GRANTED])
    got = run.request("K22", after="S6-01_02_clinician_granted_records")
    assert run.screens.clicks == ["request", "request"] and got["outcome"] == "GRANTED" and got["event_id"] == "e2"
    assert [e["result"] for e in rows] == ["DENIED", "GRANTED"]       # the refused row stays in the ledger
    assert got["proving_ms"] == 2104.5
    (remark,) = run.state["results"]["S6-01"]["notes"]
    assert remark == ("the request on K22 was refused with PROOF-FAILED because the verifier contract found its time t too "
                      "old ('time is too old'), and the same request was made once more with a new t (decision D19); the "
                      "refused record e1 stays in the ledger")
    # once only: a second refusal for the same reason is the outcome of the step
    run, rows = _requesting(tool, listed, tmp_path / "twice", [TOO_OLD, TOO_OLD, GRANTED])
    with pytest.raises(RuntimeError, match="the request on K22 was DENIED and the step S6-01_02_clinician_granted_records "
                                           "expects GRANTED"):
        run.request("K22", after="S6-01_02_clinician_granted_records")
    assert run.screens.clicks == ["request", "request"] and len(rows) == 2


@pytest.mark.parametrize("outcome, after", [
    (("DENIED", "PROOF-FAILED", "proof is not valid"), "S6-01_02_clinician_granted_records"),   # another reason of the contract
    (("DENIED", "REVOKED", "time is too old"), "S6-01_02_clinician_granted_records"),            # another deny code
    (TOO_OLD, "S6-03_01_clinician_denied_out_of_scope"),                                         # a step that expects DENIED
    (TOO_OLD, None)])                                                                            # a step that expects nothing
def test_a_request_is_never_made_again_for_another_reason(tool, listed, tmp_path, outcome, after):
    run, rows = _requesting(tool, listed, tmp_path, [outcome, GRANTED])
    try:
        got = run.request("K22", after=after)
    except RuntimeError as error:                                     # the step expected GRANTED: its outcome, unchanged
        assert str(error).startswith("the request on K22 was DENIED") and "_granted" in after
    else:
        assert got["outcome"] == "DENIED" and "_granted" not in (after or "")
    assert run.screens.clicks == ["request"] and len(rows) == 1 and not run.state["results"]["S6-01"].get("notes")


def test_a_party_who_signs_by_hand_is_told_to_make_the_refused_request_again_and_cs_05_gives_her_proof_time(
        tool, listed, tmp_path, monkeypatch):
    """Decision D19 for Dr Mitchell, who signs by hand: the tool tells her step to make the same request once more and
    waits for the next row. CS-05 notes her proof time from the proof reference of the request granted (decision D22)."""
    run, rows = _requesting(tool, listed, tmp_path, [TOO_OLD, GRANTED])
    mitchell = "did:key:zMitchell"
    monkeypatch.setattr(run, "did", lambda label: mitchell if label == "Mitchell" else label)
    monkeypatch.setattr(run.parties, "by_hand", lambda label: label == "Mitchell")
    told = []

    def hand_step(label, lines, done, shots=()):                      # Dr Mitchell makes the request in MetaMask
        told.append(lines)
        run.screens.add("c-2", mitchell, ["Observation", "Medication"], "Treatment")
        return done()
    run.hand_step = hand_step
    run.verification = lambda tx_hash: (None, {"result": True})
    run.current = "CS-05"
    run.cs_05()
    assert len(told) == 2 and len(rows) == 2 and [e["result"] for e in rows] == ["DENIED", "GRANTED"]
    assert told[0][0].startswith("request Observation, Medication for Treatment on the consent L")
    assert told[1][0].startswith("make the same request once more: Observation, Medication for Treatment on the consent L")
    assert told[1][1] == ("It was refused because the verifier contract found its time t too old ('time is too old', "
                          "decision D19). Prepare it again, so that it takes a new t, and sign it at once.")
    observed = run.state["observed"]["CS-05"]
    assert observed["outcome"] == "GRANTED" and observed["proving_ms"] == 2104.5


# ---- S6-06 and S6-18 under decision D8, and the further scenarios of Chapter 6 with an adversary (S6-24 to S6-30) ---------

def test_s6_06_and_s6_18_are_requests_of_the_us_clinician_on_k35_and_declare_no_context(tool, listed, tmp_path):
    """Decision D8: the Clinician screen takes the context of a request from the requester's credential, and its action
    refuses to declare another one. S6-06 and S6-18 are requests of did:hospital:004, whom K35 names and whose credential
    is issued for US, on K35: the screen action is given nothing but the default, and the refusal is CONTEXT-MISMATCH
    alone with the context US recorded."""
    from tools.final_run_screens import Screens
    rows = []
    run = _continued(tool, listed, tmp_path, rows)
    run.state["consents"]["K35"] = "consent-35"
    typed, codes = [], ["CONTEXT-MISMATCH"]

    def request(consent_id, requester, scope, purpose, context, shot_before=None, shot_after=None):
        page = SimpleNamespace(open=lambda role: typed.append(role), fill=lambda label, value: typed.append((label, value)),
                               pick=lambda label, value: typed.append((label, value)), choose=lambda label, values: None)
        # the screen action itself, which stops on a declared context other than AU
        Screens.clinician(page, consent_id, requester, scope, purpose, context)
        run.screens.row(consent_id, "STATE_CHECK", "ACTIVE", actor="System", lifecycle={"operation": "ACCESS"})
        run.screens.row(consent_id, "DATA_ACCESS", "DENIED", actor=requester, scope=scope, purpose=purpose, context="US",
                        deny_code=codes[0], deny_codes=list(codes), failed_checks=["VP"], modules_released=[],
                        time_source="block-timestamp")
        run.screens.shot(shot_after)
    run.screens.request = request
    for sid in ("S6-06", "S6-18"):
        run.run_part(1, sid, "", sid.lower().replace("-", "_"))
        assert run.state["results"][sid]["result"] == "PASS", run.state["results"][sid]
        assert run.state["observed"][sid]["context"] == "US" and run.state["observed"][sid]["deny_codes"] == ["CONTEXT-MISMATCH"]
    us_clinician = run.did("did:hospital:004")
    assert typed == ["Clinician", ("Enter Authorised Consent ID", "consent-35"), ("Your Clinician DID (requester)", us_clinician)] * 2
    assert [(e["consent_id"], e["actor_did"]) for e in rows if e["action"] == "DATA_ACCESS"] == [("consent-35", us_clinician)] * 2
    # a refusal with a second code beside CONTEXT-MISMATCH is not the refusal of the scenario
    codes.append("PURPOSE-MISMATCH")
    run.state["done"].remove("S6-18:")
    run.run_part(1, "S6-18", "", "s6_18")
    assert run.state["results"]["S6-18"]["result"] == "FAIL"
    assert run.state["results"]["S6-18"]["differences"] == [
        "deny_codes: observed ['CONTEXT-MISMATCH', 'PURPOSE-MISMATCH'], expected ['CONTEXT-MISMATCH']"]


def test_kgr_names_the_second_clinician_and_the_run_keeps_eight_accepted_verifications(tool, listed):
    """Decision D33 with approved run-tool choice 1: KGR, an existing consent, names did:hospital:005, a test wallet whose
    credential names the scenario patient as treated, which makes the one granted request on KGR (S6-02) and the request
    after its revocation (S6-12). The run keeps eleven mints, five revokes and eight accepted verifications (decision D22),
    and the gas the signer must hold covers them at the figures the comment of ESTIMATED_GAS names, with its margin."""
    kgr = listed.about["consents"]["KGR"]
    assert tool.SECOND_CLINICIAN == kgr["clinician"] == "did:hospital:005"
    assert kgr["patient"] == "did:patient:5f01f823-c8e8-9e40-c911-54b7b1ad843a"
    party = listed.about["identities"]["did:hospital:005"]
    assert (party["signs_with"], party["claims_of"]) == (tool.TEST_WALLET, "did:hospital:005")
    from tools import issue_demo_credentials as idc
    assert ("did:hospital:005", "Hospital 005", "AU", [idc.SCENARIOS]) in idc.DOCTORS and idc.SCENARIOS == kgr["patient"]
    assert "REQUEST on KGR: requester did:hospital:005" in listed.by_id["S6-02"]["steps"][1]
    assert "did:hospital:005 notified" in listed.by_id["S6-02"]["expected"]
    assert listed.by_id["S6-12"]["steps"][0].startswith("REQUEST on KGR: requester did:hospital:005")
    assert "did:hospital:001" not in json.dumps([listed.by_id["S6-02"], listed.by_id["S6-12"]])
    sent = listed.about["transactions_of_the_run"]
    assert (len(sent["mints"]), len(sent["revokes"]), len(sent["accepted_verifications"])) == (11, 5, 8)
    assert sent["accepted_verifications"].count("S6-02") == 1 and "KGR" in sent["mints"] and "KGR" in sent["revokes"]
    # the largest mint, revoke and verification of the November run on Sepolia, a margin of one fifth, up to the million
    need = (11 * 1_283_238 + 5 * 2_314_701 + 8 * 379_678) * 6 / 5
    assert need == 34_471_856.4 and tool.ESTIMATED_GAS == 35_000_000


def test_s6_02_and_s6_12_are_requests_of_did_hospital_005_and_their_checks_name_it(tool, listed, tmp_path):
    """S6-02 makes its granted request on KGR as did:hospital:005 and checks that the guardian's revocation notifies it;
    S6-12 asks again as did:hospital:005 and is refused with REVOKED. A revocation that notifies did:hospital:001 fails the
    check of S6-02."""
    def attempt(folder, notify):
        rows, revoked = [], {}
        run = _continued(tool, listed, folder, rows)
        run.record = lambda consent_id: {"revoked": revoked.get(consent_id, False)}

        def guardian_revoke(consent_id, guardian, shot=None):         # the guardian's revocation, as the application records it
            run.screens.row(consent_id, "ONCHAIN_REVOKE", "SUCCESS", actor="Blockchain", tx="0x" + "cc" * 32, block=12)
            run.screens.row(consent_id, "REVOKE_CONSENT", "SUCCESS", actor=guardian, revocation="REVOKED", revoker_role="Guardian",
                            complete=True, basis="one guardian before majority", recipients=[run.did(notify)],
                            shredded={"shredded": True})
            revoked[consent_id] = True
            run.screens.shot(shot)
        run.screens.guardian_revoke = guardian_revoke
        run.screens.anchored = lambda consent_id, shot=None: run.screens.shot(shot)   # the Guardian screen after the mint
        run.run_part(1, "S6-02", "creation, issue and the granted request", "s6_02_issue")
        run.run_part(1, "S6-02", "the guardian's revocation", "s6_02_revoke")

        def refused(consent_id, requester, scope, purpose, context, shot_before=None, shot_after=None):
            run.screens.shot(shot_before)
            run.screens.row(consent_id, "STATE_CHECK", "REVOKED", actor="System", lifecycle={"operation": "ACCESS"})
            run.screens.row(consent_id, "DATA_ACCESS", "DENIED", actor=requester, scope=scope, purpose=purpose, deny_code="REVOKED",
                            failed_checks=["VL"], decision_matrix={"VA": True, "VL": False}, modules_released=[],
                            time_source="block-timestamp")
            run.screens.shot(shot_after)
        run.screens.request = refused
        run.run_part(1, "S6-12", "", "s6_12")
        return run, rows

    run, rows = attempt(tmp_path / "run", "did:hospital:005")
    second = run.did("did:hospital:005")
    assert second != run.did("did:hospital:001") and second.startswith("did:key:")
    kgr = run.state["consents"]["KGR"]
    assert [(e["consent_id"], e["actor_did"], e["result"]) for e in rows if e["action"] == "DATA_ACCESS"] == [
        (kgr, second, "GRANTED"), (kgr, second, "DENIED")]
    for sid, checks in (("S6-02", {"the request before the revocation is granted", "the request is made by did:hospital:005",
                                   "the basis is one guardian before majority", "the recipient did:hospital:005 is notified",
                                   "the copy is deleted and its keys are destroyed"}),
                        ("S6-12", {"VA passes and VL fails", "nothing is released", "the request is made by did:hospital:005"})):
        result = run.state["results"][sid]
        assert result["result"] == "PASS", result
        observed = result["observed"]["checks"]
        assert checks <= set(observed) and all(good is True for good in observed.values())
    # a revocation whose notice names did:hospital:001 is not the one of S6-02
    run, rows = attempt(tmp_path / "other", "did:hospital:001")
    assert run.state["results"]["S6-02"]["result"] == "FAIL"
    assert run.state["results"]["S6-02"]["differences"] == ["check failed: the recipient did:hospital:005 is notified"]


def test_the_evidence_names_neither_the_machine_nor_its_folder(tool, tmp_path):
    """The files that pytest, the gas tool and the deployment write name a file of the repository by its place in it, and
    junit.xml loses the name of the machine and nothing else: its results are read as before."""
    place = os.path.join(tool.REPO, "tests", "test_zk.py")
    junit = tmp_path / "junit.xml"
    junit.write_text('<testsuites name="pytest tests"><testsuite name="pytest" skipped="1" tests="2" hostname="machine-1234">'
                     '<testcase classname="tests.test_zk" name="test_one" />'
                     f'<testcase classname="tests.test_zk" name="test_two"><skipped message="hostname=here">{place}:17</skipped>'
                     '</testcase></testsuite></testsuites>')
    before = tool.test_results(str(junit))
    tool.leave_out_machine_in(str(junit))
    text = junit.read_text()
    assert "machine-1234" not in text and tool.REPO not in text
    assert ">tests/test_zk.py:17<" in text and 'message="hostname=here"' in text
    assert tool.test_results(str(junit)) == before and len(before) == 2
    assert tool.leave_out_machine(f"WROTE {tool.REPO}{os.sep}evidence/run/gas.json") == "WROTE evidence/run/gas.json"
    tool.leave_out_machine_in(str(tmp_path / "missing.json"))          # a file that was not written is no error
    assert not (tmp_path / "missing.json").exists()


def test_revocation_during_the_request_path_is_judged_at_each_closing_from_the_junit_file_of_its_suite(tool, listed, tmp_path):
    """S6-24 (approved run-tool choice): the two interleavings of tests/test_revocation_release.py run in the test suite,
    and the closing judges the scenario from the results of its own suite, read from the JUnit file: NO DATA RELEASED
    when both passed, FAIL when one failed or was skipped, and NOT RUN when the closing runs no suite."""
    rows = [_decision("e1", "STATE_CHECK", "block-timestamp")]
    names = [node.split("::")[1] for node in tool.REVOKED_DURING_THE_REQUEST]
    junit = tmp_path / "junit.xml"

    def closing(first, second, with_tests=True):
        junit.write_text('<testsuites><testsuite>'
                         f'<testcase classname="tests.test_revocation_release" name="{names[0]}">{first}</testcase>'
                         f'<testcase classname="tests.test_revocation_release" name="{names[1]}">{second}</testcase>'
                         '</testsuite></testsuites>')
        run = _closing(tool, listed, tmp_path / "run", rows)
        run.run_tests = lambda: ("2 passed in 1.00s | 1 s", tool.test_results(str(junit)))
        run.close(with_tests=with_tests)
        with open(tmp_path / "run" / "summary" / "summary.json") as f:
            row = {r["scenario"]: r for r in json.load(f)["rows"]}["S6-24"]
        return run.state["results"]["S6-24"], run.state["observed"]["S6-24"], row

    result, seen, row = closing("", "")
    assert result["result"] == "PASS" and seen["outcome"] == "NO DATA RELEASED"
    assert seen["tests"] == {names[0]: "passed", names[1]: "passed"} and "tests/junit.xml" in result["evidence"]
    assert row["automated tests"] == f"{names[0]}: passed; {names[1]}: passed" and row["observed decision"] == "NO DATA RELEASED"
    # the next closing judges it again from its own suite: a test that failed or was skipped fails the scenario
    for first, second, which in (("<failure/>", "", names[0]), ("", "<skipped/>", names[1])):
        result, seen, row = closing(first, second)
        assert result["result"] == "FAIL" and seen.get("outcome") is None
        assert f"check failed: {which} passed" in result["differences"] and row["result"] == "FAIL"
    # a closing that runs no suite does not judge it
    result, seen, row = closing("", "", with_tests=False)
    assert result["result"] == "NOT RUN" and result["message"] == "the test suite was not run at this closing"
    assert seen == {} and row["result"] == "NOT RUN"


@pytest.fixture()
def adversary(tool, listed, tmp_path, monkeypatch):
    """A rehearsal start of the tool, whose test wallets sign for every party, with the credentials of the run issued to
    their did:key identifiers at the time of the test. The records of K22, K23, K35, KTRG (with the attestation of S6-10)
    and L are held in memory, approved by the wallets of their guardians and issued, and the run reads them as it reads
    the database of the run (Run.record); this start has no database, vault or key store. No chain is read: the two
    roots that a prepared request names are stand-ins."""
    from services import commitment_service, identity_service as ids, trigger_service
    from services.consent_service import create_consent
    from database import audit_db
    monkeypatch.setattr(ids, "CREDENTIALS_PATH", ids.CREDENTIALS_PATH)    # the run sets the store of its own: undone afterwards
    monkeypatch.setenv("HALAH_CREDENTIALS_PATH", ids.CREDENTIALS_PATH)
    monkeypatch.setenv("HALAH_STATUS_LIST_PATH", str(tmp_path / "issuer" / "credential_status.json"))
    run = tool.Run(str(tmp_path / "run"), listed.about, listed.scenarios, say=lambda line: None, rehearsal=True)
    run.parties.load()
    now = datetime.now().replace(microsecond=0)
    run.trusted = lambda: {"time": now, "unix": int(now.timestamp()), "source": "block-timestamp", "block_number": 1}
    run.issue_credentials()
    run.token = SimpleNamespace(read_roots=lambda: (0, 0))
    records = {}

    def issued(key, number, approvers):
        spec = listed.about["consents"][key]
        c = create_consent(spec["patient"], run.did(spec["clinician"]), run.dids(spec["guardians"]), spec["scope"], "Treatment",
                           (now - timedelta(days=1)).isoformat(), (now + timedelta(days=30)).isoformat(),
                           threshold=spec["threshold"], context="AU")
        commitment_service.commit_consent(c)
        for label in approvers:
            signature, address = ids.sign_consent_v2(run.did(label), c.consent_id, c.commitment, signer=run.parties.account(label))
            c.signatures.append(run.did(label))
            c.signature_data[run.did(label)] = {"scheme": "EIP-712", "version": 2, "signer": address, "signature": signature}
        c.token_id, c.token_address, c.state = f"SBT-{number}", "0x" + f"{number:040x}", "ACTIVE"
        if spec.get("trigger"):                                       # S6-10: the clinician attests the event on the screen
            ledger = tool.ToolLedger()
            trigger = trigger_service.add_trigger(c, spec["trigger"], attester_role="doctor", audit=ledger.log,
                                                  save=tool.keep_nothing)
            attestation = trigger_service.sign_attestation(run.did(CLINICIAN), c, spec["trigger"], signed_at=now,
                                                           signer=run.parties.account(CLINICIAN))
            assert trigger_service.present_attestation(c, attestation, trigger_id=trigger["id"], now=now, audit=ledger.log,
                                                       save=tool.keep_nothing)["VALID"] is True
        records[c.consent_id] = dataclasses.asdict(c)
        run.state["consents"][key] = c.consent_id
    for key, number, approvers in (("K22", 1, G), ("K23", 2, G), ("K35", 3, G + ["did:parent:C"]), ("KTRG", 7, G),
                                   ("L", 10, ["Faisal", "Huda"])):
        issued(key, number, approvers)
    run.record = lambda consent_id: copy.deepcopy(records.get(consent_id))
    return SimpleNamespace(run=run, records=records, kept=copy.deepcopy(records), ledger=len(audit_db.get()), now=now)


def _adversary_scenario(adversary, sid):
    """Run one of the further scenarios of Chapter 6 alone, check that no store was written, and return its result, what
    it observed and its service file."""
    from database import audit_db, consent_db
    run = adversary.run
    run.run_part(1, sid, "", sid.lower().replace("-", "_"))
    # nothing reached a store: the records of the run are as they were, the run has no database, vault or key store, and
    # the ledger and the consent store of this process are as they were
    assert adversary.records == adversary.kept
    assert not any(os.path.exists(os.path.join(run.out, "app", name)) for name in ("halah_final.db", "vault", "keystore"))
    assert len(audit_db.get()) == adversary.ledger and all(consent_db.get(consent_id) is None for consent_id in adversary.records)
    with open(os.path.join(run.out, "service", f"{sid}.json")) as f:
        service = json.load(f)
    rows = service["rows_in_the_ledger_of_the_tool"]
    assert rows and all(e["ledger"] == "of the tool" for e in rows)
    return run.state["results"][sid], run.state["observed"][sid], service


def test_forged_attestation_on_a_copy_of_k22_is_rejected_and_its_signature_is_of_the_other_wallet(adversary):
    from services import trigger_service
    run = adversary.run
    result, seen, service = _adversary_scenario(adversary, "S6-25")
    assert result["result"] == "PASS", result
    assert (seen["outcome"], seen["reason"], seen["trigger_satisfied"]) == ("REJECTED", "ATTESTATION-SIGNATURE-INVALID", False)
    forged = service["attestation_presented"]
    assert forged["attester_did"] == run.did(CLINICIAN) and forged["consent_id"] == run.cid("K22")
    signer = trigger_service.attestation_signer(forged, run.consent(run.cid("K22")))
    assert signer == run.parties.account("did:hospital:003").address != run.parties.address(CLINICIAN)
    assert [e["action"] for e in service["rows_in_the_ledger_of_the_tool"]] == ["ADD_TRIGGER", "PRESENT_ATTESTATION"]


def test_attestation_replayed_from_ktrg_with_its_signature_is_rejected_on_the_copy(adversary):
    run = adversary.run
    result, seen, service = _adversary_scenario(adversary, "S6-26")
    assert result["result"] == "PASS", result
    assert (seen["outcome"], seen["reason"], seen["trigger_satisfied"]) == ("REJECTED", "ATTESTATION-SIGNATURE-INVALID", False)
    recorded = run.consent(run.cid("KTRG")).attestations[0]
    assert service["attestation_presented"] == recorded and recorded["signature"].startswith("0x")
    assert seen["checks"] == {"the attestation verifies for KTRG, the consent it was signed for": True}


def test_attestation_of_a_guardian_is_rejected_for_its_role_on_the_copy(adversary):
    run = adversary.run
    result, seen, service = _adversary_scenario(adversary, "S6-27")
    assert result["result"] == "PASS", result
    assert (seen["outcome"], seen["reason"], seen["identity_reason"]) == ("REJECTED", "ATTESTER-NOT-AUTHORISED", "AUTHORITY_MISMATCH")
    assert service["attestation_presented"]["attester_did"] == run.did("did:parent:B") and seen["trigger_satisfied"] is False


def test_revocation_by_a_party_of_no_role_is_denied_on_a_copy_of_k23_and_nothing_is_shredded(adversary):
    run = adversary.run
    result, seen, service = _adversary_scenario(adversary, "S6-28")
    assert result["result"] == "PASS", result
    assert (seen["outcome"], seen["reason"]) == ("DENIED", "NOT-A-PARTY") and all(seen["checks"].values())
    assert service["revoker"] == run.did("did:hospital:003") and service["signer"] == run.parties.address("did:hospital:003")
    assert [(e["action"], e["result"]) for e in service["rows_in_the_ledger_of_the_tool"]] == [("REVOKE_CONSENT", "DENIED")]


def test_request_that_names_dr_mitchell_signed_by_another_wallet_is_refused_at_vi_on_a_copy_of_l(adversary):
    run = adversary.run
    result, seen, service = _adversary_scenario(adversary, "S6-29")
    assert result["result"] == "PASS", result
    assert (seen["outcome"], seen["deny_code"], seen["deny_codes"], seen["failed_checks"], seen["modules_released"]) == \
        ("DENIED", "IDENTITY-INVALID", ["IDENTITY-INVALID"], ["VI"], [])
    (access,) = [e for e in service["rows_in_the_ledger_of_the_tool"] if e["action"] == "DATA_ACCESS"]
    signed = access["metadata"]["request_signature"]
    other = run.parties.account("did:hospital:003").address
    assert access["actor_did"] == run.did("Mitchell") and service["signed_by"] == other
    assert signed["signer"] == other != run.parties.address("Mitchell") and signed["verified"] is False
    from services import request_service
    assert signed["reason"] == request_service.SIGNATURE_INVALID


def test_us_credential_that_declares_au_is_refused_with_the_context_of_its_credential_on_a_copy_of_k35(adversary):
    run = adversary.run
    result, seen, service = _adversary_scenario(adversary, "S6-30")
    assert result["result"] == "PASS", result
    assert (seen["outcome"], seen["deny_codes"], seen["failed_checks"], seen["context"]) == \
        ("DENIED", ["CONTEXT-MISMATCH"], ["VP"], "US")
    (access,) = [e for e in service["rows_in_the_ledger_of_the_tool"] if e["action"] == "DATA_ACCESS"]
    assert access["actor_did"] == run.did("did:hospital:004") and access["metadata"]["context"] == "US"


# ---- the dishonest prover of Chapter 7 (S7-11 to S7-13) on the in-memory chain ---------------------------------------------

DISHONEST_KEY_LABEL = "halah final run dishonest prover owner"    # the owner key is derived from this label (not a secret)


@pytest.fixture()
def dishonest_chain(tool, listed, tmp_path):
    """A rehearsal start of the tool on the in-memory chain (no network): ConsentSBTv4 and its Poseidon contract deployed
    from a test key, the tokens of K22, K23 and KEXP minted in that order, the record of K22 kept as S6-20 keeps it before
    the patient's revocation, then K22 revoked on chain and its record left without its opening, as the revocation leaves
    it. The window of KEXP ended ten minutes before the latest block. The run reads the three records as it reads the
    database of the run (Run.record). Skipped without the decision circuit of zk/build."""
    from services import zk_decision_service as zd
    if not zd.decision_available():
        pytest.skip("the dishonest-witness scenarios need the decision circuit of zk/build: run zk/build_decision.sh")
    pytest.importorskip("eth_tester", reason="eth-tester not installed")
    from web3 import Web3, EthereumTesterProvider
    from blockchain import contract_v4 as v4
    from services import commitment_service
    from services.consent_service import create_consent
    w3 = Web3(EthereumTesterProvider())
    key = Web3.keccak(text=DISHONEST_KEY_LABEL)
    w3.eth.send_transaction({"from": w3.eth.accounts[0], "to": w3.eth.account.from_key(key).address, "value": 10 ** 20,
                             "gas": 21000})
    poseidon, _ = v4.deploy_contract(w3, key, "PoseidonT3")
    address, _ = v4.deploy_contract(w3, key, "ConsentSBTv4", poseidon)
    owner = v4.ConsentContractV4(w3=w3, address=address, private_key=key)
    run = tool.Run(str(tmp_path / "run"), listed.about, listed.scenarios, say=lambda line: None, rehearsal=True)
    run.parties.load()
    run.w3, run.sepolia, run.token = w3, False, v4.ConsentContractV4(w3=w3, address=address, read_only=True)
    now = datetime.fromtimestamp(w3.eth.get_block("latest")["timestamp"])
    records = {}
    for number, (name, expiry) in enumerate((("K22", now + timedelta(days=30)), ("K23", now + timedelta(days=30)),
                                             ("KEXP", now - timedelta(minutes=10))), start=1):
        spec = listed.about["consents"][name]
        c = create_consent(spec["patient"], run.did(spec["clinician"]), run.dids(spec["guardians"]), spec["scope"], "Treatment",
                           (now - timedelta(days=1)).isoformat(), expiry.isoformat(), threshold=spec["threshold"], context="AU")
        commitment_service.commit_consent(c)
        assert owner.mint_consent("0x" + f"{number:040x}", c.commitment)["token_id"] == number
        records[c.consent_id] = dataclasses.asdict(c)
        run.state["consents"][name] = c.consent_id
    k22 = run.state["consents"]["K22"]
    tool.write_json(run.path("app", "snapshots", "K22_record_before_revocation.json"), records[k22])
    openings = {name: records[run.state["consents"][name]]["commitment_opening"] for name in ("K22", "K23", "KEXP")}
    assert owner.revoke(1)["status"] == 1
    records[k22].update(revoked=True, commitment_opening=None)
    run.record = lambda consent_id: copy.deepcopy(records.get(consent_id))
    return SimpleNamespace(run=run, openings=openings)


# the scenario, the predicates that do not hold for the honest witness, and the constraint of zk/halah_decision.circom that
# refuses each changed witness, as the test_dishonest_prover_* test of tests/test_zk_decision.py names it
DISHONEST = [("S7-11", ["NOT_REVOKED"], ["revocationRoot === live.root;", "consentRoot === issued.root;", "consentRoot === issued.root;"]),
             ("S7-12", ["WINDOW"], ["consentRoot === issued.root;"]),
             ("S7-13", [], ["tag === opened.out;", "consentRoot === issued.root;"])]


@pytest.mark.parametrize("sid,failed,refused_at", DISHONEST, ids=[d[0] for d in DISHONEST])
def test_dishonest_witness_gives_no_proof_at_the_constraint_its_suite_test_names(dishonest_chain, sid, failed, refused_at):
    """Decision D1: each of S7-11 to S7-13, run alone as the run makes it on the in-memory chain with the circuit of
    zk/build, gives NO PROOF: the circuit refuses each changed witness on a failed assertion, at the line of
    zk/halah_decision.circom whose source text is the constraint its suite test names, and the scenario passes."""
    run = dishonest_chain.run
    run.run_part(1, sid, "", sid.lower().replace("-", "_"))
    result, seen = run.state["results"][sid], run.state["observed"][sid]
    assert result["result"] == "PASS", result
    assert (seen["outcome"], seen["circuit_refused"], seen["refused_at"]) == ("NO PROOF", True, refused_at)
    assert seen["checks"] and all(value is True for value in seen["checks"].values())
    with open(os.path.join(run.out, "service", f"{sid}.json")) as f:
        text = f.read()
    service = json.loads(text)
    assert service["predicates_that_do_not_hold"] == failed and len(service["prover_calls"]) == len(refused_at)
    with open(os.path.join(ROOT, "zk", "halah_decision.circom")) as f:
        circuit = f.read().splitlines()
    for call, constraint in zip(service["prover_calls"], refused_at):
        assert call["proof_made"] is False and call["circuit_refused"] is True and call["source"] == constraint
        assert call["circuit_answer"].startswith("PROVE_FAILED") and "Assert Failed" in call["circuit_answer"]
        assert call["circuit_answer"].endswith(f"line: {call['line']}") and circuit[call["line"] - 1].strip() == constraint
    if sid == "S7-11":                    # j is the next consent, K23, which is live, as in the suite test
        assert (service["index_of_k22"], service["position_j"]) == (0, 1)
    # the evidence names what the prover changed, and holds no value of the witness of the opening
    assert not any(opening["blinding"] in text for opening in dishonest_chain.openings.values())


# ---- the refused verifications of the run (decision D20) on the in-memory chain ----------------------------------------------

REFUSALS_KEY_LABEL = "halah final run refused verifications owner"   # the owner key is derived from this label (not a secret)


@pytest.fixture()
def refusals_chain(tool, listed, tmp_path, monkeypatch):
    """A rehearsal start of the tool on the in-memory chain (no network): the Groth16 verifier generated from the key of
    zk/build (tests/generated_verifier.py), PoseidonT3, ConsentSBTv4 and ConsentDecisionVerifier wired to that verifier,
    deployed from a test key, and the tokens of K22, KGR and L2 minted in that order. The Refusals account is a test
    wallet of the tool, funded on this chain. The run reads the three records as it reads the database of the run
    (Run.record), and the token of each from the state of this fixture (Run.token_of). Skipped, with the reason,
    without the decision circuit of zk/build, Node, snarkjs or solc 0.8.24 in zk/node_modules, or eth-tester."""
    import generated_verifier
    pytest.importorskip("eth_tester", reason="eth-tester not installed")
    (tmp_path / "generated_verifier").mkdir()
    generated = generated_verifier.generate(tmp_path / "generated_verifier")
    from web3 import Web3, EthereumTesterProvider
    from blockchain import contract_v4 as v4
    from services import commitment_service
    from services.consent_service import create_consent
    w3 = Web3(EthereumTesterProvider())
    key = Web3.keccak(text=REFUSALS_KEY_LABEL)
    w3.eth.send_transaction({"from": w3.eth.accounts[0], "to": w3.eth.account.from_key(key).address, "value": 10 ** 20,
                             "gas": 21000})
    deployed = w3.eth.get_transaction_receipt(w3.eth.contract(abi=generated["abi"], bytecode=generated["bytecode"]).constructor()
                                              .transact({"from": w3.eth.accounts[0], "gas": 6_000_000}))
    poseidon, _ = v4.deploy_contract(w3, key, "PoseidonT3")
    token, _ = v4.deploy_contract(w3, key, "ConsentSBTv4", poseidon)
    verifier, _ = v4.deploy_contract(w3, key, "ConsentDecisionVerifier", deployed.contractAddress, token)
    owner = v4.ConsentContractV4(w3=w3, address=token, private_key=key)
    run = tool.Run(str(tmp_path / "run"), listed.about, listed.scenarios, say=lambda line: None, rehearsal=True)
    run.parties.load()
    run.v4, run.w3, run.sepolia, run.chain_id = v4, w3, False, w3.eth.chain_id
    run.network, run.url = f"chain{run.chain_id}", "the application of the test"
    run.token = v4.ConsentContractV4(w3=w3, address=token, read_only=True)
    run.verifier = v4.DecisionVerifierContract(w3=w3, address=verifier, read_only=True)
    run.refusals = run.parties.account("Refusals")
    run.fund(run.refusals.address)
    now = datetime.fromtimestamp(w3.eth.get_block("latest")["timestamp"])
    records, tokens = {}, {}
    for number, (name, spec_of) in enumerate((("K22", "K22"), ("KGR", "KGR"), ("L2", "L")), start=1):
        spec = listed.about["consents"][spec_of]
        guardians, threshold = (([spec["patient"]], 1) if name == "L2" else (run.dids(spec["guardians"]), spec["threshold"]))
        c = create_consent(spec["patient"], run.did(spec["clinician"]), guardians, spec["scope"], "Treatment",
                           (now - timedelta(days=1)).isoformat(), (now + timedelta(days=30)).isoformat(), threshold=threshold,
                           context="AU")
        commitment_service.commit_consent(c)
        assert owner.mint_consent("0x" + f"{number:040x}", c.commitment)["token_id"] == number
        records[c.consent_id], tokens[name] = dataclasses.asdict(c), number
        run.state["consents"][name] = c.consent_id
    run.record = lambda consent_id: copy.deepcopy(records.get(consent_id))
    run.token_of = lambda key: tokens[key]
    return SimpleNamespace(run=run, w3=w3, key=key, owner=owner, records=records, tokens=tokens,
                           sender=v4.DecisionVerifierContract(w3=w3, address=verifier, private_key=key))


def test_refused_verifications_are_transactions_mined_with_status_0_and_the_reason_they_expect(refusals_chain, tool, monkeypatch):
    """Decision D20 on the in-memory chain, with ConsentDecisionVerifier wired to the Groth16 verifier generated from the key
    of zk/build: S7-07 to S7-10, CS-09 and CS-12, run as the run makes them, send each refused verification as a
    transaction of the Refusals account with the gas limit of a refused verification (600,000). Each is mined with status
    0 and no log, the reason read again at the block that holds it equals the reason its scenario expects, and its hash is in
    chain/refusals.json and chain/receipts, eight transactions in all. The accepted proofs of S7-01 and CS-08 stand in as
    sent by the owner key, as the application sends them. S7-10 and CS-09 are sent after the revocation root changed;
    CS-09 builds its proof again while it waits for Layan's revocation by hand, and the proof sent is the last one built
    before the root changed. Every scenario passes."""
    c, run = refusals_chain, refusals_chain.run
    said = []
    run.say = said.append
    # S7-01 and CS-08 stand in: the accepted verification of a proof for K22 and for L2, sent by the owner key
    accepted = c.sender.verify_decision(run.prove(run.consent(run.cid("K22")), scope=["Medication"]))
    assert accepted["accepted"] is True
    run.state["kept"]["S7-01_tx"] = accepted["tx_hash"]
    for sid, function in (("S7-07", "s7_07"), ("S7-08", "s7_08"), ("S7-09", "s7_09")):
        run.run_part(1, sid, "", function)
    run.run_part(1, "S7-10", "the kept proof", "s7_10_keep")
    assert c.owner.revoke(c.tokens["KGR"])["status"] == 1             # the guardian's revocation of S6-02, on chain
    run.run_part(1, "S7-10", "the kept proof presented", "s7_10_present")
    reissued = c.sender.verify_decision(run.prove(run.consent(run.cid("L2")), scope=["Observation", "Medication"]))
    assert reissued["accepted"] is True
    run.state["kept"]["CS-08_tx"] = reissued["tx_hash"]

    # CS-09: Layan revokes by hand. The application records the revocation at the third look of the tool, and the revoke
    # reaches the chain at the second; while it waits the tool builds the proof again (every 0 seconds here)
    l2, retained = run.cid("L2"), {"Observation": {"ciphertext": "ab" * 16, "nonce": "cd" * 12, "key_id": "k"}}
    run.state["consents"]["L"] = "c-L"                                # L, whose copy CS-07 kept before the transition
    tool.write_json(run.path("app", "retained", "L.json"), retained)
    run.sealed_copy = lambda consent_id: dict(retained)
    run.revocation_evidence = lambda key, kept=None: {"deletion": True, "unintelligibility": True, "link_deleted": True,
                                                      "retained_blobs_tested": len(kept or {}), "retained_blobs_opened": []}
    looks = {"armed": False, "count": 0}
    record = run.record

    def application(consent_id):
        if consent_id == l2 and looks["armed"]:
            looks["count"] += 1
            if looks["count"] == 2:
                assert c.owner.revoke(c.tokens["L2"])["status"] == 1
            if looks["count"] >= 3:
                c.records[l2].update(revoked=True, commitment_opening=None)
        return record(consent_id)
    run.record = application
    run.screens = SimpleNamespace(my_consents=lambda patient, shot=None: looks.update(armed=True))
    layan, by_hand = run.consent(l2).patient_did, run.parties.by_hand
    run.parties.by_hand = lambda label: label == layan or by_hand(label)    # Layan signs by hand, as in the run
    run.revocation_rows = lambda key: ({"result": "SUCCESS", "metadata": {"revocation": "REVOKED", "revoker_role": "Patient"}},
                                       {"result": "SUCCESS"})
    monkeypatch.setattr(tool, "REBUILD_EVERY", 0)
    built, prove = [], run.prove

    def recorded(consent, **request):
        proof = prove(consent, **request)
        built.append(proof["publicSignals"])
        return proof
    run.prove = recorded
    run.run_part(3, "CS-09", "", "cs_09")
    run.prove = prove
    run.run_part(3, "CS-12", "", "cs_12")

    results = run.state["results"]
    for sid in ("S7-07", "S7-08", "S7-09", "S7-10", "CS-09", "CS-12"):
        assert results[sid]["result"] == "PASS", (sid, results[sid].get("message"), results[sid].get("differences"))
    # the eight refused verifications: status 0, no log, the gas limit of a refused verification, the reason expected
    expected = {"S7-07": [tool.PROOF_NOT_VALID] * 2, "S7-08": [tool.TAG_SEEN], "S7-09": [tool.TIME_TOO_OLD],
                "S7-10": [tool.ROOT_NOT_CURRENT], "CS-09": [tool.ROOT_NOT_CURRENT], "CS-12": [tool.TAG_SEEN] * 2}
    sent = [e for e in run.state["refusals"] if e["function"] == "verifyDecision"]
    assert [(e["scenario"], e["reason"]) for e in sent] == [(sid, reason) for sid, reasons in expected.items() for reason in reasons]
    for e in sent:
        receipt = c.w3.eth.get_transaction_receipt(e["tx_hash"])
        assert (receipt["status"], len(receipt["logs"]), e["status"]) == (0, 0, 0)
        assert receipt["from"] == e["from"] == run.refusals.address and e["reason_at_block"] == e["reason"]
        assert e["gas_limit"] == c.w3.eth.get_transaction(e["tx_hash"])["gas"] == tool.VERIFY_REFUSAL_GAS > receipt["gasUsed"]
        assert e["tx_hash"] in results[e["scenario"]]["transactions"]
    with open(run.path("chain", "refusals.json")) as f:
        written = json.load(f)
    assert [e["tx_hash"] for e in written] == [e["tx_hash"] for e in sent] and "signed_transaction" not in json.dumps(written)
    receipts = {r["tx_hash"]: r for r in run.export_chain([])}
    assert all(receipts[e["tx_hash"]]["status"] == 0 and receipts[e["tx_hash"]]["action"] == "refused verifyDecision" for e in sent)
    with open(run.path("chain", "receipts.json")) as f:
        assert {r["tx_hash"] for r in json.load(f)} >= {e["tx_hash"] for e in sent}
    # what each scenario observed: the reason, the transactions refused and, for S7-07, the tag of the proof left unseen
    observed = run.state["observed"]
    assert [observed[s]["transactions_refused"] for s in ("S7-07", "S7-08", "S7-09", "S7-10", "CS-09", "CS-12")] == [2, 1, 1, 1, 1, 2]
    assert observed["S7-07"]["checks"]["the tag stays unseen"] is True and observed["CS-12"]["new_proof"] == "NO PROOF"
    with open(run.path("service", "S7-09.json")) as f:
        back = json.load(f)
    assert back["tolerance_s"] == run.tolerance() == 264 and int(back["public_signals"][0]) == back["t"]
    # S7-10 and CS-09 were sent after the root changed, within the tolerance of the verifier less the age of the proof
    for sid in ("S7-10", "CS-09"):
        with open(run.path("service", f"{sid}.json")) as f:
            service = json.load(f)
        waited = service["wait_for_the_root"] if sid == "S7-10" else service["proof_kept_from_before_sent_after"]["wait_for_the_root"]
        assert waited["revocation_root_of_the_proof"] != waited["revocation_root_on_chain"]
        assert waited["tolerance_s"] == 264 and waited["bound_s"] == 264 - waited["age_of_the_proof_s"] >= 0
    # CS-09: the proof was built three times, the third just before the revoke reached the chain, and none after it; the
    # proof sent is the last one built, and the hand step gave the tolerance as the limit
    with open(run.path("service", "CS-09.json")) as f:
        kept = json.load(f)["proof_kept_from_before_sent_after"]
    assert kept["proofs_built"] == len(built) == 3 and kept["public_signals"] == [str(s) for s in built[-1]]
    (cs09,) = [e for e in sent if e["scenario"] == "CS-09"]
    assert list(cs09["public_signals"].values()) == [str(s) for s in built[-1]]
    assert any("within 264 seconds of the time t of that proof (the TOLERANCE of the deployed ConsentDecisionVerifier)" in line
               for line in said) and run.state["hand_steps"][-1]["party"] == layan
    assert not any("without a pause" in line for line in said)
    # each proof built was kept in the state of the run, without its audit part (requester and nonce of the tag)
    assert run.state["kept"]["CS-09"]["built"] == 3 and run.state["kept"]["CS-09"]["proof"]["publicSignals"] == built[-1]
    assert "audit" not in run.state["kept"]["CS-09"]["proof"]


def test_refused_verifications_whose_send_broke_off_after_the_node_took_them_are_completed_by_the_next_attempt(
        refusals_chain, tool, monkeypatch):
    """Decision D20 on the in-memory chain, an attempt that breaks off after the node took a refused verification and
    before its receipt was read. S7-07, its second transaction lost: the next attempt builds a proof of its own, reads
    the receipt of the kept transaction and sends nothing; the reason of each is read again with the data of its own
    transaction at the block that holds it, and service/S7-07.json takes the tag and the public signals from the entries
    of the transactions, not from the proof built by that attempt. S7-09 back-dates t by the TOLERANCE that the tool
    reads (here a value other than the 264 of the contract) plus one second. CS-09: Layan's revocation is made, its
    refused verification is taken by the node and the answer lost; the next attempt builds no proof, takes the proof
    kept in the state of the run, reads the receipt of its transaction and passes, the copy and the record of L2 kept
    before the revocation are not written over, and CS-12 then passes. No transaction is sent twice."""
    from hexbytes import HexBytes
    c, run, w3 = refusals_chain, refusals_chain.run, refusals_chain.w3
    results, account = run.state["results"], run.refusals.address
    send, call = w3.eth.send_raw_transaction, w3.eth.call
    lost, calls = {"send": 0}, []                    # the answer of the send counted down to 0 is lost (none at 0)

    def taken_then_lost(raw):                       # the node takes the transaction, and its answer is lost
        tx_hash = send(raw)
        if lost["send"]:
            lost["send"] -= 1
            if not lost["send"]:
                raise ConnectionError("the connection was lost")
        return tx_hash

    def recorded(transaction, block_identifier=None, *args, **kwargs):
        calls.append((HexBytes(transaction.get("data") or b"").hex(), block_identifier))
        return call(transaction, block_identifier, *args, **kwargs)
    monkeypatch.setattr(w3.eth, "send_raw_transaction", taken_then_lost)
    monkeypatch.setattr(w3.eth, "call", recorded)

    # S7-07: the second of its two transactions is lost after the node took it
    lost["send"] = 2
    run.run_part(1, "S7-07", "", "s7_07")
    assert results["S7-07"]["result"] == tool.ERROR and "ConnectionError" in results["S7-07"]["message"]
    first, kept = run.state["refusals"]
    assert first["status"] == 0 and kept["status"] is None and kept["signed_transaction"]
    assert w3.eth.get_transaction_receipt(kept["tx_hash"])["status"] == 0
    kept_hash, count = kept["tx_hash"], w3.eth.get_transaction_count(account)
    built, prove = [], run.prove
    run.prove = lambda consent, **request: built.append(prove(consent, **request)) or built[-1]
    run.run_part(1, "S7-07", "", "s7_07")
    run.prove = prove
    assert results["S7-07"]["result"] == tool.PASS, (results["S7-07"].get("message"), results["S7-07"].get("differences"))
    assert [e for e in run.state["refusals"] if e["scenario"] == "S7-07"] == [first, kept]
    assert kept["tx_hash"] == kept_hash and w3.eth.get_transaction_count(account) == count
    with open(run.path("service", "S7-07.json")) as f:
        service = json.load(f)
    # the proof that the second attempt built has a tag of its own; the evidence holds that of the transactions
    assert service["public_signals"] == list(kept["public_signals"].values()) != built[-1]["publicSignals"]
    assert service["tag"] == kept["public_signals"]["tag"] == first["public_signals"]["tag"] != built[-1]["tag"]
    assert service["tag_seen_afterwards"] is False
    for e in (first, kept):
        assert e["status"] == 0 and e["reason_at_block"] == e["reason"] == tool.PROOF_NOT_VALID
        assert (HexBytes(w3.eth.get_transaction(e["tx_hash"])["input"]).hex(), e["block_number"]) in calls

    # S7-09: the back-dating follows the TOLERANCE that the tool reads from the verifier
    tolerance = run.tolerance
    run.tolerance = lambda: 360
    run.run_part(1, "S7-09", "", "s7_09")
    run.tolerance = tolerance
    assert results["S7-09"]["result"] == tool.PASS, (results["S7-09"].get("message"), results["S7-09"].get("differences"))
    (late,) = [e for e in run.state["refusals"] if e["scenario"] == "S7-09"]
    with open(run.path("service", "S7-09.json")) as f:
        back = json.load(f)
    latest = w3.eth.get_block(late["block_number"] - 1)["timestamp"]         # the latest block when the proof was built
    assert back["tolerance_s"] == 360 and back["t"] == int(late["public_signals"]["t"]) == latest - 361
    assert late["reason_at_block"] == late["reason"] == tool.TIME_TOO_OLD

    # CS-08 stands in: the accepted verification of a proof for L2, sent by the owner key
    reissued = c.sender.verify_decision(run.prove(run.consent(run.cid("L2")), scope=["Observation", "Medication"]))
    assert reissued["accepted"] is True
    run.state["kept"]["CS-08_tx"] = reissued["tx_hash"]
    l2, retained = run.cid("L2"), {"Observation": {"ciphertext": "ab" * 16, "nonce": "cd" * 12, "key_id": "k"}}
    run.state["consents"]["L"] = "c-L"                                # L, whose copy CS-07 kept before the transition
    tool.write_json(run.path("app", "retained", "L.json"), retained)
    run.sealed_copy = lambda consent_id: {} if c.records[l2]["revoked"] else dict(retained)   # the revocation deletes it
    run.revocation_evidence = lambda key, kept=None: {"deletion": True, "unintelligibility": True, "link_deleted": True,
                                                      "retained_blobs_tested": len(kept or {}), "retained_blobs_opened": []}
    run.revocation_rows = lambda key: ({"result": "SUCCESS", "metadata": {"revocation": "REVOKED", "revoker_role": "Patient"}},
                                       {"result": "SUCCESS"})

    def revoke_on_screen(patient, consent_id, before=None, after=None):  # a test wallet revokes, as in a rehearsal
        assert c.owner.revoke(c.tokens["L2"])["status"] == 1
        c.records[l2].update(revoked=True, commitment_opening=None)
        lost["send"] = 1                                             # the refused verification that follows is lost
    run.screens = SimpleNamespace(patient_revoke=revoke_on_screen, my_consents=lambda *a, **k: None)
    run.run_part(3, "CS-09", "", "cs_09")
    assert results["CS-09"]["result"] == tool.ERROR and "ConnectionError" in results["CS-09"]["message"]
    (pending,) = [e for e in run.state["refusals"] if e["scenario"] == "CS-09"]
    assert pending["status"] is None and pending["signed_transaction"]
    assert w3.eth.get_transaction_receipt(pending["tx_hash"])["status"] == 0
    pending_hash, count = pending["tx_hash"], w3.eth.get_transaction_count(account)
    built, prove = [], run.prove
    run.prove = lambda consent, **request: built.append(request) or prove(consent, **request)
    run.run_part(3, "CS-09", "", "cs_09")                            # the next start: no proof is built
    run.prove = prove
    assert results["CS-09"]["result"] == tool.PASS, (results["CS-09"].get("message"), results["CS-09"].get("differences"))
    (sent,) = [e for e in run.state["refusals"] if e["scenario"] == "CS-09"]
    assert sent is pending and sent["tx_hash"] == pending_hash and built == [] and w3.eth.get_transaction_count(account) == count
    assert sent["status"] == 0 and sent["reason_at_block"] == sent["reason"] == tool.ROOT_NOT_CURRENT
    assert list(sent["public_signals"].values()) == run.state["kept"]["CS-09"]["proof"]["publicSignals"]
    # the copy and the record of L2 kept before the revocation were not written over by the second attempt
    with open(run.path("app", "retained", "L2.json")) as f:
        assert json.load(f) == retained
    assert run.kept_record("L2").commitment_opening and run.state["observed"]["CS-09"]["checks"][
        "copies of both consents were kept from before"] is True
    # CS-12 follows: the receipt of CS-09 is read, and its own two transactions are sent
    run.run_part(3, "CS-12", "", "cs_12")
    assert results["CS-12"]["result"] == tool.PASS, (results["CS-12"].get("message"), results["CS-12"].get("differences"))
    assert run.state["observed"]["CS-12"]["new_proof"] == "NO PROOF" and w3.eth.get_transaction_count(account) == count + 2


@pytest.mark.parametrize("attempts, lag", [(1, 0), (2, 0), (1, 3)])
def test_revocation_by_hand_confirmed_seconds_after_the_record_says_revoked_passes_cs_09(refusals_chain, tool, monkeypatch,
                                                                                          attempts, lag):
    """CS-09 by hand on the in-memory chain, in the order of revocation_service.revoke: the record of L2 says revoked, the
    revoke reaches the chain six seconds later, and its rows are written after its receipt. With two attempts the first
    one fails, REVOKE_CONSENT is written, and the retry confirms six seconds after it. The tool reads the rows and the
    root after the confirmation and sends the refused verification within one second of it. No proof is built while it
    waits for the confirmation. With a lag, the node gives the old root for that many seconds after the confirmation,
    and the tool waits for the new one. The application runs in a thread that moves only while the tool sleeps, on a
    clock of the test."""
    import threading
    from services import data_vault, key_store, revocation_service
    c, run = refusals_chain, refusals_chain.run
    l2, blob = run.cid("L2"), {"Observation": {"ciphertext": "ab" * 16, "nonce": "cd" * 12, "key_id": "k"}}
    c.records[l2]["token_id"] = f"SBT-{c.tokens['L2']}"
    run.state["consents"]["L"] = "c-L"                                # L, whose copy CS-07 kept before the transition
    tool.write_json(run.path("app", "retained", "L.json"), blob)
    run.sealed_copy = lambda consent_id: dict(blob)
    run.revocation_evidence = lambda key, kept=None: {"deletion": True, "unintelligibility": True, "link_deleted": True,
                                                      "retained_blobs_tested": len(kept or {}), "retained_blobs_opened": []}
    ledger, log = tool.ToolLedger(), tool.ToolLedger.log

    def numbered(*args, **values):
        row = log(ledger, *args, **values)
        row["event_id"] = f"e{len(ledger.rows)}"
        return row
    ledger.log, run.ledger = numbered, lambda: list(ledger.rows)
    layan, by_hand = run.consent(l2).patient_did, run.parties.by_hand
    run.parties.by_hand = lambda label: label == layan or by_hand(label)    # Layan signs by hand, as in the run
    run.screens = SimpleNamespace(my_consents=lambda patient, shot=None: None)

    clock, at, tries = {"now": 1000.0}, {}, []
    root, old = run.token.revocation_root, run.token.revocation_root()
    monkeypatch.setattr(run.token, "revocation_root",
                        lambda *block: old if not block and len(tries) == attempts and clock["now"] < tries[-1] + lag
                        else root(*block))
    waiting, mined = threading.Event(), threading.Event()

    def on_chain(consent):                                            # the transaction is sent, and its receipt is awaited
        waiting.set()
        assert mined.wait(60)
        mined.clear()
        tries.append(clock["now"])
        if len(tries) < attempts:
            raise TimeoutError("no receipt")
        return c.owner.revoke(c.tokens["L2"])
    application = threading.Thread(daemon=True, target=lambda: revocation_service.revoke(
        run.consent(l2), layan, authenticate=lambda *signed: True, onchain_revoke=on_chain, audit=ledger,
        wait=lambda attempt: attempt <= attempts, vault=data_vault.DataVault(key_store.KeyStore()),
        consent_store=SimpleNamespace(update=lambda consent: c.records.update({l2: dataclasses.asdict(consent)}))))

    def sleep(seconds):
        clock["now"] += seconds
        if clock["now"] == 1003:                                      # Layan clicks Revoke: the record says revoked
            application.start()
            assert waiting.wait(60) and c.records[l2]["revoked"] is True
        elif clock["now"] in (1009, 1015) and application.is_alive():
            waiting.clear()
            mined.set()
            while application.is_alive() and not waiting.is_set():
                application.join(0.01)
    monkeypatch.setattr(tool, "time", SimpleNamespace(time=lambda: clock["now"], sleep=sleep))
    monkeypatch.setattr(tool, "REBUILD_EVERY", 1)
    built, prove, refused = [], run.prove, run.refused_proof
    run.prove = lambda consent, **request: built.append(clock["now"]) or prove(consent, **request)
    run.refused_proof = lambda *args: at.update(sent=clock["now"]) or refused(*args)
    try:
        run.run_part(3, "CS-09", "", "cs_09")
    finally:
        mined.set()                                                   # no thread of this test is left waiting
    result = run.state["results"]["CS-09"]
    assert result["result"] == tool.PASS, (result.get("message"), result.get("differences"))
    assert [e["action"] for e in ledger.rows] == ["ONCHAIN_REVOKE", "REVOKE_CONSENT"] + \
        ["ONCHAIN_REVOKE", "REVOCATION_COMPLETION"] * (attempts - 1)
    assert tries == [1009.0, 1015.0][:attempts] and lag <= at["sent"] - tries[-1] <= lag + 1
    assert len(built) == run.state["kept"]["CS-09"]["built"] and built[-1] <= 1003     # none during the wait for the receipt


def test_the_wait_for_the_revocation_root_reads_until_it_changes_and_sends_nothing_past_its_bound(tool, listed, tmp_path,
                                                                                                  monkeypatch):
    """Decision D20, a refused verification sent within the tolerance: root_changed reads the revocation root of the
    token until it differs from the root of the kept proof, at most the TOLERANCE of the verifier less the age of the
    proof (the time of the latest block less its t). When the root is still that of the proof by then, nothing is sent
    and the part fails. A clock of the test stands in for the time of the tool."""
    run = tool.Run(str(tmp_path / "run"), listed.about, listed.scenarios, say=lambda line: None, rehearsal=True)
    clock, reads = {"now": 0.0}, []
    monkeypatch.setattr(tool, "time", SimpleNamespace(time=lambda: clock["now"],
                                                      sleep=lambda seconds: clock.update(now=clock["now"] + seconds)))
    run.tolerance, run.trusted = (lambda: 264), (lambda: {"unix": 10_000})

    def chain(*roots):
        def revocation_root():
            reads.append(clock["now"])
            return roots[min(len(reads), len(roots)) - 1]
        return SimpleNamespace(revocation_root=revocation_root)
    proof = {"publicSignals": [str(10_000 - 40), "1", "1", "1", "5", "7", "111"]}
    run.token = chain(111, 111, 111, 222)                             # the root changes at the fourth read
    assert run.root_changed(proof) == {"revocation_root_of_the_proof": "111", "revocation_root_on_chain": "222",
                                       "tolerance_s": 264, "age_of_the_proof_s": 40, "bound_s": 224, "waited_s": 3.0}
    assert reads == [0.0, 1.0, 2.0, 3.0]
    # the root does not change: it is read for 264 - 254 = 10 seconds, and nothing is sent
    clock["now"], reads[:] = 0.0, []
    proof["publicSignals"][0] = str(10_000 - 254)
    run.token = chain(111)
    with pytest.raises(RuntimeError, match=re.escape("still the root of the kept proof after 10 s, the TOLERANCE of the "
                                                     "verifier (264 s) less the age of the proof (254 s): nothing was sent")):
        run.root_changed(proof)
    assert len(reads) == 11 and clock["now"] == 10.0


def test_a_scenario_of_refused_verifications_is_rejected_only_when_each_was_mined_with_status_0(tool, listed, tmp_path):
    """Run.rejected: REJECTED and the number refused when every refused verification of a scenario was mined with status
    0, otherwise the outcome of the first one that was not, which the comparison with REJECTED then fails."""
    run = tool.Run(str(tmp_path / "run"), listed.about, listed.scenarios, say=lambda line: None, rehearsal=True)
    refused, pending, accepted, mined = ({"sent": True, "status": 0}, {"sent": True, "status": None}, {"sent": False},
                                         {"sent": True, "status": 1})
    assert run.rejected(refused, refused) == ("REJECTED", 2)
    assert run.rejected(refused, pending) == ("SENT, ITS RECEIPT NOT READ", 1)
    assert run.rejected(accepted, refused) == ("NOT SENT: THE CALL WAS ACCEPTED", 1)
    assert run.rejected(mined) == ("ACCEPTED", 0)
    result, differences = tool.compare(listed.by_id["S7-08"], {"outcome": "SENT, ITS RECEIPT NOT READ",
                                                               "reason_text": "tag already seen", "transactions_refused": 0})
    assert result == tool.FAIL and differences


# ---- the days of the run: what a missed step, an outage of the node or a tool that stops leaves to the next start ----------

# two refusals that are no answer of the decision rule, as the request path records them (services/request_service.py)
UNSIGNED = ("DENIED", "IDENTITY-INVALID", {"deny_reasons": {"IDENTITY-INVALID": "the request is not signed"}, "failed_checks": ["VI"],
                                           "request_signature": {"signature": None, "signer": None, "verified": False}})


def _chain_error(detail):
    return ("DENIED", "PROOF-FAILED", {"proof_reference": {"reference": {"error": "the chain could not be read", "detail": detail}}})


NO_NODE = _chain_error("HTTPSConnectionPool(host='node.example', port=443): Read timed out. (read timeout=10)")


def _clock(tool, monkeypatch, happens=None):
    """A clock of the test in place of the time of the tool. `happens` (second -> action) is what comes while it waits."""
    clock = {"now": 0}

    def sleep(seconds):
        for _ in range(int(seconds)):
            clock["now"] += 1
            (happens or {}).get(clock["now"], lambda: None)()
    monkeypatch.setattr(tool, "time", SimpleNamespace(time=lambda: clock["now"], sleep=sleep))
    return clock


def _start(tool, listed, folder, rows, stages, **functions):
    """A start of the tool on the folder of a run whose stages are `stages`, with stand-ins for some of its functions."""
    run = _continued(tool, listed, folder, rows)
    run.STAGES = {1: [], 2: [], 3: [], "close": [], **stages}
    run.prepare_stage = lambda stage, same_day=False: None
    run.issue_credentials = lambda: None
    run.did = lambda label: label if str(label).startswith("did:") else f"did:key:z{label}"
    run.url = "http://127.0.0.1:8501"
    run.screens.view_guardian = lambda consent_id, guardian=None, shot=None: run.screens.shot(shot)
    good = {"s6_03": "OUT-OF-SCOPE", "s6_04": "OUT-OF-SCOPE", "s6_05": "PURPOSE-MISMATCH"}
    for name, code in good.items():
        setattr(run, name, lambda code=code: run.note(outcome="DENIED", failed_checks=["VP"], state="ACTIVE", deny_code=code))
    for name, function in functions.items():
        setattr(run, name, functools.partial(function, run))
    return run


def _faisal_approves(run):
    """CS-02 as far as the step by hand, which the present code of approve asks for, and the note of the scenario."""
    run.approve("L", "Faisal", "CS-02_01_guardian_faisal_1of2")
    run.note(outcome="PENDING", approvals="1/2", state="PENDING_SIGNATURE")


BY_HAND = {1: [("CS-02", "", "cs_02"), ("S6-03", "", "s6_03"), ("S6-05", "", "s6_05")]}


def test_a_step_by_hand_not_made_in_time_stops_the_start_and_the_next_start_goes_on_at_it(tool, listed, tmp_path, monkeypatch):
    rows = []
    first = _start(tool, listed, tmp_path, rows, BY_HAND, cs_02=_faisal_approves)
    first.state["consents"]["L"] = "c-L"
    clock = _clock(tool, monkeypatch)
    with pytest.raises(tool.Stop) as stopped:
        first.run_stage(1)
    assert clock["now"] >= tool.HAND_WAIT
    assert str(stopped.value) == (
        "The step of Faisal by hand in CS-02 was not recorded as made within 60 minutes (approve the consent L (c-L) as Faisal). Start the tool again "
        "with the same folder and the same options: it goes on at this step. If the step can never be made, go on without it: "
        "--stage 1 --only S6-03,S6-05 for the scenarios after it, then --stage 2.")
    # no scenario after the step was run, the step has no result, and the summary says why
    assert set(first.state["results"]) == {"CS-02"} and "result" not in first.state["results"]["CS-02"] and first.state["done"] == []
    with open(tmp_path / "summary" / "summary.json") as f:
        row = [r for r in json.load(f)["rows"] if r["scenario"] == "CS-02"][0]
    assert row["result"] == "NOT RUN" and row["remark"].startswith("the step of Faisal by hand in CS-02 was not recorded as made within 60 minutes")
    # the next start goes on at the step, which is made now, and the remark says that an earlier attempt exists and why
    again = _start(tool, listed, tmp_path, rows, BY_HAND, cs_02=_faisal_approves)
    assert again.due_stage() == 1
    _clock(tool, monkeypatch, {5: lambda: again.screens.row("c-L", "SIGN_CONSENT", "SUCCESS", actor="did:key:zFaisal")})
    again.run_stage(1)
    assert {sid: r["result"] for sid, r in again.state["results"].items()} == {"CS-02": "PASS", "S6-03": "PASS", "S6-05": "PASS"}
    assert again.state["results"]["CS-02"]["notes"][0].startswith(
        "the scenario was run again after an attempt that broke off (the step of Faisal by hand in CS-02 was not recorded as made within 60 minutes")
    assert again.due_stage() == 2


def test_a_run_goes_on_without_a_step_by_hand_that_can_never_be_made(tool, listed, tmp_path, monkeypatch):
    """The way that the sentence of the tool names, with the options it has: --stage 1 --only <the rest>, then --stage 2."""
    run = _start(tool, listed, tmp_path, [], {**BY_HAND, 2: [("S6-04", "", "s6_04")]}, cs_02=_faisal_approves)
    run.state["consents"]["L"] = "c-L"
    _clock(tool, monkeypatch)
    with pytest.raises(tool.Stop):
        run.run_stage(1)
    run.run_stage(1, ["S6-03", "S6-05"])
    assert run.due_stage() == 1                                       # scenarios asked for alone end no stage
    run.run_stage(2)
    assert run.due_stage() == 3 and [run.state["results"][sid].get("result") for sid in ("CS-02", "S6-03", "S6-05", "S6-04")] == [
        None, "PASS", "PASS", "PASS"]
    said = []
    tool.end_of_run(run, {"PASS": 3, "FAIL": 0, "ERROR": 0, "NOT RUN": 65}, 68, say=said.append)
    assert any(line.startswith("Not finished: CS-02 (left at a step that is not finished). ") for line in said)


def test_a_step_by_hand_that_the_application_refused_is_no_missed_step(tool, listed, tmp_path, monkeypatch):
    """An approval that is not signed leaves no row, so a refused one was refused for its credential or for the window. A step
    that was only refused is the outcome of the scenario. One that was refused and then recorded is FAIL as well, with a
    remark: the application answered one complete step in two ways. The step stands for the scenarios after it."""
    refuse = lambda run: run.screens.row("c-L", "SIGN_CONSENT", "REJECTED", actor="did:key:zFaisal", reason="CREDENTIAL-INVALID")
    rows = []
    run = _start(tool, listed, tmp_path / "refused", rows, BY_HAND, cs_02=_faisal_approves)
    run.state["consents"]["L"] = "c-L"
    _clock(tool, monkeypatch, {5: lambda: refuse(run)})
    run.run_stage(1)
    result = run.state["results"]["CS-02"]
    assert result["result"] == "FAIL" and result["differences"] == [
        "the application refused the step of Faisal by hand and did not record it as made: SIGN_CONSENT REJECTED CREDENTIAL-INVALID (row e1)"]
    asked = len(run.state["hand_steps"])
    run.run_stage(1)                                                  # it is never asked for again
    assert len(run.state["hand_steps"]) == asked == 1 and run.state["results"]["CS-02"] == result and len(rows) == 1
    run = _start(tool, listed, tmp_path / "then_made", [], BY_HAND, cs_02=_faisal_approves)
    run.state["consents"]["L"] = "c-L"
    _clock(tool, monkeypatch, {5: lambda: refuse(run), 9: lambda: run.screens.row("c-L", "SIGN_CONSENT", "SUCCESS", actor="did:key:zFaisal")})
    run.run_stage(1)
    result = run.state["results"]["CS-02"]
    assert result["result"] == "FAIL" and result["differences"] == [
        "check failed: the application did not refuse the step of Faisal by hand for a reason that a missing signature does not explain "
        "(SIGN_CONSENT REJECTED CREDENTIAL-INVALID (row e1))"]
    assert ("the step of Faisal by hand was refused or failed before it was recorded, and it was made again; those rows stay in the ledger: "
            "SIGN_CONSENT REJECTED CREDENTIAL-INVALID (row e1)") in result["notes"]
    assert [run.state["results"][sid]["result"] for sid in ("S6-03", "S6-05")] == ["PASS", "PASS"] and run.due_stage() == 2


def test_a_stage_is_due_until_none_of_its_scenarios_is_in_error_and_its_not_run_ones_are_tried_again(tool, listed, tmp_path):
    def no_page(run):
        raise RuntimeError("the page did not answer")

    def no_consent(run):
        raise tool.NotRun("the consent K22 was not created in this run")
    stages = {1: [("S6-03", "", "s6_03"), ("S6-04", "", "s6_04"), ("S6-05", "", "s6_05")], 2: [("S6-06", "", "s6_05")]}
    results = lambda run: [run.state["results"][sid].get("result") for sid in ("S6-03", "S6-04", "S6-05")]
    first = _start(tool, listed, tmp_path, [], stages, s6_03=no_page, s6_04=no_consent)
    first.run_stage(1)
    assert results(first) == ["ERROR", "NOT RUN", "PASS"]
    assert first.due_stage() == 1 and "ended" not in first.state["stages"]["1"]
    said = []
    tool.end_of_run(first, {"PASS": 1, "FAIL": 0, "ERROR": 1, "NOT RUN": 66}, 68, say=said.append)
    assert "Not finished: S6-03 (ERROR). The next start of their stage tries them again. When one cannot be repaired, go on without " \
           "it, and it stays so: --stage 2 after stage 1, --stage 3 after stage 2, --stage close after stage 3." in said
    assert any(line.startswith("The run is not closed. Next: stage 1: start the tool again") for line in said)
    # asked for with --only, a scenario that was not run stays as it is
    _start(tool, listed, tmp_path, [], stages).run_stage(1, ["S6-04"])
    again = _start(tool, listed, tmp_path, [], stages, s6_05=no_page)
    assert results(again) == ["ERROR", "NOT RUN", "PASS"]
    again.run_stage(1)                                                # both are made now, and what passed is not made again
    assert results(again) == ["PASS", "PASS", "PASS"] and again.due_stage() == 2
    assert again.state["results"]["S6-04"]["notes"] == [
        "the scenario was run again after an attempt that was not run (the consent K22 was not created in this run)"]


def test_a_scenario_that_cannot_be_repaired_does_not_keep_the_run_from_its_closing(tool, listed, tmp_path):
    def no_page(run):
        raise RuntimeError("the page did not answer")
    stages = {1: [("S6-03", "", "s6_03")], 2: [("S6-04", "", "s6_04")], 3: [("S6-05", "", "s6_05")]}
    run = _start(tool, listed, tmp_path, [], stages, s6_03=no_page)
    run.run_stage(1)
    run.run_stage(1)
    assert run.due_stage() == 1                                       # it is tried again as long as nothing else is asked for
    run.run_stage(2)                                                  # --stage 2
    assert run.due_stage() == 3
    run.run_stage(3)
    assert run.due_stage() == "close" and run.state["results"]["S6-03"]["result"] == "ERROR"
    run.state["closed"] = True
    said = []
    tool.end_of_run(run, {"PASS": 2, "FAIL": 0, "ERROR": 1, "NOT RUN": 65}, 68, say=said.append)
    assert "Not finished: S6-03 (ERROR). The run is closed, and they stay so." in said and not any("Next:" in line for line in said)


def test_scenarios_whose_steps_were_not_made_are_not_run_and_stage_three_waits_for_the_take_over(tool, listed, tmp_path):
    """Without Mr Faisal's approval CS-04 and CS-03 are not run, a consent without a confirmed mint is not taken over, and
    stage 3 does not start without the transition of CS-07."""
    run = _continued(tool, listed, tmp_path, [])
    run.did = lambda label: f"did:key:z{label}"
    run.state["consents"].update({"L": "c-L", "KTR": "c-T"})
    run.consent = lambda consent_id: SimpleNamespace(consent_id=consent_id, patient_did="did:patient:layan", successor_id=None)
    for stage, sid in ((1, "CS-04"), (1, "CS-03"), (2, "S6-13"), (2, "CS-07")):
        run.run_part(stage, sid, "", sid.lower().replace("-", "_"))
    results = run.state["results"]
    assert {sid: (r["result"], r["message"]) for sid, r in results.items()} == {
        "CS-04": ("NOT RUN", "Mr Faisal has not approved Layan's consent yet (CS-02)"),
        "CS-03": ("NOT RUN", "Mr Faisal has not approved Layan's consent yet (CS-02)"),
        "S6-13": ("NOT RUN", "the consent KTR has no confirmed mint"), "CS-07": ("NOT RUN", "the consent L has no confirmed mint")}
    with pytest.raises(tool.Stop, match="CS-07, Layan's take-over of her consent, was not made.*--stage 2 first, or with --stage close"):
        run.prepare_stage(3)


@pytest.mark.parametrize("refusal, why", [
    (UNSIGNED, "the button was clicked before the request was signed"),
    (NO_NODE, "the node did not answer or answered with an error (HTTPSConnectionPool(host='node.example', port=443): Read timed out")])
def test_a_request_refused_without_a_decision_is_made_again_and_its_row_and_a_remark_stay(tool, listed, tmp_path, refusal, why):
    run, rows = _requesting(tool, listed, tmp_path / "once", [refusal, GRANTED])
    got = run.request("K22", after="S6-01_02_clinician_granted_records")
    assert (got["outcome"], got["event_id"]) == ("GRANTED", "e2") and [e["result"] for e in rows] == ["DENIED", "GRANTED"]
    (remark,) = run.state["results"]["S6-01"]["notes"]
    assert remark.startswith(f"a request on K22 was refused because {why}")
    assert remark.endswith("which is no answer of the decision rule, and it was made again; the refused record e1 stays in the ledger")
    # refused so twice, the start stops, and the next one makes the request again: every row stays with the scenario
    ask = lambda run: run.request("K22", after="S6-01_02_clinician_granted_records")
    run, rows = _requesting(tool, listed, tmp_path / "twice", [refusal, refusal])
    run.s6_01 = lambda: ask(run)
    with pytest.raises(tool.Stop, match="in S6-01 was refused twice without a decision: "):
        run.run_part(1, "S6-01", "", "s6_01")
    assert run.screens.clicks == ["request", "request"] and "result" not in run.state["results"]["S6-01"]
    again = _continued(tool, listed, tmp_path / "twice", rows)
    again.screens = _Requests(rows, str(tmp_path / "twice" / "screens"), [GRANTED])
    again.s6_01 = lambda: again.note(event=ask(again)["event_id"])
    again.run_part(1, "S6-01", "", "s6_01")
    assert again.screens.clicks == ["request"] and again.state["observed"]["S6-01"]["event"] == "e3"
    assert again.state["added"]["S6-01"] == ["e1", "e2", "e3"] and [e["result"] for e in rows] == ["DENIED", "DENIED", "GRANTED"]
    notes = again.state["results"]["S6-01"]["notes"]
    assert [sum(f"the refused record {row} stays in the ledger" in n for n in notes) for row in ("e1", "e2")] == [1, 1]
    # after such a refusal a request may still be too old once (decision D19)
    run, rows = _requesting(tool, listed, tmp_path / "both", [refusal, TOO_OLD, GRANTED])
    assert ask(run)["outcome"] == "GRANTED" and len(rows) == 3 and len(run.state["results"]["S6-01"]["notes"]) == 2


@pytest.mark.parametrize("refusal, after", [
    # a signature that does not verify, and a credential that is not valid: the request was signed, and the system refused it
    (("DENIED", "IDENTITY-INVALID", dict(UNSIGNED[2], request_signature={"signature": "0x" + "11" * 65})), "S6-01_02_clinician_granted_records"),
    (("DENIED", "IDENTITY-INVALID", dict(UNSIGNED[2], deny_reasons={"IDENTITY-INVALID": "EXPIRED"})), "S6-01_02_clinician_granted_records"),
    (("DENIED", "IDENTITY-INVALID", dict(UNSIGNED[2], deny_codes=["IDENTITY-INVALID", "OUT-OF-SCOPE"])), "S6-01_02_clinician_granted_records"),
    # a revert of a contract, and an error that is not the node's: the row does not name an outage
    (_chain_error("{'code': -32000, 'message': 'execution reverted: root is not known'}"), "S6-01_02_clinician_granted_records"),
    (_chain_error("the trees built from the events of the contract do not give its roots"), "S6-01_02_clinician_granted_records"),
    # the code -32000 alone names no outage: a node gives it for a call that the contract failed as well
    (_chain_error("{'code': -32000, 'message': 'out of gas'}"), "S6-01_02_clinician_granted_records"),
    (_chain_error("{'code': -32000, 'message': 'invalid opcode: INVALID'}"), "S6-01_02_clinician_granted_records"),
    (_chain_error("{'code': -32000, 'message': 'gas required exceeds allowance (600000)'}"), "S6-01_02_clinician_granted_records"),
    (_chain_error("{'code': -32000, 'message': 'insufficient funds for gas * price + value'}"), "S6-01_02_clinician_granted_records"),
    # a step that expects a refusal keeps the one it got
    (UNSIGNED, "S6-03_01_clinician_denied_out_of_scope"), (NO_NODE, "S6-03_01_clinician_denied_out_of_scope")])
def test_any_other_refusal_is_the_outcome_and_no_later_start_makes_the_request_again(tool, listed, tmp_path, refusal, after):
    run, rows = _requesting(tool, listed, tmp_path, [refusal, GRANTED])
    if "_granted" not in after:
        assert run.request("K22", after=after)["outcome"] == "DENIED"
        assert run.screens.clicks == ["request"] and not run.state["results"]["S6-01"].get("notes")
        return
    run.s6_01 = lambda: run.request("K22", after=after)
    for _ in range(2):                                                # this start, and one after it
        run.run_part(1, "S6-01", "", "s6_01")
        result = run.state["results"]["S6-01"]
        assert result["result"] == "FAIL" and result["differences"][0].startswith("the request on K22 was DENIED")
        assert run.screens.clicks == ["request"] and len(rows) == 1 and not result.get("notes")


def test_a_party_who_clicked_before_signing_is_told_so_and_asked_for_the_request_again(tool, listed, tmp_path, monkeypatch):
    run, rows = _requesting(tool, listed, tmp_path, [UNSIGNED, GRANTED])
    monkeypatch.setattr(run, "did", lambda label: f"did:key:z{label}")
    monkeypatch.setattr(run.parties, "by_hand", lambda label: label == "Mitchell")
    told = []

    def hand_step(label, lines, done, shots=()):
        told.append(lines)
        run.screens.add("c-2", "did:key:zMitchell", ["Observation"], "Treatment")
        return done()
    run.hand_step = hand_step
    run.request("L", requester="Mitchell", after="CS-05_02_clinician_granted")
    # the first instruction says it as well: CS-06 and CS-11 expect a refusal, and no second asking follows an early click there
    assert any("'Request Data Access', only after the screen has taken the signature" in line for line in told[0])
    assert told[1][0].startswith("make the same request once more: Observation for Treatment on the consent L")
    assert told[1][1] == ("It was refused because the button was clicked before the request was signed. Prepare it again and sign it, and "
                          "click 'Request Data Access' only after the screen has taken the signature.")


def test_a_request_made_late_is_not_run_when_a_later_step_has_ended_its_consent(tool, listed, tmp_path):
    """A scenario that broke off is tried again at a later start, when a later scenario may have revoked its consent: the
    refusal of such a request would say nothing of the scenario, so no request is made."""
    run, rows = _requesting(tool, listed, tmp_path, [GRANTED])
    run.record = lambda consent_id: {"consent_id": consent_id, "revoked": True}
    run.s6_01 = lambda: run.request("K22", after="S6-01_02_clinician_granted_records")
    run.run_part(1, "S6-01", "", "s6_01")
    assert rows == [] and run.state["results"]["S6-01"]["result"] == "NOT RUN"
    assert run.state["results"]["S6-01"]["message"] == "the consent K22 was revoked by a later step before this request could be made"
    run.screens.outcomes = [("DENIED", "REVOKED", None)]              # S6-19 asks on the revoked consent
    assert run.request("K22", after="S6-19_02_clinician_denied_revoked", revoked=True)["deny_code"] == "REVOKED"


def test_a_mint_that_was_under_way_when_the_tool_stopped_is_submitted_again_by_the_next_start(tool, listed, tmp_path, monkeypatch):
    """The threshold was met and the mint submitted (MINT_SBT), and the tool stopped, and the application with it, before the
    receipt: the ledger never gets an ONCHAIN_MINT row. The anchoring is submitted again once, after MINT_WAIT seconds."""
    rows = []
    run = _continued(tool, listed, tmp_path, rows)
    run.current, run.state["consents"]["K22"], asked = "S5-01", "c-1", []
    run.screens.row("c-1", "MINT_SBT", "SUCCESS", actor="Blockchain")

    def anchor_again(consent_id):
        asked.append((consent_id, clock["now"]))
        run.screens.row(consent_id, "ONCHAIN_LOOKUP", "NOT_FOUND", before="resubmission")
        run.screens.row(consent_id, "ONCHAIN_MINT", "SUCCESS", actor="Blockchain", token_id=3, tx="0x" + "cd" * 32, block=7)
    run.screens.anchor_again = anchor_again
    clock = _clock(tool, monkeypatch)
    assert run.anchored("K22")["metadata"]["token_id"] == 3
    assert [consent_id for consent_id, _ in asked] == ["c-1"] and tool.MINT_WAIT <= asked[0][1] < 600
    (note,) = run.state["results"]["S5-01"]["notes"]
    assert note.startswith("the ledger held no ONCHAIN_MINT row of K22 300 seconds after the tool began to wait for its mint")
    # a mint whose row comes in time is not submitted again, and a consent that never met its threshold is not either
    slow = _continued(tool, listed, tmp_path / "slow", [])
    slow.current, slow.state["consents"]["K22"], slow.screens.anchor_again = "S5-01", "c-1", lambda consent_id: pytest.fail("asked again")
    slow.screens.row("c-1", "MINT_SBT", "SUCCESS", actor="Blockchain")
    _clock(tool, monkeypatch, {250: lambda: slow.screens.row("c-1", "ONCHAIN_MINT", "SUCCESS", actor="Blockchain", token_id=3)})
    assert slow.anchored("K22")["metadata"]["token_id"] == 3 and not slow.state["results"].get("S5-01", {}).get("notes")
    slow.state["consents"]["K23"] = "c-2"
    with pytest.raises(RuntimeError, match="waited 600 seconds for the mint of K23"):
        slow.anchored("K23")


def test_a_revoke_that_the_node_refuses_again_breaks_the_take_over_off_and_the_next_start_completes_it(tool, listed, tmp_path):
    """The second click of a take-over left at REVOKE-PENDING can meet the node's error again: the scenario is then ERROR, not
    FAIL, and the next start makes the click again."""
    rows = []

    def pending(run, reason="REVOKE-FAILED", error="{'code': -32000, 'message': 'nonce too low'}"):
        run.screens.row("c-T", "CAPACITY_TRANSITION", "REVOKE-PENDING", actor="System", reason=reason, error=error)

    def start(second):
        run = _continued(tool, listed, tmp_path, rows)
        run.state["consents"]["KTR"], run.current, clicks = "c-T", "S6-13", []
        run.consent = lambda consent_id: SimpleNamespace(consent_id=consent_id, successor_id="c-T2" if consent_id == "c-T" else None)
        run.screens.take_over = lambda patient, before, after: clicks.append(patient) or second(run)
        run.token = SimpleNamespace(check_valid=lambda number: False)
        return run, clicks
    run, clicks = start(pending)
    run.screens.row("c-T", "ONCHAIN_MINT", "SUCCESS", actor="Blockchain", token_id=7)
    pending(run)                                                      # the first click was made: the re-issue is minted
    with pytest.raises(RuntimeError, match="the revoke of the old token of KTR is still outstanding: .*nonce too low") as broke:
        run.take_over("KTR", None, "S6-13_01_patient_took_over")
    assert len(clicks) == 1 and not isinstance(broke.value, tool.WrongAnswer)
    (note,) = run.state["results"]["S6-13"]["notes"]                  # the remark says what the click did, not what was hoped for
    assert "did not complete it ({'code': -32000, 'message': 'nonce too low'})" in note and "it was completed by" not in note
    run, clicks = start(lambda run: run.screens.row("c-T", "CAPACITY_TRANSITION", "SUCCESS", actor="System"))
    transition = run.take_over("KTR", None, "S6-13_01_patient_took_over")[-1]
    assert len(clicks) == 1 and transition["result"] == "SUCCESS"
    assert [e["result"] for e in rows][1:] == ["REVOKE-PENDING", "REVOKE-PENDING", "SUCCESS"]      # no row is lost
    assert run.take_over("KTR", None, "S6-13_01_patient_took_over") and len(clicks) == 1            # a completed one is not clicked again
    assert not run.state["observed"].get("S6-13")                     # nothing but the node left it open


DAY_ONE = {1: [("S6-03", "", "s6_03"), ("CS-01", "", "cs_01"), ("CS-02", "", "cs_02")]}


@pytest.mark.parametrize("created", [False, True])
def test_stage_one_stops_when_the_day_before_the_majority_is_over(tool, listed, tmp_path, created):
    """From midnight on Layan is eighteen and her consent waits for its transition: whether it was created before midnight
    or not, the parts of stage 1 that need it cannot give their expected answer any more, and none of them is made."""
    made = []

    def start(folder, now):
        run = _start(tool, listed, folder, [], DAY_ONE, cs_01=lambda run: made.append("CS-01"), cs_02=lambda run: made.append("CS-02"))
        run.state["credentials"] = {"birth_date_of_layan_and_the_transition_patient": "2008-11-18"}
        run.trusted = lambda: {"time": now["time"]}
        if created:
            run.state["consents"]["L"] = "c-L"
            run.state["done"].append("CS-01:")
            run.state["results"]["CS-01"] = {"result": "PASS"}
        return run
    lost = "CS-02" if created else "CS-01, CS-02"
    after = {"time": datetime(2026, 11, 18, 0, 10, 0)}
    run = start(tmp_path / "after", after)
    with pytest.raises(tool.Stop) as stopped:
        run.run_stage(1)
    assert str(stopped.value).startswith(f"{lost} had to be made before 2026-11-18 00:00 (time zone of this machine), and the time of the "
                                         "chain has passed it")
    assert "they need a new deployment and a new folder" in str(stopped.value)
    assert str(stopped.value).endswith("To go on without them, start with --stage 1 --only S6-03 for the other scenarios of stage 1, then "
                                       "start with --stage 2.")
    assert made == [] and "S6-03" not in run.state["results"]
    run.run_stage(1, ["S6-03"])                                       # the way that the sentence names
    assert run.state["results"]["S6-03"]["result"] == "PASS" and made == []
    # a start that was made before midnight and passes it stops before the first of these parts
    now = {"time": datetime(2026, 11, 17, 23, 50, 0)}
    run = start(tmp_path / "across", now)
    run.s6_03 = lambda: now.update(after)
    with pytest.raises(tool.Stop, match=f"^{lost} had to be made before 2026-11-18 00:00"):
        run.run_stage(1)
    assert made == [] and "S6-03:" in run.state["done"]
    # on the day before, nothing stops
    start(tmp_path / "before", {"time": datetime(2026, 11, 17, 23, 50, 0)}).run_stage(1)
    assert made == (["CS-02"] if created else ["CS-01", "CS-02"])
    assert {f"{sid}:{part}" for sid, part, _ in tool.Run.STAGES[1]} >= set(tool.Run.DAY_BEFORE)


def test_state_of_the_run_is_whole_when_the_tool_stops_while_it_writes_it(tool, listed, tmp_path):
    run = _run(tool, listed, tmp_path)
    run.state["consents"]["K22"] = "c-1"
    run.save()
    kept = open(tmp_path / "run_state.json", encoding="utf-8").read()

    class Stopped:
        def __str__(self):
            raise KeyboardInterrupt
    run.state["consents"]["K23"] = "c-2"
    run.state["kept"]["half"] = Stopped()                             # the tool is stopped in the middle of the file
    with pytest.raises(KeyboardInterrupt):
        run.save()
    assert open(tmp_path / "run_state.json", encoding="utf-8").read() == kept
    assert _run(tool, listed, tmp_path).state["consents"] == {"K22": "c-1"}
    run.state["kept"].pop("half")
    run.save()
    assert _run(tool, listed, tmp_path).state["consents"] == {"K22": "c-1", "K23": "c-2"}
    assert not [name for name in os.listdir(tmp_path) if name.endswith(".tmp")]


def test_exported_ledger_numbers_its_rows_from_zero_in_the_csv_file_only(tool, listed, tmp_path):
    rows = []
    run = _continued(tool, listed, tmp_path, rows)
    for action in ("CREATE_CONSENT", "SIGN_CONSENT", "SIGN_CONSENT"):
        run.screens.row("c-1", action, "SUCCESS")
    run.state["added"]["S5-01"] = ["e2"]
    run.export_ledger()
    with open(tmp_path / "ledger" / "audit_ledger.csv", encoding="utf-8", newline="") as f:
        table = list(csv.DictReader(f))
    assert list(table[0])[:2] == ["row", "timestamp"]
    assert [(r["row"], r["event_id"]) for r in table] == [("0", "e1"), ("1", "e2"), ("2", "e3")]
    with open(tmp_path / "ledger" / "audit_ledger.json", encoding="utf-8") as f:
        exported = json.load(f)
    assert [r["event_id"] for r in table] == [e["event_id"] for e in exported] and not any("row" in e for e in exported)
    with open(tmp_path / "ledger" / "by_scenario" / "S5-01.json", encoding="utf-8") as f:
        assert "row" not in json.load(f)[0]


# ---- what is no wrong answer, and what is one ------------------------------------------------------------------------------

def _layan_takes_over(tool, listed, folder, rows, second=None):
    """A start of CS-07 on the folder of a run in which Layan (consent L, token 7) takes her consent over by hand: the
    record of L gets its successor when `record` does, and `second` stands for the second click of the application."""
    run, record = _continued(tool, listed, folder, rows), {"successor_id": None}
    run.current, run.url, run.state["consents"]["L"] = "CS-07", "http://127.0.0.1:8501", "c-L"
    if not rows:
        run.screens.row("c-L", "ONCHAIN_MINT", "SUCCESS", actor="Blockchain", token_id=7)
    run.consent = lambda consent_id: SimpleNamespace(consent_id=consent_id,
                                                     successor_id=record["successor_id"] if consent_id == "c-L" else None)
    run.screens.my_consents = lambda patient, shot=None: run.screens.shot(shot)
    run.screens.take_over = lambda patient, before, after: (second or _closes)(run)
    run.token = SimpleNamespace(check_valid=lambda number: False, consent_count=lambda: 1)
    return run, record


def _closes(run, result="SUCCESS", **metadata):
    run.screens.row("c-L", "CAPACITY_TRANSITION", result, actor="System", **metadata)


@pytest.mark.parametrize("reason, explained", [("PATIENT-SIGNATURE-INVALID", True), ("SUCCESSOR-MISMATCH", False),
                                                ("COMMITMENT-NOT-CURRENT", False)])
def test_a_take_over_by_hand_refused_for_another_reason_than_its_signature_is_a_wrong_answer(tool, listed, tmp_path, monkeypatch,
                                                                                            reason, explained):
    run, record = _layan_takes_over(tool, listed, tmp_path, [])
    _clock(tool, monkeypatch, {5: lambda: _closes(run, "REJECTED", reason=reason), 9: lambda: (record.update(successor_id="c-L2"), _closes(run))})
    assert run.take_over("L", None, "CS-07_02_patient_reissued_on_chain")[-1]["result"] == "SUCCESS"       # the step stands
    checks = run.state["observed"].get("CS-07", {}).get("checks", {})
    assert checks == ({} if explained else {"the application did not refuse the step of did:patient:fe621c76-a591-b7be-5668-b77f00240d82 by "
                                            "hand for a reason that a missing signature does not explain (CAPACITY_TRANSITION REJECTED "
                                            f"{reason} (row e2))": False})
    assert any(f"CAPACITY_TRANSITION REJECTED {reason} (row e2)" in n for n in run.state["results"]["CS-07"]["notes"])


def test_a_step_by_hand_that_an_error_of_the_node_stopped_is_named_with_its_row(tool, listed, tmp_path, monkeypatch):
    """Layan signed and the mint of the re-issue met an error of the node. The tool does not say that the step was not made: the
    sentence of the stop and the remark name the row, also beside the row of an early click."""
    stopped = lambda run: _closes(run, "FAILED", reason="MINT-FAILED", error="HTTPSConnectionPool: Read timed out.")
    row = "CAPACITY_TRANSITION FAILED MINT-FAILED (row e2, an error of the node)"
    run, record = _layan_takes_over(tool, listed, tmp_path / "hour", [])
    _clock(tool, monkeypatch, {5: lambda: stopped(run)})
    with pytest.raises(tool.Stop) as over:
        run.take_over("L", None, "CS-07_02_patient_reissued_on_chain")
    assert "was not recorded as made within 60 minutes" in str(over.value)
    assert str(over.value).endswith(f"; it was tried, and the ledger holds {row}") and "was not made" not in str(over.value)
    run, record = _layan_takes_over(tool, listed, tmp_path / "again", [])
    _clock(tool, monkeypatch, {5: lambda: stopped(run), 7: lambda: _closes(run, "REJECTED", reason="PATIENT-SIGNATURE-INVALID"),
                               9: lambda: (record.update(successor_id="c-L2"), _closes(run))})
    run.take_over("L", None, "CS-07_02_patient_reissued_on_chain")
    notes = run.state["results"]["CS-07"]["notes"]
    assert any(f"those rows stay in the ledger: {row}, CAPACITY_TRANSITION REJECTED PATIENT-SIGNATURE-INVALID (row e3)" in n for n in notes)
    assert not run.state["observed"].get("CS-07")                     # neither is a wrong answer


OPEN = "nothing but an error of the node or the end of the tool left the take-over of L open"


@pytest.mark.parametrize("reason, error, by_node", [
    ("REVOKE-FAILED", "Read timed out.", True), ("SHRED-FAILED", "the vault does not answer", False),
    ("REVOKE-FAILED", "the revoke transaction failed", False), ("REVOKE-FAILED", "execution reverted: not the owner", False)])
def test_a_take_over_left_open_by_a_fault_of_the_system_is_completed_and_fails(tool, listed, tmp_path, reason, error, by_node):
    """The second click serves the scenarios after CS-07 whatever left the transition open. CS-07 itself passes only when
    that was an error of the node, and an earlier row of another cause is not hidden by a later one."""
    for later in (False, True):
        run, record = _layan_takes_over(tool, listed, tmp_path / str(later), [])
        record.update(successor_id="c-L2")
        _closes(run, "REVOKE-PENDING", reason=reason, error=error)
        if later:
            _closes(run, "REVOKE-PENDING", reason="REVOKE-FAILED", error="Read timed out.")
        assert run.take_over("L", None, "CS-07_02_patient_reissued_on_chain")[-1]["result"] == "SUCCESS"
        assert run.state["consents"]["L2"] == "c-L2"                  # the scenarios after it have their consent
        assert run.state["observed"].get("CS-07", {}).get("checks", {}) == ({} if by_node else {OPEN: False})
        (note,) = run.state["results"]["CS-07"]["notes"]
        assert "was left at REVOKE-PENDING (" in note and "it was completed by the second click" in note


def test_a_take_over_without_a_row_is_an_interruption_only_when_the_tool_was_stopped(tool, listed, tmp_path):
    """The re-issue is stored and no CAPACITY_TRANSITION row exists. When the tool was stopped while the part ran, that is the
    cause; else the application left the row out by itself. The remark names no REVOKE-PENDING, which no row says."""
    def start(folder, state=None):
        rows = []
        run, record = _layan_takes_over(tool, listed, folder, rows)
        run.state.update(state or {})
        record.update(successor_id="c-L2")
        run.cs_07 = lambda: run.take_over("L", None, "CS-07_02_patient_reissued_on_chain")
        run.run_part(2, "CS-07", "", "cs_07")
        return run.state["observed"].get("CS-07", {}).get("checks", {}), run.state["results"]["CS-07"]["notes"]
    checks, notes = start(tmp_path / "stopped", {"running": {"part": "CS-07:", "rows": 1}})
    assert checks == {} and notes[0] == "the scenario was run again after an attempt that broke off (the tool was stopped while it ran)"
    assert notes[1] == ("the re-issue of L was stored and the ledger held no CAPACITY_TRANSITION row of the call that made it; it was completed "
                        "by the second click that the Patient screen offers for it; what was recorded before stays in the ledger")
    checks, notes = start(tmp_path / "alone")
    assert checks == {OPEN: False} and len(notes) == 1 and "REVOKE-PENDING" not in notes[0]


@pytest.mark.parametrize("shown_at, clicked_at", [(40, 40), (None, 300)])
def test_the_second_click_waits_for_a_revoke_that_may_still_be_with_the_node(tool, listed, tmp_path, monkeypatch, shown_at, clicked_at):
    """The receipt of the first revoke did not come. A second one sent at once would be mined after it and revert: the click is
    made once the chain shows the token revoked, or after MINT_WAIT seconds."""
    clicks = []
    run, record = _layan_takes_over(tool, listed, tmp_path, [], second=lambda run: clicks.append(clock["now"]) or _closes(run))
    record.update(successor_id="c-L2")
    _closes(run, "REVOKE-PENDING", reason="REVOKE-FAILED", error="Transaction HexBytes('0xaa') is not in the chain after 240 seconds")
    clock = _clock(tool, monkeypatch)
    run.token.check_valid = lambda number: number == 7 and (shown_at is None or clock["now"] < shown_at)
    assert run.take_over("L", None, "CS-07_02_patient_reissued_on_chain")[-1]["result"] == "SUCCESS" and clicks == [clicked_at]


def test_a_take_over_minted_twice_names_the_token_without_a_row_and_is_not_one_mint(tool, listed, tmp_path, monkeypatch):
    """The mint of the first take-over was mined and its receipt was lost (MINT-FAILED), and the re-issue was minted again: the
    chain holds a token that no row names. The remark says so, and "one mint" of CS-07 is not true. Its steps stand."""
    from services import state_service
    monkeypatch.setattr(state_service, "lifecycle_state", lambda consent, now: "ACTIVE")
    for on_chain, expected in ((9, "PASS"), (10, "FAIL")):
        case = _CaseStudy(listed.by_id["CS-07"]["expected_check"]["successor_guardians"][0])
        run = case.start(tool, listed, tmp_path / expected)
        for number in range(1, 9):                                    # the tokens before the take-over, L is 7
            if number != 7:
                run.screens.row(f"c-{number}", "ONCHAIN_MINT", "SUCCESS", actor="Blockchain", token_id=number)
        run.screens.row("c-L", "CAPACITY_TRANSITION", "FAILED", actor="System", reason="MINT-FAILED", error="Read timed out.")
        run.token.consent_count = lambda: on_chain
        run.run_part(2, "CS-07", "", "cs_07")
        result = run.state["results"]["CS-07"]
        assert result["result"] == expected, result
        assert result["differences"] == ([] if expected == "PASS" else ["check failed: one mint and one revocation on chain"])
        assert run.state["consents"]["L2"] == "c-L2" and run.stage_done(2) is False and "CS-07:" in run.state["done"]
    run, record = _layan_takes_over(tool, listed, tmp_path / "remark", [])
    _closes(run, "FAILED", reason="MINT-FAILED", error="Read timed out.")
    record.update(successor_id="c-L2")
    run.screens.row("c-L2", "ONCHAIN_MINT", "SUCCESS", actor="Blockchain", token_id="SBT-9")
    _closes(run)
    run.token.consent_count = lambda: 9
    run.take_over("L", None, "CS-07_02_patient_reissued_on_chain")
    note = [n for n in run.state["results"]["CS-07"]["notes"] if n.startswith("the chain holds token 1, token 2")][0]
    assert "token 7" not in note and "token 9" not in note and "That token stays valid on chain without a record" in note


@pytest.mark.parametrize("meanwhile, says", [(("DENIED", "OUT-OF-SCOPE", None), "FAIL"),
                                             (("DENIED", "PROOF-FAILED", "proof is not valid"), "FAIL"), (UNSIGNED, "stop")])
def test_a_request_clicked_again_while_the_tool_draws_its_picture_is_judged_too(tool, listed, tmp_path, monkeypatch, meanwhile, says):
    """Dr Mitchell clicked before she signed (e1), and clicked again while the tool took the picture (e2). The tool reads e2 and
    does not wait for a third request, which would be granted."""
    run, rows = _requesting(tool, listed, tmp_path, [UNSIGNED, meanwhile, GRANTED])
    monkeypatch.setattr(run, "did", lambda label: f"did:key:z{label}")
    monkeypatch.setattr(run.parties, "by_hand", lambda label: label == "Mitchell")
    ask = lambda: run.screens.add("c-2", "did:key:zMitchell", ["Observation"], "Treatment")
    run.screens.view_clinician = lambda *a: run.screens.shot(a[-1]) or (ask() if len(rows) == 1 else None)

    def hand_step(label, lines, done, shots=()):
        if not done():
            ask()
        return done()
    run.hand_step = hand_step
    run.cs_05 = lambda: run.request("L", requester="Mitchell", after="CS-05_02_clinician_granted_two_modules")
    if says == "stop":
        with pytest.raises(tool.Stop, match="in CS-05 was refused twice without a decision"):
            run.run_part(1, "CS-05", "", "cs_05")
        assert [sum(f"record {row} stays" in n for n in run.state["results"]["CS-05"]["notes"]) for row in ("e1",)] == [1]
    else:
        run.run_part(1, "CS-05", "", "cs_05")
        result = run.state["results"]["CS-05"]
        assert result["result"] == "FAIL" and result["differences"][0].startswith("the request on L was DENIED")
        assert run.state["observed"]["CS-05"]["deny_code"] == meanwhile[1]
    assert [e["event_id"] for e in rows] == ["e1", "e2"]


@pytest.mark.parametrize("refused, says", [(True, "FAIL"), (False, "ERROR")])
def test_a_refusal_in_the_ledger_is_no_unread_time_of_the_chain(tool, listed, tmp_path, refused, says):
    """The Patient and Guardian screens read the time again after each click: "could not be read" can stand on the page beside a
    refusal that the application recorded. The refusal is then its answer, and no later start asks again."""
    rows = []
    run = _continued(tool, listed, tmp_path, rows)
    run.screens.row("c-0", "REVOKE_CONSENT", "DENIED", reason="GUARDIAN-AFTER-MAJORITY")       # of an earlier part
    run.state["consents"]["KGR"] = "c-G"
    run.record = lambda consent_id: {"consent_id": consent_id, "revoked": False}
    run.screens.text = lambda: "The time of the chain could not be read (Read timed out.)."
    run.screens.guardian_revoke = lambda consent_id, guardian, shot: refused and run.screens.row(
        consent_id, "REVOKE_CONSENT", "DENIED", actor=guardian, reason="NOT-A-PARTY")
    run.run_part(1, "S6-02", "the guardian's revocation", "s6_02_revoke")
    assert run.state["results"]["S6-02"]["result"] == says
    assert ("S6-02:the guardian's revocation" in run.state["done"]) is refused


def test_without_the_revocation_the_notices_of_its_withdrawal_are_not_run(tool, listed, tmp_path):
    """CS-10 and S6-23 read the notices of a revocation. When it was not made they are NOT RUN, not an ERROR at every start,
    and the closing can follow."""
    run = _continued(tool, listed, tmp_path, [])
    run.state["consents"].update({"L": "c-L", "L2": "c-L2", "K22": "c-1"})
    run.record = lambda consent_id: {"consent_id": consent_id, "revoked": False}
    for stage, sid, key in ((3, "CS-10", "L2"), (1, "S6-23", "K22")):
        run.run_part(stage, sid, "", sid.lower().replace("-", "_"))
        assert run.state["results"][sid]["result"] == "NOT RUN"
        assert run.state["results"][sid]["message"] == f"the consent {key} is not revoked: the step that revokes it was not made"


@pytest.mark.parametrize("refused", [True, False])
def test_the_mint_scenario_does_not_hide_a_refused_approval_of_its_consent(tool, listed, tmp_path, monkeypatch, refused):
    """The second approval of K22 is a step of S5-01 that S5-12 submits. When the application refused it there, S5-01 makes it
    again so that K22 is issued for the rest of the run, and is FAIL: its own step had two answers."""
    from services import access_service, state_service
    monkeypatch.setattr(state_service, "lifecycle_state", lambda consent, now: "ACTIVE")
    monkeypatch.setattr(access_service, "guardian_approvals", lambda consent: ["A", "B"])
    run = _continued(tool, listed, tmp_path, [])
    run.state["consents"]["K22"] = "c-1"
    if refused:
        run.screens.row("c-1", "SIGN_CONSENT", "REJECTED", actor="did:parent:B", reason="CREDENTIAL_REVOKED")
    address, commitment = "0x" + "11" * 20, "0x" + "22" * 32
    run.approve = lambda key, guardian, shot=None: None
    run.anchored = lambda key, shot=None: {"tx_hash": "0xaa", "result": "SUCCESS"}
    run.consent = lambda consent_id: SimpleNamespace(token_id="SBT-1", token_address=address, commitment=commitment, threshold=2)
    run.token_of = lambda key: 1
    data = bytes(16) + bytes.fromhex("11" * 20) + bytes.fromhex("22" * 32)
    run.w3 = SimpleNamespace(eth=SimpleNamespace(get_transaction=lambda tx: {"input": data}))
    functions = SimpleNamespace(consents=lambda token: None, checkValid=lambda token: None)
    run.token = SimpleNamespace(consent_of=lambda token: {"commitment": int(commitment, 16)}, contract=SimpleNamespace(functions=functions))
    run.read = lambda what, call, token=None: True
    run.trusted = lambda: {"time": datetime.now()}
    run.current = "S5-01"
    run.s5_01_mint()
    failed = [name for name, ok in run.state["observed"]["S5-01"]["checks"].items() if ok is not True]
    assert run.state["observed"]["S5-01"]["outcome"] == "ISSUED" and failed == (["no approval of K22 was refused"] if refused else [])
