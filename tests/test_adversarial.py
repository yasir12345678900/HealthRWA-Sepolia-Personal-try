"""Adversarial evaluation of the HALAH authorisation decision.
The twelve attack scenarios A1-A12 of Table 5.4, each aimed at one component of C = (I, A, P, T, L, E) or at the
contract, and A13 of Chapter 8, Section 8.4.1, aimed at E. Every one of them must end in a refusal. A1 to A12 are refused
before they take effect. A13 is refused by the check: the attacker can write the file of the ledger, and
tools/verify_poc.py then rejects that ledger and names the row, or the rows between two roots when the digests were made
again. One further test has no number: it shows that a rewritten audit event no longer matches its digest. No Sepolia
transaction is sent: A11 runs the real ConsentSBTv3 bytecode on an in-memory EVM (eth-tester), as A13 does with its
root, and A7/A8 are additionally evidenced on-chain by tools/verify_poc."""
import json, os, pytest
from datetime import datetime, timedelta
from models.consent import Consent
from models.access import AccessRequest
from services.access_service import evaluate_allow, check_scope
from services.state_service import evaluate_state
from services.identity_service import sign_consent, verify_signature, verify_vc, issue_credential, get_credential
from services import zk_service as zk
from database import audit_db, db

G = ["did:parent:A", "did:parent:B"]

def consent(**kw):
    c = Consent(consent_id="adv-1", patient_did="did:patient:x", requester_did="did:hospital:001", guardian_dids=list(G),
                purpose="Treatment", scope=["Observation", "Medication"], threshold=2, signatures=[],
                start_date=(datetime.now() - timedelta(days=1)).isoformat(), expiry_date=(datetime.now() + timedelta(days=30)).isoformat(),
                state="ACTIVE", token_id="SBT-1")
    for g in G:
        sig, addr = sign_consent(g, c.consent_id); c.signatures.append(g); c.signature_data[g] = {"signer": addr, "signature": sig}
    for k, v in kw.items(): setattr(c, k, v)
    return c

def decide(c, jur="AU", requester=None, verify_did=verify_vc):
    return evaluate_allow(c, jur, verify_sig=verify_signature, verify_did=verify_did, requester_did=requester)

def test_baseline_allows():
    assert decide(consent())["ALLOW"] is True

# A1 - a signer outside the guardian set G submits a valid signature
def test_A1_signer_outside_G_is_not_counted():
    c = consent(); c.signatures = ["did:parent:A"]; del c.signature_data["did:parent:B"]
    sig, addr = sign_consent("did:parent:Z", c.consent_id)          # cryptographically valid, but Z is not in G
    c.signatures.append("did:parent:Z"); c.signature_data["did:parent:Z"] = {"signer": addr, "signature": sig}
    m = decide(c); assert m["VA"] is False and m["ALLOW"] is False
    assert evaluate_state(c) == "PENDING_SIGNATURE"                 # the lifecycle does not count Z either

# A2 - replay of a guardian's signature for a different consent
def test_A2_replayed_signature_is_rejected():
    sig, _ = sign_consent("did:parent:A", "some-other-consent")
    assert verify_signature("did:parent:A", "adv-1", sig) is False
    c = consent(); c.signature_data["did:parent:A"]["signature"] = sig
    m = decide(c); assert m["VA"] is False and m["ALLOW"] is False    # the approval is not counted (decision D11)

# A3 - the same guardian approves twice to reach the threshold
def test_A3_duplicate_approval_does_not_reach_threshold():
    c = consent(); c.signatures = ["did:parent:A", "did:parent:A"]; del c.signature_data["did:parent:B"]
    m = decide(c); assert m["VA"] is False and m["ALLOW"] is False
    assert evaluate_state(c) == "PENDING_SIGNATURE"                 # nor does the lifecycle count A twice

# A4 - requested scope exceeds the authorised scope (S_R not a subset of S_C)
def test_A4_over_scope_request_is_rejected():
    c = consent()
    ok = AccessRequest("did:hospital:001", c.patient_did, ["Observation"], "Treatment", datetime.now().isoformat())
    assert check_scope(c, ok) is True                                 # positive control: a subset is accepted
    r = AccessRequest("did:hospital:001", c.patient_did, ["Observation", "Procedure"], "Treatment", datetime.now().isoformat())
    assert check_scope(c, r) is False

# A5 - empty request scope
def test_A5_empty_scope_is_rejected():
    c = consent()
    ok = AccessRequest("did:hospital:001", c.patient_did, ["Observation", "Medication"], "Treatment", datetime.now().isoformat())
    assert check_scope(c, ok) is True                                 # positive control: the full authorised scope is accepted
    r = AccessRequest("did:hospital:001", c.patient_did, [], "Treatment", datetime.now().isoformat())
    assert check_scope(c, r) is False

# A6 - request outside the validity interval (before notBefore, after expiry)
def test_A6_outside_validity_interval_is_denied():
    early = consent(start_date=(datetime.now() + timedelta(days=1)).isoformat())
    late = consent(expiry_date=(datetime.now() - timedelta(hours=1)).isoformat())
    assert decide(early)["VT"] is False and decide(early)["ALLOW"] is False
    assert decide(late)["VT"] is False and decide(late)["ALLOW"] is False

# A7 - requester declares a jurisdiction different from the consent's (a policy-context condition, checked in VP)
def test_A7_jurisdiction_mismatch_is_denied():
    m = decide(consent(), "US"); assert m["VP"] is False and m["ALLOW"] is False
    assert decide(consent(), "AU")["ALLOW"] is True

# A8 - access after revocation
def test_A8_revoked_consent_is_denied():
    m = decide(consent(revoked=True)); assert m["VA"] is False and m["VL"] is False and m["ALLOW"] is False
    assert evaluate_state(consent(revoked=True)) == "REVOKED"

# A9 - tampered Groth16 proof / public signal
def test_A9_tampered_proof_fails_verification():
    if not zk.zk_available(): pytest.skip("zk build missing")
    p = zk.generate_proof(consent()); assert zk.verify_proof(p) is True
    bad = dict(p); bad["publicSignals"] = list(p["publicSignals"]); bad["publicSignals"][1] = str(int(bad["publicSignals"][1]) ^ 1)
    assert zk.verify_proof(bad) is False
    bad2 = json.loads(json.dumps(p)); bad2["proof"]["pi_a"][0] = str(int(bad2["proof"]["pi_a"][0]) + 1)
    assert zk.verify_proof(bad2) is False

# A10 - the honest prover (server clock, stored expiry) cannot generate a proof for an expired consent
def test_A10_honest_prover_cannot_prove_expired_consent():
    if not zk.zk_available(): pytest.skip("zk build missing")
    with pytest.raises(RuntimeError, match=r"(?i)assert"):            # the circuit constraint now <= expiry fails, not the tooling
        zk.generate_proof(consent(expiry_date=(datetime.now() - timedelta(days=1)).isoformat()))

# No number in Table 5.4 - rewriting a digested field of an audit event changes its digest (A13 below: the digest is made again too)
def test_rewritten_event_changes_its_digest():
    e = {"actor_did": "did:hospital:001", "action": "DATA_ACCESS", "patient_did": "did:patient:x", "consent_id": "adv-1",
         "result": "DENIED", "timestamp": datetime.now().isoformat()}
    e["event_digest"] = audit_db.event_digest(e)
    assert audit_db.event_digest(e) == e["event_digest"]
    e["result"] = "GRANTED"                                           # the attacker rewrites the outcome
    assert audit_db.event_digest(e) != e["event_digest"]

# A11 - mint and revoke from an account that is not the contract owner (real bytecode on an in-memory EVM)
def test_A11_non_owner_cannot_mint_or_revoke():
    try:
        from web3 import Web3, EthereumTesterProvider
    except Exception:
        pytest.skip("eth-tester not installed")
    art = json.load(open(os.path.join(os.path.dirname(__file__), "..", "blockchain", "abi", "ConsentSBTv3.json")))
    w3 = Web3(EthereumTesterProvider()); owner, attacker, patient, doctor = w3.eth.accounts[:4]
    C = w3.eth.contract(abi=art["abi"], bytecode=art["bytecode"])
    addr = w3.eth.get_transaction_receipt(C.constructor().transact({"from": owner})).contractAddress
    c = w3.eth.contract(address=addr, abi=art["abi"])
    now = w3.eth.get_block("latest").timestamp
    tid = c.functions.mintConsentV3(patient, doctor, "Treatment", now, now + 86400, b"AU", 2).call({"from": owner})
    c.functions.mintConsentV3(patient, doctor, "Treatment", now, now + 86400, b"AU", 2).transact({"from": owner})
    assert c.functions.checkValidAt(tid, b"AU").call() is True and c.functions.checkValidAt(tid, b"US").call() is False
    with pytest.raises(Exception):                                    # Ownable: caller is not the owner
        c.functions.mintConsentV3(attacker, doctor, "Treatment", now, now + 86400, b"AU", 2).transact({"from": attacker})
    with pytest.raises(Exception):
        c.functions.revoke(tid).transact({"from": attacker})
    assert c.functions.checkValid(tid).call() is True                 # still valid: the attacker changed nothing
    with pytest.raises(Exception):                                    # soulbound: transfer is impossible even for the holder
        c.functions.transferFrom(patient, attacker, tid).transact({"from": patient})
    c.functions.revoke(tid).transact({"from": owner})
    assert c.functions.checkValid(tid).call() is False

# A12 - invalid or forged credentials (original report, 6.6 Step 4): a request or an approval backed by a credential that
# fails VC_valid = Sig_VC AND Issuer_valid AND Subject_match AND Time_valid, or by the wrong role, is refused.
# The forger here does not hold the issuer key; in the demo that key, like the guardian keys, can be reproduced from the source.
def test_A12_invalid_or_forged_credential_is_rejected():
    from eth_account import Account
    from web3 import Web3
    doctor = "did:hospital:001"
    good = get_credential(doctor)
    assert verify_vc(doctor, role="doctor", credential=good) is True                  # positive control
    forger = Account.from_key(Web3.keccak(text="attacker key"))
    forged_issuer = issue_credential(doctor, "doctor", signer=forger)                  # signed by a key that is not the issuer's
    untrusted = issue_credential(doctor, "doctor", issuer_did="did:example:unknown-issuer", signer=forger)
    tampered = json.loads(json.dumps(get_credential("did:parent:A"))); tampered["credentialSubject"]["role"] = "doctor"
    other_subject = get_credential("did:hospital:002")                                 # a real credential, but for another DID
    expired = issue_credential(doctor, "doctor", valid_until=(datetime.now() - timedelta(days=1)).isoformat(timespec="seconds"))
    wrong_role = get_credential("did:parent:A")                                       # a valid guardian credential, not a doctor's
    for bad in (forged_issuer, untrusted, tampered, other_subject, expired):
        assert verify_vc(doctor, role="doctor", credential=bad) is False
        m = decide(consent(), verify_did=lambda d, role=None, b=bad: verify_vc(d, role=role, credential=b))
        assert m["VI"] is False and m["ALLOW"] is False
    assert verify_vc("did:parent:A", role="doctor", credential=wrong_role) is False
    m = decide(consent(requester_did="did:parent:A"), requester="did:parent:A")       # a guardian posing as the doctor
    assert m["VI"] is False and m["ALLOW"] is False
    assert decide(consent(), requester="did:hospital:002")["VI"] is False              # valid doctor, not the one in the consent
    assert decide(consent(), requester="did:hospital:999")["VI"] is False              # well-formed DID with no credential
    assert verify_vc("did:parent:A", role="guardian", credential=forged_issuer) is False   # a forged guardian credential

# A13 - an event of the audit ledger is rewritten in the database, and every digest from it to the end is made again
def test_A13_rewritten_ledger_is_refused_by_the_check(tmp_path, monkeypatch, capsys):
    try:
        from web3 import Web3, EthereumTesterProvider
        w3 = Web3(EthereumTesterProvider())
    except Exception:
        pytest.skip("eth-tester not installed")
    from blockchain import ledger_anchor
    from services import ledger_chain
    from tools import verify_poc
    monkeypatch.setenv("HALAH_DB_PATH", str(tmp_path / "ledger.db")); monkeypatch.setattr(audit_db, "AUDIT", [])
    key = Web3.keccak(text="halah ledger anchor test account"); account = w3.eth.account.from_key(key).address
    w3.eth.send_transaction({"from": w3.eth.accounts[0], "to": account, "value": 10 ** 18})
    monkeypatch.setenv("LEDGER_ANCHOR_ADDRESS", account)

    def check(rows):                                                  # the independent verification tool, over the exported rows
        path = tmp_path / "audit_ledger.json"; path.write_text(json.dumps(rows))
        return verify_poc.main_ledger([str(path)], w3=w3), capsys.readouterr().out
    for i in range(4):
        audit_db.log("did:hospital:001", "Doctor", "DATA_ACCESS", "did:patient:x", "adv-1", result="DENIED")
    ledger_anchor.anchor(w3, key)
    genuine = json.dumps(db.all_rows("audit", "ts"))
    assert check(json.loads(genuine))[0] == 0                         # positive control: the ledger as it was written is accepted
    rows = json.loads(genuine); rows[2]["result"] = "GRANTED"         # the attacker rewrites the outcome
    code, text = check(rows)
    assert code == 1 and "row 2 (DATA_ACCESS" in text                 # the digest of the row no longer matches
    for before, r in zip(rows[1:], rows[2:]):                         # and makes every digest after it again
        r["previous_digest"] = before["event_digest"]; r["event_digest"] = audit_db.event_digest(r)
    assert ledger_chain.check(rows)["faults"] == []                   # the chain alone now holds
    code, text = check(rows)
    assert code == 1 and "a change lies in rows 0 to 3" in text       # and the root on the chain refuses it
    rows = json.loads(genuine)[:3]                                    # or cuts the end of the ledger, with the row of the root
    assert ledger_chain.check(rows)["faults"] == []
    code, text = check(rows)
    assert code == 1 and "no row of the ledger opens it" in text
