"""The command for the scenarios of Chapter 8 (tools/chapter8_run.py) on in-memory chains.

The first part runs on a made-up finished run: one active consent (K23) on contracts whose Groth16 verifier is
MockDecisionVerifier, which proves nothing, and a ledger from before the chain of digests. It covers what is sent, the
refusals before anything is sent (a wrong key, no balance, an anchor account that is not new, missing folders), the hidden
prompt, the interruptions, and the errors of a node, which are never an answer of the contracts or of the application. The
node of the search is tried on the evidence of the final run. The last test runs the whole command with real proofs on the
folder that a rehearsal of the whole final run leaves (tests/test_final_run_whole_run.py); it needs zk/build and node and is
skipped without them."""
import getpass
import json
import os
import shutil
import time
import uuid
import warnings
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest
from requests.exceptions import HTTPError, ReadTimeout
from web3.exceptions import BlockNotFound, ContractLogicError, TransactionNotFound, Web3RPCError

import test_chain_client_nonce_trees_front_run as client
from test_chain_client_nonce_trees_front_run import base                              # noqa: F401 (fixture)
from test_final_run_whole_run import whole                                            # noqa: F401 (fixture)
from tools import chapter8_run, ledger_attack, scan_chain

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
THE_FINAL_RUN = os.path.join(ROOT, "evidence", "final_run_2026-12-26_sepolia")


def _json(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def _no_waiting(monkeypatch, tmp_path):
    """The lock in the folder of the test, no pause between two questions to a node, and no setting of the search."""
    monkeypatch.setattr(chapter8_run, "LOCKS", str(tmp_path), raising=False)
    monkeypatch.setattr(chapter8_run, "PAUSE", 0, raising=False)
    monkeypatch.setattr(ledger_attack, "PAUSE", 0, raising=False)
    monkeypatch.setattr(scan_chain, "PAUSES", (), raising=False)
    monkeypatch.delenv("SCAN_RPC_URL", raising=False)


def _funded(w3, ether="0.1"):
    account = w3.eth.account.create()
    w3.eth.send_transaction({"from": w3.eth.accounts[0], "to": account.address, "value": w3.to_wei(ether, "ether"), "gas": 21000})
    return account


def _without_the_chain_of_digests(path):
    """The exported ledger as the build of the final run wrote it, before the digests were chained."""
    from services import ledger_chain
    rows = _json(path)
    for row in rows:
        row.pop("sequence", None), row.pop("previous_digest", None)
        row["event_digest"] = ledger_chain.old_digest(row)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(rows, f)


# ---- a made-up finished run ----------------------------------------------------------------------------------------------

@pytest.fixture(scope="module")
def made(base, tmp_path_factory):                                                     # noqa: F811
    """The folder of a finished run with the consent K23, whose token is followed by nine others. Made once for the module."""
    with pytest.MonkeyPatch.context() as monkeypatch:
        yield _finished_run(base, tmp_path_factory.mktemp("made") / "final_run", monkeypatch)


def _finished_run(c, out, monkeypatch):
    from database import audit_db, consent_db
    from services import commitment_service, consent_service, identity_service as ids
    from tools import final_run
    w3 = c.w3
    monkeypatch.setenv("CHAIN_ID", str(c.chain_id))
    monkeypatch.setattr(ids, "CHAIN_ID", c.chain_id)
    monkeypatch.setattr(ids, "DEMO_KEYS_IN_TESTS", False)
    monkeypatch.setattr(ids, "CREDENTIALS_PATH", ids.CREDENTIALS_PATH)
    monkeypatch.setenv("HALAH_CREDENTIALS_PATH", ids.CREDENTIALS_PATH)
    monkeypatch.setenv("HALAH_STATUS_LIST_PATH", str(out / "app" / "credential_status.json"))
    monkeypatch.setenv("HALAH_DB_PATH", str(out / "app" / "halah_final.db"))
    monkeypatch.setattr(consent_db, "CONSENTS", {})
    monkeypatch.setattr(audit_db, "AUDIT", [])
    (out / "app").mkdir(parents=True)
    about, scenarios = final_run.load_scenarios()
    run = final_run.Run(str(out), about, scenarios, say=lambda *_: None, rehearsal=True)
    run.parties.load()
    run.w3, run.v4, run.chain_id, run.sepolia = w3, c.v4, c.chain_id, False
    run.token, run.verifier = client.token_client(c, read_only=True), client.verifier_client(c, read_only=True)
    run.issue_credentials()

    spec, now = about["consents"]["K23"], run.trusted()["time"]
    guardians = [run.did(g) for g in spec["guardians"]]
    consent = consent_service.create_consent(run.did(spec["patient"]) if spec["patient"] in run.parties.entries else spec["patient"],
                                             run.did(spec["clinician"]), guardians, spec["scope"], "Treatment",
                                             (now - timedelta(minutes=1)).isoformat(), (now + timedelta(days=30)).isoformat(),
                                             threshold=spec["threshold"], context=spec["context"], patient_address="0x" + "11" * 20)
    commitment_service.commit_consent(consent)
    for guardian in guardians[:2]:
        signature, address = ids.sign_consent_v2(guardian, consent.consent_id, consent.commitment, signer=run.parties.account(guardian))
        consent.signatures.append(guardian)
        consent.signature_data[guardian] = {"scheme": "EIP-712", "version": 2, "signer": address, "signature": signature}
    owner = client.token_client(c)
    owner.mint_consent(client.address(c, 1), client.commitment(c, 1))
    minted = owner.mint_consent(client.address(c, 0), consent.commitment)
    consent.token_id, consent.token_address = f"SBT-{minted['token_id']}", minted["token_address"]
    consent_db.save(consent)
    for n in range(2, 11):
        owner.mint_consent(client.address(c, n), client.commitment(c, n))
    token = run.token
    listed = [{"contract": "ConsentSBTv4", "address": token.address, "owner": token.contract.functions.owner().call(), "deploy_block": None},
              {"contract": "PoseidonT3", "address": token.contract.functions.hasher().call()},
              {"contract": "Groth16Verifier (HalahDecisionVerifier)", "address": c.mock.address},
              {"contract": "ConsentDecisionVerifier", "address": run.verifier.address}]
    final_run.write_json(run.path("chain", "contracts.json"), [dict(entry, chain_id=c.chain_id) for entry in listed])
    for i, result in enumerate(("DENIED", "GRANTED", "DENIED")):
        audit_db.log(run.did(spec["clinician"]), "Doctor", "DATA_ACCESS", consent.patient_did, consent.consent_id, result=result)
    final_run.write_json(run.path("ledger", "audit_ledger.json"), audit_db.get())
    _without_the_chain_of_digests(run.path("ledger", "audit_ledger.json"))
    run.state.update(closed=True, consents={"K23": consent.consent_id}, build={"files": {}}, specs={"K23": {
        "patient": consent.patient_did, "patient_address": consent.patient_address, "clinician": consent.requester_did, "guardians": guardians,
        "threshold": 2, "scope": spec["scope"], "context": spec["context"], "start": consent.start_date, "expiry": consent.expiry_date}})
    run.save()
    refusals = run.parties.account("Refusals")
    w3.eth.send_transaction({"from": w3.eth.accounts[0], "to": refusals.address, "value": 10 ** 17, "gas": 21000})
    return SimpleNamespace(chain=c, folder=out, refusals=refusals, consent=consent, tokens=run.token.consent_count())


@pytest.fixture()
def finished(made, tmp_path, monkeypatch):
    """The command on a copy of the made-up finished run, on a machine with no setting of a chain. What a test does to the
    chain is undone after it."""
    from blockchain import deploy_v4
    from services import identity_service as ids, zk_decision_service as zd
    c, w3, out, refusals, consent = made.chain, made.chain.w3, tmp_path / "final_run", made.refusals, made.consent
    _no_waiting(monkeypatch, tmp_path)
    snapshot = c.tester.take_snapshot()
    shutil.copytree(made.folder, out)
    monkeypatch.setattr(ids, "CHAIN_ID", c.chain_id)
    monkeypatch.setattr(ids, "DEMO_KEYS_IN_TESTS", False)

    # the parts that need the circuit: the prover, and the check of the deployed Groth16 verifier against zk/build
    def prove(statement, consent_tree, revocation_tree, check=True):
        signals = [str(s) for s in statement["publicSignals"]]
        assert signals[5:] == [str(consent_tree.root), str(revocation_tree.root)]
        return {"mode": "groth16", "scheme": "mock", "circuit": "mock", "proof": client.mock_proof(c, signals), "publicSignals": signals,
                "public": dict(statement["public"]), "tag": signals[4], "audit": dict(statement["audit"])}
    monkeypatch.setattr(zd, "prove_decision", prove)
    monkeypatch.setattr(zd, "decision_available", lambda: True)
    monkeypatch.setattr(chapter8_run, "PROVER", str(tmp_path))
    monkeypatch.setattr(deploy_v4, "check_deployment", lambda *a, **k: {"consent_count": made.tokens})
    monkeypatch.setenv("HALAH_DB_PATH", str(tmp_path / "a_database_that_the_command_never_opens.db"))
    anchor, evidence = _funded(w3), tmp_path / "chapter8"
    keys = {"Refusals": w3.to_hex(refusals.key), "anchor": w3.to_hex(anchor.key)}
    r = SimpleNamespace(w3=w3, tester=c.tester, folder=out, out=evidence, refusals=refusals, anchor=anchor, keys=keys, said=[], asked=[],
                        owner=c.key, consent=consent, tmp=tmp_path)

    def ask(prompt):
        name = "Refusals" if "Refusals" in prompt else "anchor"
        r.asked.append(name)
        answer = r.keys[name]
        return answer.pop(0) if isinstance(answer, list) else answer
    r.go = lambda *more, only="S8-03,S8-06": (r.said.clear(), r.asked.clear(), chapter8_run.main(
        ["--final-run", str(out), "--out", str(evidence), "--only", only, *more], w3=w3, ask_key=ask, say=r.said.append))[-1]
    r.sent = lambda: (w3.eth.get_transaction_count(refusals.address), w3.eth.get_transaction_count(anchor.address))
    r.text = lambda: "\n".join(map(str, r.said))
    r.results = lambda: {k: v["result"] for k, v in _json(evidence / "run_state.json")["results"].items()}
    yield r
    c.tester.revert_to_snapshot(snapshot)


def _no_key_in(r, folder):
    for account in (r.refusals, r.anchor):
        key = r.w3.to_hex(account.key)[2:]
        assert key not in r.text().lower()
        for at, _, names in os.walk(folder):
            for name in names:
                with open(os.path.join(at, name), "rb") as f:
                    content = f.read().lower()
                assert key.encode() not in content and bytes(account.key) not in content, name


def test_three_transactions_are_sent_and_a_second_start_sends_nothing(finished):
    r, before, start = finished, chapter8_run.checksums(finished.folder), finished.sent()
    environment = dict(os.environ)
    assert r.go() == 0, r.text()
    assert (r.sent()[0] - start[0], r.sent()[1] - start[1]) == (1, 2) and r.asked == ["Refusals", "anchor"]
    assert r.results() == {"S8-03": "PASS", "S8-06": "PASS"}
    assert "Still to make: S8-01, S8-02, S8-04, S8-05." in r.text()
    (refusal,) = _json(r.out / "chain" / "refusals.json")
    receipt = r.w3.eth.get_transaction_receipt(refusal["tx_hash"])
    assert receipt["status"] == refusal["status"] == 0 and refusal["reason"] == refusal["reason_at_block"] == "consent root is not recent"
    recorded = os.path.join(THE_FINAL_RUN, "summary", "summary.json")
    summary, of_the_final_run = _json(r.out / "summary" / "summary.json"), _json(recorded)
    assert set(summary) == set(of_the_final_run) and set(summary["rows"][0]) == set(of_the_final_run["rows"][0])      # its form
    ledger = _json(r.out / "ledger" / "summary.json")
    assert [r.w3.eth.get_transaction(x["tx_hash"])["from"] for x in ledger["roots"]] == [r.anchor.address] * 2
    assert "audit" not in _json(r.out / "run_state.json")["kept"]["S8-03"]["proof"]          # the nonce of the tag is for the ledger only
    # nothing of the final run, of the environment or of the application was changed, and no key was written or shown
    assert chapter8_run.checksums(r.folder) == before and dict(os.environ) == environment
    assert not (r.tmp / "a_database_that_the_command_never_opens.db").exists()
    _no_key_in(r, r.out)
    readme = (r.out / "README.md").read_text()
    assert refusal["tx_hash"] in readme and all(x["tx_hash"] in readme for x in ledger["roots"])
    files, sent = chapter8_run.checksums(r.out), r.sent()
    assert r.go() == 0 and r.asked == [] and r.sent() == sent and chapter8_run.checksums(r.out) == files
    assert "Nothing was sent" in r.text()


def test_the_command_runs_in_the_time_zone_of_the_final_run_only(finished):
    """The records of the final run hold local times without a zone. In another zone S8-01 and S8-02 would fail for good."""
    r, start = finished, finished.sent()
    (r.folder / "verification").mkdir(exist_ok=True)
    (r.folder / "verification" / "verify_poc.json").write_text(json.dumps({"time_zone": "UTC, UTC+0000"}))
    try:
        with pytest.MonkeyPatch.context() as zone:
            for name in ("Asia/Riyadh", "Australia/Sydney"):
                zone.setenv("TZ", name)
                time.tzset()
                assert r.go() == 1 and r.asked == [] and r.sent() == start and not (r.out / "run_state.json").exists()
                assert "the final run was made in UTC+0000" in r.said[-1] and "Type TZ=UTC" in r.said[-1]
            zone.setenv("TZ", "UTC")
            time.tzset()
            assert r.go("--check") == 0 and "UTC+0000, as in the final run" in r.text() and r.sent() == start
    finally:
        time.tzset()


def test_a_wrong_key_is_refused_and_nothing_is_sent(finished):
    r, start = finished, finished.sent()
    r.keys["Refusals"] = ["not a key", r.keys["anchor"], ""]
    assert r.go() == 1 and r.asked == ["Refusals"] * 3
    assert "This is not the key of an account. Try again (2 left)." in r.said
    assert f"The Refusals account of the final run is {r.refusals.address}" in r.text() and "Nothing was sent" in r.said[-1]
    assert r.sent() == start and not (r.out / "run_state.json").exists()
    # the anchor account is not an account of the final run, and it is a new one
    used = _funded(r.w3)
    spent = used.sign_transaction({"to": used.address, "value": 0, "nonce": 0, "gas": 21000, "gasPrice": 10 ** 10, "chainId": r.w3.eth.chain_id})
    r.w3.eth.send_raw_transaction(spent.raw_transaction)
    r.keys.update(Refusals=r.w3.to_hex(r.refusals.key), anchor=[r.w3.to_hex(r.owner), r.w3.to_hex(r.refusals.key), r.w3.to_hex(used.key)])
    assert r.go() == 1 and r.asked == ["Refusals"] + ["anchor"] * 3
    assert r.text().count("an account of the final run") == 2 and "has sent 1 other transaction(s)" in r.text()
    assert r.sent() == start and not (r.out / "run_state.json").exists()
    # the second answer is the right one, and a key without 0x is one
    r.keys["anchor"] = ["wrong", r.w3.to_hex(r.anchor.key)[2:] + "\n"]
    assert r.go() == 0 and r.sent() == (start[0] + 1, start[1] + 2), r.text()


def test_an_account_without_test_ether_is_named_and_nothing_is_sent(finished):
    r, empty = finished, finished.w3.eth.account.create()
    r.keys["anchor"], start = r.w3.to_hex(empty.key), r.sent()
    assert r.go() == 1 and f"The anchor account {empty.address} holds 0.000000 ETH" in r.said[-1] and "Nothing was sent" in r.said[-1]
    r.w3.eth.send_transaction({"from": r.w3.eth.accounts[0], "to": empty.address, "value": 10 ** 9, "gas": 21000})
    assert r.go() == 1 and "Send test ether to this address" in r.said[-1]
    # the address of the Refusals account is known, so its balance is read before a key is asked for
    price = 10 ** 10
    everything = r.w3.eth.get_balance(r.refusals.address) - 21000 * price
    r.w3.eth.send_raw_transaction(r.refusals.sign_transaction({
        "to": r.w3.eth.accounts[0], "value": everything, "nonce": start[0], "gas": 21000, "gasPrice": price,
        "chainId": r.w3.eth.chain_id}).raw_transaction)
    assert r.go() == 1 and r.asked == [] and f"The Refusals account {r.refusals.address} holds 0.000000 ETH" in r.said[-1]
    assert r.sent() == (start[0] + 1, start[1]) and not (r.out / "run_state.json").exists()


@pytest.mark.parametrize("lost", [KeyboardInterrupt, ConnectionError])
def test_an_interruption_never_sends_a_transaction_twice(finished, monkeypatch, lost):
    """The receipt of each of the three transactions is lost once, by a stop at the keyboard or by an error of the node."""
    r, start, wait, stops = finished, finished.sent(), finished.w3.eth.wait_for_transaction_receipt, []

    def once(tx_hash, *args, **more):
        name = str(r.w3.to_hex(tx_hash) if isinstance(tx_hash, bytes) else tx_hash)
        if name not in stops:
            stops.append(name)
            raise lost("the receipt did not come")
        return wait(tx_hash, *args, **more)
    monkeypatch.setattr(r.w3.eth, "wait_for_transaction_receipt", once)
    starts = 0
    while r.go() and starts < 6:
        starts += 1
        assert chapter8_run.AGAIN.lower() in r.text().lower()
    assert r.results() == {"S8-03": "PASS", "S8-06": "PASS"}, r.text()
    assert len(stops) == 3 and r.sent() == (start[0] + 1, start[1] + 2)
    assert _json(r.out / "run_state.json")["kept"]["S8-03"]["proof"]["publicSignals"][4] == \
        _json(r.out / "chain" / "refusals.json")[0]["public_signals"]["tag"]                     # the proof that was sent
    assert len(_json(r.out / "chain" / "refusals.json")) == 1 and len(_json(r.out / "ledger" / "summary.json")["roots"]) == 2
    _no_key_in(r, r.out)


def test_a_transaction_that_never_reached_the_node_is_replaced_by_one_with_the_same_nonce(finished, monkeypatch):
    """The send of S8-03 fails, and the next start comes when the time of its proof is too old: a new proof is sent with the
    same nonce. When the first transaction was mined after all, it is taken back. It was refused for its time, which says
    nothing about the root, so the scenario is made again with a new proof and both transactions stay in the evidence."""
    r, start, send, held = finished, finished.sent(), finished.w3.eth.send_raw_transaction, []

    def fails(raw):
        held.append(raw)
        raise ConnectionError("the node did not answer")
    monkeypatch.setattr(r.w3.eth, "send_raw_transaction", fails)
    assert r.go(only="S8-03") == 1 and r.results() == {"S8-03": "ERROR"} and r.sent() == start
    r.tester.time_travel(r.w3.eth.get_block("latest")["timestamp"] + 600)
    r.tester.mine_block()
    assert r.go(only="S8-03") == 1 and len(held) == 2 and held[0] != held[1] and r.sent() == start
    kept = _json(r.out / "run_state.json")["refusals"]
    assert len(kept) == 1 and kept[0]["nonce"] == start[0] and kept[0]["replaced"]["tx_hash"] == kept[0]["dropped_tx_hash"]
    monkeypatch.setattr(r.w3.eth, "send_raw_transaction", send)
    snapshot, files = r.tester.take_snapshot(), r.tmp / "kept"
    shutil.copytree(r.out, files)
    assert r.go(only="S8-03") == 0 and r.sent()[0] == start[0] + 1, r.text()
    (entry,) = _json(r.out / "chain" / "refusals.json")
    assert entry["reason_at_block"] == "consent root is not recent" and "replaced" not in entry
    # the other course: the first transaction reached a block (here too late for its time, which the scenario then says)
    r.tester.revert_to_snapshot(snapshot)
    shutil.rmtree(r.out)
    shutil.copytree(files, r.out)
    send(held[0])
    assert r.go(only="S8-03") == 1 and r.sent()[0] == start[0] + 1
    (entry,) = _json(r.out / "chain" / "refusals.json")
    assert entry["tx_hash"] == entry["dropped_tx_hash"] and entry["reason_at_block"] == "time is too old" and r.results() == {"S8-03": "ERROR"}
    assert r.go(only="S8-03") == 0 and r.sent()[0] == start[0] + 2 and r.results() == {"S8-03": "PASS"}, r.text()
    late, last = _json(r.out / "chain" / "refusals.json")
    assert late["tx_hash"] == entry["tx_hash"] and late["transaction"].endswith("mined after the time of the proof")
    assert last["reason_at_block"] == "consent root is not recent"
    assert all(e["tx_hash"] in (r.out / "README.md").read_text() for e in (late, last))


def test_another_anchor_account_never_continues_a_ledger(finished, monkeypatch):
    r, other = finished, _funded(finished.w3)
    with monkeypatch.context() as stopped:
        stopped.setattr(r.w3.eth, "wait_for_transaction_receipt", lambda *a, **k: (_ for _ in ()).throw(KeyboardInterrupt()))
        assert r.go(only="S8-06") == 1 and r.sent()[1] == 1
    r.keys["anchor"] = [r.w3.to_hex(other.key)] * 3
    assert r.go(only="S8-06") == 1 and f"was signed by {r.anchor.address}: use that account again" in r.text()
    assert r.w3.eth.get_transaction_count(other.address) == 0 and r.sent()[1] == 1


def test_what_exists_only_on_the_machine_of_the_final_run_is_named_when_it_is_missing(finished):
    r, start = finished, finished.sent()
    (r.folder / "private").rename(r.tmp / "private")
    assert r.go(only="S8-04") == 1 and "private/wallets.json is not in the folder of the final run, and S8-04 need it" in r.said[-1]
    assert "--only S8-05,S8-06" in r.said[-1]
    (r.folder / "app").rename(r.tmp / "app")
    assert r.go() == 1 and "app/halah_final.db" in r.said[-1] and r.asked == [] and r.sent() == start
    assert r.go(only="S8-06") == 0 and r.sent() == (start[0], start[1] + 2)          # it needs neither folder
    assert r.go(only="S8-09") == 1 and "No scenario is called S8-09" in r.said[-1]


def test_no_consent_with_an_old_root_is_said_before_a_key_is_asked_for(finished):
    r, start = finished, finished.sent()
    r.tester.time_travel(int(datetime.fromisoformat(r.consent.expiry_date).timestamp()) - 60)
    r.tester.mine_block()
    assert r.go() == 1 and r.asked == [] and r.sent() == start
    assert "S8-03 needs a consent of the final run that is active" in r.said[-1] and "--only S8-06" in r.said[-1]


def test_only_a_finished_run_of_this_chain_is_taken_and_its_folder_is_never_written(finished, monkeypatch):
    r = finished
    state = _json(r.folder / "run_state.json")
    argv = ["--final-run", str(r.folder), "--only", "S8-06"]
    said = []
    inside = chapter8_run.main(argv + ["--out", str(r.folder / "chapter8")], w3=r.w3, ask_key=lambda p: 1 / 0, say=said.append)
    assert inside == 1 and "not written into the folder of the final run" in said[-1] and not (r.folder / "chapter8").exists()
    # a file of the final run that changes while the command runs is said, and the exit code is 1
    make = chapter8_run.Chapter8.make
    monkeypatch.setattr(chapter8_run.Chapter8, "make", lambda self, asked: (make(self, asked), (r.folder / "links.md").write_text("x")))
    assert r.go(only="S8-06") == 1 and "changed while the command ran: links.md. " in r.text() and "A FILE CHANGED" in (r.out / "README.md").read_text()
    for change in ({"closed": False}, {"trial": True}):
        (r.folder / "run_state.json").write_text(json.dumps(dict(state, **change)))
        assert r.go() == 1 and "No finished final run was found" in r.said[-1]
    with pytest.raises(chapter8_run.Stop):
        (r.folder / "run_state.json").write_text(json.dumps(state))
        chapter8_run.final_run_of("sepolia", str(r.folder))                            # a rehearsal is not the final run


def test_the_two_folders_are_found_without_being_named(monkeypatch, tmp_path):
    monkeypatch.setattr(chapter8_run, "REPO", str(tmp_path))
    with pytest.raises(chapter8_run.Stop, match="No finished final run"):
        chapter8_run.final_run_of("sepolia")
    for name, state in (("final_run_2026-12-20_sepolia", {"closed": True}), ("final_run_2026-12-26_sepolia", {"closed": True, "trial": False}),
                        ("final_run_2026-12-27_sepolia", {"closed": False}), ("final_run_2026-12-28_sepolia", {"closed": True, "rehearsal": True}),
                        ("final_run_2026-12-28_chain31337", {"closed": True})):
        (tmp_path / "evidence" / name).mkdir(parents=True)
        (tmp_path / "evidence" / name / "run_state.json").write_text(json.dumps(state))
    assert os.path.basename(chapter8_run.final_run_of("sepolia")[0]) == "final_run_2026-12-26_sepolia"
    new = f"chapter8_run_{datetime.now():%Y-%m-%d}_sepolia"
    assert os.path.basename(chapter8_run.evidence_folder("sepolia")) == new
    begun = tmp_path / "evidence" / "chapter8_run_2026-12-29_sepolia"               # begun on another day: it is continued
    begun.mkdir()
    (begun / "run_state.json").write_text("{}")
    assert chapter8_run.evidence_folder("sepolia") == str(begun)


def test_keys_are_typed_at_a_hidden_prompt_only(monkeypatch):
    monkeypatch.setattr(chapter8_run.sys, "stdin", SimpleNamespace(isatty=lambda: False))
    with pytest.raises(chapter8_run.Stop, match="start the command in a terminal"):
        chapter8_run.hidden("key: ")
    monkeypatch.setattr(chapter8_run.sys, "stdin", SimpleNamespace(isatty=lambda: True))

    def shown(prompt):
        warnings.warn("Can not control echo on the terminal.", getpass.GetPassWarning)
        raise AssertionError("a key was asked for where it is shown")
    monkeypatch.setattr(chapter8_run.getpass, "getpass", shown)
    with pytest.raises(chapter8_run.Stop, match="cannot hide what is typed"):
        chapter8_run.hidden("key: ")
    monkeypatch.setattr(chapter8_run.getpass, "getpass", lambda prompt: "typed")
    assert chapter8_run.hidden("key: ") == "typed"


def test_a_key_in_the_environment_is_never_used(finished, monkeypatch):
    r = finished
    for name in chapter8_run.KEYS_NOT_USED:
        monkeypatch.setenv(name, "a value that is not a key")
    seen = []
    make = chapter8_run.Chapter8.make
    monkeypatch.setattr(chapter8_run.Chapter8, "make",
                        lambda self, asked: (seen.extend(os.environ.get(n) for n in chapter8_run.KEYS_NOT_USED), make(self, asked)))
    assert r.go() == 0 and seen == [None] * 3 and r.asked == ["Refusals", "anchor"], r.text()
    assert all(os.environ[name] == "a value that is not a key" for name in chapter8_run.KEYS_NOT_USED)


# ---- an error of the node is no answer --------------------------------------------------------------------------------------

def _fail(monkeypatch, on, name, error, when):
    """`on.name` raises `error` for the calls that `when(number of the call so far, arguments)` picks. The rest is as it was."""
    real, calls = getattr(on, name), []

    def asked(*args, **more):
        picked = when(len(calls), args, more)
        if picked is not None:                                                        # None: not a call that is meant
            calls.append(picked)
        if picked:
            raise error
        return real(*args, **more)
    monkeypatch.setattr(on, name, asked)
    return calls


def _verifications(which):
    """The calls of verifyDecision, by their number and the block they are asked at (None for the latest one)."""
    selector = scan_chain._selector("verifyDecision(uint256[2],uint256[2][2],uint256[2],uint256[7])")[:4]

    def when(number, args, more):
        block, data = args[1] if len(args) > 1 else more.get("block_identifier"), args[0].get("data") or args[0].get("input") or b""
        mine = (bytes.fromhex(data[2:]) if isinstance(data, str) else bytes(data)).startswith(selector)
        return which(number, block if isinstance(block, int) else None) if mine else None
    return when


NODE_IS_BEHIND = ContractLogicError("execution reverted: time is in the future")
AT_A_BLOCK = _verifications(lambda number, block: None if block is None else True)


@pytest.mark.parametrize("call", [0, 1], ids=["the control", "the call before the transaction"])
@pytest.mark.parametrize("error", [ReadTimeout("read timed out"), HTTPError("429 Client Error: Too Many Requests"), NODE_IS_BEHIND],
                         ids=["timeout", "too many requests", "a node one block behind"])
def test_a_call_without_an_answer_of_the_contract_sends_nothing_and_is_made_again(finished, monkeypatch, error, call):
    r, start = finished, finished.sent()
    _fail(monkeypatch, r.w3.eth, "call", error, _verifications(lambda number, block: number == call))
    assert r.go(only="S8-03") == 1 and r.results() == {"S8-03": "ERROR"} and r.sent() == start, r.text()
    if call == 0:                                                       # a control that was not accepted is never kept as one that was
        assert "S8-03" not in _json(r.out / "run_state.json")["kept"]
    if error is not NODE_IS_BEHIND:
        calls = r.out / "chain" / "calls.json"
        assert not calls.exists() or not any(c["refused"] for c in _json(calls))
    assert r.go(only="S8-03") == 0 and r.results() == {"S8-03": "PASS"} and r.sent()[0] == start[0] + 1, r.text()
    observed = _json(r.out / "run_state.json")["observed"]["S8-03"]
    assert observed["checks"]["the same request with the current root is accepted by a call"] is True


def test_the_evidence_of_a_scenario_that_failed_names_no_folder_of_the_machine(finished, monkeypatch):
    r = finished
    _fail(monkeypatch, r.w3.eth, "call", ReadTimeout("read timed out"), _verifications(lambda number, block: number == 0))
    assert r.go(only="S8-03") == 1 and r.results() == {"S8-03": "ERROR"}, r.text()
    for name in ("errors.log", "preflight.txt"):
        text = (r.out / name).read_text(encoding="utf-8")
        assert chapter8_run.REPO not in text and 'File "/' not in text, name
    assert 'File "tools/chapter8_run.py"' in (r.out / "errors.log").read_text(encoding="utf-8")


def test_a_file_of_an_installed_package_is_named_by_its_place_among_the_packages(tmp_path):
    log = tmp_path / "errors.log"
    log.write_text('  File "/home/a/.local/lib/python3.11/site-packages/web3/eth.py", line 5, in call\n'
                   f'  File "{chapter8_run.REPO}/tools/chapter8_run.py", line 7, in call\n'
                   '  File "/usr/lib/python3.11/json/decoder.py", line 9, in decode\n', encoding="utf-8")
    chapter8_run.leave_out_machine_in(str(log))
    assert log.read_text(encoding="utf-8") == ('  File "site-packages/web3/eth.py", line 5, in call\n'
                                               '  File "tools/chapter8_run.py", line 7, in call\n'
                                               '  File "python3.11/json/decoder.py", line 9, in decode\n')
    chapter8_run.leave_out_machine_in(str(tmp_path / "none.log"))
    assert not (tmp_path / "none.log").exists()


def test_the_check_names_the_packages_of_the_prover_when_they_are_not_installed(finished, monkeypatch, tmp_path):
    r, start = finished, finished.sent()
    monkeypatch.setattr(chapter8_run, "PROVER", str(tmp_path / "none"))
    assert r.go("--check", only="S8-03") != 0 and "zk/node_modules/snarkjs" in r.text() and r.sent() == start, r.text()


def test_a_control_that_the_contract_refuses_is_a_wrong_answer_and_nothing_is_sent(finished, monkeypatch):
    r, start = finished, finished.sent()
    _fail(monkeypatch, r.w3.eth, "call", ContractLogicError("execution reverted: proof is not valid"),
          _verifications(lambda number, block: number == 0))
    assert r.go(only="S8-03") == 1 and r.results() == {"S8-03": "FAIL"} and r.sent() == start
    assert "proof is not valid" in _json(r.out / "run_state.json")["results"]["S8-03"]["differences"][0]


def test_the_reason_of_the_mined_transaction_is_asked_for_until_the_contract_answers(finished, monkeypatch):
    """The receipt comes from one node of a pool and the next question goes to one that does not hold the block yet."""
    r, start = finished, finished.sent()
    _fail(monkeypatch, r.w3.eth, "call", Web3RPCError("{'code': -32000, 'message': 'header not found'}"),
          _verifications(lambda number, block: None if block is None else number < 3))
    assert r.go(only="S8-03") == 0 and r.results() == {"S8-03": "PASS"} and r.sent()[0] == start[0] + 1, r.text()
    (entry,) = _json(r.out / "chain" / "refusals.json")
    assert entry["reason_at_block"] == "consent root is not recent"


@pytest.fixture()
def without_a_reason(finished, monkeypatch):
    """S8-03 when the node takes and mines its transaction, but never answers the call at the block that holds it."""
    r, start = finished, finished.sent()
    monkeypatch.setattr(chapter8_run, "WAIT", 0, raising=False)
    with monkeypatch.context() as silent:
        _fail(silent, r.w3.eth, "call", HTTPError("403 Client Error: Forbidden"), AT_A_BLOCK)
        assert r.go(only="S8-03") == 1 and r.results() == {"S8-03": "ERROR"}, r.text()
    assert "the next start only reads the reason" in _json(r.out / "run_state.json")["results"]["S8-03"]["message"]
    (entry,) = _json(r.out / "chain" / "refusals.json")
    assert entry["status"] == 0 and r.sent()[0] == start[0] + 1
    assert entry["reason_at_block"] is None                             # and not the text of the node in the place of a reason
    r.entry, r.start = entry, start
    return r


def _state_is_gone(r, monkeypatch, **changed):
    """More blocks than a public node keeps the state of, and `changed` in the record of the transaction."""
    r.tester.mine_blocks(130)
    state = _json(r.out / "run_state.json")
    state["refusals"][0].update(changed)
    (r.out / "run_state.json").write_text(json.dumps(state))
    _fail(monkeypatch, r.w3.eth, "call", Web3RPCError("missing trie node"), AT_A_BLOCK)


def test_a_later_start_only_reads_the_reason(without_a_reason):
    r = without_a_reason
    assert r.go(only="S8-03") == 0 and r.results() == {"S8-03": "PASS"} and r.sent()[0] == r.start[0] + 1, r.text()
    (entry,) = _json(r.out / "chain" / "refusals.json")
    assert entry["tx_hash"] == r.entry["tx_hash"] and entry["reason_at_block"] == "consent root is not recent"


def test_when_the_state_of_the_block_is_gone_the_reason_follows_from_the_receipt(without_a_reason, monkeypatch):
    r = without_a_reason
    _state_is_gone(r, monkeypatch)
    assert r.go(only="S8-03") == 0 and r.results() == {"S8-03": "PASS"} and r.sent()[0] == r.start[0] + 1, r.text()
    (entry,) = _json(r.out / "chain" / "refusals.json")
    assert entry["reason_at_block"] == "not readable any more" and 0 <= entry["age_of_the_proof_at_the_block_s"] <= 264
    observed = _json(r.out / "run_state.json")["observed"]["S8-03"]                    # the evidence says how the reason was found
    assert observed["reason_at_block"] == "not readable any more"
    assert observed["checks"]["the mined transaction reverts, and its receipt leaves the reason of the call as the only one"] is True
    assert "the mined transaction reverts for the reason of the call" not in observed["checks"]


def test_without_enough_left_to_judge_the_receipt_no_answer_is_given(without_a_reason, monkeypatch):
    r = without_a_reason
    _state_is_gone(r, monkeypatch, gas_used=r.entry["gas_limit"])                     # it could have run out of gas
    for _ in range(2):
        assert r.go(only="S8-03") == 1 and r.results() == {"S8-03": "ERROR"} and r.sent()[0] == r.start[0] + 1
    assert "does not follow from its receipt" in _json(r.out / "run_state.json")["results"]["S8-03"]["message"]


def test_a_transaction_that_waited_too_long_is_followed_by_one_with_a_new_proof(without_a_reason, monkeypatch):
    r = without_a_reason
    old = dict(r.entry["public_signals"], t=str(int(r.entry["public_signals"]["t"]) - 400))
    with monkeypatch.context() as gone:
        _state_is_gone(r, gone, public_signals=old)
        assert r.go(only="S8-03") == 1 and r.results() == {"S8-03": "ERROR"} and r.sent()[0] == r.start[0] + 1
    (late,) = _json(r.out / "chain" / "refusals.json")
    assert late["reason_at_block"] == "time is too old" and late["transaction"].endswith("mined after the time of the proof")
    assert r.go(only="S8-03") == 0 and r.results() == {"S8-03": "PASS"} and r.sent()[0] == r.start[0] + 2, r.text()


@pytest.mark.parametrize("found, result", [("[XX] the check could not be completed: read timed out", "ERROR"),
                                           ("[XX] changed: row 0 (ANCHOR_LEDGER) does not match its digest", "FAIL")],
                         ids=["a check that broke off", "another row is named"])
def test_a_refused_copy_counts_only_with_a_finding_about_its_change(finished, monkeypatch, found, result):
    """A check of the ledger that breaks off ends with the exit code of a refusal, and is none."""
    r, run, start, first = finished, ledger_attack.run, finished.sent(), []

    def attack(w3, key, before, out):
        done = run(w3, key, before, out)
        if not first:
            first.append(1)
            summary = _json(os.path.join(out, "summary.json"))
            summary["outcomes"]["attack_changed"]["found"] = [found]
            with open(os.path.join(out, "summary.json"), "w", encoding="utf-8") as f:
                json.dump(summary, f)
        return done
    monkeypatch.setattr(ledger_attack, "run", attack)
    assert r.go(only="S8-06") == 1 and r.results() == {"S8-06": result} and r.sent()[1] == start[1] + 2, r.text()
    if result == "ERROR":
        assert r.go(only="S8-06") == 0 and r.results() == {"S8-06": "PASS"} and r.sent()[1] == start[1] + 2
    else:
        assert _json(r.out / "run_state.json")["observed"]["S8-06"]["checks"][
            "a finding names the changed row or the root for every refused copy"] is False


# ---- two starts, and what the person at the keyboard is told ----------------------------------------------------------------

def test_a_second_start_beside_the_first_one_is_refused(finished):
    """The first start stands at its prompt. A second one in another window would send its transactions again."""
    r, start, beside = finished, finished.sent(), []

    def ask(prompt):
        if not beside:
            second = []
            code = chapter8_run.main(["--final-run", str(r.folder), "--out", str(r.out), "--only", "S8-03,S8-06"], w3=r.w3,
                                     ask_key=lambda p: r.keys["Refusals" if "Refusals" in p else "anchor"], say=second.append)
            beside.append((code, second))
        return r.keys["Refusals" if "Refusals" in prompt else "anchor"]
    code = chapter8_run.main(["--final-run", str(r.folder), "--out", str(r.out), "--only", "S8-03,S8-06"], w3=r.w3, ask_key=ask,
                             say=r.said.append)
    assert beside == [(1, ["STOPPED: The command is still running in another window. Wait for it."])]
    assert code == 0 and r.sent() == (start[0] + 1, start[1] + 2), r.text()
    assert r.go() == 0 and "Nothing was sent" in r.text()                             # the lock went with the first start
    assert not any("lock" in name for name in chapter8_run.checksums(r.out))


def test_check_asks_for_no_key_and_writes_nothing(finished):
    r, start = finished, finished.sent()
    assert r.go("--check") == 0 and r.asked == [] and r.sent() == start and not r.out.exists(), r.text()
    assert "Do not paste anything yet." in r.said[0] and "Nothing was sent, and nothing was written." in r.said[-1]
    for line in ("Chain  ", "Final run  ", "Contracts  ", "Consent of S8-03  ", "Refusals account  "):
        assert any(said.startswith(line) for said in r.said), line
    assert r.go("--check", only="S8-05") == 1 and "S8-05 has no node that holds the old blocks." in r.said[-1] and not r.out.exists()


def test_without_a_node_for_the_search_the_others_are_made_and_the_evidence_can_be_saved(finished, monkeypatch):
    """Nodes that keep the latest blocks only, one of them named with its key. S8-05 waits, and nothing else does."""
    r, start, secret = finished, finished.sent(), "0123456789abcdefSECRET"
    token = _json(r.folder / "chain" / "contracts.json")[0]["address"]
    (mint, *_) = r.w3.eth.get_logs({"address": token, "fromBlock": 0, "toBlock": "latest"})
    chain = r.folder / "chain"
    (chain / "events.json").write_text(json.dumps([{"tx_hash": r.w3.to_hex(mint["transactionHash"]), "block_number": mint["blockNumber"]}]))
    (chain / "receipts.json").write_text(json.dumps([{"tx_hash": r.w3.to_hex(mint["transactionHash"])}]))
    url = f"https://node.example/{secret}"
    monkeypatch.setenv("SCAN_RPC_URL", url)
    pruned = SimpleNamespace(eth=SimpleNamespace(chain_id=r.w3.eth.chain_id, get_logs=lambda *a: (_ for _ in ()).throw(
        HTTPError(f"403 pruned history unavailable for url: {url}"))), provider=SimpleNamespace(endpoint_uri=url))
    monkeypatch.setattr(scan_chain, "client_of", lambda named: pruned, raising=False)
    assert r.go(only="S8-03,S8-05,S8-06") == 1 and r.sent() == (start[0] + 1, start[1] + 2)
    assert r.results() == {"S8-03": "PASS", "S8-05": "NOT RUN", "S8-06": "PASS"}, r.text()
    asked = next(i for i, line in enumerate(r.said) if line.startswith("Node of the search"))
    paid = next(i for i, line in enumerate(r.said) if line.startswith("Anchor account"))
    assert asked < paid and "https://node.example cannot be used" in r.said[asked]              # known before a key is asked for
    assert "S8-05 waits for a node that holds the old blocks." in r.text() and "Not finished: S8-05." in r.text()
    assert any("git add" in line for line in r.said) and "    git push" in r.said
    # the next start asks for no key and sends nothing, and no part of the key of the node is written or shown
    assert r.go(only="S8-03,S8-05,S8-06") == 1 and r.asked == [] and r.sent() == (start[0] + 1, start[1] + 2)
    assert secret not in r.text()
    assert not any(secret.encode() in (r.out / name).read_bytes() for name in chapter8_run.checksums(r.out))


def test_the_last_lines_say_what_to_do(finished):
    r = finished
    folder, state = chapter8_run.final_run_of(f"chain{r.w3.eth.chain_id}", str(r.folder))
    run = chapter8_run.Chapter8(str(r.out), folder, state, str(r.tmp), r.w3, lambda *_: None)

    def lines(results, asked=chapter8_run.SCENARIOS):
        run.state["results"], said = {k: {"result": v} for k, v in results.items()}, []
        chapter8_run.what_next(run, list(asked), {c: sum(v == c for v in results.values()) for c in ("PASS", "FAIL")}, said.append)
        return "\n".join(said)
    passed = dict.fromkeys(chapter8_run.SCENARIOS, "PASS")
    for results, asked in ((passed, chapter8_run.SCENARIOS), (dict(passed, **{"S8-05": "ERROR"}), chapter8_run.SCENARIOS),
                           ({"S8-06": "PASS"}, ("S8-06",)), (dict(passed, **{"S8-03": "FAIL"}), chapter8_run.SCENARIOS)):
        text = lines(results, asked)
        assert "git add" in text and "git push" in text and "Never use the anchor account again" in text, text
    assert "git" not in lines({"S8-01": "ERROR"}, ("S8-01",)) and "anchor account" not in lines({"S8-01": "PASS"}, ("S8-01",))
    stopped = lines({"S8-01": "ERROR"}, ("S8-01",))
    assert "preflight.txt and run_state.json" in stopped and "name the step that stopped" in stopped


# ---- the requests on copies: S8-01 and S8-02 ---------------------------------------------------------------------------------

@pytest.fixture()
def with_the_records(finished, monkeypatch):
    """The made-up finished run with K35, and with KTR and KTR2 as the take-over leaves them: the token of KTR is revoked and
    its record has lost the link to it."""
    import contextlib
    import io
    from blockchain.contract_v4 import ConsentContractV4
    from database import audit_db, consent_db
    from services import commitment_service, consent_service, identity_service as ids
    r = finished
    r.tester.time_travel(r.w3.eth.get_block("latest")["timestamp"] + 2 * 86400)       # the patient of KTR is eighteen now
    r.tester.mine_block()
    folder, state = chapter8_run.final_run_of(f"chain{r.w3.eth.chain_id}", str(r.folder))
    run = chapter8_run.Chapter8(str(r.out), folder, state, str(r.tmp), r.w3, lambda *_: None)
    real = _json(THE_FINAL_RUN + "/run_state.json")["specs"]
    now, k35, ktr = run.trusted()["time"], run.about["consents"]["K35"], real["KTR"]
    monkeypatch.setenv("HALAH_DB_PATH", str(r.folder / "app" / "halah_final.db"))
    monkeypatch.setattr(consent_db, "CONSENTS", {})
    monkeypatch.setattr(audit_db, "AUDIT", [])
    owner, mints = ConsentContractV4(w3=r.w3, address=run.at["ConsentSBTv4"], private_key=r.owner), []
    parents, clinician = [run.did("did:parent:A"), run.did("did:parent:B")], run.did("did:hospital:001")
    with contextlib.redirect_stdout(io.StringIO()):
        for key, patient, doctor, guardians, signing, n in (
                ("K35", real["K35"]["patient"], run.did(k35["clinician"]), [run.did(g) for g in k35["guardians"]], 3, 3),
                ("KTR", ktr["patient"], clinician, parents, 2, 2), ("KTR2", ktr["patient"], clinician, [ktr["patient"]], 1, 1)):
            wallet, at = run.parties.account(patient), "0x" + f"{60 + len(mints):02x}" * 20
            c = consent_service.create_consent(patient, doctor, guardians, ["Observation", "Medication"], "Treatment",
                                               (now - timedelta(minutes=1)).isoformat(), (now + timedelta(days=30)).isoformat(),
                                               threshold=n, context="AU", patient_address=wallet.address if wallet else at)
            commitment_service.commit_consent(c)
            for g in guardians[:signing]:
                signature, address = ids.sign_consent_v2(g, c.consent_id, c.commitment, signer=run.parties.account(g))
                c.signatures.append(g)
                c.signature_data[g] = {"scheme": "EIP-712", "version": 2, "signer": address, "signature": signature}
            minted = owner.mint_consent(at, c.commitment)
            c.token_id, c.token_address = f"SBT-{minted['token_id']}", minted["token_address"]
            if key == "KTR":
                owner.revoke(minted["token_id"])
                c.revoked, c.state, c.signature_data = True, "REVOKED", {}
                c.token_id = c.token_address = c.commitment = c.zk_commitment = None
            mints.append({"key": key, "token": minted["token_id"]})
            consent_db.save(c)
            state["consents"][key] = c.consent_id
            state["specs"][key] = {"expiry": c.expiry_date}
    (r.folder / "run_state.json").write_text(json.dumps(state))
    (r.folder / "chain" / "mints.json").write_text(json.dumps(mints))
    r.run = run
    return r


def test_a_request_that_could_not_be_prepared_or_signed_is_no_refusal(with_the_records, monkeypatch):
    """The roots are read for the request that is signed. Without them nothing is signed, and the application refuses it for that."""
    from blockchain.contract_v4 import ConsentContractV4
    r = with_the_records
    with monkeypatch.context() as behind:
        _fail(behind, ConsentContractV4, "read_roots", BlockNotFound("Block with id: '0xbdc5a0' not found."), lambda *_: True)
        assert r.go(only="S8-01,S8-02") == 1 and r.results() == {"S8-01": "ERROR", "S8-02": "ERROR"}, r.text()
    assert r.go(only="S8-01,S8-02") == 0 and r.results() == {"S8-01": "PASS", "S8-02": "PASS"}, r.text()
    signed = [a["request"]["signature"] for a in _json(r.out / "service" / "S8-01.json")["attempts"].values()]
    assert len(signed) == 7 and all(s["verified"] is True for s in signed) and len({s["signer"] for s in signed}) == 1
    own, for_him, on_the_old = (a["signature"] for a in _json(r.out / "service" / "S8-02.json")["requests"].values())
    assert own["verified"] is on_the_old["verified"] is True and own["signer"] == for_him["signer"] == on_the_old["signer"]
    assert for_him["verified"] is False and "does not recover" in for_him["reason"]


def test_what_the_take_over_ended_is_the_weight_of_her_approval(with_the_records, monkeypatch):
    r = with_the_records
    assert r.go(only="S8-02") == 0, r.text()
    approval = _json(r.out / "service" / "S8-02.json")["her_approval"]
    new, old = approval["of the re-issued consent"], approval["of the consent that was replaced"]
    assert (new["guardian_of_this_consent"], new["approvals_counted"]) == (False, [])
    assert (old["guardian_of_this_consent"], old["approvals_counted"]) == (True, ["did:parent:A"])
    assert int(old["commitment"], 16) == r.run.token.consent_of(_json(r.folder / "chain" / "mints.json")[1]["token"])["commitment"]
    # the refusals of her requests are no effect of it: a guardian in office who asks for data gets the same answer
    from services import identity_service
    monkeypatch.setattr(identity_service, "CREDENTIALS_PATH", r.run.credentials_path)
    monkeypatch.setenv("HALAH_STATUS_LIST_PATH", r.run.status_list)
    consent = r.run.consent(r.run.cid("K23"))
    guardian = consent.guardian_dids[0]
    for more in ({"requester": guardian}, {"requester": consent.requester_did, "signed_by": guardian}):
        got = r.run.on_copy(r.run.consent(r.run.cid("K23")), **more)
        assert (got["outcome"], got["deny_code"]) == ("DENIED", "IDENTITY-INVALID")


def test_after_the_windows_only_what_needs_none_is_offered(with_the_records):
    r = with_the_records
    r.tester.time_travel(r.w3.eth.get_block("latest")["timestamp"] + 31 * 86400)
    r.tester.mine_block()
    assert r.go(only="S8-01,S8-02,S8-03,S8-06") == 1 and r.asked == []
    assert r.said[-1].endswith("The others can be made without it: --only S8-06.")
    assert r.go(only="S8-01,S8-02") == 1 and r.results() == {"S8-01": "NOT RUN", "S8-02": "NOT RUN"}
    assert "outside its window" in _json(r.out / "run_state.json")["results"]["S8-02"]["message"]


# ---- the node of the search, on the evidence of the final run ----------------------------------------------------------------

def _node(url, only=lambda block: True, refuses=lambda block: False, chain_id=11155111, receipts=True, tokens=11):
    """A node that holds the logs of the events of the final run in the blocks that `only` picks, answers the others with an
    empty list, and refuses the ranges that begin in a block that `refuses` picks."""
    from web3 import Web3
    events, issued = _json(THE_FINAL_RUN + "/chain/events.json"), scan_chain._selector("ConsentIssued(uint256,uint256)")

    def get_logs(asked):
        if refuses(asked["fromBlock"]):
            raise Web3RPCError("{'code': 4444, 'message': 'pruned history unavailable'} " + url)
        return [{"address": asked["address"][0], "blockNumber": e["block_number"], "logIndex": 0, "data": b"",
                 "transactionHash": Web3.to_bytes(hexstr=e["tx_hash"]), "topics": [issued if e["event"] == "ConsentIssued" else b"\0" * 32]}
                for e in events if asked["fromBlock"] <= e["block_number"] <= asked["toBlock"] and only(e["block_number"])]

    def held(tx_hash):
        if not receipts:
            raise TransactionNotFound("not found")
        return {"nonce": 0, "from": "0x", "to": "0x", "value": 0, "input": b"", "blockNumber": 12413225, "status": 1, "gasUsed": 21000}
    eth = SimpleNamespace(chain_id=chain_id, block_number=12430000, get_logs=get_logs, get_transaction=held, get_transaction_receipt=held,
                          get_block=lambda n: {"timestamp": 0}, get_transaction_count=lambda a: 1,
                          call=lambda tx: tokens.to_bytes(32, "big"))
    return SimpleNamespace(eth=eth, provider=SimpleNamespace(endpoint_uri=url))


def test_the_search_takes_the_first_node_that_holds_the_whole_run(monkeypatch):
    monkeypatch.delenv("SCAN_RPC_URL", raising=False)
    monkeypatch.setattr(scan_chain, "PAUSES", ())
    secret, first, second = "0123456789abcdefSECRET", *scan_chain.PUBLIC_NODES
    nodes, said = {}, []
    monkeypatch.setattr(scan_chain, "client_of", nodes.__getitem__)

    def used(own, **public):
        nodes.update({url: _node(url, **public.get(name, {})) for url, name in ((first, "first"), (second, "second"))})
        said.clear()
        return scan_chain.host_of(scan_chain.node_of_the_search(own, THE_FINAL_RUN, said.append))
    latest = dict(refuses=lambda block: block < 12420000)
    own = _node(f"https://node.example/{secret}")
    assert used(own) == "https://node.example" and len(said) == 1
    own = _node(f"https://node.example/{secret}", **latest)
    assert used(own) == first and len(said) == 2 and "pruned history" in said[0]
    # an empty answer without an error, for the whole range or for a part of it, is found, and so is a missing receipt
    assert used(own, first=dict(only=lambda block: False)) == second and "24 event(s) of the evidence have no log" in said[1]
    assert used(own, first=dict(only=lambda block: block < 12426000)) == second and "incomplete history" in said[1]
    assert used(own, first=dict(receipts=False)) == second and used(own, first=dict(chain_id=1)) == second
    with pytest.raises(scan_chain.ScanError, match="no node gave the whole history of the run.*SCAN_RPC_URL"):
        used(own, first=latest, second=latest)
    assert secret not in "\n".join(said)
    # the setting names the node, and then no other one is asked
    monkeypatch.setenv("SCAN_RPC_URL", f"https://named.example/{secret}")
    nodes[os.environ["SCAN_RPC_URL"]] = _node(os.environ["SCAN_RPC_URL"])
    assert used(own) == "https://named.example" and len(said) == 1
    nodes[os.environ["SCAN_RPC_URL"]] = _node(os.environ["SCAN_RPC_URL"], **latest)
    with pytest.raises(scan_chain.ScanError):
        used(own)
    assert len(said) == 1 and secret not in said[0]


@pytest.mark.parametrize("node", [dict(only=lambda block: False), dict(only=lambda block: block < 12426000), dict(tokens=12)],
                         ids=["no log at all", "the last blocks empty", "a mint without a log"])
def test_an_incomplete_history_is_never_searched(monkeypatch, node):
    monkeypatch.setattr(scan_chain, "PAUSES", (), raising=False)
    with pytest.raises(scan_chain.ScanError, match="incomplete history"):
        scan_chain.read_chain(_node("https://node.example", **node), THE_FINAL_RUN)


def test_a_node_that_refuses_too_many_questions_is_asked_again(monkeypatch):
    """Every other question is refused, as a public node does with questions that follow each other too fast."""
    monkeypatch.setattr(scan_chain, "PAUSES", (0,), raising=False)
    node, asked = _node("https://node.example"), []

    def sometimes(real):
        def answer(*question):
            asked.append(1)
            if len(asked) % 2:
                raise HTTPError("429 Client Error: Too Many Requests")
            return real(*question)
        return answer
    for name in ("get_logs", "get_block", "get_transaction", "get_transaction_receipt", "get_transaction_count", "call"):
        monkeypatch.setattr(node.eth, name, sometimes(getattr(node.eth, name)))
    raw = scan_chain.read_chain(node, THE_FINAL_RUN)
    assert len(raw["logs"]) == 24 and len(raw["transactions"]) == 35 + 4 and raw["read_from"] == "https://node.example"


# ---- the scenario list -----------------------------------------------------------------------------------------------------

def test_scenario_list_has_the_form_of_the_final_run():
    from tools import final_run
    _, known = final_run.load_scenarios()
    _, scenarios = final_run.load_scenarios(chapter8_run.SCENARIO_FILE)
    assert [s["id"] for s in scenarios] == list(chapter8_run.SCENARIOS) == [s for s, _, _ in chapter8_run.Chapter8.STAGES[1]]
    assert all(set(s) == set.intersection(*(set(k) for k in known)) | {"can_run_against"} for s in scenarios)
    assert {(s["class"], s["chapter"]) for s in scenarios} == {("adversarial", "8")}
    assert not {s["id"] for s in scenarios} & {s["id"] for s in known}
    assert all(hasattr(chapter8_run.Chapter8, function) for _, _, function in chapter8_run.Chapter8.STAGES[1])


# ---- the whole command, with real proofs -------------------------------------------------------------------------------------

def test_whole_command_on_a_finished_run(whole, tmp_path, monkeypatch):                # noqa: F811
    """The rehearsal of the whole final run is closed, then the six scenarios run on its folder: every one passes."""
    from blockchain import deploy_v4
    _no_waiting(monkeypatch, tmp_path)
    tool, run, w3, window = whole.tool, whole.run, whole.w3, whole.tool.window
    # The chain in memory runs days in minutes. A window that opens an hour earlier keeps the time of a request, which is
    # public, from falling on the second at which the window of another consent opens, which the search of S8-05 would name.
    monkeypatch.setattr(tool, "window", lambda kind, now: (lambda s, e: (s - timedelta(hours=1) if s <= now else s, e))(*window(kind, now)))
    run.check_build("start of stage 1")
    for stage in (1, 2, 3):
        run.run_stage(stage)
    run.close(with_tests=False)
    _without_the_chain_of_digests(whole.out / "ledger" / "audit_ledger.json")
    # the Groth16 verifier of the rehearsal is generated from the key of this machine and is not the one of the ceremony
    matches = deploy_v4.code_matches
    monkeypatch.setattr(deploy_v4, "code_matches", lambda code, name, wired=(): name == "HalahDecisionVerifier" or matches(code, name, wired))
    before, out, said, anchor = chapter8_run.checksums(whole.out), tmp_path / "chapter8", [], _funded(w3)
    keys = {"Refusals": w3.to_hex(run.refusals.key), "anchor": w3.to_hex(anchor.key)}
    sent = w3.eth.get_transaction_count(run.refusals.address), w3.eth.block_number

    def go(*more):
        said.clear()
        return chapter8_run.main(["--final-run", str(whole.out), "--out", str(out), *more], w3=w3, say=said.append,
                                 ask_key=lambda prompt: keys["Refusals" if "Refusals" in prompt else "anchor"])
    # a search before the transaction of S8-03 says that it does not cover it, and is made again when there is one
    of_the_search = lambda: _json(out / "run_state.json")["observed"]["S8-05"]
    assert go("--only", "S8-05") == 0 and any("git push" in line for line in said), said
    assert of_the_search()["checks"] == {"S8-03 was not made, so its transaction was not searched": True}
    assert of_the_search()["transactions_of_s8_03"] == 0
    code = go()
    assert of_the_search()["checks"] == {"the transaction of S8-03 was searched too": True}
    assert of_the_search()["transactions_of_s8_03"] == 1
    results = _json(out / "run_state.json")["results"]
    assert {k: (v["result"], v.get("differences"), v.get("message")) for k, v in results.items()} == {
        s: ("PASS", [], None) for s in chapter8_run.SCENARIOS}, said
    assert code == 0 and "All six scenarios passed." in said and any("git push" in line for line in said)
    assert w3.eth.block_number == sent[1] + 3 and w3.eth.get_transaction_count(run.refusals.address) == sent[0] + 1
    assert w3.eth.get_transaction_count(anchor.address) == 2 and chapter8_run.checksums(whole.out) == before
    collusion, former = _json(out / "service" / "S8-01.json"), _json(out / "service" / "S8-02.json")
    assert {a["count"] for a in collusion["attempts"].values()} == {"PENDING", "REJECTED"} and collusion["control"]["approvals_counted"] == 3
    assert former["control"]["decision"]["ALLOW"] is True
    crossing = _json(out / "service" / "S8-04.json")
    assert crossing["take_over"] == {"status": "WITHDRAWN", "reason": "CONSENT-REVOKED", "pending": []} and crossing["tokens_still_valid"] == []
    searched = _json(out / "scan" / "scan_output.json")
    assert searched["long_matches"] == [] and searched["failed"] == [] and len(searched["transactions_after_the_run"]) == 1
    summary = _json(out / "ledger" / "summary.json")
    assert sum(o["observed"] == "refused" for o in summary["outcomes"].values()) == 11
    # a value of the run that is written into the raw data is found, in an input as in the data of a log
    raw, planted = scan_chain.read_raw(str(out / "scan" / "raw")), uuid.UUID(run.cid("K23")).hex
    for rows, field in ((raw["transactions"], "input"), (raw["logs"], "data")):
        row = next(r for r in rows if len(r[field]) > 200 and r.get("to", True))
        kept, row[field] = row[field], row[field][:-32] + planted
        assert scan_chain.scan(str(whole.out), raw, say=lambda *_: None)["long_matches"], field
        row[field] = kept
    # the search on its own, on the raw data that the command kept, finds the same
    assert scan_chain.main(["--evidence", str(whole.out), "--out", str(tmp_path / "again"), "--raw", str(out / "scan" / "raw")]) == 0
    assert go() == 0 and w3.eth.block_number == sent[1] + 3 and "Nothing was sent" in said[-1]
