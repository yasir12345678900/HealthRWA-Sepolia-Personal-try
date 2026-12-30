"""The tamper-evident ledger (thesis Section 8.4.1): the chain of digests that audit_db.log writes, the roots that
blockchain/ledger_anchor.py puts on the chain, and check 7 of tools/verify_poc.py, which names what was changed.

The chain is an in-memory EVM (no network, no Sepolia). The key of the anchor account is derived from a label in this
file: it is a test key and holds nothing. The adversary of these tests can write the database file. The weak one leaves
the digests as they are, the strong one makes every digest again from the changed row to the end of the ledger."""
import json
import os
import sqlite3
import subprocess
import sys
import threading
from contextlib import closing
from types import SimpleNamespace

import pytest

from database import audit_db, db
from services import ledger_chain as chain

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FINAL_RUN = os.path.join(ROOT, "evidence", "final_run_2026-12-26_sepolia", "ledger", "audit_ledger.json")
PATIENT, CLINICIAN = "did:patient:x", "did:hospital:001"


# ---- fixtures and helpers ----------------------------------------------------------------------------------------------

@pytest.fixture(autouse=True)
def ledger(tmp_path, monkeypatch):
    """An empty ledger of the test's own. The run of the attack does not pause between two readings of the chain."""
    monkeypatch.setenv("HALAH_DB_PATH", str(tmp_path / "ledger.db"))
    monkeypatch.setattr(audit_db, "AUDIT", [])
    monkeypatch.setattr("tools.ledger_attack.PAUSE", 0, raising=False)


@pytest.fixture()
def net():
    """An in-memory chain with a funded anchor account."""
    pytest.importorskip("eth_tester", reason="eth-tester not installed")
    from web3 import EthereumTesterProvider, Web3
    w3, key = Web3(EthereumTesterProvider()), Web3.keccak(text="halah ledger anchor test account")
    account = w3.eth.account.from_key(key).address
    w3.eth.send_transaction({"from": w3.eth.accounts[0], "to": account, "value": 10 ** 18})
    return SimpleNamespace(w3=w3, key=key, account=account)


def decisions(n, result="DENIED"):
    return [audit_db.log(CLINICIAN, "Doctor", "DATA_ACCESS", PATIENT, "consent-1", scope=["Observation"], purpose="Treatment",
                         result=result, metadata={"deny_code": "EXPIRED", "modules": ("Observation",), "at": 1.5}) for _ in range(n)]


def stored():
    return db.all_rows("audit", "ts")


def store(rows):
    """The adversary writes the whole table again."""
    with closing(sqlite3.connect(db.db_path())) as c, c:
        c.execute("DELETE FROM audit")
        c.executemany("INSERT INTO audit (event_id, ts, body) VALUES (?,?,?)", [(r["event_id"], r["timestamp"], json.dumps(r)) for r in rows])


def digests_made_again(rows, first=0):
    """The strong adversary: every number and every digest from row `first` on is made again."""
    for i in range(first, len(rows)):
        rows[i].update(sequence=i, previous_digest=rows[i - 1]["event_digest"] if i else chain.start_digest([]))
        rows[i]["event_digest"] = chain.event_digest(rows[i])
    return rows


def anchored(net):
    from blockchain import ledger_anchor
    return ledger_anchor.anchor(net.w3, net.key)


def check(net=None, rows=None, places=False):
    """Check 7 as the tool makes it: (the kinds of the faults, the rows they name, the printed lines, passed)."""
    from tools import verify_poc
    lines = []
    report = verify_poc._Report(lines.append)
    data = verify_poc.check_ledger(stored() if rows is None else rows, report, net and net.w3, net and net.account, places=places)
    return SimpleNamespace(kinds=[f["kind"] for f in data["faults"]], named=[r["sequence"] for f in data["faults"] for r in f["rows"]],
                           text="\n".join(lines), passed=report.result(), data=data)


# ---- the chain ---------------------------------------------------------------------------------------------------------

def test_each_row_has_its_number_and_the_digest_of_the_row_before_it():
    made = decisions(3)
    assert [r["sequence"] for r in stored()] == [0, 1, 2]
    assert made[0]["previous_digest"] == chain.start_digest([]) and made[2]["previous_digest"] == made[1]["event_digest"]
    assert all(audit_db.event_digest(r) == r["event_digest"] for r in stored() + made)      # as read back, and in memory
    assert check().passed


def test_digest_covers_every_field_of_a_row_where_the_earlier_digest_covered_six():
    row = decisions(1)[0]
    others = {name: "changed" for name in row if name not in ("event_digest", "previous_digest")}
    assert len(others) == 15
    for name, value in dict(others, previous_digest=chain.start_digest([row]), one_more_field=1).items():
        assert chain.event_digest(dict(row, **{name: value})) != row["event_digest"], name
    missed = {name for name in others if chain.old_digest(dict(row, **{name: "changed"})) == chain.old_digest(row)}
    assert missed == {"event_id", "actor_role", "scope", "purpose", "metadata", "onchain", "tx_hash", "block_number", "sequence"}


def test_writers_in_threads_and_in_processes_never_take_the_same_place():
    decisions(1)
    writer = ("import os, sys; sys.path.insert(0, sys.argv[1])\nfrom database import audit_db\n"
              "for i in range(25): audit_db.log('did:x', 'Process', 'STATE_CHECK', 'did:patient:x', sys.argv[2])")
    processes = [subprocess.Popen([sys.executable, "-c", writer, ROOT, f"p{n}"], cwd=ROOT) for n in range(3)]
    threads = [threading.Thread(target=lambda: [decisions(1) for _ in range(25)]) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert [p.wait(timeout=120) for p in processes] == [0, 0, 0]
    rows = stored()
    assert [r["sequence"] for r in rows] == list(range(176)) and check().passed          # and the times follow the numbers


def test_row_that_cannot_be_written_takes_no_place():
    decisions(1)
    with closing(sqlite3.connect(db.db_path())) as c, c:
        c.execute("CREATE TRIGGER full BEFORE INSERT ON audit BEGIN SELECT RAISE(ABORT, 'the disk is full'); END")
    with pytest.raises(sqlite3.IntegrityError):
        decisions(1)
    with closing(sqlite3.connect(db.db_path())) as c, c:
        c.execute("DROP TRIGGER full")
    decisions(1)
    assert [r["sequence"] for r in stored()] == [0, 1] == [r["sequence"] for r in audit_db.get()] and check().passed


def test_chain_goes_on_after_a_row_that_was_written_past_the_ledger_function():
    decisions(4)
    row = dict(decisions(1)[0], event_id="past")                       # as a build without the chain writes it
    del row["sequence"], row["previous_digest"]
    store(stored()[:4] + [dict(row, event_digest=chain.old_digest(row))])
    decisions(3)
    assert [r.get("sequence") for r in stored()] == [0, 1, 2, 3, None, 4, 5, 6]
    result = check()
    assert result.kinds == ["inserted"] and result.named == [None] and "event past" in result.text


# ---- rows from before the chain ----------------------------------------------------------------------------------------

def old_rows(n):
    rows = []
    for i in range(n):
        row = {"event_id": f"old-{i}", "timestamp": f"2026-12-01T00:00:0{i}", "actor_did": CLINICIAN, "actor_role": "Doctor",
               "action": "DATA_ACCESS", "patient_did": PATIENT, "consent_id": "consent-0", "scope": None, "purpose": None,
               "result": "GRANTED" if i == 1 else "DENIED", "metadata": None, "onchain": False, "tx_hash": None, "block_number": None}
        rows.append(dict(row, event_digest=chain.old_digest(row)))
    db.all_rows("audit")                                               # the tables are made
    store(rows)
    return rows


def test_rows_from_before_the_chain_stay_readable_and_the_first_row_of_the_chain_covers_them():
    before = old_rows(3)
    new = decisions(2)
    assert stored() == before + json.loads(json.dumps(new))            # nothing of them was written again
    assert new[0]["sequence"] == 0 and new[0]["previous_digest"] == chain.start_digest(before)
    result = check()
    assert result.passed and "2 rows of 5, 0 to 1. 3 rows from before the chain" in result.text


@pytest.mark.parametrize("attack", ["purpose", "deleted", "added", "result"])
def test_change_of_a_row_from_before_the_chain_is_found_once_the_chain_covers_it(attack):
    before = old_rows(3)
    decisions(1)
    rows = stored()
    if attack == "deleted":
        del rows[1]
    elif attack == "added":
        rows.insert(1, dict(before[1], event_id="old-9"))
    else:
        rows[1][attack] = "changed"                                    # purpose: a field its own digest does not cover
    result = check(rows=rows)
    assert not result.passed and result.kinds == (["changed", "rewritten"] if attack == "result" else ["rewritten"])


@pytest.mark.parametrize("new", [0, 2])
@pytest.mark.parametrize("order, moved", [([2, 1, 0], ["old-2", "old-0"]), ([0, 2, 1], ["old-2", "old-1"]), ([2, 0, 1], ["old-2", "old-0", "old-1"])])
def test_row_from_before_the_chain_in_another_place_of_an_exported_file_is_named(new, order, moved):
    old_rows(3)
    decisions(new)
    rows = stored()
    assert check(rows=rows, places=True).passed
    result = check(rows=[rows[i] for i in order] + rows[3:], places=True)
    assert set(result.kinds) == {"order"} and [r["event_id"] for f in result.data["faults"] for r in f["rows"]] == moved
    assert f"event {moved[0]}) stands where event old-{order.index(2)} from before the chain belongs" in result.text


@pytest.mark.parametrize("order", [[0, 1, 2], [0, 2, 1]])
def test_rows_from_before_the_chain_with_one_time_may_stand_in_either_order(order):
    rows = old_rows(3)
    rows[2]["timestamp"] = rows[1]["timestamp"]
    rows[2]["event_digest"] = chain.old_digest(rows[2])
    store(rows)
    decisions(1)
    assert check(rows=[rows[i] for i in order] + stored()[3:], places=True).passed


@pytest.mark.parametrize("digest", ["none", None, "", "abc", "0x" + "zz" * 32, 5])
def test_no_row_follows_a_last_row_that_lost_its_digest(digest):
    decisions(2)
    rows = stored()
    rows[1]["event_digest"] = digest
    if digest == "none":
        rows[1].pop("event_digest")
    store(rows)
    with pytest.raises(RuntimeError, match="the last row of the audit ledger has lost its digest.*tools.verify_poc"):
        decisions(1)
    assert len(stored()) == 2 and check().kinds == ["changed"]


def test_row_from_before_the_chain_that_stands_among_the_chained_rows_is_named():
    old_rows(3)
    decisions(2)
    rows = stored()
    result = check(rows=rows[:1] + rows[2:] + [rows[1]], places=True)
    assert set(result.kinds) == {"order"} and "event old-1) stands where row 1 belongs" in result.text


def test_ledger_of_the_final_run_is_read_as_rows_from_before_the_chain():
    if not os.path.exists(FINAL_RUN):
        pytest.skip("the evidence of the final run is not in this copy")
    with open(FINAL_RUN, encoding="utf-8") as f:
        rows = json.load(f)
    result = check(rows=rows, places=True)
    assert result.passed and result.data["old_rows"] == len(rows) == 201 and result.data["chained"] == 0


# ---- what the check finds ----------------------------------------------------------------------------------------------

def changed(rows):
    rows[3]["result"] = "GRANTED"


def deleted(rows):
    del rows[3]


def inserted(rows):
    rows.insert(4, dict(rows[3], event_id="forged", result="GRANTED"))


def exchanged(rows):
    for name in ("sequence", "timestamp"):
        rows[3][name], rows[5][name] = rows[5][name], rows[3][name]


def cut(rows):
    del rows[6:]


@pytest.mark.parametrize("attack, kinds, named", [
    (changed, ["changed"], [3]), (deleted, ["deleted"], []), (inserted, ["inserted"], [3]), (exchanged, ["changed", "changed"], [5, 3])])
def test_each_change_is_found_and_the_row_is_named_without_a_root(attack, kinds, named):
    decisions(8)
    rows = stored()
    attack(rows)
    store(rows)
    result = check()
    assert not result.passed and result.kinds == kinds and sorted(result.named) == sorted(named)
    if attack is deleted:
        assert "row 3 missing before row 4" in result.text
    if attack is inserted:
        assert "event forged" in result.text


def test_rows_of_an_exported_file_in_another_order_are_named():
    decisions(6)
    rows = stored()
    rows[2], rows[4] = rows[4], rows[2]
    result = check(rows=rows, places=True)
    assert result.kinds == ["order", "order"] and result.named == [4, 2]
    assert check(rows=rows).passed                                     # in the database the number gives the order


@pytest.mark.parametrize("place", [0, 2, 5])
def test_row_that_lost_both_digests_is_named(place):
    decisions(6)
    rows = stored()
    del rows[place]["event_digest"], rows[place]["previous_digest"]
    rows[place]["result"] = "GRANTED"
    result = check(rows=rows)
    assert result.kinds == ["changed"] and result.named == [place]


def test_row_without_a_number_among_the_chained_rows_is_named():
    old_rows(2)
    decisions(3)
    rows = stored()
    rows.append(dict(rows[0], event_id="forged", timestamp=rows[-1]["timestamp"]))
    rows[-1]["event_digest"] = chain.old_digest(rows[-1])
    result = check(rows=rows)
    assert result.kinds == ["inserted"] and "event forged" in result.text


def test_rewritten_row_with_a_new_digest_breaks_the_link_to_the_next_row():
    decisions(6)
    rows = stored()
    rows[3]["result"] = "GRANTED"
    rows[3]["event_digest"] = chain.event_digest(rows[3])
    result = check(rows=rows)
    assert result.kinds == ["rewritten"] and result.named == [3, 4]


@pytest.mark.parametrize("attack", [changed, deleted, inserted, exchanged, cut])
def test_strong_adversary_is_found_by_the_root_on_the_chain(net, attack):
    decisions(2)
    anchored(net)                                                      # rows 0 and 1, and then two rows of the root itself
    decisions(4)
    anchored(net)                                                      # rows 0 to 7
    decisions(1)
    assert check(net).passed
    rows = stored()
    if attack is cut:
        del rows[6:]
    else:
        attack(rows)
        digests_made_again(sorted(rows, key=lambda r: r["sequence"]) if attack is exchanged else rows)
    store(rows)
    assert check().kinds == [] or attack is not cut                    # the chain alone shows nothing of a cut
    result = check(net)
    assert not result.passed
    if attack is cut:                                                  # the row that opens the second root went with the cut
        assert "root 1 of" in result.text and "no row of the ledger opens it" in result.text and "(last row of the ledger: 5)" in result.text
    else:                                                              # the first root covers rows 0 and 1 and still holds
        assert "a change lies in rows 2 to" in result.text and "root 0 in block" in result.text


def test_root_is_computed_from_the_rows_and_not_from_the_digests_they_hold(net):
    decisions(4)
    anchored(net)
    rows = stored()
    rows[1]["result"] = "GRANTED"                                      # the weak adversary: every stored digest stays as it was
    result = check(net, rows=rows)
    assert result.kinds == ["changed", "rewritten"] and "is not the root of its rows" in result.text


def test_ledger_written_again_with_roots_from_another_account_is_refused(net):
    from blockchain import ledger_anchor
    decisions(4)
    anchored(net)
    store(stored()[:2])                                                # the adversary cuts the ledger and puts a root of its own
    key = net.w3.keccak(text="another account")
    account = net.w3.eth.account.from_key(key).address
    net.w3.eth.send_transaction({"from": net.w3.eth.accounts[0], "to": account, "value": 10 ** 18})
    ledger_anchor.anchor(net.w3, key)
    assert check(SimpleNamespace(w3=net.w3, account=account)).passed    # it holds for the account that the adversary names
    result = check(net)                                                # and not for the one that the auditor has from elsewhere
    assert not result.passed and "no row of the ledger opens it" in result.text


def test_cut_that_leaves_the_opening_of_a_root_is_named(net):
    decisions(4)
    anchored(net)
    rows = stored()
    rows = rows[:2] + rows[4:]                                         # rows 2 and 3 go, the row that opens the root stays
    assert "deleted" in check(net, rows=rows).kinds
    opening = dict(rows[2], sequence=2)                                # renumbered by the strong adversary
    result = check(net, rows=digests_made_again(rows[:2] + [opening]))
    assert result.kinds == ["cut"] and "row 3 missing at the end" in result.text


def test_rows_that_no_root_covers_are_counted_only_when_the_ledger_passes(net):
    decisions(4)
    anchored(net)
    assert "rows that no root covers yet: 2. A change or a cut there" in check(net).text
    rows = stored()
    rows[1]["result"] = "GRANTED"
    result = check(net, rows=rows)
    assert not result.passed and "rows that no root covers yet" not in result.text and "are not counted" in result.text


# ---- what the check does not find --------------------------------------------------------------------------------------

def test_limits_rows_after_the_last_root_and_a_ledger_written_again_before_the_first(net):
    decisions(4)
    everything = stored()
    everything[1]["result"] = "GRANTED"
    store(digests_made_again(everything))                              # before the first root: the whole ledger again
    assert check(net).passed
    anchored(net)
    decisions(3)
    rows = stored()
    assert "rows that no root covers yet: 5" in check(net).text        # ANCHOR_LEDGER, ONCHAIN_ANCHOR and the three
    store(rows[:-1])                                                   # after the last root: a cut at the end
    assert check(net).passed
    rows[-2]["result"] = "GRANTED"                                     # and a row with every digest after it made again
    store(digests_made_again(rows, len(rows) - 2))
    assert check(net).passed
    anchored(net)                                                      # from the next root on it is covered as it stands
    assert check(net).passed


# ---- the roots ---------------------------------------------------------------------------------------------------------

def test_root_on_the_chain_is_32_bytes_that_show_nothing_of_the_rows(net):
    decisions(3)
    confirmed = anchored(net)
    sent = net.w3.eth.get_transaction(confirmed["tx_hash"])
    opening = next(r for r in stored() if r["action"] == "ANCHOR_LEDGER")["metadata"]
    assert len(sent["input"]) == 32 and sent["value"] == 0 and sent["from"] == sent["to"] == net.account
    head = stored()[2]["event_digest"]
    assert net.w3.to_hex(sent["input"]) == chain.root(opening["salt"], 3, head) != head
    # a reader who guesses every row still has 32 random bytes to guess, and the same rows give another root each time
    assert chain.root("0x" + "00" * 32, 3, head) != opening["root"] and len(bytes.fromhex(opening["salt"][2:])) == 32
    assert confirmed["block_number"] == sent["blockNumber"] and confirmed["onchain"] is True
    assert confirmed["metadata"]["times"]["confirmed_at"] >= confirmed["metadata"]["times"]["submitted_at"]


def test_nothing_is_sent_without_a_new_row_and_an_old_ledger_can_be_covered(net):
    assert anchored(net) is None                                       # an empty ledger
    old_rows(3)
    assert anchored(net)["metadata"]["covers"] == 0                    # the rows from before the chain alone
    assert anchored(net) is None and net.w3.eth.get_transaction_count(net.account) == 1
    result = check(net)
    assert result.passed and "is the root of the rows from before the chain" in result.text
    rows = stored()
    rows[1]["purpose"] = "Research"
    result = check(net, rows=rows)
    assert not result.passed and "is not the root of its rows" in result.text


def test_ledger_that_fails_its_check_gets_no_root(net):
    from blockchain.ledger_anchor import NotAnchored
    decisions(4)
    rows = stored()
    rows[1]["result"] = "GRANTED"
    store(rows)
    with pytest.raises(NotAnchored, match="row 1 .* does not match its digest"):
        anchored(net)
    assert net.w3.eth.get_transaction_count(net.account) == 0


def test_account_that_was_used_for_something_else_is_refused(net):
    from blockchain.ledger_anchor import NotAnchored
    net.w3.eth.send_raw_transaction(net.w3.eth.account.from_key(net.key).sign_transaction(
        {"to": net.account, "value": 0, "gas": 21000, "gasPrice": net.w3.eth.gas_price, "nonce": 0, "chainId": net.w3.eth.chain_id}).raw_transaction)
    decisions(1)
    with pytest.raises(NotAnchored, match="an anchor account of its own"):
        anchored(net)
    assert not check(net).passed


def without(function, *hidden):
    """A node that answers as `function` does and does not hold the transactions `hidden`."""
    from web3.exceptions import TransactionNotFound

    def called(tx_hash, *args, **more):
        if tx_hash in hidden:
            raise TransactionNotFound(f"Transaction with hash: {tx_hash!r} not found.")
        return function(tx_hash, *args, **more)
    return called


def test_node_that_does_not_hold_a_root_gives_no_answer_about_the_ledger_or_the_account(net, monkeypatch, tmp_path, capsys):
    from tools import verify_poc
    decisions(2)
    sent = anchored(net)["tx_hash"]
    decisions(1)
    path = tmp_path / "audit_ledger.json"
    path.write_text(json.dumps(stored()), encoding="utf-8")
    monkeypatch.setenv("LEDGER_ANCHOR_ADDRESS", net.account)
    with monkeypatch.context() as pruned:
        pruned.setattr(net.w3.eth, "get_transaction", without(net.w3.eth.get_transaction, sent))
        with pytest.raises(RuntimeError, match=f"does not hold transaction {sent}.* a node with the full history"):
            anchored(net)                                              # the right account is not called one of another ledger
        assert verify_poc.main_ledger([str(path)], w3=net.w3) == 1
        said = capsys.readouterr().out
        assert "the check could not be completed: NodeIncomplete" in said and "cut:" not in said
    assert verify_poc.main_ledger([str(path)], w3=net.w3) == 0 and net.w3.eth.get_transaction_count(net.account) == 1
    rows = stored()
    rows[2]["metadata"]["anchor_tx"] = "0x" + "ab" * 32                # the same words when it is the row that was changed
    path.write_text(json.dumps(digests_made_again(rows, 2)), encoding="utf-8")
    assert verify_poc.main_ledger([str(path)], w3=net.w3) == 1
    said = capsys.readouterr().out
    assert "When no node holds it, no row of the ledger opens that root" in said and "changed:" not in said


def test_transaction_that_no_node_holds_does_not_hide_the_rows_that_were_changed(net, tmp_path, monkeypatch, capsys):
    from tools import verify_poc
    decisions(1)
    anchored(net)
    rows = stored()
    rows[0]["result"], rows[1]["metadata"]["anchor_tx"] = "GRANTED", "0x" + "77" * 32
    path = tmp_path / "audit_ledger.json"
    path.write_text(json.dumps(rows), encoding="utf-8")
    monkeypatch.setenv("LEDGER_ANCHOR_ADDRESS", net.account)
    assert verify_poc.main_ledger([str(path)], w3=net.w3) == 1
    said = capsys.readouterr().out
    assert said.count("changed: ") == 2 and "changed: row 0 " in said and "changed: row 1 " in said
    assert said.index("changed: row 1 ") < said.index("the check could not be completed: NodeIncomplete")


def test_command_that_stops_after_the_send_or_before_it_leaves_a_ledger_that_can_be_checked(net, monkeypatch):
    from blockchain import ledger_anchor
    decisions(2)

    def stop(*args, **kwargs):
        raise KeyboardInterrupt
    with monkeypatch.context() as m:
        m.setattr(net.w3.eth, "send_raw_transaction", stop)            # the row was written, nothing was sent
        with pytest.raises(KeyboardInterrupt):
            anchored(net)
    result = check(net)
    assert result.passed and "1 ANCHOR_LEDGER rows name a transaction that the chain does not hold" in result.text
    with monkeypatch.context() as m:
        m.setattr(net.w3.eth, "wait_for_transaction_receipt", stop)    # the root is on the chain, its receipt was not read
        with pytest.raises(KeyboardInterrupt):
            anchored(net)
    assert check(net).passed and [r["action"] for r in stored()[2:]] == ["ANCHOR_LEDGER", "ANCHOR_LEDGER"]
    assert anchored(net) is None                                       # no new row: only the missing record is written
    assert [r["action"] for r in stored()[4:]] == ["ONCHAIN_ANCHOR"] and check(net).passed
    assert ledger_anchor.read_anchors(net.w3, net.account, stored())["missing"] == []


def test_command_prints_the_account_and_never_the_key(net, monkeypatch, capsys):
    from blockchain import ledger_anchor
    monkeypatch.setenv("CHAIN_ID", str(net.w3.eth.chain_id))
    monkeypatch.setenv("LEDGER_ANCHOR_KEY", net.w3.to_hex(net.key))
    decisions(1)
    assert ledger_anchor.main([], w3=net.w3) == 0 and ledger_anchor.main([], w3=net.w3) == 0
    monkeypatch.setenv("CHAIN_ID", "11155111")
    assert ledger_anchor.main([], w3=net.w3) == 1                      # another chain than the one that is expected
    monkeypatch.setenv("CHAIN_ID", str(net.w3.eth.chain_id))
    monkeypatch.setenv("LEDGER_ANCHOR_KEY", "0xnot-a-key")
    assert ledger_anchor.main([], w3=net.w3) == 1
    said = capsys.readouterr()
    assert f"LEDGER_ANCHOR_ADDRESS={net.account}" in said.out and "root of the first 1 rows" in said.out and "nothing was sent" in said.out
    assert "CHAIN_ID is 11155111" in said.err and "not a usable key" in said.err
    for secret in (net.key.hex(), "not-a-key"):
        assert secret not in said.out + said.err and secret not in json.dumps(stored())


# ---- the tool over an exported ledger ----------------------------------------------------------------------------------

def test_tool_over_an_exported_ledger(net, tmp_path, monkeypatch, capsys):
    from tools import verify_poc
    decisions(3)
    anchored(net)
    path, out = tmp_path / "audit_ledger.json", tmp_path / "result.json"

    def run(rows):
        path.write_text(json.dumps(rows, indent=1), encoding="utf-8")
        code = verify_poc.main_ledger([str(path), "--json", str(out)], w3=net.w3)
        return code, capsys.readouterr().out, json.loads(out.read_text())
    code, text, data = run(stored())
    assert code == 1 and "LEDGER_ANCHOR_ADDRESS is not set" in text     # the ledger names a root that was not checked
    monkeypatch.setenv("LEDGER_ANCHOR_ADDRESS", net.account)
    code, text, data = run(stored())
    assert code == 0 and text.endswith("RESULT: ALL CHECKS PASSED\n") and data["passed"] is True
    assert data["ledger_chain"]["roots"][0]["covers"] == 3 and "salt" not in json.dumps(data)
    rows = stored()
    rows[1]["result"] = "GRANTED"
    code, text, data = run(rows)
    assert code == 1 and "changed: row 1 (DATA_ACCESS" in text and data["ledger_chain"]["faults"][0]["rows"][0]["sequence"] == 1
    path.unlink()
    assert verify_poc.main(["ledger", str(path)]) == 1                  # never a traceback, never the exit code 0


@pytest.mark.parametrize("case", ["another chain", "an account that sent nothing", "a node behind the last root", "roots of another account"])
def test_rewritten_ledger_is_refused_when_the_node_does_not_show_its_roots(net, tmp_path, monkeypatch, capsys, case):
    from web3 import EthereumTesterProvider, Web3
    from blockchain import ledger_anchor
    from tools import verify_poc
    decisions(2)
    anchored(net)
    decisions(3)
    snapshot = net.w3.provider.ethereum_tester.take_snapshot()
    anchored(net)                                                      # root 1 covers rows 0 to 6
    rows, w3, account = stored(), net.w3, net.account
    assert [r["action"] for r in rows].count(ledger_anchor.CONFIRMED) == 2
    path = tmp_path / "audit_ledger.json"

    def run(content):
        path.write_text(json.dumps(content), encoding="utf-8")
        monkeypatch.setenv("LEDGER_ANCHOR_ADDRESS", account)
        return verify_poc.main_ledger([str(path)], w3=w3), capsys.readouterr().out
    assert run(rows)[0] == 0
    rows[5]["result"] = "GRANTED"                                      # between the two roots, and every digest after it again
    digests_made_again(rows, 5)
    if case == "another chain":
        w3 = Web3(EthereumTesterProvider())
    elif case == "a node behind the last root":
        w3.provider.ethereum_tester.revert_to_snapshot(snapshot)
    else:
        account = w3.eth.accounts[1]
    if case == "roots of another account":
        w3.eth.send_transaction({"from": account, "to": account, "value": 0})
    code, text = run(rows)
    assert code == 1 and f"root not found: row {rows[-1]['sequence']} (ONCHAIN_ANCHOR" in text and f"no such root of {account}" in text
    if case in ("another chain", "an account that sent nothing"):
        rows = [r for r in rows if r["action"] not in (ledger_anchor.SUBMITTED, ledger_anchor.CONFIRMED)]
        code, text = run(digests_made_again(rows))                     # the rows that name the roots are gone as well
        assert code == 1 and f"{account} has sent nothing on chain {w3.eth.chain_id}" in text


@pytest.mark.parametrize("content", ["[]", "{}"])
@pytest.mark.parametrize("anchor_account", [False, True])
def test_file_without_rows_is_refused(net, tmp_path, monkeypatch, capsys, content, anchor_account):
    from tools import verify_poc
    monkeypatch.setenv("LEDGER_ANCHOR_ADDRESS", net.account if anchor_account else "")
    path = tmp_path / "audit_ledger.json"
    path.write_text(content, encoding="utf-8")
    assert verify_poc.main_ledger([str(path)], w3=net.w3) == 1
    assert ("the file holds no row" if content == "[]" else "does not hold a list of rows") in capsys.readouterr().out


def test_key_that_stands_twice_in_a_row_of_the_file_is_refused(net, tmp_path, monkeypatch, capsys):
    from tools import verify_poc
    row = decisions(2)[1]
    anchored(net)
    monkeypatch.setenv("LEDGER_ANCHOR_ADDRESS", net.account)
    path, text = tmp_path / "audit_ledger.json", json.dumps(stored())
    assert text.count('"result": "DENIED"') == 2
    first, second = text.split(row["event_id"])
    path.write_text(first + row["event_id"] + second.replace('"result": "DENIED"', '"result": "GRANTED", "result": "DENIED"'), encoding="utf-8")
    assert check(net, rows=json.loads(path.read_text()), places=True).passed      # json.load alone sees nothing
    assert verify_poc.main_ledger([str(path)], w3=net.w3) == 1
    assert f"a key stands twice in one object of the file (event {row['event_id'][:8]})" in capsys.readouterr().out


def test_rows_that_hold_anything_at_all_fail_and_stop_nothing(net):
    decisions(3)
    anchored(net)
    for name, value in [("sequence", "2"), ("sequence", True), ("sequence", -1), ("sequence", 10 ** 30), ("sequence", None), ("previous_digest", []),
                        ("previous_digest", "0xzz"), ("event_digest", {}), ("event_digest", None), ("metadata", 7), ("timestamp", None)]:
        for place in (1, 3):                                           # a decision, and the row that opens the root
            rows = stored()
            rows[place][name] = value
            assert not check(net, rows=rows).passed, (name, value, place)


# ---- the run of A13 (tools/ledger_attack.py) ---------------------------------------------------------------------------

def test_run_of_the_attack_refuses_every_attack_and_shows_the_limit(net, tmp_path, monkeypatch):
    from tools import ledger_attack
    monkeypatch.setenv("LEDGER_ANCHOR_ADDRESS", "")                     # the run sets it, and the test gives it back
    monkeypatch.chdir(tmp_path)
    before = tmp_path / "before.json"
    before.write_text(json.dumps(old_rows(3)), encoding="utf-8")
    db_file = tmp_path / "ledger.db"
    db_file.unlink()
    assert ledger_attack.run(net.w3, net.key, str(before), str(tmp_path / "out")) is True
    summary = json.loads((tmp_path / "out" / "summary.json").read_text())
    assert [r["covers"] for r in summary["roots"]] == [0, 8]            # the old rows, then two rows of root 0 and six of the requests
    found = {name: " ".join(o["found"]) for name, o in summary["outcomes"].items()}
    assert "changed: row 3 (DATA_ACCESS" in found["attack_changed"] and "row 3 missing before row 4" in found["attack_deleted"]
    assert "inserted: row 3 (DATA_ACCESS, event 00000000)" in found["attack_inserted"]
    assert "stands where row 3 belongs" in found["attack_exchanged"] and "stands where row 5 belongs" in found["attack_exchanged"]
    for name in ("changed", "deleted", "inserted", "exchanged"):
        assert "a change lies in rows 0 to 7" in found[f"attack_{name}_with_new_digests"], name
    assert "root 1 of" in found["attack_cut_at_the_end"]
    assert "the 3 rows from before the chain are not those that row 0" in found["attack_access_hidden"]
    assert found["attack_access_hidden_with_new_digests"].count("is not the root of its rows") == 2
    assert summary["outcomes"]["attack_after_the_last_root"]["observed"] == "accepted" and found["ledger"] == ""
    assert net.key.hex() not in "".join(p.read_text() for p in (tmp_path / "out").iterdir())
    assert ledger_attack.run(net.w3, net.key, str(before), str(tmp_path / "again")) is True      # the same database again


@pytest.fixture()
def attack(net, tmp_path, monkeypatch):
    """The run of the attack on three old rows: attack() gives its result, attack.summary() its file, attack.sent() what
    the anchor account has sent."""
    from tools import ledger_attack
    monkeypatch.setenv("LEDGER_ANCHOR_ADDRESS", "")
    before = tmp_path / "before.json"
    before.write_text(json.dumps(old_rows(3)), encoding="utf-8")
    (tmp_path / "ledger.db").unlink()

    def run():
        return ledger_attack.run(net.w3, net.key, str(before), str(tmp_path / "out"))
    run.file = tmp_path / "out" / "summary.json"
    run.summary = lambda: json.loads(run.file.read_text())
    run.sent = lambda: net.w3.eth.get_transaction_count(net.account)
    return run


@pytest.mark.parametrize("number", [1, 6])                              # the unchanged ledger, and a copy with new digests
def test_check_that_was_not_completed_is_no_outcome_and_is_made_again(attack, monkeypatch, number):
    from tools import verify_poc
    checked, made = verify_poc.check_ledger, []

    def fails_once(*args, **more):
        made.append(1)
        if len(made) == number:
            raise ConnectionError("the node did not answer")
        return checked(*args, **more)
    monkeypatch.setattr(verify_poc, "check_ledger", fails_once)
    with pytest.raises(RuntimeError, match="could not be completed: ConnectionError: the node did not answer"):
        attack()
    assert not attack.file.exists() and attack.sent() == 2
    assert attack() is True and attack.sent() == 2 and len(attack.summary()["roots"]) == 2


def behind(net, monkeypatch, root, lookups=(), counts=()):
    """The node does not know the root with the number `root` yet in the look-ups with these numbers, and counts one
    transaction less in these counts. Returns how many of both were made."""
    from web3.exceptions import TransactionNotFound
    find, number, made = net.w3.eth.get_transaction, net.w3.eth.get_transaction_count, {"lookups": 0, "counts": 0}

    def get_transaction(tx_hash):
        found = find(tx_hash)
        if (found["from"], found["nonce"]) == (net.account, root):
            made["lookups"] += 1
            if made["lookups"] - 1 in lookups:
                raise TransactionNotFound(f"Transaction with hash: {tx_hash!r} not found.")
        return found

    def get_transaction_count(account, *block):
        count = number(account, *block)
        if count == root + 1:
            made["counts"] += 1
        return count - (count == root + 1 and made["counts"] - 1 in counts)
    monkeypatch.setattr(net.w3.eth, "get_transaction", get_transaction)
    monkeypatch.setattr(net.w3.eth, "get_transaction_count", get_transaction_count)
    return made


@pytest.mark.parametrize("root, lookups, counts, readings", [
    (0, {0}, (), 4),                                                   # before the second root is made over the first one
    (1, {0}, (), 4), (1, {0, 1, 2}, {0, 1, 2}, 6), (1, (), {0}, 4),    # before the checks: the transaction, both, the number
    (1, {0, 1, 4}, (), 8)])                                            # two good readings do not count when the third is behind
def test_run_waits_until_the_node_shows_a_root_in_three_readings_one_after_the_other(net, attack, monkeypatch, root, lookups, counts, readings):
    made = behind(net, monkeypatch, root, lookups, counts)
    assert attack() is True and attack.sent() == 2 == len(attack.summary()["roots"])
    assert made["lookups"] == readings + (0 if root else 4)            # the second root reads the first one, and so do the last three


def test_node_that_never_shows_a_root_stops_the_run_and_the_next_start_goes_on(net, attack, monkeypatch):
    from tools import ledger_attack
    monkeypatch.setattr(ledger_attack, "LONGEST", 0, raising=False)
    with monkeypatch.context() as slow:
        behind(net, slow, 1, range(1000), range(1000))
        with pytest.raises(RuntimeError, match="the node does not show the roots of the ledger .it shows 1 of 2 roots"):
            attack()
    assert not attack.file.exists() and attack.sent() == 2
    assert attack() is True and attack.sent() == 2


def test_all_checks_take_the_same_reading_and_ask_no_node(net, attack, monkeypatch):
    from tools import verify_poc
    check_one = verify_poc.main_ledger

    def without_a_node(*args, **more):
        monkeypatch.setattr(net.w3.manager, "request_blocking", lambda *a, **k: (_ for _ in ()).throw(ConnectionError("the node is gone")))
        return check_one(*args, **more)
    monkeypatch.setattr(verify_poc, "main_ledger", without_a_node)
    assert attack() is True
    assert all(len(r["root"]) == 66 for r in attack.summary()["roots"])


def test_clock_that_goes_back_does_not_refuse_the_unchanged_ledger(attack, monkeypatch):
    from datetime import datetime, timedelta
    times = iter(range(1000))
    monkeypatch.setattr(audit_db, "datetime", SimpleNamespace(now=lambda: datetime.now() - timedelta(hours=next(times) > 12)))
    assert attack() is True and attack.summary()["outcomes"]["ledger"]["found"] == []


@pytest.mark.parametrize("stop_at", ["the receipt of the first root", "the send of the second root", "the receipt of the second root",
                                     "a request after the first root", "the request after the second root", "the check of the copies",
                                     "between the two rows of the first request", "between the two rows of the last request"])
def test_run_of_the_attack_that_stopped_goes_on_and_sends_no_root_twice(net, tmp_path, monkeypatch, stop_at):
    from tools import ledger_attack, verify_poc
    monkeypatch.setenv("LEDGER_ANCHOR_ADDRESS", "")
    before = tmp_path / "before.json"
    before.write_text(json.dumps(old_rows(3)), encoding="utf-8")
    (tmp_path / "ledger.db").unlink()

    def stops_at(function, number):
        seen = []

        def called(*args, **more):
            seen.append(1)
            if len(seen) == number:
                raise KeyboardInterrupt
            return function(*args, **more)
        return called
    with monkeypatch.context() as once:
        if stop_at.startswith("the receipt"):
            once.setattr(net.w3.eth, "wait_for_transaction_receipt", stops_at(net.w3.eth.wait_for_transaction_receipt, 1 + ("second" in stop_at)))
        elif stop_at.startswith("the send"):
            once.setattr(net.w3.eth, "send_raw_transaction", stops_at(net.w3.eth.send_raw_transaction, 2))
        elif stop_at.startswith("the check"):
            once.setattr(verify_poc, "main_ledger", stops_at(verify_poc.main_ledger, 5))
        elif stop_at.startswith("between"):
            write, last = db.append_audit, stops_at(lambda: None, 1 if "first" in stop_at else 4)
            once.setattr(db, "append_audit", lambda e, seal: (last() if e["action"] == "DATA_ACCESS" else None, write(e, seal)))
        else:
            once.setattr(ledger_attack, "refused_request", stops_at(ledger_attack.refused_request, 2 if stop_at.startswith("a ") else 4))
        with pytest.raises(KeyboardInterrupt):
            ledger_attack.run(net.w3, net.key, str(before), str(tmp_path / "out"))
    assert ledger_attack.run(net.w3, net.key, str(before), str(tmp_path / "out")) is True
    summary = json.loads((tmp_path / "out" / "summary.json").read_text())
    assert len(summary["roots"]) == net.w3.eth.get_transaction_count(net.account) == 2
    assert sum(o["observed"] == "refused" for o in summary["outcomes"].values()) == 11
    assert sum(r["action"] == "DATA_ACCESS" and "sequence" in r for r in db.all_rows("audit")) == 4      # no request is made again
