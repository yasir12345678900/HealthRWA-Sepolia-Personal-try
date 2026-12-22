"""The submit-to-confirmation times of a final run read from its evidence (tools/submit_confirmation.py; Chapter 5,
point 11 and decisions D22 and D27: every mint as median, minimum and maximum, and every revoke and verification).

One definition for every transaction: from the send of the signed transaction by the client of the application to its
receipt, the two times the client took and the row of the transaction keeps (times of the ONCHAIN_MINT and ONCHAIN_REVOKE
rows, times of the proof reference of the DATA_ACCESS row). tools/final_run.py writes chain/receipts.csv with the same
function (client_times); tests/test_final_run_tool.py checks that the two agree.

tests/fixtures/linkage_november_run holds the 24 events of the final run on Sepolia of 18 to 20 November 2026 and the
rows of its ledger that the linkage script and this script read (see tests/test_linkage_rate.py). That ledger was written
before the client times were recorded, so none of its transactions has a time: no time is guessed for them."""
import json
import os
import shutil

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NOVEMBER = os.path.join(ROOT, "tests", "fixtures", "linkage_november_run")
T0 = 1795000000.0                                     # 2026-11-18T11:06:40 UTC, the time of the first send below


@pytest.fixture()
def tool():
    from tools import submit_confirmation
    return submit_confirmation


def _write_run(folder, events, ledger):
    for name, data in (("chain/events.json", events), ("ledger/audit_ledger.json", ledger)):
        os.makedirs(os.path.dirname(os.path.join(folder, name)), exist_ok=True)
        with open(os.path.join(folder, name), "w", encoding="utf-8") as f:
            json.dump(data, f)
    return str(folder)


def _times(sent, receipt):
    return {"submitted_at": T0 + sent, "confirmed_at": T0 + receipt}


def _timed_run():
    """A run whose rows keep the client times: two mints, the mint and the revoke of a transition at majority written by
    the capacity transition (their times passed through from the receipts), a revoke of the revocation service and a
    verification. The ledger rows that started each step (MINT_SBT, STATE_CHECK) stand much earlier, and play no part."""
    events = [{"tx_hash": "0xm1", "block_number": 10, "event": "ConsentIssued", "arguments": {"tokenId": "1"}},
              {"tx_hash": "0xm2", "block_number": 11, "event": "ConsentIssued", "arguments": {"tokenId": "2"}},
              {"tx_hash": "0xv1", "block_number": 12, "event": "ConsentVerified", "arguments": {"result": True}},
              {"tx_hash": "0xm3", "block_number": 13, "event": "ConsentIssued", "arguments": {"tokenId": "3"}},
              {"tx_hash": "0xr1", "block_number": 14, "event": "ConsentRevoked", "arguments": {"tokenId": "1"}},
              {"tx_hash": "0xr2", "block_number": 15, "event": "ConsentRevoked", "arguments": {"tokenId": "2"}}]
    transition = {"lifecycle": {"operation": "TRANSITION"}}
    ledger = [
        {"action": "MINT_SBT", "timestamp": "2026-11-18T01:00:00", "consent_id": "c1"},
        {"action": "ONCHAIN_MINT", "timestamp": "2026-11-18T01:05:00", "consent_id": "c1", "tx_hash": "0xm1", "result": "SUCCESS",
         "metadata": {"token_id": 1, "times": _times(0, 12.5)}},
        {"action": "MINT_SBT", "timestamp": "2026-11-18T01:06:00", "consent_id": "c2"},
        {"action": "ONCHAIN_MINT", "timestamp": "2026-11-18T01:09:00", "consent_id": "c2", "tx_hash": "0xm2", "result": "SUCCESS",
         "metadata": json.dumps({"token_id": 2, "times": _times(20, 28.25)})},            # the database keeps it as text
        {"action": "DATA_ACCESS", "timestamp": "2026-11-18T01:10:00", "consent_id": "c1", "result": "GRANTED",
         "metadata": {"proof_reference": {"tx_hash": "0xv1", "reference": {"times": dict(_times(40, 58), proving_ms=2500.0)}}}},
        {"action": "STATE_CHECK", "timestamp": "2026-11-18T01:11:00", "consent_id": "c2", "metadata": transition},
        {"action": "ONCHAIN_MINT", "timestamp": "2026-11-18T01:12:00", "consent_id": "c3", "tx_hash": "0xm3", "result": "SUCCESS",
         "metadata": {"token_id": 3, "predecessor_id": "c2", "capacity_transition": "tr-1", "times": _times(60, 70)}},
        {"action": "ONCHAIN_REVOKE", "timestamp": "2026-11-18T01:13:00", "consent_id": "c1", "tx_hash": "0xr1", "result": "SUCCESS",
         "metadata": {"attempt": 1, "submitted_at": "2026-11-18T01:12:30", "already_revoked": False, "times": _times(80, 91)}},
        {"action": "ONCHAIN_REVOKE", "timestamp": "2026-11-18T01:14:00", "consent_id": "c2", "tx_hash": "0xr2", "result": "SUCCESS",
         "metadata": {"token_id": "SBT-2", "capacity_transition": "tr-1", "times": _times(71, 84.5)}}]
    return events, ledger


def test_every_time_runs_from_the_send_of_the_client_to_the_receipt_in_iso_form(tool, tmp_path):
    r = tool.measure(_write_run(tmp_path / "run", *_timed_run()))
    assert r["left_out"] == [] and r["ledger_transactions_without_event"] == []
    by_tx = {t["tx_hash"]: t for t in r["transactions"]}
    assert {tx: by_tx[tx]["seconds"] for tx in by_tx} == {"0xm1": 12.5, "0xm2": 8.25, "0xv1": 18.0, "0xm3": 10.0,
                                                          "0xr1": 11.0, "0xr2": 13.5}
    # the times of the client in ISO form (UTC), never the timestamps of the ledger rows
    assert (by_tx["0xm1"]["submitted_at"], by_tx["0xm1"]["confirmed_at"]) == ("2026-11-18T11:06:40.000000+00:00",
                                                                              "2026-11-18T11:06:52.500000+00:00")
    # the mint and the revoke of the transition written by the capacity transition have times of their own: the revoke is
    # sent after the receipt of the mint, and neither starts from the STATE_CHECK row of the transition
    assert by_tx["0xm3"]["confirmed_at"] < by_tx["0xr2"]["submitted_at"]
    assert [(t["kind"], t["confirmed_row"]) for t in r["transactions"]] == [
        ("mint", "ONCHAIN_MINT"), ("mint", "ONCHAIN_MINT"), ("verification", "DATA_ACCESS"), ("mint", "ONCHAIN_MINT"),
        ("revoke", "ONCHAIN_REVOKE"), ("revoke", "ONCHAIN_REVOKE")]
    assert r["summary"] == {"mint": {"n": 3, "median_s": 10.0, "min_s": 8.25, "max_s": 12.5},
                            "revoke": {"n": 2, "median_s": 12.25, "min_s": 11.0, "max_s": 13.5},
                            "verification": {"n": 1, "median_s": 18.0, "min_s": 18.0, "max_s": 18.0}}
    assert r["unit"] == "seconds; submitted_at and confirmed_at in ISO 8601, UTC"


def test_a_copied_verification_an_already_revoked_token_and_a_mint_found_later_have_no_time(tool, tmp_path):
    events = [{"tx_hash": "0xm1", "block_number": 10, "event": "ConsentIssued", "arguments": {"tokenId": "1"}},
              {"tx_hash": "0xm2", "block_number": 11, "event": "ConsentIssued", "arguments": {"tokenId": "2"}},
              {"tx_hash": "0xcopy", "block_number": 12, "event": "ConsentVerified", "arguments": {"result": True}},
              {"tx_hash": "0xr1", "block_number": 13, "event": "ConsentRevoked", "arguments": {"tokenId": "1"}},
              {"tx_hash": "0xr9", "block_number": 14, "event": "ConsentRevoked", "arguments": {"tokenId": "9"}}]
    copied = {"note": "...", "transaction": "0xcopy", "submitted_by": "0x" + "77" * 20, "own_tx_hash": "0xown", "own_status": 0}
    ledger = [
        {"action": "ONCHAIN_MINT", "timestamp": "2026-11-18T01:00:12", "consent_id": "c1", "tx_hash": "0xm1", "result": "SUCCESS",
         "metadata": {"token_id": 1, "times": _times(0, 12)}},
        {"action": "ONCHAIN_MINT", "timestamp": "2026-11-18T02:00:00", "consent_id": "c2", "tx_hash": "0xm2", "result": "SUCCESS",
         "metadata": {"token_id": 2, "reconciled_from_chain": True}},
        {"action": "DATA_ACCESS", "timestamp": "2026-11-18T01:03:00", "consent_id": "c1", "result": "GRANTED",
         "metadata": {"proof_reference": {"tx_hash": "0xcopy", "reference": {
             "times": _times(30, 45), "verified_by_another_transaction": copied}}}},
        # the receipt of the first attempt was lost; the chain read before the retry found the token revoked
        {"action": "ONCHAIN_REVOKE", "timestamp": "2026-11-18T01:05:00", "consent_id": "c1", "tx_hash": None, "result": "FAILED",
         "metadata": {"attempt": 1, "times": None}},
        {"action": "ONCHAIN_REVOKE", "timestamp": "2026-11-18T01:05:03", "consent_id": "c1", "tx_hash": "0xr1", "result": "SUCCESS",
         "metadata": {"attempt": 2, "submitted_at": None, "already_revoked": True, "times": None}},
        {"action": "ONCHAIN_REVOKE", "timestamp": "2026-11-18T01:06:00", "consent_id": "c9", "tx_hash": "0xother", "result": "SUCCESS",
         "metadata": {"times": _times(60, 70)}}]
    r = tool.measure(_write_run(tmp_path / "run", events, ledger))
    assert r["summary"]["mint"] == {"n": 1, "median_s": 12.0, "min_s": 12.0, "max_s": 12.0}
    assert r["summary"]["verification"]["n"] == 0 and r["summary"]["revoke"]["n"] == 0
    assert [(x["tx_hash"], x["why"]) for x in r["left_out"]] == [("0xm2", tool.FOUND_LATER), ("0xcopy", tool.COPIED),
                                                                 ("0xr1", tool.ALREADY_REVOKED), ("0xr9", tool.NO_ROW)]
    by_tx = {t["tx_hash"]: t for t in r["transactions"]}
    # the copied verification keeps the times of the server's own transaction beside its hash, and has no time itself
    assert by_tx["0xcopy"]["seconds"] is None and by_tx["0xcopy"]["submitted_at"] is None
    assert by_tx["0xcopy"]["own_transaction"] == {"tx_hash": "0xown", "submitted_at": "2026-11-18T11:07:10.000000+00:00",
                                                  "confirmed_at": "2026-11-18T11:07:25.000000+00:00"}
    assert "own_transaction" not in by_tx["0xm1"]
    assert r["ledger_transactions_without_event"] == ["0xother"]
    lines = tool.summary_lines(r)
    assert ("  1 transaction(s) confirmed in the ledger have no event in chain/events.json and are not in the median, "
            "minimum and maximum (see ledger_transactions_without_event).") in lines


def test_a_ledger_written_before_the_client_times_were_recorded_gets_no_guessed_time(tool):
    r = tool.measure(NOVEMBER)
    assert r["summary"] == {kind: {"n": 0, "median_s": None, "min_s": None, "max_s": None}
                            for kind in ("mint", "revoke", "verification")}
    assert len(r["transactions"]) == 24 and r["ledger_transactions_without_event"] == []
    assert [x["why"] for x in r["left_out"]] == [tool.NO_CLIENT_TIMES] * 24
    assert all(t["seconds"] is None and t["submitted_at"] is None and t["confirmed_at"] is None for t in r["transactions"])
    assert [t["kind"] for t in r["transactions"]].count("mint") == 11


def test_command_writes_the_result_next_to_the_inputs_or_to_the_named_file(tool, tmp_path, capsys):
    run = _write_run(tmp_path / "run", *_timed_run())
    assert tool.main([run]) == 0
    with open(os.path.join(run, "submit_confirmation.json"), encoding="utf-8") as f:
        written = json.load(f)
    assert written["summary"]["mint"]["median_s"] == 10.0
    assert written["inputs"] == {"events": "chain/events.json", "events_read": 6,
                                 "ledger": "ledger/audit_ledger.json", "ledger_rows_read": 9}
    printed = capsys.readouterr().out
    assert "Submit to confirmation, 3 mints: median 10.000 s, minimum 8.250 s, maximum 12.500 s." in printed
    named = tmp_path / "elsewhere" / "times.json"
    assert tool.main([run, "--out", str(named)]) == 0
    assert json.loads(named.read_text())["summary"]["revoke"]["n"] == 2
    # the evidence of November, whose ledger holds no times of the client: every transaction is left out, and said so
    november = tmp_path / "november"
    shutil.copytree(NOVEMBER, november)
    assert tool.main([str(november)]) == 0
    printed = capsys.readouterr().out
    assert "Submit to confirmation, 0 mints." in printed and "  24 transaction(s) left out (see left_out)." in printed


def test_a_folder_without_the_evidence_stops_with_a_sentence(tool, tmp_path, capsys):
    assert tool.main([str(tmp_path)]) == 1
    assert "events.json of the evidence folder" in capsys.readouterr().err
