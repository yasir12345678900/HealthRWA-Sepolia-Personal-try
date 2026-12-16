"""The linkage measurement (tools/linkage_rate.py): task 1 of the linkage scenario of Section 7.6.4 (a proof matched to
its token by an observer who reads the chain only) and the pairing of the mint and the revoke of the transition at
majority (Chapter 6, point 12).

tests/fixtures/linkage_november_run holds what this script and tools/submit_confirmation.py read of the evidence of the
final run on Sepolia of 18 to 20 November 2026 (FINAL RUN SEPOLIA 2), and nothing else: the 24 events of
chain/events.json with their transaction, block and token, or the result of a verification; and 48 rows of
ledger/audit_ledger.json, in the order of the ledger, each with its timestamp: the 11 ONCHAIN_MINT rows, the 8
DATA_ACCESS rows with a proof reference and the 2 CAPACITY_TRANSITION rows that this script reads, and the rows from
which the submit-to-confirmation times are read: the 5 ONCHAIN_REVOKE rows, the 9 MINT_SBT rows and the 13 STATE_CHECK
rows (lifecycle operation TRANSITION or ACCESS) that start a transaction, with the fields the scripts read. The
consents are of synthetic patients. The other tests build small inputs of their own."""
import json
import os
import shutil
import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NOVEMBER = os.path.join(ROOT, "tests", "fixtures", "linkage_november_run")


@pytest.fixture()
def tool():
    from tools import linkage_rate
    return linkage_rate


def _issued(tx, block, token):
    return {"tx_hash": tx, "block_number": block, "event": "ConsentIssued", "arguments": {"tokenId": str(token)}}


def _revoked(tx, block, token):
    return {"tx_hash": tx, "block_number": block, "event": "ConsentRevoked", "arguments": {"tokenId": str(token)}}


def _verified(tx, block, result=True):
    return {"tx_hash": tx, "block_number": block, "event": "ConsentVerified", "arguments": {"result": result}}


def _mint_row(consent, tx, token, result="SUCCESS"):
    return {"action": "ONCHAIN_MINT", "result": result, "consent_id": consent, "tx_hash": tx, "metadata": {"token_id": token}}


def _access_row(consent, tx, event_id="row"):
    return {"event_id": event_id, "action": "DATA_ACCESS", "consent_id": consent,
            "metadata": {"proof_reference": {"tx_hash": tx}}}


def _write_run(folder, events, ledger):
    for name, data in (("chain/events.json", events), ("ledger/audit_ledger.json", ledger)):
        os.makedirs(os.path.dirname(os.path.join(folder, name)), exist_ok=True)
        with open(os.path.join(folder, name), "w", encoding="utf-8") as f:
            json.dump(data, f)
    return str(folder)


# ---- the November run ----------------------------------------------------------------------------------------------------

def test_november_run_matches_six_of_eight_proofs_against_a_chance_level_of_0_1765(tool):
    one = tool.measure(NOVEMBER)["task_1"]
    assert (one["proofs"], one["with_ground_truth"], one["correct"]) == (8, 8, 6)
    assert one["rate"] == 0.75
    assert round(one["chance_level"], 4) == 0.1765          # (1/4 + 2/5 + 2/6 + 3/7) / 8
    assert one["anonymity_set_sizes"] == [4, 5, 5, 6, 6, 7, 7, 7]
    assert one["without_ground_truth"] == [] and one["ledger_proofs_without_event"] == []
    # the two misses are the two proofs of token 1, made after tokens 2 to 5 were issued: the observer guessed token 5
    missed = [p for p in one["per_proof"] if not p["correct"]]
    assert [(p["block_number"], p["token"], p["guess"], p["later_mints"]) for p in missed] == [
        (12158138, 1, 5, 4), (12158141, 1, 5, 4)]
    # every hit is a proof with no other token issued between its mint and the proof, 3 to 5 blocks after the mint,
    # or about 24 hours after it for token 11
    hits = [p for p in one["per_proof"] if p["correct"]]
    assert [(p["token"], p["blocks_after_mint"], p["later_mints"]) for p in hits] == [
        (4, 3, 0), (6, 4, 0), (7, 5, 0), (8, 3, 0), (9, 4, 0), (11, 6965, 0)]
    # the revoked tokens 1, 6, 8 and 9 are out of the set of the last proof
    assert one["per_proof"][-1]["anonymity_set"] == [2, 3, 4, 5, 7, 10, 11]


def test_november_transitions_stand_as_a_mint_and_a_revoke_in_consecutive_blocks(tool):
    pairs = tool.measure(NOVEMBER)["transition"]
    assert (pairs["transitions"], pairs["paired"], pairs["observer_pairs"], pairs["wrong_pairs"]) == (2, 2, 2, 0)
    assert [(t["new_token"], t["old_token"], t["mint_block"], t["revoke_block"], t["blocks_apart"])
            for t in pairs["per_transition"]] == [(10, 8, 12165134, 12165135, 1), (11, 9, 12165138, 12165139, 1)]
    assert [t["predecessor_id"][:8] for t in pairs["per_transition"]] == ["a242490e", "bcddbae6"]


def test_command_writes_the_result_next_to_the_inputs_or_to_the_named_file(tool, tmp_path, capsys):
    run = tmp_path / "run"
    shutil.copytree(NOVEMBER, run)
    assert tool.main([str(run)]) == 0
    with open(run / "linkage_rate.json", encoding="utf-8") as f:
        written = json.load(f)
    assert (written["task_1"]["correct"], written["task_1"]["with_ground_truth"]) == (6, 8)
    assert written["inputs"] == {"events": "chain/events.json", "events_read": 24,
                                 "ledger": "ledger/audit_ledger.json", "ledger_rows_read": 48}
    printed = capsys.readouterr().out
    assert "6 of 8 proofs" in printed and "chance level 0.1765" in printed and "2 of 2 transitions" in printed
    named = tmp_path / "elsewhere" / "linkage.json"
    assert tool.main([str(run), "--out", str(named)]) == 0
    with open(named, encoding="utf-8") as f:
        assert json.load(f)["transition"]["paired"] == 2


# ---- the rules on inputs of their own ------------------------------------------------------------------------------------

def test_observer_guesses_from_the_chain_and_the_ledger_gives_only_the_ground_truth(tool, tmp_path):
    events = [_issued("0xm1", 10, 1), _issued("0xm2", 11, 2), _revoked("0xr2", 12, 2),
              _verified("0xv1", 13),                       # token 2 is revoked: the set is {1} and the guess is token 1
              _issued("0xm3", 14, 3), _verified("0xv2", 14),   # one block: the mint comes first in events.json
              _verified("0xv3", 15),                       # no DATA_ACCESS row names this transaction
              _verified("0xv4", 16, result=False)]         # not an accepted proof
    ledger = [_mint_row("c1", "0xm1", 1), _mint_row("c2", "0xm2", 2), _mint_row("c3", "0xm3", "SBT-3"),
              _mint_row("c3", "0xfailed", 9, result="FAILED"),
              _access_row("c1", "0xv1", "a1"), _access_row("c1", "0xv2", "a2"), _access_row("c2", "0xgone", "a3")]
    one = tool.measure(_write_run(tmp_path, events, ledger))["task_1"]
    assert one["proofs"] == 3 and one["with_ground_truth"] == 2
    first, second, third = one["per_proof"]
    assert (first["anonymity_set"], first["guess"], first["token"], first["correct"]) == ([1], 1, 1, True)
    assert (second["anonymity_set"], second["guess"], second["token"], second["correct"]) == ([1, 3], 3, 1, False)
    assert (second["consent_id"], second["ledger_event_id"], second["later_mints"]) == ("c1", "a2", 2)
    assert third["token"] is None and one["without_ground_truth"] == ["0xv3"]
    assert (one["correct"], one["rate"], one["chance_level"]) == (1, 0.5, (1 / 1 + 1 / 2) / 2)
    assert one["ledger_proofs_without_event"] == ["0xgone"]


def test_only_a_revoke_right_after_the_mint_of_another_token_is_paired(tool, tmp_path):
    events = [_issued("0xm1", 9, 1),
              _issued("0xm2", 10, 2), _revoked("0xr2", 11, 2),                       # the same token: no pair
              _issued("0xm3", 12, 3), _issued("0xm4", 13, 4), _verified("0xv", 14),
              _revoked("0xr1", 15, 1),                                               # a proof between: no pair
              _issued("0xm5", 20, 5), _revoked("0xr3", 21, 3),                       # the transition of the ledger
              _issued("0xm6", 30, 6), _revoked("0xr5", 30, 5)]                       # paired, but not a transition
    ledger = [_mint_row("old", "0xm3", 3), _mint_row("new", "0xm5", "SBT-5"),
              {"action": "CAPACITY_TRANSITION", "result": "SUCCESS",
               "metadata": {"transition_id": "trn-1", "predecessor_id": "old", "successor_id": "new"}},
              {"action": "CAPACITY_TRANSITION", "result": "REJECTED", "metadata": {"predecessor_id": "other"}}]
    pairs = tool.measure(_write_run(tmp_path, events, ledger))["transition"]
    assert [(p["minted"], p["revoked"], p["correct"]) for p in pairs["pairs"]] == [(5, 3, True), (6, 5, False)]
    assert (pairs["transitions"], pairs["paired"], pairs["wrong_pairs"]) == (1, 1, 1)
    assert [(t["new_token"], t["old_token"], t["blocks_apart"]) for t in pairs["per_transition"]] == [(5, 3, 1)]


def test_token_numbers_are_read_as_the_chain_gives_them(tool):
    assert [tool.token_number(v) for v in (7, "7", "SBT-10", "SBT-LOCAL-eaf82b72", None, "")] == [7, 7, 10, None, None, None]


def test_missing_input_stops_with_one_plain_sentence_and_writes_nothing(tool, tmp_path, capsys):
    with pytest.raises(tool.Stop, match="events.json"):
        tool.measure(str(tmp_path))
    assert tool.main([str(tmp_path)]) == 1
    assert "cannot be read" in capsys.readouterr().err
    assert not (tmp_path / "linkage_rate.json").exists()
