"""The independent verification tool on ConsentSBTv4 (thesis Section 8.4.4): tools/verify_poc.py fetches the receipt of
every anchored transaction, recomputes each token's commitment from the opening held in E (the consent record), verifies
the recorded approvals over the commitment on the token (decision D25), and compares the token and the revocation state
with the chain. It holds no key. One token is checked right after its mint (verify_token), and the closing run states
which tokens could not be recomputed and why; a token of the contract that E names no consent for fails the run.

The chain is an in-memory EVM with the real bytecode of blockchain/abi (no network, no Sepolia). The key of the owner is
derived from a label in this file: it is a test key and holds nothing. The ledger of each test is built by the functions
the application calls. One test needs the built decision circuit (zk/build) and is skipped without it. The others
replace the Groth16 verifier by MockDecisionVerifier, which proves nothing."""
import copy
import json
import os
from datetime import datetime, timedelta
from types import SimpleNamespace
import pytest
from request_signing import submit_signed

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TEST_KEY_LABEL = "halah verification tool test owner"          # the owner key is derived from this label (not a secret)
PATIENT, CLINICIAN = "did:patient:x", "did:hospital:001"
G = ["did:parent:A", "did:parent:B"]


# ---- fixtures and helpers ----------------------------------------------------------------------------------------------

@pytest.fixture(autouse=True)
def treated(treating_clinician_of):
    """The named clinician treats the test patient (decision D8: Treatment needs the claim)."""
    treating_clinician_of(PATIENT)


@pytest.fixture(scope="module")
def base():
    """One in-memory chain for the module, with a funded test key and the four contracts deployed from it."""
    pytest.importorskip("eth_tester", reason="eth-tester not installed")
    from web3 import Web3, EthereumTesterProvider
    from blockchain import contract_v4 as v4, deploy_v4
    w3 = Web3(EthereumTesterProvider())
    key = Web3.keccak(text=TEST_KEY_LABEL)
    signer = w3.eth.account.from_key(key).address
    w3.eth.send_transaction({"from": w3.eth.accounts[0], "to": signer, "value": 10 ** 19, "gas": 21000})
    stack = {}
    for name, k in deploy_v4.ORDER:
        args = {"token": ("poseidon",), "verifier": ("groth16", "token")}.get(k, ())
        stack[k], _ = v4.deploy_contract(w3, key, name, *[stack[x] for x in args])
    return SimpleNamespace(w3=w3, Web3=Web3, v4=v4, tester=w3.provider.ethereum_tester, key=key, key_hex=Web3.to_hex(key),
                           signer=signer, stack=stack, chain_id=w3.eth.chain_id)


@pytest.fixture()
def onchain(base, monkeypatch):
    """The services in on-chain mode against the in-memory chain, in its fresh state for each test."""
    from services import blockchain_service as bc
    monkeypatch.setenv("CHAIN_ID", str(base.chain_id))
    monkeypatch.setenv("CONTRACT_V4_ADDRESS", base.stack["token"])
    monkeypatch.setenv("VERIFIER_ADDRESS", base.stack["verifier"])
    monkeypatch.setenv("PRIVATE_KEY", base.key_hex)
    monkeypatch.setattr(bc, "token_client", lambda read_only=False: base.v4.ConsentContractV4(
        w3=base.w3, address=base.stack["token"], private_key=None if read_only else base.key, read_only=read_only))
    monkeypatch.setattr(bc, "verifier_client", lambda read_only=False: base.v4.DecisionVerifierContract(
        w3=base.w3, address=base.stack["verifier"], private_key=None if read_only else base.key, read_only=read_only))
    snapshot = base.tester.take_snapshot()
    yield base
    base.tester.revert_to_snapshot(snapshot)


def _mock_verifier(chain, monkeypatch):
    """A wrapper whose Groth16 verifier is MockDecisionVerifier, and a prover that gives the one "proof" the mock accepts
    for the public inputs of the signed statement. It proves nothing: it lets a request be granted on chain without the
    circuit."""
    from eth_abi import encode
    from eth_utils import keccak
    from services import blockchain_service as bc, commitment_service as cs
    mock, _ = chain.v4.deploy_contract(chain.w3, chain.key, "MockDecisionVerifier")
    wrapper, _ = chain.v4.deploy_contract(chain.w3, chain.key, "ConsentDecisionVerifier", mock, chain.stack["token"])
    monkeypatch.setattr(bc, "verifier_client", lambda read_only=False: chain.v4.DecisionVerifierContract(
        w3=chain.w3, address=wrapper, private_key=None if read_only else chain.key, read_only=read_only))

    def prove_statement(statement):
        public = [int(x) for x in statement["publicSignals"]]
        b, c = ((21, 22), (23, 24)), (31, 32)
        digest = keccak(encode(["uint256[7]", "uint256", "uint256[2][2]", "uint256[2]"], [public, 11, b, c]))
        return {"mode": "groth16", "circuit": "mock", "proof": ([int.from_bytes(digest, "big") % cs.FIELD, 11], [list(b[0]), list(b[1])], list(c)),
                "publicSignals": [str(x) for x in public], "tag": statement["public"]["tag"], "audit": dict(statement["audit"])}
    monkeypatch.setattr(bc, "prove_statement", prove_statement)
    return wrapper


def _issued(scope=("Observation",)):
    """A consent created, approved by both guardians over its commitment and minted on ConsentSBTv4, with the ledger
    rows the application writes for it."""
    from database import audit_db, consent_db
    from services import blockchain_service as bc, commitment_service, identity_service as ids
    from services.consent_service import create_consent
    c = create_consent(PATIENT, CLINICIAN, list(G), list(scope), "Treatment", (datetime.now() - timedelta(days=1)).isoformat(),
                       (datetime.now() + timedelta(days=30)).isoformat(), threshold=2, context="AU")
    commitment_service.commit_consent(c)
    for g in G:
        signature, address = ids.sign_consent_v2(g, c.consent_id, c.commitment)
        c.signatures.append(g)
        c.signature_data[g] = {"scheme": "EIP-712", "version": 2, "signer": address, "signature": signature}
    receipt = bc.mint_consent(c)
    c.token_id = f"SBT-{receipt['token_id']}"
    consent_db.save(c)
    audit_db.log(actor_did="Blockchain", actor_role="SmartContract", action="ONCHAIN_MINT", patient_did=c.patient_did,
                 consent_id=c.consent_id, scope=c.scope, purpose=c.purpose, result="SUCCESS", tx_hash=receipt["tx_hash"],
                 block_number=receipt["block_number"], metadata={"token_id": receipt["token_id"], "gas_used": receipt["gas_used"]})
    return c, receipt["token_id"]


def _source(patient_did, scope):
    return {module: [{"module": module, "patient": patient_did}] for module in scope}


def _granted(c):
    out = submit_signed(c, CLINICIAN, ["Observation"], "Treatment", source=_source)
    assert out["outcome"] == "GRANTED"
    return out


def _revoked(c):
    from services import blockchain_service as bc, request_service, revocation_service
    t, _ = request_service.decision_time()
    signature, _ = revocation_service.sign_revocation(c.patient_did, c.consent_id)
    out = revocation_service.revoke(c, c.patient_did, signature=signature, now=t["time"], time_label=t["source"],
                                    onchain_revoke=bc.revoke_onchain)
    assert out["result"] == "REVOKED" and out["complete"] is True
    return out


def _ledger(*consents):
    """The rows of the database file for these consents: (events in order, consent records)."""
    from database import db
    ids = {c.consent_id for c in consents}
    return ([e for e in db.all_rows("audit", "ts") if e.get("consent_id") in ids],
            [r for r in db.all_rows("consents") if r["consent_id"] in ids])


def _run(chain, events, consents, verifier=True):
    """The tool with read-only clients, as an auditor runs it: (passed, the printed lines)."""
    from services import blockchain_service as bc
    from tools import verify_poc
    lines = []
    token = bc.token_client(read_only=True)
    reader = bc.verifier_client(read_only=True) if verifier else None
    assert token.account is None and (reader is None or reader.account is None)          # no key is held
    return verify_poc.verify_v4(token, events, consents, reader, out=lines.append), lines


# ---- the checks --------------------------------------------------------------------------------------------------------

def test_ledger_of_a_mint_a_verified_request_and_a_revocation_passes_without_a_key(onchain, monkeypatch):
    from tools import verify_poc
    _mock_verifier(onchain, monkeypatch)
    kept, kept_token = _issued()
    gone, gone_token = _issued(scope=["Observation", "Medication"])
    granted = _granted(gone)
    _revoked(gone)
    events, consents = _ledger(kept, gone)
    ok, lines = _run(onchain, events, consents)
    text = "\n".join(lines)
    assert ok is True and lines[-1] == "RESULT: ALL CHECKS PASSED" and "[XX]" not in text
    # every transaction of the ledger was fetched: two mints and one revoke, and the verification behind the request
    anchored = [e for e in events if e.get("tx_hash")]
    assert [e["action"] for e in anchored] == ["ONCHAIN_MINT", "ONCHAIN_MINT", "ONCHAIN_REVOKE"]
    assert all(any(e["tx_hash"] in line and "[OK]" in line and "SUCCESS" in line for line in lines) for e in anchored)
    assert any(granted["verification"]["tx_hash"] in line and "[OK]" in line for line in lines)
    # the token that still has its opening: the commitment is recomputed from the opening held in E and found on the
    # token, and both recorded approvals verify over the commitment on the token (decision D25)
    at = lines.index(f"Consent {kept.consent_id} -> token #{kept_token} (mint in block {anchored[0]['block_number']})")
    assert lines[at + 1].endswith("== commitment of the ConsentIssued event") and "[OK]" in lines[at + 1]
    assert ("[OK] commitment recomputed from the opening held in E (canonical specification and blinding value of the consent "
            "record) == commitment on the token") in lines[at + 2]
    assert "[OK] the local record still holds the values that were committed" in lines[at + 3]
    assert lines[at + 4].startswith(f"  [OK] the local record names token #{kept_token} and its per-consent address 0x")
    assert lines[at + 5] == (f"  [OK] approvals over the commitment on the token: 2 of N=2 recorded approvals verify "
                             f"({', '.join(G)}) -> THRESHOLD-MET")
    assert lines[at + 6].endswith("revocation state: chain revoked=False checkValid=True | local revoked=False")
    # the revoked one: its opening is deleted, so the commitment cannot be recomputed at the closing. Its approvals are
    # counted over the commitment on the token, but against the G and the N of the record, which nothing binds to c
    # without the opening: the count is information, not a check. The revocation deleted the signatures of the
    # approvals with the link to the token (decision D16), so none verifies, and the line says why. The revocation
    # state is compared
    at = [i for i, line in enumerate(lines) if line.startswith(f"Consent {gone.consent_id} -> token #{gone_token} ")][0]
    assert "cannot be recomputed at the closing" in lines[at + 2] and "[--]" in lines[at + 2]
    assert lines[at + 3] == (f"  [--] not a check: approvals over the commitment on the token: 0 of N=2 recorded approvals verify "
                             f"(none; not verified: {', '.join(G)}) -> REJECTED, APPROVAL-NOT-VERIFIED; the revocation deleted the "
                             "signatures of the approvals over c with the link to the token (Algorithm 6.4, decision D16), and the "
                             "ledger keeps them in its SIGN_CONSENT rows")
    assert lines[at + 4].endswith("revocation state: chain revoked=True checkValid=False | local revoked=True")
    # the closing statement names the token that was not recomputed, and why
    at = lines.index("Commitments recomputed from the opening held in E: 1 of the 2 tokens on the contract")
    assert lines[at + 1] == (f"  [--] token #{gone_token} of consent {gone.consent_id}: not recomputed: the opening was deleted "
                             "with the revocation (Algorithm 6.4); only the check right after the mint (verify_token) recomputes it")
    assert any(f"ConsentRevoked names token [{gone_token}] == token #{gone_token} of consent {gone.consent_id}" in line for line in lines)
    # the granted request: the event, the tag, the requester's signature over the public inputs of the event, the proof
    assert any("ConsentVerified event: result True, its t, role, purpose, context and tag are those of the ledger row" in line and "[OK]" in line
               for line in lines)
    assert any("the request tag opens to the requester of the row with the recorded nonce" in line and "[OK]" in line for line in lines)
    assert any(f"[OK]   the requester's signature kept in E recovers to the key bound to {CLINICIAN} over the public inputs of the "
               f"event and the request of the row (signer {granted['request_signature']['signer']})" in line for line in lines)
    assert any("the proof read back from the transaction verifies again" in line and "[OK]" in line for line in lines)
    assert lines[4].startswith("E is the audit ledger and the consent records of the database file: the opening of a commitment")
    # the header names the CHAIN_ID under which the signatures are checked and the time zone the times of E are read in
    assert " | signatures checked under CHAIN_ID " in lines[0] and "| consentCount 2" in lines[1]
    assert lines[5].startswith("Times in E without a zone are local times of the run: the tool must run in the time zone of the run (it runs in ")
    # the header says what the tool checks, in the words of Chapter 5, point 13 and Chapter 7, point 5, that a revoked
    # token is recomputed by the check right after its mint, and which checks of the ledger stand beside them
    assert lines[6].startswith("What is checked (Chapter 5, point 13; Chapter 7, point 5): for every token of the contract, c "
                               "recomputed from the opening held in E and compared with the commitment on the token (a revoked "
                               "token by the check right after its mint, verify_token, since the revocation deletes the opening), "
                               "so that each token commits to the consent the guardians signed")
    assert ("for every DATA_ACCESS record with the outcome GRANTED, the ConsentVerified event it carries and the requester's "
            "signature kept in E, so that an auditor who opens the tag can also check that the requester asked. ") in lines[6]
    assert lines[6].endswith("Checked as well: the receipt of every transaction of the ledger, the revocation state of every "
                             "token, the token that every revoke names and the time source of every decision")
    # Chapter 7, point 5(b) quoted to the end of the sentence, in the header and in the description of the tool
    quote = ('Chapter 7, point 5(b): "every DATA_ACCESS record with the outcome GRANTED carries a ConsentVerified event, and '
             'the completeness of E rests on the server, which releases data only through Algorithm 6.5"')
    assert quote + ". Checked as well: " in lines[6]
    assert quote in " ".join(verify_poc.__doc__.split())


def test_changed_opening_or_a_changed_record_fails_the_commitment_check(onchain):
    c, token = _issued()
    events, consents = _ledger(c)
    assert _run(onchain, events, consents)[0] is True
    changed = copy.deepcopy(consents)
    changed[0]["commitment_opening"]["scopeMask"] = "15"              # the opening no longer hashes to the commitment on chain
    ok, lines = _run(onchain, events, changed)
    assert ok is False and lines[-1] == "RESULT: SOME CHECKS FAILED"
    assert any("[XX] commitment recomputed from the opening held in E" in line and "== commitment on the token" in line for line in lines)
    assert any(line.startswith(f"  [--] token #{token} of consent {c.consent_id}: not recomputed: the opening held in E does not hash")
               and line.endswith("; the token FAILED (its failed check is above)") for line in lines)
    assert any("[XX] approvals over the commitment on the token" in line and "REJECTED, COMMITMENT-NOT-CURRENT" in line for line in lines)
    changed = copy.deepcopy(consents)
    changed[0]["scope"] = ["Observation", "Procedure"]                # the record was widened after the guardians approved
    ok, lines = _run(onchain, events, changed)
    assert ok is False and any("[XX] the local record still holds the values that were committed" in line for line in lines)
    assert any("[OK] commitment recomputed from the opening" in line for line in lines)   # the opening itself is intact
    assert any("[XX] approvals over the commitment on the token" in line and "REJECTED, COMMITMENT-NOT-CURRENT" in line for line in lines)
    changed = copy.deepcopy(consents)
    changed[0]["commitment_opening"] = None                           # an opening that is missing without a revocation
    ok, lines = _run(onchain, events, changed)
    assert ok is False and any("holds no opening although the consent is not revoked" in line for line in lines)


def test_revocation_that_is_missing_on_chain_or_missing_in_the_record_fails(onchain):
    from services import blockchain_service as bc
    c, token = _issued()
    events, consents = _ledger(c)
    marked = copy.deepcopy(consents)
    marked[0]["revoked"] = True                                       # revoked in the record, still valid on chain
    ok, lines = _run(onchain, events, marked)
    assert ok is False and any("[XX] revocation state: chain revoked=False checkValid=True | local revoked=True" in line for line in lines)
    bc.token_client().revoke(token)                                   # revoked on chain, the record knows nothing of it
    ok, lines = _run(onchain, events, consents)
    assert ok is False and any("[XX] revocation state: chain revoked=True checkValid=False | local revoked=False" in line for line in lines)
    assert _run(onchain, events, marked)[0] is True                   # with both in the same state the check passes again


def test_transaction_that_is_unknown_or_in_another_block_fails(onchain):
    c, _ = _issued()
    events, consents = _ledger(c)
    moved = copy.deepcopy(events)
    moved[-1]["block_number"] += 1
    ok, lines = _run(onchain, moved, consents)
    assert ok is False and any("[XX] ONCHAIN_MINT" in line and f"(ledger {moved[-1]['block_number']})" in line for line in lines)
    unknown = copy.deepcopy(events)
    unknown[-1]["tx_hash"] = "0x" + "12" * 32
    ok, lines = _run(onchain, unknown, consents)
    assert ok is False and any("NOT FOUND" in line for line in lines)


def test_revoke_that_names_another_token_fails(onchain):
    first, _ = _issued()
    second, _ = _issued()
    _revoked(second)
    events, consents = _ledger(first, second)
    assert _run(onchain, events, consents)[0] is True
    swapped = copy.deepcopy(events)
    for e in swapped:
        if e["action"] == "ONCHAIN_REVOKE":
            e["consent_id"] = first.consent_id                        # the ledger claims the revoke for the other consent
    ok, lines = _run(onchain, swapped, consents)
    assert ok is False and any("[XX] ONCHAIN_REVOKE" in line and "ConsentRevoked names token" in line for line in lines)


def test_proof_reference_that_does_not_open_to_the_requester_fails(onchain, monkeypatch):
    _mock_verifier(onchain, monkeypatch)
    c, _ = _issued()
    _granted(c)
    events, consents = _ledger(c)
    assert _run(onchain, events, consents)[0] is True
    other = copy.deepcopy(events)
    access = [e for e in other if e["action"] == "DATA_ACCESS"][0]
    access["actor_did"] = "did:hospital:002"                          # the row names another requester than the tag hides
    ok, lines = _run(onchain, other, consents)
    assert ok is False and any("[XX]   the request tag opens to the requester" in line for line in lines)
    ok, lines = _run(onchain, events, consents, verifier=False)       # without the verifier address the proof cannot be checked
    assert ok is False and any("VERIFIER_ADDRESS is not set" in line for line in lines)


def test_decision_that_was_not_taken_at_the_block_timestamp_fails(onchain, monkeypatch):
    from services import blockchain_service as bc, request_service, time_source
    from tools import verify_poc
    _mock_verifier(onchain, monkeypatch)
    c, _ = _issued()
    _granted(c)
    with monkeypatch.context() as m:                                  # one request while the chain cannot be read

        def unreadable():
            raise time_source.TimeSourceError("the node did not answer")
        m.setattr(bc, "chain_time", unreadable)
        refused = request_service.submit_request(c, CLINICIAN, ["Observation"], "Treatment", "AU", source=_source)
        assert (refused["outcome"], refused["time_source"], refused["failed_checks"]) == ("DENIED", "unavailable", ["time source"])
    events, consents = _ledger(c)
    decided = [e for e in events if e["action"] in ("STATE_CHECK", "DATA_ACCESS")]
    assert [(e["action"], e["result"]) for e in decided] == [("STATE_CHECK", "ACTIVE"), ("DATA_ACCESS", "GRANTED"), ("DATA_ACCESS", "DENIED")]
    # every decision at the block timestamp, and the refusal that used no time: the check passes
    ok, lines = _run(onchain, events, consents)
    assert ok is True and "  [OK] time source: the 3 STATE_CHECK and DATA_ACCESS rows that name one name the block timestamp" in lines
    assert verify_poc.time_sources(events) == (decided, [])
    # a request decided at the server clock, and a lifecycle check at the server clock: each row is named and fails
    for action, place in (("DATA_ACCESS", lambda metadata: metadata), ("STATE_CHECK", lambda metadata: metadata["time"])):
        changed = copy.deepcopy(events)
        row = [e for e in changed if e["action"] == action][0]
        place(row["metadata"])["time_source" if action == "DATA_ACCESS" else "source"] = "system-clock-fallback"
        ok, lines = _run(onchain, changed, consents)
        assert ok is False and lines[-1] == "RESULT: SOME CHECKS FAILED"
        (failed,) = [line for line in lines if "[XX]" in line]
        assert failed.startswith(f"  [XX] time source: {action} {row['event_id'][:8]} of consent {c.consent_id} ")
        assert failed.endswith("names system-clock-fallback, not the block timestamp")
        named = verify_poc.time_sources(changed)[1]
        assert [(n["event_id"], n["action"], n["time_source"]) for n in named] == [(row["event_id"], action, "system-clock-fallback")]
    # a lifecycle check that says its time was unavailable is not the refusal of a request: it fails as well
    changed = copy.deepcopy(events)
    [e for e in changed if e["action"] == "STATE_CHECK"][0]["metadata"]["time"]["source"] = "unavailable"
    assert _run(onchain, changed, consents)[0] is False


def test_real_proof_of_a_granted_request_is_verified_again_from_the_chain(onchain):
    from services import zk_decision_service
    if not zk_decision_service.decision_available():
        pytest.skip("the decision circuit is not built (zk/build)")
    c, _ = _issued()
    out = _granted(c)                                                 # the Groth16 proof, accepted by the verifier contract
    assert out["verification"]["accepted"] is True
    events, consents = _ledger(c)
    ok, lines = _run(onchain, events, consents)
    assert ok is True and lines[-1] == "RESULT: ALL CHECKS PASSED"
    assert any("[OK]   the proof read back from the transaction verifies again" in line for line in lines)
    assert any("[OK] the decision verifier reads its roots from this consent contract" in line for line in lines)


def test_approval_over_another_commitment_or_a_missing_approval_fails_the_count_over_the_token(onchain):
    """Decision D25: the recorded approvals are verified over the commitment on the token. An approval that was given over
    another commitment is not counted (APPROVAL-NOT-VERIFIED), and a record whose approvals fall short of N is not met."""
    from services import identity_service as ids
    c, _ = _issued()
    events, consents = _ledger(c)
    assert _run(onchain, events, consents)[0] is True
    other = copy.deepcopy(consents)
    signature, address = ids.sign_consent_v2(G[1], c.consent_id, "0x" + "ab" * 32)      # a signature of B over another c
    other[0]["signature_data"][G[1]] = {"scheme": "EIP-712", "version": 2, "signer": address, "signature": signature}
    ok, lines = _run(onchain, events, other)
    assert ok is False and lines[-1] == "RESULT: SOME CHECKS FAILED"
    assert any(line == f"  [XX] approvals over the commitment on the token: 1 of N=2 recorded approvals verify ({G[0]}; "
                       f"not verified: {G[1]}) -> REJECTED, APPROVAL-NOT-VERIFIED" for line in lines)
    assert any("[OK] commitment recomputed from the opening held in E" in line for line in lines)   # the commitment itself is intact
    fewer = copy.deepcopy(consents)
    fewer[0]["signatures"] = [G[0]]                                   # the record names one approval of two
    del fewer[0]["signature_data"][G[1]]
    ok, lines = _run(onchain, events, fewer)
    assert ok is False and any(line == f"  [XX] approvals over the commitment on the token: 1 of N=2 recorded approvals verify "
                                       f"({G[0]}) -> PENDING" for line in lines)


def test_token_is_checked_right_after_its_mint_and_a_changed_opening_fails_it_at_issuance(onchain):
    """Decision D25: verify_token checks one token right after its mint, before any revocation deletes the opening, with
    the mint receipt (the ConsentIssued event names the token and the commitment the mint wrote)."""
    from database import db
    from services import blockchain_service as bc
    from tools import verify_poc
    c, token = _issued()
    events, consents = _ledger(c)
    # the receipt is given with its ONCHAIN_MINT row of E, as the final-run tool gives it: a mint receipt without its row
    # cannot be compared with E and fails the token (see the receipt of another transaction below)
    (mint_row,) = [e for e in events if e["action"] == "ONCHAIN_MINT"]
    mint = bc.token_client(read_only=True).w3.eth.get_transaction_receipt(mint_row["tx_hash"])
    reader = bc.token_client(read_only=True)
    assert reader.account is None
    lines, summary = [], {}
    ok = verify_poc.verify_token(reader, consents[0], mint=mint, mint_row=mint_row, out=lines.append, summary=summary)
    assert ok is True and lines[-1] == "RESULT: ALL CHECKS PASSED" and lines[-2] == "7 checks, 0 failed"
    assert lines[0] == (f"  [OK] Consent {c.consent_id}: mint {mint_row['tx_hash']} block {mint['blockNumber']} "
                        f"(ledger {mint_row['block_number']}) SUCCESS")
    assert lines[1] == f"Consent {c.consent_id} -> token #{token} (mint in block {mint['blockNumber']}), checked at its mint"
    assert "[OK] commitment on chain" in lines[2] and lines[2].endswith("== commitment of the ConsentIssued event")
    assert "[OK] commitment recomputed from the opening held in E" in lines[3]
    assert lines[6] == f"  [OK] approvals over the commitment on the token: 2 of N=2 recorded approvals verify ({', '.join(G)}) -> THRESHOLD-MET"
    assert summary["mode"] == "token" and summary["passed"] is True and summary["not_recomputed"] == []
    assert summary["token"]["recomputed"] is True and summary["token"]["approvals"]["result"] == "THRESHOLD-MET"
    assert summary["token"]["commitment_on_chain"] == c.commitment and summary["token"]["ok"] is True
    # the record's opening altered: the recomputation fails at issuance, and the count refuses the record as not current
    changed = copy.deepcopy(consents[0])
    changed["commitment_opening"]["blinding"] = str(int(changed["commitment_opening"]["blinding"]) ^ 1)
    lines, summary = [], {}
    ok = verify_poc.verify_token(reader, changed, mint=mint, mint_row=mint_row, out=lines.append, summary=summary)
    assert ok is False and lines[-1] == "RESULT: SOME CHECKS FAILED"
    assert "[XX] commitment recomputed from the opening held in E" in lines[3]
    assert "[XX] approvals over the commitment on the token" in lines[6] and "COMMITMENT-NOT-CURRENT" in lines[6]
    assert summary["token"]["recomputed"] is False and summary["not_recomputed"] == [
        {"consent_id": c.consent_id, "token": token, "why": verify_poc.NOT_RECOMPUTED_MISMATCH}]
    # the token number from the record alone, without the mint receipt
    lines = []
    assert verify_poc.verify_token(reader, consents[0], out=lines.append) is True and lines[0].endswith(f"token #{token}, checked at its mint")
    assert not any("ConsentIssued event" in line for line in lines)
    # a receipt that is not a mint of this contract fails the check (it went to another address, carries no
    # ConsentIssued event of the contract, and E holds no ONCHAIN_MINT row of it to compare it with), and the token the
    # record names is checked all the same
    sent = onchain.w3.eth.send_transaction({"from": onchain.w3.eth.accounts[0], "to": onchain.signer, "value": 1, "gas": 21000})
    other = onchain.w3.eth.get_transaction_receipt(sent)
    lines = []
    assert verify_poc.verify_token(reader, consents[0], mint=other, out=lines.append) is False
    assert lines[0] == (f"  [XX] Consent {c.consent_id}: the mint receipt it was given went to {onchain.signer}, not to the "
                        f"consent contract {reader.address}")
    assert lines[1] == f"  [XX] Consent {c.consent_id}: the mint receipt it was given carries no ConsentIssued event of {reader.address}"
    assert lines[2] == (f"  [XX] Consent {c.consent_id}: mint {onchain.Web3.to_hex(sent)} block {other['blockNumber']}: a mint "
                        "receipt without its ONCHAIN_MINT row in E cannot be compared")
    assert lines[3].startswith(f"Consent {c.consent_id} -> token #{token} (mint in block ") and lines[-2] == "8 checks, 3 failed"
    # a record that names no token and no receipt: nothing to check, and the result says so
    lines = []
    assert verify_poc.verify_token(reader, dict(consents[0], token_id=None, token_address=None), out=lines.append) is False
    assert lines[0].startswith(f"  [XX] Consent {c.consent_id}: no token to check")
    # after a revocation the opening is gone: the closing run can no longer recompute this token and says so; the
    # approvals are counted over the commitment on the token as information only, and their signatures were deleted with
    # the link to the token (decision D16)
    _revoked(c)
    events, consents = _ledger(c)
    assert consents[0]["commitment_opening"] is None and consents[0]["commitment"] is None
    ok, lines = _run(onchain, events, consents)
    assert ok is True
    at = lines.index("Commitments recomputed from the opening held in E: 0 of the 1 tokens on the contract")
    assert lines[at + 1] == (f"  [--] token #{token} of consent {c.consent_id}: not recomputed: the opening was deleted with the "
                             "revocation (Algorithm 6.4); only the check right after the mint (verify_token) recomputes it")
    assert any(line.startswith(f"  [--] not a check: approvals over the commitment on the token: 0 of N=2 recorded approvals verify "
                               f"(none; not verified: {', '.join(G)}) -> REJECTED, APPROVAL-NOT-VERIFIED; the revocation deleted "
                               "the signatures") for line in lines)
    assert not any("[OK] approvals" in line for line in lines)
    assert [r for r in db.all_rows("consents") if r["consent_id"] == c.consent_id][0]["revoked"] is True


def test_main_checks_one_token_at_its_mint_and_writes_the_result_as_json(onchain, monkeypatch, capsys, tmp_path):
    from services import blockchain_service as bc
    from tools import verify_poc
    _mock_verifier(onchain, monkeypatch)
    c, token = _issued()
    _granted(c)
    events, consents = _ledger(c)
    reader, verifier = bc.token_client(read_only=True), bc.verifier_client(read_only=True)
    # one token, right after its mint, from the command line: the record and the mint receipt are found in E
    path = tmp_path / "out" / "token.json"
    assert verify_poc.main(["token", c.consent_id, "--json", str(path)], token=reader, events=events, consents=consents) == 0
    out = capsys.readouterr().out
    assert out.splitlines()[0] == f"JSON result: {path}" and out.rstrip().endswith("RESULT: ALL CHECKS PASSED")
    assert f"Consent {c.consent_id} -> token #{token} (mint in block " in out and "checked at its mint" in out
    with open(path) as f:
        written = json.load(f)
    assert written["mode"] == "token" and written["passed"] is True and written["token"]["token"] == token
    assert written["token"]["recomputed"] is True and written["token"]["approvals"]["counted"] == sorted(G)
    assert written["token"]["status"] == "PASSED" and written["token"]["approvals"]["bound_to_commitment"] is True
    # the evidence of one token names the chain and the contract it was read against, and not the RPC URL
    assert (written["consent_contract"], written["chain_id"]) == (reader.address, onchain.w3.eth.chain_id)
    assert {"head_block", "signature_chain_id", "time_zone"} <= set(written) and "rpc" not in written
    assert any(line.startswith(f"  [OK] Consent {c.consent_id}: mint 0x") and line.endswith("SUCCESS") for line in out.splitlines())
    assert verify_poc.main(["token", "no-such-consent"], token=reader, events=events, consents=consents) == 1
    assert "no local record" in capsys.readouterr().out
    # the mint receipt that the ledger row names must be in the block of the row, as in check 1 of the closing run
    moved = copy.deepcopy(events)
    mint_row = [e for e in moved if e["action"] == "ONCHAIN_MINT"][0]
    mint_row["block_number"] += 1
    assert verify_poc.main(["token", c.consent_id, "--json", str(tmp_path / "moved.json")], token=reader, events=moved, consents=consents) == 1
    out = capsys.readouterr().out
    assert any(line.startswith(f"  [XX] Consent {c.consent_id}: mint {mint_row['tx_hash']} block ")
               and f"(ledger {mint_row['block_number']}) SUCCESS" in line for line in out.splitlines())
    # the closing run writes every check as data
    path = tmp_path / "closing.json"
    assert verify_poc.main(["--json", str(path)], token=reader, verifier=verifier, events=events, consents=consents) == 0
    assert capsys.readouterr().out.rstrip().endswith("RESULT: ALL CHECKS PASSED")
    with open(path) as f:
        written = json.load(f)
    assert written["mode"] == "closing" and written["passed"] is True and written["failed"] == 0
    assert written["consent_contract"] == reader.address and written["verifier_contract"] == verifier.address
    assert written["ledger"] == {"events": len(events), "with_tx_hash": 1} and len(written["receipts"]) == 1
    (row,) = written["tokens"]
    assert (row["consent_id"], row["token"], row["recomputed"], row["ok"]) == (c.consent_id, token, True, True)
    assert row["approvals"]["result"] == "THRESHOLD-MET" and row["revocation"]["ok"] is True and written["not_recomputed"] == []
    (access,) = written["accesses"]
    assert (access["requester"], access["verification_found"], access["signature_verified"], access["reverified"], access["ok"]) == (CLINICIAN, True, True, True, True)
    assert access["public_inputs"]["tag"] == int([e for e in events if e["action"] == "DATA_ACCESS"][0]["metadata"]["proof_reference"]["tag"])
    assert written["time_sources"]["rows"] == 2 and written["time_sources"]["other"] == []
    # without --json the result goes beside the database file named by HALAH_DB_PATH
    monkeypatch.setenv("HALAH_DB_PATH", str(tmp_path / "db" / "halah.db"))
    assert verify_poc.main([], token=reader, verifier=verifier, events=events, consents=consents) == 0
    assert (tmp_path / "db" / "verify_poc.json").exists()
    monkeypatch.setenv("VERIFY_POC_JSON", str(tmp_path / "named.json"))
    assert verify_poc.main([], token=reader, verifier=verifier, events=events, consents=consents) == 0
    assert (tmp_path / "named.json").exists()


def test_main_checks_the_chain_of_the_whole_ledger_and_its_root(onchain, monkeypatch, tmp_path, capsys):
    """Check 7 in the ordinary command, which reads the database itself: a ledger whose root is on the chain passes, and one
    changed row fails the run."""
    import sqlite3
    from contextlib import closing
    from blockchain import ledger_anchor
    from database import audit_db, db
    from services import blockchain_service as bc
    from tools import verify_poc
    monkeypatch.setenv("HALAH_DB_PATH", str(tmp_path / "halah.db"))
    monkeypatch.setattr(audit_db, "AUDIT", [])
    _issued()
    key = onchain.Web3.keccak(text="halah ledger anchor test account")
    account = onchain.w3.eth.account.from_key(key).address
    onchain.w3.eth.send_transaction({"from": onchain.w3.eth.accounts[0], "to": account, "value": 10 ** 18, "gas": 21000})
    covers = ledger_anchor.anchor(onchain.w3, key)["metadata"]["covers"]
    monkeypatch.setenv("LEDGER_ANCHOR_ADDRESS", account)

    def run():
        code = verify_poc.main([], token=bc.token_client(read_only=True), verifier=bc.verifier_client(read_only=True))
        return code, capsys.readouterr().out
    code, text = run()
    assert code == 0 and f"is the root of the rows 0 to {covers - 1}" in text and "rows that no root covers yet: 2" in text
    row = dict(db.all_rows("audit", "ts")[0], purpose="Research")
    with closing(sqlite3.connect(db.db_path())) as c, c:
        c.execute("UPDATE audit SET body = ? WHERE event_id = ?", (json.dumps(row), row["event_id"]))
    code, text = run()
    assert code == 1 and "changed: row 0 (" in text and "is not the root of its rows" in text


def test_main_takes_the_new_contract_when_it_is_configured_and_the_older_one_otherwise(onchain, monkeypatch, capsys):
    from services import blockchain_service as bc
    from tools import verify_poc
    c, _ = _issued()
    events, consents = _ledger(c)
    monkeypatch.setattr(verify_poc, "main_v3", lambda: 3)
    assert verify_poc.main([], token=bc.token_client(read_only=True), verifier=bc.verifier_client(read_only=True),
                           events=events, consents=consents) == 0
    assert capsys.readouterr().out.rstrip().endswith("RESULT: ALL CHECKS PASSED")
    broken = copy.deepcopy(consents)
    broken[0]["revoked"] = True
    assert verify_poc.main([], token=bc.token_client(read_only=True), events=events, consents=broken) == 1
    assert capsys.readouterr().out.rstrip().endswith("RESULT: SOME CHECKS FAILED")
    assert verify_poc.main(["v3"], token=bc.token_client(read_only=True)) == 3       # the older contract on request
    monkeypatch.delenv("CONTRACT_V4_ADDRESS")
    assert verify_poc.main([]) == 3                                   # and when ConsentSBTv4 is not configured


# ---- the failure modes of the coverage of every token (decision D25) ---------------------------------------------------

def test_check_of_one_token_after_its_revocation_fails_because_c_was_not_recomputed(onchain, tmp_path, capsys):
    """The check of one token at its mint never passes without recomputing c. Run late, after a revocation has deleted
    the opening, it fails: with the mint receipt, with the token number, and from the command line (exit code 1)."""
    from services import blockchain_service as bc
    from tools import verify_poc
    c, token = _issued()
    _revoked(c)
    events, consents = _ledger(c)
    assert consents[0]["commitment_opening"] is None and consents[0]["revoked"] is True
    reader = bc.token_client(read_only=True)
    late = (f"  [XX] token #{token}: c was not recomputed from the opening held in E (the opening was deleted with the "
            "revocation (Algorithm 6.4) before this check ran); this check must run before any revocation deletes the opening")
    (mint_row,) = [e for e in events if e["action"] == "ONCHAIN_MINT"]
    mint = reader.w3.eth.get_transaction_receipt(mint_row["tx_hash"])
    # the receipt with its ONCHAIN_MINT row (a receipt without its row fails on that alone), or the token number: the
    # revocation also deleted the link to the token
    for given in ({"mint": mint, "mint_row": mint_row}, {"n": token}):
        lines, summary = [], {}
        assert verify_poc.verify_token(reader, consents[0], out=lines.append, summary=summary, **given) is False
        assert late in lines and lines[-1] == "RESULT: SOME CHECKS FAILED" and lines[-2].endswith(" checks, 1 failed")
        assert not any("at the closing" in line for line in lines)
        assert not any("[OK] approvals" in line for line in lines)              # the count is not a check without the opening
        assert summary["passed"] is False and summary["token"]["recomputed"] is None
        assert (summary["token"]["ok"], summary["token"]["status"]) == (False, "FAILED")
        assert summary["not_recomputed"] == [{"consent_id": c.consent_id, "token": token, "why": verify_poc.NOT_RECOMPUTED_LATE}]
    path = tmp_path / "late.json"
    assert verify_poc.main(["token", c.consent_id, "--json", str(path)], token=reader, events=events, consents=consents) == 1
    out = capsys.readouterr().out
    assert late in out.splitlines() and out.rstrip().endswith("RESULT: SOME CHECKS FAILED")
    with open(path) as f:
        written = json.load(f)
    assert written["passed"] is False and written["token"]["ok"] is False and written["token"]["recomputed"] is None


def test_token_on_the_contract_that_E_names_no_consent_for_fails_the_run(onchain, tmp_path, capsys):
    """The tokens of the contract are 1 to consentCount, and the result is reported for every token of the final run
    (decision D25). A token that E names no consent for (no ONCHAIN_MINT row and no record) is a failed check: the final
    run is made on fresh contracts (decision D18: all four deployed again, tokens from #1), so such a token was minted
    outside the system. The closing statement still says how many of the tokens on the contract were recomputed, names
    the token with an [XX] line and the reason, the JSON gives it the status FAILED, and the run ends with SOME CHECKS
    FAILED and exit code 1. "(every token)" is printed only when every token of the contract was recomputed."""
    from services import blockchain_service as bc
    from tools import verify_poc
    first, first_token = _issued()
    second, second_token = _issued()
    assert bc.token_client(read_only=True).consent_count() == 2
    events, consents = _ledger(first)                                 # E names the first consent only
    lines, summary = [], {}
    ok = verify_poc.verify_v4(bc.token_client(read_only=True), events, consents, bc.verifier_client(read_only=True),
                              out=lines.append, summary=summary)
    assert ok is False and lines[-1] == "RESULT: SOME CHECKS FAILED"
    at = lines.index("Commitments recomputed from the opening held in E: 1 of the 2 tokens on the contract")
    assert lines[at + 1] == (f"  [XX] token #{second_token}: not recomputed: E names no consent for this token (no ONCHAIN_MINT "
                             "row and no record), so no consent the guardians signed can be compared with it")
    assert [line for line in lines if "[XX]" in line] == [lines[at + 1]]          # the only failed check of the run
    assert not any("(every token)" in line for line in lines)
    assert summary["consent_count"] == 2 and [t["token"] for t in summary["tokens"]] == [first_token, second_token]
    named, unnamed = summary["tokens"]
    assert (named["consent_id"], named["status"], named["ok"]) == (first.consent_id, "PASSED", True)
    assert (unnamed["consent_id"], unnamed["status"], unnamed["ok"], unnamed["recomputed"]) == (None, "FAILED", False, None)
    assert unnamed["not_recomputed_because"] == verify_poc.NOT_RECOMPUTED_NOT_NAMED
    assert summary["not_recomputed"] == [{"consent_id": None, "token": second_token, "why": verify_poc.NOT_RECOMPUTED_NOT_NAMED}]
    assert (summary["passed"], summary["failed"], summary["result"]) == (False, 1, "SOME CHECKS FAILED")
    # from the command line: exit code 1, and the token in the JSON with the status FAILED
    path = tmp_path / "closing.json"
    assert verify_poc.main(["--json", str(path)], token=bc.token_client(read_only=True), verifier=bc.verifier_client(read_only=True),
                           events=events, consents=consents) == 1
    out = capsys.readouterr().out.splitlines()
    assert out[-1] == "RESULT: SOME CHECKS FAILED" and lines[at + 1] in out
    with open(path) as f:
        written = json.load(f)
    assert written["passed"] is False and [(t["token"], t["status"]) for t in written["tokens"]] == [(first_token, "PASSED"), (second_token, "FAILED")]
    # E names both: every token of the contract, and the run passes
    ok, lines = _run(onchain, *_ledger(first, second))
    assert ok is True and "Commitments recomputed from the opening held in E: 2 of the 2 tokens on the contract (every token)" in lines


def test_revoked_record_whose_guardians_threshold_and_approvals_were_replaced_is_not_reported_as_verified(onchain):
    """After a revocation the opening is gone, and with it what binds the G and the N of the record to c. A record
    rewritten after the revocation (one new guardian, N = 1, that guardian's signature over the c of the token) is
    counted as information only: no approval line is a check, the approvals are not bound to the commitment, and the
    token is "not recomputed", never passed, in the text and in the JSON. The record as the revocation leaves it holds no
    signature of an approval over c (decision D16), so its count finds none, and the line says why."""
    from services import blockchain_service as bc, commitment_service as cs, identity_service as ids
    from tools import verify_poc
    c, token = _issued()
    _revoked(c)
    events, consents = _ledger(c)
    on_token = cs.commitment_hex(bc.token_client(read_only=True).consent_of(token)["commitment"])
    forged = copy.deepcopy(consents)
    fake = "did:parent:F"
    signature, address = ids.sign_consent_v2(fake, c.consent_id, on_token)
    forged[0].update(guardian_dids=[fake], threshold=1, signatures=[fake],
                     signature_data={fake: {"scheme": "EIP-712", "version": 2, "signer": address, "signature": signature}})
    deleted = ("the revocation deleted the signatures of the approvals over c with the link to the token (Algorithm 6.4, "
               "decision D16), and the ledger keeps them in its SIGN_CONSENT rows")
    unbound = "G and N are those of the record and are not bound to c without the opening"
    for rows, approvers, count in ((consents, [], f"0 of N=2 recorded approvals verify (none; not verified: {', '.join(G)}) -> "
                                                 f"REJECTED, APPROVAL-NOT-VERIFIED; {deleted}"),
                                   (forged, [fake], f"1 of N=1 recorded approvals verify ({fake}) -> THRESHOLD-MET; {unbound}")):
        lines, summary = [], {}
        ok = verify_poc.verify_v4(bc.token_client(read_only=True), events, rows, bc.verifier_client(read_only=True),
                                  out=lines.append, summary=summary)
        assert ok is True and not any("[OK] approvals" in line or "[XX] approvals" in line for line in lines)
        assert f"  [--] not a check: approvals over the commitment on the token: {count}" in lines
        (result,) = summary["tokens"]
        assert result["approvals"]["bound_to_commitment"] is False and result["approvals"]["checked"] is False
        assert result["approvals"]["ok"] is None and result["approvals"]["counted"] == list(approvers)
        assert (result["recomputed"], result["ok"], result["status"]) == (None, None, "NOT RECOMPUTED")
        assert summary["not_recomputed"] == [{"consent_id": c.consent_id, "token": token, "why": verify_poc.NOT_RECOMPUTED_REVOKED}]
        # the check at the mint, run on this record, fails: it cannot recompute c
        assert verify_poc.verify_token(bc.token_client(read_only=True), rows[0], n=token, out=[].append) is False


# ---- the check of one token: what it was checked against, and the block of its mint ------------------------------------

def test_json_of_one_token_names_the_contract_the_chain_and_the_head_block_and_never_the_rpc_url(onchain, monkeypatch, tmp_path, capsys):
    """Token mode: the JSON says which contract the token was checked against: the address of the consent contract, the
    chainId of the chain read (w3.eth.chain_id) and its head block. It never holds the RPC URL, which can carry the key
    of an RPC provider: not for a token checked, not for a consent without a record, not in the summary of
    verify_token. The URL set here is a made-up one that looks like a provider URL with a key in it."""
    from services import blockchain_service as bc
    from tools import verify_poc
    c, token = _issued()
    events, consents = _ledger(c)
    keyed = "https://sepolia.provider.invalid/v3/made-up-key-of-this-test"
    monkeypatch.setenv("RPC_URL", keyed)                              # read by the client when it is made; nothing connects to it
    reader = bc.token_client(read_only=True)
    assert reader.rpc == keyed                                        # the client holds the URL: the JSON must not
    for argv, code in ((["token", c.consent_id], 0), (["token", "no-such-consent"], 1)):
        path = tmp_path / f"{argv[1]}.json"
        assert verify_poc.main(argv + ["--json", str(path)], token=reader, events=events, consents=consents) == code
        assert keyed not in capsys.readouterr().out
        text = path.read_text()
        written = json.loads(text)
        assert written["mode"] == "token"
        assert (written["consent_contract"], written["chain_id"], written["head_block"]) == (
            reader.address, onchain.w3.eth.chain_id, onchain.w3.eth.block_number)
        assert "rpc" not in written and keyed not in text and "made-up-key" not in text
    summary = {}
    assert verify_poc.verify_token(reader, consents[0], n=token, out=[].append, summary=summary) is True
    assert (summary["consent_contract"], summary["chain_id"], summary["head_block"]) == (
        reader.address, onchain.w3.eth.chain_id, onchain.w3.eth.block_number)
    assert "rpc" not in summary and keyed not in json.dumps(summary, default=str)


def test_closing_run_names_the_rpc_endpoint_by_its_scheme_and_host_only(onchain, monkeypatch, tmp_path, capsys):
    """The closing run names the endpoint it read on its first line, and the final-run tool keeps that text as evidence
    (verification/verify_poc.txt). The path and the query of a provider URL can hold its key, so the line, the JSON and
    every error text name the scheme and the host only (services/safe_text). The URL set here is a made-up one."""
    from services import blockchain_service as bc
    from tools import verify_poc
    c, _ = _issued()
    events, consents = _ledger(c)
    keyed = "https://sepolia.provider.invalid/v3/made-up-key-of-this-test?apikey=made-up-query-key"
    monkeypatch.setenv("RPC_URL", keyed)                              # read by the client when it is made; nothing connects to it
    reader, verifier = bc.token_client(read_only=True), bc.verifier_client(read_only=True)
    assert reader.rpc == keyed
    path = tmp_path / "closing.json"
    assert verify_poc.main(["--json", str(path)], token=reader, verifier=verifier, events=events, consents=consents) == 0
    out = capsys.readouterr().out
    assert [line for line in out.splitlines() if line.startswith("RPC ")][0].startswith(
        f"RPC https://sepolia.provider.invalid | chainId {onchain.w3.eth.chain_id} | head block ")
    text = path.read_text()
    assert json.loads(text)["rpc"] == "https://sepolia.provider.invalid"
    assert "made-up" not in out and "made-up" not in text and keyed not in out + text


def test_mint_receipt_in_another_block_than_its_ledger_row_fails_the_token(onchain, tmp_path, capsys):
    """Token mode, as check 1 of the closing run: the block of the mint receipt is compared with the block_number of its
    ONCHAIN_MINT row in the ledger. The same block passes. Another block, or a row that names no block or a value that
    is not a block number, is a failed check: the token is FAILED in the JSON, although its c was recomputed, and the
    command ends with exit code 1. The JSON of the token records the comparison. A receipt given without its ledger
    row cannot be compared with E: that is a failed check as well (it passed with mint.ok null before; a case the tool
    cannot confirm fails), and the JSON says that no row was compared."""
    from services import blockchain_service as bc
    from tools import verify_poc
    c, token = _issued()
    events, consents = _ledger(c)
    reader = bc.token_client(read_only=True)
    (mint_row,) = [e for e in events if e["action"] == "ONCHAIN_MINT"]
    mint = reader.w3.eth.get_transaction_receipt(mint_row["tx_hash"])
    lines, summary = [], {}
    assert verify_poc.verify_token(reader, consents[0], mint=mint, mint_row=mint_row, out=lines.append, summary=summary) is True
    assert lines[0] == (f"  [OK] Consent {c.consent_id}: mint {mint_row['tx_hash']} block {mint['blockNumber']} "
                        f"(ledger {mint_row['block_number']}) SUCCESS")
    assert summary["token"]["mint"] == {"tx_hash": mint_row["tx_hash"], "found": True, "to": reader.address,
                                        "block": mint["blockNumber"], "status": 1, "ledger_block": mint_row["block_number"], "ok": True}
    assert (summary["token"]["status"], summary["passed"]) == ("PASSED", True)
    for ledger_block in (mint_row["block_number"] + 1, None, "not a block", float(mint_row["block_number"]) + 0.9,
                         f"{mint_row['block_number']}.9", True, "9" * 5000):  # a value that is no block fails, no traceback
        lines, summary = [], {}
        assert verify_poc.verify_token(reader, consents[0], mint=mint, mint_row=dict(mint_row, block_number=ledger_block),
                                       out=lines.append, summary=summary) is False
        assert lines[0] == (f"  [XX] Consent {c.consent_id}: mint {mint_row['tx_hash']} block {mint['blockNumber']} "
                            f"(ledger {ledger_block}) SUCCESS")
        assert [line for line in lines if "[XX]" in line] == [lines[0]]          # every other check of the token passes
        assert summary["token"]["recomputed"] is True and summary["not_recomputed"] == []
        assert (summary["token"]["status"], summary["token"]["ok"]) == ("FAILED", False)
        assert (summary["token"]["mint"]["ok"], summary["token"]["mint"]["ledger_block"]) == (False, ledger_block)
        assert (summary["passed"], summary["result"]) == (False, "SOME CHECKS FAILED")
    # the receipt without its ONCHAIN_MINT row: nothing of E to compare it with, so the line fails and the token with it
    lines, summary = [], {}
    assert verify_poc.verify_token(reader, consents[0], mint=mint, out=lines.append, summary=summary) is False
    assert [line for line in lines if "[XX]" in line] == [
        f"  [XX] Consent {c.consent_id}: mint {mint_row['tx_hash']} block {mint['blockNumber']}: a mint receipt without its "
        "ONCHAIN_MINT row in E cannot be compared"]
    assert summary["token"]["recomputed"] is True and (summary["token"]["status"], summary["passed"]) == ("FAILED", False)
    assert (summary["token"]["mint"]["ok"], summary["token"]["mint"]["ledger_block"]) == (False, None)
    assert lines[-1] == "RESULT: SOME CHECKS FAILED"
    # from the command line the row is taken from the ledger: exit code 1 and the token FAILED in the JSON
    moved = copy.deepcopy(events)
    [e for e in moved if e["action"] == "ONCHAIN_MINT"][0]["block_number"] += 1
    path = tmp_path / "moved.json"
    assert verify_poc.main(["token", c.consent_id, "--json", str(path)], token=reader, events=moved, consents=consents) == 1
    assert capsys.readouterr().out.rstrip().endswith("RESULT: SOME CHECKS FAILED")
    written = json.loads(path.read_text())
    assert written["passed"] is False and (written["token"]["status"], written["token"]["ok"]) == ("FAILED", False)
    assert (written["token"]["mint"]["ok"], written["token"]["mint"]["ledger_block"]) == (False, mint_row["block_number"] + 1)


def test_mint_row_whose_transaction_is_not_on_the_chain_fails_the_token(onchain, tmp_path, capsys):
    """Token mode, as check 1 of the closing run: every ONCHAIN_MINT row of the consent that names a transaction is
    checked. A row whose transaction is not on the chain is a failed check that names the row and the error, although
    the record still names the token and its c is recomputed: the command ends with exit code 1, the token is FAILED in
    the JSON, and token.mint says that the transaction of the row was not found. The closing run on the same E fails on
    the same row."""
    from services import blockchain_service as bc
    from tools import verify_poc
    c, token = _issued()
    events, consents = _ledger(c)
    reader = bc.token_client(read_only=True)
    unknown = copy.deepcopy(events)
    (mint_row,) = [e for e in unknown if e["action"] == "ONCHAIN_MINT"]
    mint_row["tx_hash"] = "0x" + "ab" * 32                            # a transaction that is not on the chain
    path = tmp_path / "unknown.json"
    assert verify_poc.main(["token", c.consent_id, "--json", str(path)], token=reader, events=unknown, consents=consents) == 1
    out = capsys.readouterr().out.splitlines()
    assert out[-1] == "RESULT: SOME CHECKS FAILED"
    (failed,) = [line for line in out if "[XX]" in line]
    assert failed.startswith(f"  [XX] Consent {c.consent_id}: ONCHAIN_MINT {mint_row['tx_hash']} "
                             f"(ledger {mint_row['block_number']}) NOT FOUND: ")
    assert any("[OK] commitment recomputed from the opening held in E" in line for line in out)    # the token the record names
    written = json.loads(path.read_text())
    assert (written["passed"], written["result"]) == (False, "SOME CHECKS FAILED")
    assert (written["token"]["token"], written["token"]["recomputed"]) == (token, True)
    assert (written["token"]["status"], written["token"]["ok"]) == ("FAILED", False)
    assert written["token"]["mint"] == {"tx_hash": mint_row["tx_hash"], "found": False, "to": None, "block": None,
                                        "status": None, "ledger_block": mint_row["block_number"], "ok": False}
    ok, lines = _run(onchain, unknown, consents)                      # the closing run on the same E
    assert ok is False and any(line.startswith(f"  [XX] ONCHAIN_MINT    {mint_row['tx_hash']} NOT FOUND") for line in lines)


def _reverted_call(chain, token):
    """A transaction to the consent contract that reverts (a revocation of a token that does not exist, from an account
    that is not the owner), mined with the status 0: the receipt of a failed mint as the ledger could name it."""
    sender = chain.w3.eth.accounts[0]
    call = token.contract.functions.revoke(999).build_transaction(
        {"from": sender, "gas": 300000, "gasPrice": chain.w3.eth.gas_price, "nonce": chain.w3.eth.get_transaction_count(sender)})
    sent = chain.w3.eth.send_transaction({"from": sender, "to": token.address, "data": call["data"], "gas": 300000})
    receipt = chain.w3.eth.get_transaction_receipt(sent)
    assert receipt["status"] == 0
    return receipt


def test_mint_row_that_reverted_fails_the_token_alone_or_beside_the_mint_that_succeeded(onchain, tmp_path, capsys):
    """Token mode, as check 1 of the closing run: an ONCHAIN_MINT row of the consent whose transaction reverted fails the
    token. Alone, it is the mint the token is checked with and its status fails it (and its receipt carries no
    ConsentIssued event); beside the mint that succeeded, the token is checked with the one that succeeded and the
    reverted row has a failed line of its own. Both end with exit code 1 and the token FAILED in the JSON, which lists
    every ONCHAIN_MINT row of the consent with its outcome."""
    from services import blockchain_service as bc
    from tools import verify_poc
    c, token = _issued()
    events, consents = _ledger(c)
    reader = bc.token_client(read_only=True)
    reverted = _reverted_call(onchain, reader)
    tx, block = onchain.Web3.to_hex(reverted["transactionHash"]), int(reverted["blockNumber"])
    (good,) = [e for e in events if e["action"] == "ONCHAIN_MINT"]
    alone = copy.deepcopy(events)
    [e for e in alone if e["action"] == "ONCHAIN_MINT"][0].update(tx_hash=tx, block_number=block)
    path = tmp_path / "alone.json"
    assert verify_poc.main(["token", c.consent_id, "--json", str(path)], token=reader, events=alone, consents=consents) == 1
    out = capsys.readouterr().out.splitlines()
    assert out[-1] == "RESULT: SOME CHECKS FAILED"
    assert f"  [XX] Consent {c.consent_id}: mint {tx} block {block} (ledger {block}) REVERTED" in out
    assert f"  [XX] Consent {c.consent_id}: the mint receipt it was given carries no ConsentIssued event of {reader.address}" in out
    written = json.loads(path.read_text())
    assert (written["token"]["token"], written["token"]["recomputed"]) == (token, True)        # the token the record names
    assert (written["token"]["status"], written["passed"]) == ("FAILED", False)
    assert (written["token"]["mint"]["tx_hash"], written["token"]["mint"]["status"], written["token"]["mint"]["ok"]) == (tx, 0, False)
    assert written["token"]["mint_rows"] == [written["token"]["mint"]]
    # the reverted row before the mint that succeeded: the token is checked with the mint that succeeded
    both = copy.deepcopy(events)
    at = [i for i, e in enumerate(both) if e["action"] == "ONCHAIN_MINT"][0]
    both.insert(at, dict(copy.deepcopy(good), event_id="reverted-mint", tx_hash=tx, block_number=block, result="FAILED"))
    path = tmp_path / "both.json"
    assert verify_poc.main(["token", c.consent_id, "--json", str(path)], token=reader, events=both, consents=consents) == 1
    out = capsys.readouterr().out.splitlines()
    failed = [line for line in out if "[XX]" in line]
    assert failed == [f"  [XX] Consent {c.consent_id}: ONCHAIN_MINT {tx} block {block} (ledger {block}) REVERTED to {reader.address}"]
    assert f"  [OK] Consent {c.consent_id}: mint {good['tx_hash']} block {good['block_number']} (ledger {good['block_number']}) SUCCESS" in out
    assert any(line.endswith("== commitment of the ConsentIssued event") and "[OK]" in line for line in out)
    written = json.loads(path.read_text())
    assert (written["token"]["status"], written["passed"]) == ("FAILED", False)
    assert (written["token"]["mint"]["tx_hash"], written["token"]["mint"]["ok"]) == (good["tx_hash"], True)
    assert [(m["tx_hash"], m["status"], m["ok"]) for m in written["token"]["mint_rows"]] == [(tx, 0, False), (good["tx_hash"], 1, True)]
    ok, lines = _run(onchain, both, consents)                         # the closing run fails on the same row
    assert ok is False and any(line.startswith(f"  [XX] ONCHAIN_MINT    {tx} block {block}") and "REVERTED" in line for line in lines)


def test_mint_of_another_consent_contract_is_not_a_mint_of_this_token(onchain, tmp_path, capsys):
    """A ConsentSBTv4 deployment other than the configured one (an older deployment, for instance) mints the same
    commitment to the same per-consent address. web3 decodes a ConsentIssued event in any receipt whatever contract
    emitted it, so the tool reads only the logs of the consent contract: given to verify_token, the receipt of the other
    deployment fails (it went to another contract and carries no ConsentIssued event of this one), with or without its
    ledger row. In the ledger, a row whose mint went to another contract is checked as in check 1, stated ([--]) and left
    out, and the token passes on its own mint."""
    from services import blockchain_service as bc
    from tools import verify_poc
    c, token = _issued()
    events, consents = _ledger(c)
    reader = bc.token_client(read_only=True)
    other, _ = onchain.v4.deploy_contract(onchain.w3, onchain.key, "ConsentSBTv4", onchain.stack["poseidon"])
    theirs = onchain.v4.ConsentContractV4(w3=onchain.w3, address=other, private_key=onchain.key)
    minted = theirs.mint_consent(consents[0]["token_address"], c.commitment)
    assert minted["status"] == 1 and minted["token_id"] == token                  # the same token number on the other contract
    receipt = onchain.w3.eth.get_transaction_receipt(minted["tx_hash"])
    assert verify_poc._issued_token(theirs, receipt)[0] == token and verify_poc._issued_token(reader, receipt) == (None, None)
    row = dict(copy.deepcopy([e for e in events if e["action"] == "ONCHAIN_MINT"][0]), tx_hash=minted["tx_hash"],
               block_number=minted["block_number"])
    for given in ({}, {"mint_row": row}):
        lines, summary = [], {}
        assert verify_poc.verify_token(reader, consents[0], mint=receipt, out=lines.append, summary=summary, **given) is False
        assert lines[0] == (f"  [XX] Consent {c.consent_id}: the mint receipt it was given went to {other}, not to the "
                            f"consent contract {reader.address}")
        assert lines[1] == f"  [XX] Consent {c.consent_id}: the mint receipt it was given carries no ConsentIssued event of {reader.address}"
        assert (summary["token"]["status"], summary["token"]["mint"]["to"], summary["token"]["mint"]["ok"]) == ("FAILED", other, False)
    # the row of the other deployment in the ledger, before the mint of this token: stated and left out
    beside = copy.deepcopy(events)
    at = [i for i, e in enumerate(beside) if e["action"] == "ONCHAIN_MINT"][0]
    beside.insert(at, dict(row, event_id="other-deployment"))
    path = tmp_path / "beside.json"
    assert verify_poc.main(["token", c.consent_id, "--json", str(path)], token=reader, events=beside, consents=consents) == 0
    out = capsys.readouterr().out.splitlines()
    assert out[-1] == "RESULT: ALL CHECKS PASSED" and not any("[XX]" in line for line in out)
    assert (f"  [OK] Consent {c.consent_id}: ONCHAIN_MINT {minted['tx_hash']} block {minted['block_number']} "
            f"(ledger {minted['block_number']}) SUCCESS to {other}") in out
    assert f"  [--] Consent {c.consent_id}: the mint {minted['tx_hash']} went to another contract ({other}) - skipped" in out
    written = json.loads(path.read_text())
    assert (written["token"]["status"], written["token"]["mint"]["to"]) == ("PASSED", reader.address)
    assert [(m["to"], m.get("skipped")) for m in written["token"]["mint_rows"]] == [
        (other, "the mint went to another contract"), (reader.address, None)]


def test_error_of_the_chain_is_printed_without_the_rpc_url_in_token_mode(onchain, monkeypatch, tmp_path, capsys):
    """A connection error of web3 or requests can name the host of the RPC with its path, and the path of a provider URL
    can hold its key. The check of one token prints such an error without the URL, its path or its query, on the line
    that names the ONCHAIN_MINT row whose receipt could not be read. The URL set here is a made-up one."""
    from services import blockchain_service as bc
    from tools import verify_poc
    keyed = "https://sepolia.provider.invalid/v3/made-up-key-of-this-test?token=made-up-query"
    monkeypatch.setenv("RPC_URL", keyed)                              # read by the client when it is made; nothing connects to it
    c, _ = _issued()
    events, consents = _ledger(c)
    reader = bc.token_client(read_only=True)
    assert reader.rpc == keyed

    def unreachable(tx_hash):
        raise ConnectionError(f"HTTPSConnectionPool(host='sepolia.provider.invalid', port=443): Max retries exceeded with "
                              f"url: /v3/made-up-key-of-this-test?token=made-up-query (while reading {keyed})")
    monkeypatch.setattr(reader.w3.eth, "get_transaction_receipt", unreachable)
    path = tmp_path / "unreachable.json"
    assert verify_poc.main(["token", c.consent_id, "--json", str(path)], token=reader, events=events, consents=consents) == 1
    out = capsys.readouterr().out
    assert "made-up-key" not in out and "made-up-query" not in out and keyed not in out
    (failed,) = [line for line in out.splitlines() if "[XX]" in line]
    assert "ONCHAIN_MINT" in failed and "NOT FOUND: HTTPSConnectionPool(host='sepolia.provider.invalid', port=443)" in failed
    assert "made-up" not in path.read_text()
    assert verify_poc._error_text("plain error", None) == "plain error"


# ---- every case the tool cannot confirm fails ----------------------------------------------------------------------------

def test_block_number_of_a_ledger_row_is_an_int_or_a_string_of_digits_only():
    """A ledger row names its block as an int, or as a string of the digits 0 to 9. Any other value is not a block
    number and fails the comparison with the receipt: 7.9 and "7.9" are not cut down to block 7. A string of more
    digits than Python converts to an int (4300 by default) is no block either: int() refuses it with a ValueError,
    and the row fails its comparison instead of stopping the run."""
    from tools import verify_poc
    assert [verify_poc._ledger_block(value) for value in (7, "7", 0, "0", 12345678)] == [7, 7, 0, 0, 12345678]
    for value in (7.9, "7.9", 7.0, "7.0", True, False, None, "", " 7", "7 ", "-7", "+7", "0x7", "seven",
                  "٧", "²", [7], {"block": 7}, "9" * 5000):
        assert verify_poc._ledger_block(value) is None, value[:20] if isinstance(value, str) else value


def test_block_number_of_more_digits_than_python_converts_fails_its_row_in_the_closing_run_and_in_token_mode(onchain, tmp_path, capsys):
    """A ledger row whose block_number is a quoted string of 5000 digits is valid JSON in the row body, so the server can
    write it, and int() refuses it (Python converts at most 4300 digits to an int by default). It is no block number:
    in the closing run (check 1), and in token mode for the mint the token is checked with and for another mint row of
    the consent, the row is a failed line and the run ends with its RESULT line and exit code 1, never a traceback."""
    from services import blockchain_service as bc
    from tools import verify_poc
    long = "9" * 5000
    c, token = _issued()
    events, consents = _ledger(c)
    reader, verifier = bc.token_client(read_only=True), bc.verifier_client(read_only=True)
    (own,) = [e for e in events if e["action"] == "ONCHAIN_MINT"]
    tx, block = own["tx_hash"], own["block_number"]
    rows = copy.deepcopy(events)
    [e for e in rows if e["action"] == "ONCHAIN_MINT"][0]["block_number"] = long
    # the closing run: check 1 fails the row; the token is checked from its mint receipt all the same, and passes
    path = tmp_path / "closing.json"
    assert verify_poc.main(["--json", str(path)], token=reader, verifier=verifier, events=rows, consents=consents) == 1
    out = capsys.readouterr().out.splitlines()
    assert out[-1] == "RESULT: SOME CHECKS FAILED" and out[-2].endswith(" checks, 1 failed")
    assert [line for line in out if "[XX]" in line] == [
        f"  [XX] ONCHAIN_MINT    {tx} block {block} (ledger {long}) SUCCESS gas {onchain.w3.eth.get_transaction_receipt(tx)['gasUsed']} "
        f"to {reader.address}"]
    written = json.loads(path.read_text())
    assert written["passed"] is False and [(r["tx_hash"], r["ok"]) for r in written["receipts"]] == [(tx, False)]
    assert [(t["token"], t["status"]) for t in written["tokens"]] == [(token, "PASSED")]
    # token mode: the only mint row of the consent, the one the token is checked with
    path = tmp_path / "token.json"
    assert verify_poc.main(["token", c.consent_id, "--json", str(path)], token=reader, events=rows, consents=consents) == 1
    out = capsys.readouterr().out.splitlines()
    assert out[-1] == "RESULT: SOME CHECKS FAILED"
    assert [line for line in out if "[XX]" in line] == [f"  [XX] Consent {c.consent_id}: mint {tx} block {block} (ledger {long}) SUCCESS"]
    written = json.loads(path.read_text())
    assert (written["token"]["status"], written["token"]["recomputed"], written["token"]["mint"]["ok"]) == ("FAILED", True, False)
    # token mode: another mint row of the consent (the same mint written twice, the first time with that block): the
    # token is checked with the second, and the first fails its comparison with its receipt
    twice = copy.deepcopy(events)
    at = [i for i, e in enumerate(twice) if e["action"] == "ONCHAIN_MINT"][0]
    twice.insert(at, dict(copy.deepcopy(own), event_id="same-mint-long-block", block_number=long))
    path = tmp_path / "twice.json"
    assert verify_poc.main(["token", c.consent_id, "--json", str(path)], token=reader, events=twice, consents=consents) == 1
    out = capsys.readouterr().out.splitlines()
    assert out[-1] == "RESULT: SOME CHECKS FAILED"
    assert [line for line in out if "[XX]" in line] == [
        f"  [XX] Consent {c.consent_id}: ONCHAIN_MINT {tx} block {block} (ledger {long}) SUCCESS to {reader.address}"]
    written = json.loads(path.read_text())
    assert [(m["ledger_block"], m["ok"]) for m in written["token"]["mint_rows"]] == [(long, False), (block, True)]
    assert (written["token"]["status"], written["passed"]) == ("FAILED", False)


def test_extra_mint_row_that_names_the_token_of_another_consent_fails_the_check_of_one_token(onchain, tmp_path, capsys):
    """Token mode, as checks 2 of the closing run: an ONCHAIN_MINT row of the consent whose receipt went to this contract
    and succeeded is a mint of this contract, and the token its ConsentIssued event names is compared with the token
    that the record names. Consent A's ledger with an extra ONCHAIN_MINT row of consent B's token fails the check of A
    (exit code 1): before A's own mint the row is compared with the record and fails, after it the token is checked with
    it and A's opening does not recompute the commitment of B's token. A second row of A's own mint names A's token and
    passes. The closing run on the same E fails as well."""
    from services import blockchain_service as bc
    from tools import verify_poc
    a, ta = _issued()
    b, tb = _issued(scope=["Observation", "Medication"])
    events, consents = _ledger(a, b)
    reader = bc.token_client(read_only=True)
    own = [e for e in events if e["action"] == "ONCHAIN_MINT" and e["consent_id"] == a.consent_id][0]
    theirs = [e for e in events if e["action"] == "ONCHAIN_MINT" and e["consent_id"] == b.consent_id][0]
    extra = dict(copy.deepcopy(theirs), consent_id=a.consent_id, event_id="extra-mint-row")
    at = events.index(own)
    before = copy.deepcopy(events)
    before.insert(at, extra)
    path = tmp_path / "before.json"
    assert verify_poc.main(["token", a.consent_id, "--json", str(path)], token=reader, events=before, consents=consents) == 1
    out = capsys.readouterr().out.splitlines()
    assert out[-1] == "RESULT: SOME CHECKS FAILED"
    assert (f"  [OK] Consent {a.consent_id}: ONCHAIN_MINT {theirs['tx_hash']} block {theirs['block_number']} "
            f"(ledger {theirs['block_number']}) SUCCESS to {reader.address}") in out
    assert [line for line in out if "[XX]" in line] == [
        f"  [XX] Consent {a.consent_id}: ONCHAIN_MINT {theirs['tx_hash']}: its ConsentIssued event names token #{tb} | the "
        f"local record names SBT-{ta}"]
    written = json.loads(path.read_text())
    assert (written["passed"], written["token"]["token"], written["token"]["recomputed"]) == (False, ta, True)
    assert (written["token"]["status"], written["token"]["ok"]) == ("FAILED", False)
    assert [(m["tx_hash"], m.get("token"), m["ok"]) for m in written["token"]["mint_rows"]] == [
        (theirs["tx_hash"], tb, False), (own["tx_hash"], None, True)]
    # the extra row after A's own mint: the token is checked with it, and the record of A is not B's consent
    after = copy.deepcopy(events)
    after.insert(at + 1, extra)
    assert verify_poc.main(["token", a.consent_id, "--json", str(tmp_path / "after.json")], token=reader, events=after,
                           consents=consents) == 1
    out = capsys.readouterr().out.splitlines()
    assert out[-1] == "RESULT: SOME CHECKS FAILED"
    assert (f"  [OK] Consent {a.consent_id}: ONCHAIN_MINT {own['tx_hash']}: its ConsentIssued event names token #{ta} | the "
            f"local record names SBT-{ta}") in out
    assert any(line.startswith("  [XX] commitment recomputed from the opening held in E") for line in out)
    assert any(line.startswith(f"  [XX] the local record names token #{tb} ") for line in out)
    # a second row of A's own mint names A's token: compared with the record, it passes
    twice = copy.deepcopy(events)
    twice.insert(at, dict(copy.deepcopy(own), event_id="same-mint-again"))
    assert verify_poc.main(["token", a.consent_id, "--json", str(tmp_path / "twice.json")], token=reader, events=twice,
                           consents=consents) == 0
    out = capsys.readouterr().out.splitlines()
    assert out[-1] == "RESULT: ALL CHECKS PASSED"
    assert (f"  [OK] Consent {a.consent_id}: ONCHAIN_MINT {own['tx_hash']}: its ConsentIssued event names token #{ta} | the "
            f"local record names SBT-{ta}") in out
    assert _run(onchain, before, consents)[0] is False                # the closing run on the same E


def test_closing_statement_says_no_mint_row_confirmed_by_the_chain_when_E_holds_one_the_chain_does_not_confirm(onchain):
    """A revoked consent has lost the link to its token. When E still holds its ONCHAIN_MINT row but the chain does not
    confirm that transaction (not found, or reverted), no row of E that the chain confirms names the token: the closing
    statement fails the token and says so ("no ONCHAIN_MINT row confirmed by the chain and no record"), not that E holds
    no ONCHAIN_MINT row. With the row gone from E, the reason is that E holds no ONCHAIN_MINT row."""
    from services import blockchain_service as bc
    from tools import verify_poc
    c, token = _issued()
    _revoked(c)
    events, consents = _ledger(c)
    reader = bc.token_client(read_only=True)
    reverted = _reverted_call(onchain, reader)
    unconfirmed = ({"tx_hash": "0x" + "cd" * 32},                     # a transaction that is not on the chain
                   {"tx_hash": onchain.Web3.to_hex(reverted["transactionHash"]), "block_number": int(reverted["blockNumber"])})
    for change in unconfirmed:
        rows = copy.deepcopy(events)
        [e for e in rows if e["action"] == "ONCHAIN_MINT"][0].update(change)
        lines, summary = [], {}
        assert verify_poc.verify_v4(reader, rows, consents, bc.verifier_client(read_only=True), out=lines.append,
                                    summary=summary) is False
        assert (f"  [XX] token #{token}: not recomputed: E names no consent for this token (no ONCHAIN_MINT row confirmed by "
                "the chain and no record), so no consent the guardians signed can be compared with it") in lines
        assert not any(verify_poc.NOT_RECOMPUTED_NOT_NAMED in line for line in lines)
        assert summary["not_recomputed"] == [{"consent_id": None, "token": token, "why": verify_poc.NOT_RECOMPUTED_NOT_CONFIRMED}]
        assert [(t["token"], t["status"]) for t in summary["tokens"]] == [(token, "FAILED")]
    # no ONCHAIN_MINT row in E at all: the reason is that E holds none
    rows = [e for e in events if e["action"] != "ONCHAIN_MINT"]
    lines, summary = [], {}
    assert verify_poc.verify_v4(reader, rows, consents, bc.verifier_client(read_only=True), out=lines.append, summary=summary) is False
    assert summary["not_recomputed"] == [{"consent_id": None, "token": token, "why": verify_poc.NOT_RECOMPUTED_NOT_NAMED}]
    # the row confirmed by the chain: the token is checked from its mint, stated as not recomputed, and the run passes
    assert _run(onchain, events, consents)[0] is True


def test_token_named_only_by_a_record_without_a_mint_row_that_cannot_be_recomputed_fails_the_run(onchain, tmp_path, capsys):
    """A token of the contract that only a local record names (token_id and token_address kept), with no ONCHAIN_MINT
    row in E, and whose c that record does not recompute fails the closing run: nothing that the chain confirms ties a
    consent to it, and without the recomputation no consent the guardians signed can be compared with it (as for a
    token that E names no consent for, decision D25). The case: a token minted outside the run and revoked on chain,
    and a record written for it as a revoked consent whose opening is gone. Records that name their token without a
    mint row but recompute c (consents recorded from the chain, Sync) still pass."""
    from services import blockchain_service as bc
    from tools import verify_poc
    a, ta = _issued()
    b, tb = _issued(scope=["Observation", "Medication"])            # stands for a token minted outside the run
    events, records = _ledger(a, b)
    synced = [e for e in events if e["action"] != "ONCHAIN_MINT"]     # both recorded from the chain, c recomputed
    ok, lines = _run(onchain, synced, records)
    assert ok is True and f"Consent {b.consent_id} -> token #{tb} (no mint transaction in the ledger)" in lines
    bc.token_client().revoke(tb)                                      # the outside token, revoked on chain
    events = [e for e in events if e.get("consent_id") == a.consent_id]          # E holds the rows of A only
    forged = copy.deepcopy(records)
    record = [r for r in forged if r["consent_id"] == b.consent_id][0]
    record.update(revoked=True, commitment_opening=None, commitment=None)         # the token_id and the address kept
    assert record["token_id"] == f"SBT-{tb}" and record["token_address"]
    lines, summary = [], {}
    assert verify_poc.verify_v4(bc.token_client(read_only=True), events, forged, bc.verifier_client(read_only=True),
                                out=lines.append, summary=summary) is False
    assert lines[-1] == "RESULT: SOME CHECKS FAILED"
    why = f"{verify_poc.NOT_RECOMPUTED_RECORD_ONLY} ({verify_poc.NOT_RECOMPUTED_REVOKED})"
    assert [line for line in lines if "[XX]" in line] == [
        f"  [XX] token #{tb} of consent {b.consent_id}: not recomputed: {why}, so no consent the guardians signed can be "
        "compared with it"]
    assert any(line.endswith("revocation state: chain revoked=True checkValid=False | local revoked=True") for line in lines)
    # the closing statement names it as well, as information, and says that the token failed: the [--] marker is not
    # its result
    assert (f"  [--] token #{tb} of consent {b.consent_id}: not recomputed: {why}; the token FAILED (its failed check is "
            "above)") in lines
    (result,) = [t for t in summary["tokens"] if t["token"] == tb]
    assert (result["consent_id"], result["recomputed"], result["ok"], result["status"]) == (b.consent_id, None, False, "FAILED")
    assert result["not_recomputed_because"] == why
    assert summary["not_recomputed"] == [{"consent_id": b.consent_id, "token": tb, "why": why}]
    path = tmp_path / "record_only.json"
    assert verify_poc.main(["--json", str(path)], token=bc.token_client(read_only=True), verifier=bc.verifier_client(read_only=True),
                           events=events, consents=forged) == 1
    assert capsys.readouterr().out.rstrip().endswith("RESULT: SOME CHECKS FAILED")
    written = json.loads(path.read_text())
    assert written["passed"] is False and [(t["token"], t["status"]) for t in written["tokens"]] == [(ta, "PASSED"), (tb, "FAILED")]


def test_error_of_the_chain_in_the_closing_run_is_printed_without_the_rpc_url(onchain, monkeypatch, tmp_path, capsys):
    """The closing run names the endpoint by its scheme and host only, on its first line and in its JSON, and prints the
    text of an error of the chain (the receipt of a ledger row in check 1, a verification in check 5) without the URL,
    its path or its query, also when the URL is known to the clients alone and not to the RPC_URL setting. The URL set
    here is a made-up one with a key in its path and in its query."""
    from services import blockchain_service as bc
    from tools import verify_poc
    keyed = "https://sepolia.provider.invalid/v3/made-up-key-of-this-test?apikey=made-up-query-key"
    monkeypatch.setenv("RPC_URL", keyed)                              # read by the clients when they are made; nothing connects to it
    _mock_verifier(onchain, monkeypatch)
    c, _ = _issued()
    _granted(c)
    events, consents = _ledger(c)
    reader, verifier = bc.token_client(read_only=True), bc.verifier_client(read_only=True)
    assert reader.rpc == verifier.rpc == keyed
    monkeypatch.delenv("RPC_URL")                                     # the clients alone hold the URL now

    def unreachable(tx_hash):
        raise ConnectionError("HTTPSConnectionPool(host='sepolia.provider.invalid', port=443): Max retries exceeded with "
                              "url: /v3/made-up-key-of-this-test?apikey=made-up-query-key")
    monkeypatch.setattr(reader.w3.eth, "get_transaction_receipt", unreachable)
    path = tmp_path / "unreachable.json"
    assert verify_poc.main(["--json", str(path)], token=reader, verifier=verifier, events=events, consents=consents) == 1
    out = capsys.readouterr().out
    text = path.read_text()
    assert "made-up" not in out and "made-up" not in text and "/v3/" not in out + text
    assert [line for line in out.splitlines() if line.startswith("RPC ")][0].startswith("RPC https://sepolia.provider.invalid | chainId ")
    assert json.loads(text)["rpc"] == "https://sepolia.provider.invalid"
    failed = [line for line in out.splitlines() if "[XX]" in line]
    assert any(line.startswith("  [XX] ONCHAIN_MINT ") and "NOT FOUND: HTTPSConnectionPool(host='sepolia.provider.invalid', "
               "port=443)" in line for line in failed)
    assert any(line.startswith("  [XX] DATA_ACCESS ") and "NOT FOUND: HTTPSConnectionPool(host='sepolia.provider.invalid', "
               "port=443)" in line for line in failed)
    assert out.rstrip().endswith("RESULT: SOME CHECKS FAILED")


def test_error_of_the_chain_that_stops_a_run_fails_it_without_the_rpc_url_and_without_a_traceback(onchain, monkeypatch, tmp_path, capsys):
    """The closing run reads the chain before its checks (the chainId, the head block, consentCount, the code and the
    owner of the contracts), and token mode reads the chainId and the head block. An error of the chain there, or in a
    later call, stops the run: it must fail the run, never pass it, and print no traceback, since the text of a requests
    error names the RPC URL ("Max retries exceeded with url: /v3/<key>", or "401 Client Error: ... for url:
    https://<host>/v3/<key>" for a wrong or expired key). The run prints one failed line with the text of the error
    without the URL and then the RESULT line, ends with exit code 1, and its JSON holds the error and, in the closing
    run, the endpoint by its scheme and host only. E that cannot be read (a row body whose integer has more digits than
    Python converts) stops the run in the same way. The URL here is a made-up one with a key in its path and in its
    query, known to the clients alone (RPC_URL removed after they are made)."""
    import sqlite3
    import requests
    from database import db
    from services import blockchain_service as bc
    from tools import verify_poc
    keyed = "https://sepolia.provider.invalid/v3/made-up-key-of-this-test?apikey=made-up-query-key"
    monkeypatch.setenv("RPC_URL", keyed)                              # read by the clients when they are made; nothing connects to it
    c, _ = _issued()
    events, consents = _ledger(c)
    reader, verifier = bc.token_client(read_only=True), bc.verifier_client(read_only=True)
    assert reader.rpc == verifier.rpc == keyed
    monkeypatch.delenv("RPC_URL")                                     # the clients alone hold the URL now
    stopped_by = "  [XX] the run could not be completed: "

    def stopped(argv, name, **given):
        path = tmp_path / f"{name}.json"
        given = dict({"events": events, "consents": consents}, **given)
        assert verify_poc.main(argv + ["--json", str(path)], token=reader, verifier=verifier, **given) == 1
        captured = capsys.readouterr()
        text = path.read_text()
        for written in (captured.out, captured.err, text):
            assert "made-up" not in written and "/v3/" not in written and "Traceback" not in written
        out = captured.out.splitlines()
        assert out[-1] == "RESULT: SOME CHECKS FAILED"
        (failed,) = [line for line in out if "[XX]" in line]
        assert failed == out[-2] and failed.startswith(stopped_by)
        result = json.loads(text)
        assert (result["passed"], result["result"], result["completed"]) == (False, "SOME CHECKS FAILED", False)
        assert result["error"] == failed[len(stopped_by):] and result["consent_contract"] == reader.address
        return failed, result

    errors = (requests.exceptions.ConnectionError("HTTPSConnectionPool(host='sepolia.provider.invalid', port=443): Max "
                                                  "retries exceeded with url: /v3/made-up-key-of-this-test?apikey=made-up-query-key"),
              requests.exceptions.HTTPError(f"401 Client Error: Unauthorized for url: {keyed}"))
    for error in errors:
        kind = type(error).__name__

        def fail(*args, **kwargs):
            raise error
        # the closing run: consentCount, read for its header
        with monkeypatch.context() as m:
            m.setattr(reader, "consent_count", fail)
            failed, result = stopped([], f"count_{kind}")
        assert failed.startswith(f"{stopped_by}{kind}: ") and "sepolia.provider.invalid" in failed
        assert (result["mode"], result["rpc"]) == ("closing", "https://sepolia.provider.invalid")
        # the chainId of the chain read, the first read of both modes
        for argv, mode in (([], "closing"), (["token", c.consent_id], "token")):
            with monkeypatch.context() as m:
                m.setattr(type(reader.w3.eth), "chain_id", property(fail))
                failed, result = stopped(argv, f"chain_id_{kind}_{mode}")
            assert failed.startswith(f"{stopped_by}{kind}: ") and result["mode"] == mode
            if mode == "token":                                       # the JSON of token mode never names the endpoint
                assert result["consent_id"] == c.consent_id and "rpc" not in result
    # E that cannot be read: json.loads refuses an integer of more digits than Python converts, before any check
    database = tmp_path / "unreadable.db"
    monkeypatch.setenv("HALAH_DB_PATH", str(database))
    assert db.all_rows("audit") == []                                 # the tables are made
    with sqlite3.connect(database) as conn:
        conn.execute("INSERT INTO audit (event_id, ts, body) VALUES (?, ?, ?)", ("long", "", '{"block_number": ' + "9" * 5000 + "}"))
    conn.close()
    failed, result = stopped([], "unreadable", events=None, consents=None)
    assert failed.startswith(f"{stopped_by}ValueError: ") and result["mode"] == "closing"
    # the same E read without the chain error passes: what stopped the runs above was the error alone
    assert verify_poc.main(["--json", str(tmp_path / "read.json")], token=reader, verifier=verifier, events=events,
                           consents=consents) == 0
