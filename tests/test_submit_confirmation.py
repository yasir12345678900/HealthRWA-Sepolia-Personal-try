"""The submit-to-confirmation times of a final run read from its evidence (tools/submit_confirmation.py; Chapter 5,
point 11 and decision D27: every mint as median, minimum and maximum, and every revoke and verification).

tests/fixtures/linkage_november_run holds the 24 events of the final run on Sepolia of 18 to 20 November 2026 and the
rows of its ledger that the linkage script and this script read, with their timestamps (see tests/test_linkage_rate.py).
The times of each transaction agree with latency_s of chain/receipts.csv of that run, which the final-run tool wrote
by the same rule (7.298, 15.657 and 8.905 seconds for the mints of tokens 1 to 3 in Table 5.9)."""
import json
import os
import shutil

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NOVEMBER = os.path.join(ROOT, "tests", "fixtures", "linkage_november_run")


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


def test_november_run_gives_the_median_minimum_and_maximum_of_every_kind(tool):
    r = tool.measure(NOVEMBER)
    assert r["summary"] == {
        "mint": {"n": 11, "median_s": 9.839, "min_s": 6.984, "max_s": 23.36},
        "revoke": {"n": 5, "median_s": 12.834, "min_s": 11.418, "max_s": 35.126},
        "verification": {"n": 8, "median_s": 18.724, "min_s": 12.11, "max_s": 27.078}}
    assert r["left_out"] == [] and r["ledger_transactions_without_event"] == []
    mints = [t for t in r["transactions"] if t["kind"] == "mint"]
    assert [(t["token_id"], t["seconds"], t["submitted_row"]) for t in mints[:3]] == [
        ("1", 7.298, "MINT_SBT"), ("2", 15.657, "MINT_SBT"), ("3", 8.905, "MINT_SBT")]
    assert all(t["seconds"] is not None for t in r["transactions"])
    assert all(t["submitted_row"] == "STATE_CHECK" for t in r["transactions"] if t["kind"] != "mint")


def test_the_mint_and_the_revoke_of_a_transition_start_from_the_same_row(tool):
    by_tx = {t["tx_hash"][:10]: t for t in tool.measure(NOVEMBER)["transactions"]}
    mint, revoke = by_tx["0x36785b9a"], by_tx["0x8782e5d4"]          # token 10 issued, token 8 revoked, 19 November
    assert (mint["kind"], mint["token_id"], revoke["kind"], revoke["token_id"]) == ("mint", "10", "revoke", "8")
    assert mint["submitted_at"] == revoke["submitted_at"] == "2026-11-19T01:03:15.234444"
    assert mint["start_shared_with"] == [revoke["tx_hash"]] and revoke["start_shared_with"] == [mint["tx_hash"]]
    assert (mint["seconds"], revoke["seconds"]) == (23.36, 35.126)
    alone = [t for t in by_tx.values() if not t["start_shared_with"]]
    assert len(alone) == 20


def test_a_transaction_without_both_rows_or_found_later_is_left_out(tool, tmp_path):
    events = [{"tx_hash": "0xm1", "block_number": 10, "event": "ConsentIssued", "arguments": {"tokenId": "1"}},
              {"tx_hash": "0xm2", "block_number": 11, "event": "ConsentIssued", "arguments": {"tokenId": "2"}},
              {"tx_hash": "0xv1", "block_number": 12, "event": "ConsentVerified", "arguments": {"result": True}},
              {"tx_hash": "0xr1", "block_number": 13, "event": "ConsentRevoked", "arguments": {"tokenId": "1"}}]
    ledger = [
        {"action": "MINT_SBT", "timestamp": "2026-11-18T01:00:00", "consent_id": "c1"},
        {"action": "ONCHAIN_MINT", "timestamp": "2026-11-18T01:00:12.5", "consent_id": "c1", "tx_hash": "0xm1", "result": "SUCCESS"},
        {"action": "MINT_SBT", "timestamp": "2026-11-18T01:01:00", "consent_id": "c2"},
        {"action": "ONCHAIN_MINT", "timestamp": "2026-11-18T02:00:00", "consent_id": "c2", "tx_hash": "0xm2", "result": "SUCCESS",
         "metadata": {"reconciled_from_chain": True}},
        {"action": "DATA_ACCESS", "timestamp": "2026-11-18T01:03:00", "consent_id": "c1",
         "metadata": {"proof_reference": {"tx_hash": "0xv1"}}},
        {"action": "ONCHAIN_REVOKE", "timestamp": "2026-11-18T01:05:00", "consent_id": "c9", "tx_hash": "0xother", "result": "SUCCESS"}]
    r = tool.measure(_write_run(tmp_path / "run", events, ledger))
    assert r["summary"]["mint"] == {"n": 1, "median_s": 12.5, "min_s": 12.5, "max_s": 12.5}
    assert r["summary"]["verification"]["n"] == 0 and r["summary"]["revoke"]["n"] == 0
    assert [(x["tx_hash"], x["kind"]) for x in r["left_out"]] == [("0xm2", "mint"), ("0xv1", "verification"), ("0xr1", "revoke")]
    assert "found on chain later" in r["left_out"][0]["why"]
    assert "started this step" in r["left_out"][1]["why"] and "confirms" in r["left_out"][2]["why"]
    assert r["ledger_transactions_without_event"] == ["0xother"]


def test_command_writes_the_result_next_to_the_inputs_or_to_the_named_file(tool, tmp_path, capsys):
    run = tmp_path / "run"
    shutil.copytree(NOVEMBER, run)
    assert tool.main([str(run)]) == 0
    with open(run / "submit_confirmation.json", encoding="utf-8") as f:
        written = json.load(f)
    assert written["summary"]["mint"]["median_s"] == 9.839
    assert written["inputs"] == {"events": "chain/events.json", "events_read": 24,
                                 "ledger": "ledger/audit_ledger.json", "ledger_rows_read": 48}
    printed = capsys.readouterr().out
    assert "11 mints: median 9.839 s, minimum 6.984 s, maximum 23.360 s" in printed
    named = tmp_path / "elsewhere" / "times.json"
    assert tool.main([str(run), "--out", str(named)]) == 0
    assert json.loads(named.read_text())["summary"]["revoke"]["n"] == 5


def test_a_folder_without_the_evidence_stops_with_a_sentence(tool, tmp_path, capsys):
    assert tool.main([str(tmp_path)]) == 1
    assert "events.json of the evidence folder" in capsys.readouterr().err
