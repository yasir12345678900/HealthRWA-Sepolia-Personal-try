"""The independent verification tool (tools/verify_poc.py) on the verification of a decision proof: the transaction
that a DATA_ACCESS row names as its proof reference must have gone to the decision verifier of the configuration, and
the proof read back from that transaction must hold against the Groth16 verifier behind it. Every GRANTED row names a
verification transaction, or it fails (Chapter 7, point 5(b)), the public inputs of its ConsentVerified event are those
of the row, and the requester's signature kept in E beside the nonce
of the tag must recover to the key bound to the requester identifier over the public inputs of the ConsentVerified
event and the request of the row (Chapter 7, point 5(a); decision D25).

The chain is an in-memory EVM with the real bytecode of blockchain/abi (no network, no Sepolia). The fixtures and the
helpers are those of tests/test_verify_poc_v4.py. The granted request of these tests is verified by a wrapper whose
Groth16 verifier is MockDecisionVerifier, which proves nothing."""
import copy
from test_verify_poc_v4 import CLINICIAN, base, onchain, treated, _granted, _issued, _ledger, _mock_verifier, _run      # fixtures and helpers


def test_verification_that_went_to_another_contract_than_the_configured_verifier_fails(onchain, monkeypatch):
    from services import blockchain_service as bc
    from tools import verify_poc
    configured = bc.verifier_client                                   # the decision verifier that the settings name
    wrapper = _mock_verifier(onchain, monkeypatch)                    # the request is verified by another contract
    c, _ = _issued()
    out = _granted(c)
    events, consents = _ledger(c)
    assert _run(onchain, events, consents)[0] is True                 # read with the contract that verified, the ledger passes
    lines = []
    reader = configured(read_only=True)
    assert reader.address.lower() == onchain.stack["verifier"].lower() != wrapper.lower()
    ok = verify_poc.verify_v4(bc.token_client(read_only=True), events, consents, reader, out=lines.append)
    assert ok is False and lines[-1] == "RESULT: SOME CHECKS FAILED"
    tx = out["verification"]["tx_hash"]
    named = [line for line in lines if f"verification {tx}" in line]
    assert len(named) == 1 and named[0].startswith("  [XX] DATA_ACCESS ") and named[0].lower().endswith(f"to {wrapper.lower()}")


def test_proof_that_does_not_hold_when_it_is_read_back_fails(onchain, monkeypatch):
    _mock_verifier(onchain, monkeypatch)
    c, _ = _issued()
    _granted(c)
    events, consents = _ledger(c)
    ok, lines = _run(onchain, events, consents)
    assert ok is True and any("[OK]   the proof read back from the transaction verifies again" in line for line in lines)
    # the Groth16 verifier answers that the proof of the transaction does not hold
    monkeypatch.setattr(onchain.v4.DecisionVerifierContract, "reverify", lambda self, proof, public_signals=None: False)
    ok, lines = _run(onchain, events, consents)
    assert ok is False and any("[XX]   the proof read back from the transaction verifies again" in line for line in lines)


def test_granted_row_without_a_verification_transaction_fails(onchain, monkeypatch):
    """Chapter 7, point 5(b): every DATA_ACCESS record with the outcome GRANTED carries a ConsentVerified event. A GRANTED
    row whose proof reference names no verification transaction fails the check instead of being skipped."""
    _mock_verifier(onchain, monkeypatch)
    c, _ = _issued()
    _granted(c)
    events, consents = _ledger(c)
    assert _run(onchain, events, consents)[0] is True
    for strip in (lambda reference: {k: v for k, v in reference.items() if k not in ("tx_hash", "block_number")},
                  lambda reference: {"digest": reference["digest"], "mode": "placeholder"},          # as a demo-mode release records it
                  lambda reference: None):
        without = copy.deepcopy(events)
        access = [e for e in without if e["action"] == "DATA_ACCESS"][0]
        access["metadata"]["proof_reference"] = strip(access["metadata"]["proof_reference"])
        ok, lines = _run(onchain, without, consents)
        assert ok is False and lines[-1] == "RESULT: SOME CHECKS FAILED"
        (failed,) = [line for line in lines if "[XX]" in line]
        assert failed.startswith(f"  [XX] DATA_ACCESS {access['event_id'][:8]} by {CLINICIAN}: GRANTED without a verification transaction")
    # a refused request names no transaction and is not a granted access: it is not failed for it
    refused = copy.deepcopy(events)
    access = [e for e in refused if e["action"] == "DATA_ACCESS"][0]
    access["result"], access["metadata"]["proof_reference"] = "DENIED", None
    assert _run(onchain, refused, consents)[0] is True


def test_event_whose_public_inputs_are_not_those_of_the_granted_row_fails(onchain, monkeypatch):
    """The public inputs of the ConsentVerified event are those of the row: t is its decision time, the purpose its
    purpose, the context its context and the tag the tag of its proof reference. A row changed after the verification
    fails on the input it no longer matches. A consent that names no context permits every context, and its statement
    carries the context 0."""
    from datetime import datetime, timedelta
    _mock_verifier(onchain, monkeypatch)
    c, _ = _issued()
    _granted(c)
    events, consents = _ledger(c)
    assert _run(onchain, events, consents)[0] is True

    def changed(change, name):
        rows = copy.deepcopy(events)
        change([e for e in rows if e["action"] == "DATA_ACCESS"][0])
        ok, lines = _run(onchain, rows, consents)
        assert ok is False and lines[-1] == "RESULT: SOME CHECKS FAILED"
        failed = [line for line in lines if line.startswith("  [XX]   ConsentVerified event: result True")]
        assert len(failed) == 1 and failed[0].endswith(f"; not those of the row: {name}"), lines

    later = lambda row: (datetime.fromisoformat(row["metadata"]["decision_time"]) + timedelta(seconds=60)).isoformat()
    changed(lambda row: row["metadata"].update(decision_time=later(row)), "t")
    changed(lambda row: row.update(purpose="Research"), "purpose")
    changed(lambda row: row["metadata"].update(context="US"), "context")
    changed(lambda row: row["metadata"]["proof_reference"].update(tag=str(int(row["metadata"]["proof_reference"]["tag"]) + 1)), "tag")
    # the context the event may carry: the context of the row, and 0 as well for a consent that names no context
    from types import SimpleNamespace
    from services import commitment_service as cs
    from tools import verify_poc
    access = [e for e in events if e["action"] == "DATA_ACCESS"][0]
    assert access["metadata"]["context"] == "AU"
    assert verify_poc._row_inputs(access, SimpleNamespace(jurisdiction="AU"))["context"] == {cs.context_code("AU")}
    assert verify_poc._row_inputs(access, SimpleNamespace(jurisdiction=""))["context"] == {cs.context_code("AU"), 0}


def test_stored_request_signature_that_does_not_recover_to_the_requester_fails(onchain, monkeypatch):
    """Chapter 7, point 5(a): the requester's signature kept in E is verified over the public inputs of the ConsentVerified
    event and the request of the row (requester, consent, scope, nonce). A signature by another key, a signature over
    another request, a row whose scope is not the one signed, and a missing signature all fail."""
    from services import identity_service as ids
    _mock_verifier(onchain, monkeypatch)
    c, _ = _issued(scope=["Observation", "Medication"])
    out = _granted(c)
    events, consents = _ledger(c)
    ok, lines = _run(onchain, events, consents)
    signed = f"the requester's signature kept in E recovers to the key bound to {CLINICIAN}"
    assert ok is True and any("[OK]   " + signed in line for line in lines)
    access = [e for e in events if e["action"] == "DATA_ACCESS"][0]
    reference = access["metadata"]["proof_reference"]
    public = {name: out["verification"]["event"][name] for name in ids.REQUEST_PUBLIC_INPUTS}
    typed = ids.request_typed_data(CLINICIAN, c.consent_id, ["Observation"], reference["reference"]["nonce"], public)
    assert ids.verify_request_signature(CLINICIAN, typed, reference["reference"]["signature"]) is True     # the stored one holds

    def failing(change):
        changed = copy.deepcopy(events)
        row = [e for e in changed if e["action"] == "DATA_ACCESS"][0]
        change(row)
        ok, lines = _run(onchain, changed, consents)
        assert ok is False and lines[-1] == "RESULT: SOME CHECKS FAILED"
        failed = [line for line in lines if "[XX]" in line]
        assert any(line.startswith("  [XX]   " + signed) for line in failed), failed
        return failed

    def another_key(row):                                             # the registrar signed the same request
        row["metadata"]["proof_reference"]["reference"]["signature"] = ids.sign_request("did:hospital:002", typed)[0]
    assert len(failing(another_key)) == 1
    def another_request(row):                                         # Dr Mitchell's signature over another nonce
        other = dict(typed, message=dict(typed["message"], nonce=str(int(typed["message"]["nonce"]) + 1)))
        row["metadata"]["proof_reference"]["reference"]["signature"] = ids.sign_request(CLINICIAN, other)[0]
    assert len(failing(another_request)) == 1
    def another_scope(row):                                           # the row says Medication, the signature covers Observation
        row["scope"] = ["Medication"]
    assert len(failing(another_scope)) == 1
    def tampered(row):                                                # one byte of r changed (the last byte is the recovery id)
        signature = row["metadata"]["proof_reference"]["reference"]["signature"]
        row["metadata"]["proof_reference"]["reference"]["signature"] = signature[:10] + ("00" if signature[10:12] != "00" else "01") + signature[12:]
    assert len(failing(tampered)) == 1
    def missing(row):
        del row["metadata"]["proof_reference"]["reference"]["signature"]
    assert len(failing(missing)) == 1


def test_verification_whose_proof_reference_names_a_malformed_block_fails_without_a_traceback(onchain, monkeypatch, tmp_path, capsys):
    """Check 5 compares the block of the verification receipt with the block that the proof reference of the row names,
    as check 1 compares a ledger row: an int, or a string of the digits 0 to 9. A value that is not a block number (7.9,
    "7.9", a word, none, a boolean, a string of more digits than Python converts to an int) is a failed line, and the
    run ends with its RESULT line and exit code 1, never a traceback. 7.9 is not cut down to block 7."""
    import json
    from services import blockchain_service as bc
    from tools import verify_poc
    _mock_verifier(onchain, monkeypatch)
    c, _ = _issued()
    out = _granted(c)
    events, consents = _ledger(c)
    assert _run(onchain, events, consents)[0] is True
    tx = out["verification"]["tx_hash"]
    block = [e for e in events if e["action"] == "DATA_ACCESS"][0]["metadata"]["proof_reference"]["block_number"]
    assert isinstance(block, int) and block > 0
    as_text = copy.deepcopy(events)                                   # the same block as a string of digits
    [e for e in as_text if e["action"] == "DATA_ACCESS"][0]["metadata"]["proof_reference"]["block_number"] = str(block)
    assert _run(onchain, as_text, consents)[0] is True
    for value in (float(block) + 0.9, f"{block}.9", "not a block", None, True, "9" * 5000):
        rows = copy.deepcopy(events)
        access = [e for e in rows if e["action"] == "DATA_ACCESS"][0]
        access["metadata"]["proof_reference"]["block_number"] = value
        ok, lines = _run(onchain, rows, consents)
        assert ok is False and lines[-1] == "RESULT: SOME CHECKS FAILED" and lines[-2].endswith(" checks, 1 failed")
        (failed,) = [line for line in lines if "[XX]" in line]
        assert failed.startswith(f"  [XX] DATA_ACCESS {access['event_id'][:8]} by {CLINICIAN}: verification {tx} block {block} "
                                 f"(ledger {value}) SUCCESS")
    # from the command line: exit code 1, and the receipt of the verification not ok in the JSON
    path = tmp_path / "malformed.json"
    assert verify_poc.main(["--json", str(path)], token=bc.token_client(read_only=True), verifier=bc.verifier_client(read_only=True),
                           events=rows, consents=consents) == 1
    assert capsys.readouterr().out.rstrip().endswith("RESULT: SOME CHECKS FAILED")
    (checked,) = json.loads(path.read_text())["accesses"]
    assert (checked["verification_found"], checked["receipt_ok"], checked["ok"]) == (True, False, False)
