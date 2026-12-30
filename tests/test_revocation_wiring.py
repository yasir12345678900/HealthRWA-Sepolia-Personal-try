"""Revocation and the capacity transition as the running application performs them (thesis Chapter 6), with Streamlit's
test runner (no browser).

B5 Revoke is Algorithm 6.4 (revocation_service.revoke): the deletion of the consent-bound copy and the destruction of its
   keys first, then the on-chain revoke, retried until it confirms with the chain read before each retry (decision D13),
   the deletion of the link to the token and the notification of every recipient, all recorded.
   The patient screen calls it. The guardian screen has a Revoke control: before majority one guardian revokes alone,
   after the transition a guardian is refused and the refusal is recorded. The clinician screen shows the notice.
B6 at majority the patient takes the consent over: the re-issued consent is committed, signed by the patient over its
   commitment and, with ConsentSBTv4 configured, minted on chain, and the old token is revoked on chain.
Before a revocation and before the old consent is retired, the requested transition to REVOKED is checked against the
transition policy and recorded (Algorithm 6.2, lines 16 to 20).
D16 after a revocation the audit ledger keeps the rows and the fields that Section 6.2.4 lists, and no store outside the
   ledger joins a token to the patient: line 4 of Algorithm 6.4 deletes the link held outside the ledger (option B).

The chain is an in-memory EVM with the real bytecode of blockchain/abi (no network, no Sepolia). The key of the owner is
derived from a label in this file: it is a test key and holds nothing. The tests that need a proof replace the Groth16
verifier by MockDecisionVerifier, which proves nothing."""
import os, re, threading
from datetime import datetime, timedelta
from types import SimpleNamespace
import pytest
from request_signing import sign_steps, submit_signed

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TEST_KEY_LABEL = "halah revocation wiring test owner"          # the owner key is derived from this label (not a secret)
CLINICIAN, REGISTRAR = "did:hospital:001", "did:hospital:002"
G = ["did:parent:A", "did:parent:B"]
RECORDED = " The refused request is recorded in the audit ledger."
AFTER_MAJORITY = "the patient has reached the age of majority, and only the patient may revoke now"


# ---- fixtures and helpers ----------------------------------------------------------------------------------------------

@pytest.fixture()
def app_test(monkeypatch):
    try:
        from streamlit.testing.v1 import AppTest
    except Exception:
        pytest.skip("streamlit testing API not available")
    monkeypatch.chdir(ROOT)
    return AppTest


@pytest.fixture(scope="module")
def patients():
    """Patients of the source record (the Synthea subset of the repository). Each test takes one of its own, so the
    list "My Consents" of a test shows the consents of that test."""
    import database.repository as repository
    return repository.SyntheaRepository(os.path.join(ROOT, "data", "synthea")).get_patient_dids()["DID"].tolist()[3:]


@pytest.fixture(autouse=True)
def treated(treating_clinician_of, patients):
    """The named clinician treats the patients of these tests (decision D8: Treatment needs the claim)."""
    treating_clinician_of(*patients)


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
def chain(base, monkeypatch):
    """The chain in its fresh state: whatever a test does is undone after it."""
    monkeypatch.setenv("CHAIN_ID", str(base.chain_id))
    snapshot = base.tester.take_snapshot()
    yield base
    base.tester.revert_to_snapshot(snapshot)


@pytest.fixture()
def onchain(chain, monkeypatch):
    """The application in on-chain mode against the in-memory chain: the settings name the deployed contracts and the
    two client factories of the adapter give clients on that chain. The sidebar status is read once."""
    from blockchain import onchain_ui
    from services import blockchain_service as bc
    monkeypatch.setenv("CONTRACT_V4_ADDRESS", chain.stack["token"])
    monkeypatch.setenv("VERIFIER_ADDRESS", chain.stack["verifier"])
    monkeypatch.setenv("PRIVATE_KEY", chain.key_hex)
    monkeypatch.setattr(bc, "token_client", lambda read_only=False: chain.v4.ConsentContractV4(
        w3=chain.w3, address=chain.stack["token"], private_key=None if read_only else chain.key, read_only=read_only))
    monkeypatch.setattr(bc, "verifier_client", lambda read_only=False: chain.v4.DecisionVerifierContract(
        w3=chain.w3, address=chain.stack["verifier"], private_key=None if read_only else chain.key, read_only=read_only))
    status = bc.chain_status()
    monkeypatch.setattr(onchain_ui, "_cached_status", lambda: status)
    chain.status, chain.token = status, bc.token_client(read_only=True)
    return chain


def _born(days_to_majority):
    """A date of birth whose eighteenth birthday lies `days_to_majority` days from today (negative: in the past)."""
    day = datetime.now().date() + timedelta(days=days_to_majority)
    try:
        return day.replace(year=day.year - 18)
    except ValueError:                                                # 29 February
        return day.replace(year=day.year - 18, day=28)


def _consent(patient, scope=("Observation",), approvals=None, token=True, majority_in=None, trigger=None):
    """A consent as the form and the guardian screen leave it: committed, approved over the commitment, and with the
    local token once the threshold is met. `majority_in` gives the patient a date of birth and schedules the transition
    at majority, as the form does while the patient is a minor (it is scheduled as of a month ago)."""
    from database import consent_db
    from services import capacity_service, commitment_service, identity_service as ids, trigger_service
    from services.consent_service import create_consent
    c = create_consent(patient, CLINICIAN, list(G), list(scope), "Treatment",
                       (datetime.now() - timedelta(days=40)).isoformat(), (datetime.now() + timedelta(days=30)).isoformat(),
                       threshold=len(G), context="AU",
                       patient_birth_date=None if majority_in is None else _born(majority_in))
    commitment_service.commit_consent(c)
    for g in (G if approvals is None else approvals):
        signature, address = ids.sign_consent_v2(g, c.consent_id, c.commitment)
        c.signatures.append(g)
        c.signature_data[g] = {"scheme": "EIP-712", "version": 2, "signer": address, "signature": signature}
    if token:
        c.token_id = f"SBT-LOCAL-{c.consent_id[:8]}"
    consent_db.save(c)
    if majority_in is not None:
        assert capacity_service.schedule_majority_transition(c, datetime.now() - timedelta(days=30)) is not None
    if trigger:
        trigger_service.add_trigger(c, trigger, attester_role="doctor", actor_did=patient, actor_role="Patient")
    return c


def _anchored(c):
    """Mint the token of the consent on the in-memory chain and record it, as the background job does."""
    from database import consent_db
    from services import blockchain_service as bc
    receipt = bc.mint_consent(c)
    assert receipt["status"] == 1
    c.token_id = f"SBT-{receipt['token_id']}"
    consent_db.update(c)
    return receipt


def _source(patient_did, scope):
    """Stands for the source record: one row for each module asked for."""
    return {module: [{"module": module, "patient": patient_did}] for module in scope}


def _ask(c, requester=CLINICIAN, scope=("Observation",), **kw):
    """One request through the function the clinician screen calls, prepared and signed by the requester first."""
    return submit_signed(c, requester, list(scope), "Treatment", **kw)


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


def _no_pause(monkeypatch, stop_after=None):
    """The pause before a retry of the on-chain revoke (decision D13), without the wait of a block. With stop_after the
    process stops after that many attempts and the revoke is left pending, as when the application stops while it
    retries. Returns the attempts the pause was called for."""
    from services import revocation_service
    waits = []

    def wait(attempt):
        waits.append(attempt)
        return stop_after is None or attempt <= stop_after
    monkeypatch.setattr(revocation_service, "wait_before_retry", wait)
    return waits


def _patient_screen(AppTest, patient):
    at = AppTest.from_file(os.path.join(ROOT, "app.py"), default_timeout=120).run()
    [s for s in at.selectbox if s.label == "Patient DID (Identity Pointer)"][0].set_value(patient).run()
    return at


def _guardian_screen(AppTest, cid, did=None):
    at = AppTest.from_file(os.path.join(ROOT, "app.py"), default_timeout=120).run()
    at.sidebar.selectbox[0].set_value("Guardian").run()
    [t for t in at.text_input if t.label == "Enter Target Consent ID"][0].set_value(cid).run()
    if did is not None:
        [s for s in at.selectbox if s.label == "Select Your Guardian DID Identity"][0].set_value(did).run()
    return at


def _clinician_screen(AppTest, cid, requester=CLINICIAN):
    at = AppTest.from_file(os.path.join(ROOT, "app.py"), default_timeout=120).run()
    at.sidebar.selectbox[0].set_value("Clinician").run()
    [t for t in at.text_input if t.label == "Enter Authorised Consent ID"][0].set_value(cid).run()
    [t for t in at.text_input if t.label == "Your Clinician DID (requester)"][0].set_value(requester).run()
    return at


def _click(at, label=None, key=None):
    sign_steps(at)                                                    # every party signs in its wallet first (D3)
    button = at.button(key=key) if key else [b for b in at.button if b.label == label][0]
    button.click().run()
    assert not at.exception
    return at


def _labels(at):
    return [b.label for b in at.button]


def _rows(cid, action=None):
    from database import audit_db
    return [e for e in audit_db.get() if e["consent_id"] == cid and (action is None or e["action"] == action)]


def _stored(cid):
    from database import db
    return [r for r in db.all_rows("consents") if r["consent_id"] == cid][0]                 # the row in SQLite, not the object in memory


def _page_text(at):
    groups = (at.error, at.warning, at.caption, at.info, at.success, at.markdown)
    return " | ".join(str(e.value) for group in groups for e in group)


# ---- B5: the patient's Revoke is Algorithm 6.4 -------------------------------------------------------------------------

def test_patient_revoke_on_the_screen_deletes_the_copy_destroys_the_keys_and_notifies_the_recipient(app_test, patients):
    from services import data_vault, notification_service, revocation_service
    patient = patients[0]
    c = _consent(patient, scope=["Observation", "Medication"])
    assert _ask(c, source=_source)["outcome"] == "GRANTED"            # the clinician received data, so there is a recipient
    vault = data_vault.default_vault()
    assert vault.modules(c.consent_id) == ["Medication", "Observation"] and len(vault.key_store.key_ids(c.consent_id)) == 2
    retained = vault.export_copy(c.consent_id)                        # a copy of the ciphertext kept from before
    before = len(_rows(c.consent_id))
    at = _patient_screen(app_test, patient)
    assert f"rv_{c.consent_id}" in [b.key for b in at.button]
    at = _click(at, key=f"rv_{c.consent_id}")
    # the message survives the rerun that follows the click
    assert any(s.value == "Consent revoked (local ledger)." for s in at.success)
    assert any(i.value == "Consent-bound copy deleted: Medication, Observation. Keys destroyed: 2. "
               f"Recipients notified: {CLINICIAN}." for i in at.info)
    assert f"rv_{c.consent_id}" not in [b.key for b in at.button]     # a revoked consent offers no Revoke
    rows = _rows(c.consent_id)[before:]
    assert [e["action"] for e in rows] == ["STATE_CHECK", "WITHDRAWAL_NOTIFICATION", "REVOKE_CONSENT"]
    check, notice, revoke = rows
    # Algorithm 6.2, lines 16 to 20: the requested transition to REVOKED, recorded before the revocation
    lifecycle = check["metadata"]["lifecycle"]
    assert (lifecycle["operation"], lifecycle["target"], lifecycle["VALID"], lifecycle["state"]) == ("TRANSITION", "REVOKED", True, "ACTIVE")
    assert check["metadata"]["requested_by"] == patient and "VI" not in check["metadata"]
    assert check["metadata"]["time"]["source"] == "system-clock-fallback"
    assert (notice["result"], notice["metadata"]["recipient_did"], notice["metadata"]["releases"]) == ("SENT", CLINICIAN, 1)
    m = revoke["metadata"]
    assert (revoke["result"], revoke["actor_did"], revoke["actor_role"]) == ("SUCCESS", patient, "Patient")
    assert (m["revocation"], m["revoker_role"], m["basis"], m["complete"], m["pending"]) == ("REVOKED", "Patient", "patient", True, [])
    assert m["onchain"]["status"] == "NOT_APPLICABLE" and m["time_source"] == "system-clock-fallback"
    assert m["shredded"]["copies_remaining"] == 0 and m["shredded"]["keys_remaining"] == 0 and m["shredded"]["keys_destroyed"] == 2
    assert m["link"]["status"] == "DELETED" and m["recipients"] == [CLINICIAN]
    # nothing is left to decrypt, and the record holds neither the opening nor the link to the token
    assert not vault.has_copy(c.consent_id) and vault.key_store.key_ids(c.consent_id) == {}
    stored = _stored(c.consent_id)
    assert stored["revoked"] and stored["state"] == "REVOKED" and stored["revoked_by"] == patient
    assert not stored["commitment_opening"] and not stored["commitment"] and not stored["token_id"]
    evidence = revocation_service.revocation_evidence(c, retained_copy=retained)
    assert evidence["deletion"] and evidence["unintelligibility"] and evidence["notification"] and evidence["link_deleted"]
    assert evidence["retained_blobs_tested"] == 2 and evidence["retained_blobs_opened"] == []
    assert [n["consent_id"] for n in notification_service.inbox(CLINICIAN)].count(c.consent_id) == 1
    refused = _ask(c, source=_source)                                 # the request that follows
    assert refused["outcome"] == "DENIED" and refused["deny_code"] == "REVOKED" and refused["failed_checks"] == ["VL"]


def test_my_consents_shows_the_state_without_writing_it_into_the_record(app_test, patients):
    patient = patients[1]
    c = _consent(patient, trigger="Hospital admission confirmed")
    recorded = c.state
    at = _patient_screen(app_test, patient)
    assert any(m.value == "**SUSPENDED**" for m in at.markdown)       # the state at the trusted time, with SUSPENDED
    assert c.state == recorded                                        # drawing the list changes nothing in the record
    out = _ask(c, source=_source)
    assert out["outcome"] == "DENIED" and out["deny_code"] == "AWAITING-TRIGGER"
    moved = _rows(c.consent_id, "CONDITION_CHECK")                    # so the move into SUSPENDED is still recorded
    assert len(moved) == 1 and moved[0]["result"] == "SUSPENDED" and moved[0]["metadata"]["deny_codes"] == ["AWAITING-TRIGGER"]


# ---- B5: the guardian's Revoke -----------------------------------------------------------------------------------------

def test_one_guardian_alone_revokes_before_majority_on_the_guardian_screen(app_test, patients, guardian_of):
    from services import data_vault
    patient = patients[2]
    guardian_of(patient)                                              # Algorithm 5.1 for the guardian who revokes (line 18)
    c = _consent(patient, majority_in=3000)                           # a minor: majority lies years ahead
    assert _ask(c, source=_source)["outcome"] == "GRANTED"
    at = _guardian_screen(app_test, c.consent_id, "did:parent:B")
    assert any(x.value == "Revocation: before the patient's majority any one guardian may revoke alone. "
               "After it only the patient may revoke." for x in at.caption)
    at = _click(at, "Revoke Consent (as guardian)")
    assert any(s.value == "Consent revoked by guardian did:parent:B. One guardian may revoke alone before the patient's majority."
               for s in at.success)
    assert any(i.value == f"Consent-bound copy deleted: Observation. Keys destroyed: 1. Recipients notified: {CLINICIAN}." for i in at.info)
    assert any(i.value == f"Found consent for Patient: `{patient}` (state: REVOKED)" for i in at.info)
    assert not any("NOT anchored" in w.value for w in at.warning)     # a revoked consent is not offered for anchoring again
    assert [e["action"] for e in _rows(c.consent_id)][-4:] == ["STATE_CHECK", "IDENTITY_VERIFICATION", "WITHDRAWAL_NOTIFICATION",
                                                               "REVOKE_CONSENT"]
    revoke = _rows(c.consent_id, "REVOKE_CONSENT")[-1]
    m = revoke["metadata"]
    assert (revoke["result"], revoke["actor_did"], revoke["actor_role"]) == ("SUCCESS", "did:parent:B", "Guardian")
    assert (m["revoker_role"], m["basis"], m["after_majority"], m["complete"]) == ("Guardian", "one guardian before majority", False, True)
    assert _rows(c.consent_id, "STATE_CHECK")[-1]["metadata"]["requested_by"] == "did:parent:B"
    assert not data_vault.default_vault().has_copy(c.consent_id) and _stored(c.consent_id)["revoked_by"] == "did:parent:B"
    # the control stays for a revoked consent, and the second request is answered and changes nothing
    at = _click(at, "Revoke Consent (as guardian)")
    assert any(i.value == "This consent is already revoked." for i in at.info)
    assert _rows(c.consent_id, "REVOKE_CONSENT")[-1]["metadata"]["revocation"] == "ALREADY_REVOKED"


def test_guardian_is_refused_after_majority_and_after_the_take_over_and_the_refusal_is_recorded(app_test, patients):
    from database import consent_db
    patient = patients[3]
    c = _consent(patient, majority_in=-1)                             # the patient turned eighteen yesterday
    at = _guardian_screen(app_test, c.consent_id, "did:parent:A")
    assert any(i.value == f"Found consent for Patient: `{patient}` (state: SUSPENDED)" for i in at.info)
    at = _click(at, "Revoke Consent (as guardian)")
    assert any(e.value == f"Revocation refused: {AFTER_MAJORITY}." + RECORDED for e in at.error)
    assert "GUARDIAN-AFTER-MAJORITY" not in _page_text(at)            # the reason code stays in the ledger
    denied = _rows(c.consent_id, "REVOKE_CONSENT")[-1]
    assert (denied["result"], denied["actor_did"], denied["actor_role"]) == ("DENIED", "did:parent:A", "Guardian")
    assert denied["metadata"]["reason"] == "GUARDIAN-AFTER-MAJORITY" and denied["metadata"]["after_majority"] is True
    assert not _stored(c.consent_id)["revoked"]                       # nothing was revoked
    # the patient takes the consent over, and the guardian asks again on the consent that was replaced
    _click(_patient_screen(app_test, patient), key=f"tr_{c.consent_id}")
    successor = consent_db.get(consent_db.get(c.consent_id).successor_id)
    at = _guardian_screen(app_test, c.consent_id, "did:parent:A")
    assert any(i.value == f"Found consent for Patient: `{patient}` (state: REVOKED)" for i in at.info)
    assert "Revoke Consent (as guardian)" in _labels(at)              # offered for a re-issued consent as well
    at = _click(at, "Revoke Consent (as guardian)")
    assert any(e.value == f"Revocation refused: {AFTER_MAJORITY}." + RECORDED for e in at.error)
    denied = _rows(c.consent_id, "REVOKE_CONSENT")[-1]
    assert denied["result"] == "DENIED" and denied["metadata"]["reason"] == "GUARDIAN-AFTER-MAJORITY"
    assert denied["metadata"]["successor_id"] == successor.consent_id
    # the re-issued consent offers only the patient in the selector, and it stays ACTIVE
    at = _guardian_screen(app_test, successor.consent_id)
    assert list([s for s in at.selectbox if s.label == "Select Your Guardian DID Identity"][0].options) == [patient]
    assert any(i.value == f"Found consent for Patient: `{patient}` (state: ACTIVE)" for i in at.info)
    assert not _rows(successor.consent_id, "REVOKE_CONSENT")


def test_patient_who_revokes_the_reissued_consent_on_the_guardian_screen_is_named_as_the_patient(app_test, patients):
    from database import consent_db
    patient = patients[17]
    c = _consent(patient, majority_in=-1)                             # the patient turned eighteen yesterday
    _click(_patient_screen(app_test, patient), key=f"tr_{c.consent_id}")
    successor = consent_db.get(consent_db.get(c.consent_id).successor_id)
    # the patient is the sole guardian of the re-issued consent, so the selector of the Guardian screen offers her
    at = _guardian_screen(app_test, successor.consent_id, patient)
    at = _click(at, "Revoke Consent (as guardian)")
    said = [s.value for s in at.success]
    assert [line for line in said if line.startswith("Consent revoked by")] == [f"Consent revoked by the patient {patient}."]
    assert not any("guardian" in line or "before the patient's majority" in line for line in said)
    assert any(s == "Consent revoked (local ledger)." for s in said)  # the lines of the revocation follow, as for a guardian
    assert any(i.value == f"Found consent for Patient: `{patient}` (state: REVOKED)" for i in at.info)
    revoke = _rows(successor.consent_id, "REVOKE_CONSENT")[-1]
    m = revoke["metadata"]
    assert (revoke["result"], revoke["actor_did"], revoke["actor_role"]) == ("SUCCESS", patient, "Patient")
    assert (m["revoker_role"], m["basis"], m["after_majority"], m["complete"]) == ("Patient", "patient", True, True)


def test_refused_revocation_and_unfinished_transition_are_explained_in_plain_words():
    from services import capacity_service as cap, revocation_service as rev
    assert rev.refusal_words(rev.REFUSED_GUARDIAN_AFTER_MAJORITY) == AFTER_MAJORITY
    assert rev.refusal_words(rev.REFUSED_FORMER_GUARDIAN) == "a guardian of the replaced consent cannot revoke the re-issued consent"
    assert rev.refusal_words(rev.REFUSED_NOT_A_PARTY) == "this identifier is neither the patient nor a guardian of this consent"
    assert rev.refusal_words(rev.REFUSED_SIGNATURE_INVALID) == "the request is not signed by the key of the revoker"
    assert rev.refusal_words(rev.REFUSED_SUPERSEDED) == "this consent was re-issued: revoke the re-issued consent"
    assert set(rev.REFUSAL_WORDS) == {rev.REFUSED_NOT_A_PARTY, rev.REFUSED_FORMER_GUARDIAN, rev.REFUSED_GUARDIAN_AFTER_MAJORITY,
                                      rev.REFUSED_SIGNATURE_INVALID, rev.REFUSED_SUPERSEDED,
                                      rev.REFUSED_COMMITMENT_NOT_CURRENT, rev.REFUSED_APPROVAL_NOT_VERIFIED}
    assert rev.refusal_words("CREDENTIAL_REVOKED") == "the guardian credential is not valid (the credential was revoked by its issuer)"
    assert rev.refusal_words("AUTHORITY_MISMATCH") == ("the guardian credential is not valid (it does not name this guardian as "
                                                      "a guardian of the patient)")
    assert rev.pending_words(["onchain_revoke", "link_deletion", "notification:did:hospital:001"]) == \
        "on-chain revoke, link deletion, notification of did:hospital:001"
    assert cap.outcome_words({"status": cap.REFUSED, "reason": cap.NO_TRANSITION_DUE}) == "The consent was not re-issued: no transition is due."
    assert cap.outcome_words({"status": cap.REFUSED, "reason": cap.TOKEN_PENDING}) == \
        "The consent was not re-issued: its own token is not confirmed yet. Try again after the anchoring."
    assert cap.outcome_words({"status": cap.REFUSED, "reason": cap.PATIENT_SIGNATURE_INVALID}) == \
        "The consent was not re-issued: the patient's signature or record could not be verified."
    assert cap.outcome_words({"status": cap.MINT_FAILED, "error": "out of gas"}).endswith("Try again. (out of gas)")
    assert "click again to submit it" in cap.outcome_words({"status": cap.REVOKE_PENDING, "reason": cap.REVOKE_FAILED})
    # no reason code of a service is among the words
    shown = list(rev.REFUSAL_WORDS.values()) + [cap.outcome_words({"status": cap.REFUSED, "reason": r}) for r in
                                                (cap.CONSENT_REVOKED, cap.ALREADY_TRANSITIONED, cap.SUCCESSOR_MISMATCH)]
    assert not any(re.search(r"[A-Z]{3,}[-_][A-Z]", words) for words in shown)


# ---- B5: the notice on the clinician screen -----------------------------------------------------------------------------

def test_clinician_screen_shows_the_withdrawal_notice_to_the_recipient_only(app_test, patients):
    from services import notification_service
    patient = patients[4]
    c = _consent(patient, scope=["Observation", "Medication"])
    assert _ask(c, scope=["Medication"], source=_source)["outcome"] == "GRANTED"
    other = _consent(patient)                                         # another consent, on whose page the notice is read
    at = _clinician_screen(app_test, other.consent_id)
    before = len(notification_service.inbox(CLINICIAN))
    # (the sidebar holds the wallet identifier of decision D3, so the expanders of the page itself are compared)
    assert [e.label for e in at.main.expander] == ([f"Withdrawal notices for this clinician ({before})"] if before else [])
    _click(_patient_screen(app_test, patient), key=f"rv_{c.consent_id}")
    at = _clinician_screen(app_test, other.consent_id)
    box = [e for e in at.expander if e.label == f"Withdrawal notices for this clinician ({before + 1})"]
    assert len(box) == 1
    lines = [m.value for m in box[0].markdown]
    # the fields of the notice come from E and are drawn as text (services/safe_text.markdown_text), not in a code span
    from services.safe_text import markdown_text
    assert any(line.startswith(f"Consent {markdown_text(c.consent_id)} - withdrawn at ") and
               line.endswith(" - modules received: Medication - releases: 1") for line in lines)
    assert any("has been withdrawn" in x.value and "is not recalled by this system" in x.value for x in box[0].caption)
    # a clinician who received nothing under the consent has no notice of it
    at = _clinician_screen(app_test, other.consent_id, REGISTRAR)
    assert not any(c.consent_id in m.value for e in at.expander for m in e.markdown)
    assert c.consent_id not in [n["consent_id"] for n in notification_service.inbox(REGISTRAR)]


# ---- B5 on chain: the revoke of ConsentSBTv4 ---------------------------------------------------------------------------

def test_patient_revoke_in_on_chain_mode_revokes_the_token_and_changes_the_revocation_root(app_test, onchain, monkeypatch, patients):
    from web3.logs import DISCARD
    patient = patients[5]
    _mock_verifier(onchain, monkeypatch)
    c = _consent(patient)
    token = _anchored(c)["token_id"]
    assert _ask(c, source=_source)["outcome"] == "GRANTED"            # verified on chain (the mock), so there is a recipient
    root = onchain.token.revocation_root()
    assert onchain.token.check_valid(token) is True
    at = _click(_patient_screen(app_test, patient), key=f"rv_{c.consent_id}")
    rows = _rows(c.consent_id)
    assert [e["action"] for e in rows][-4:] == ["STATE_CHECK", "ONCHAIN_REVOKE", "WITHDRAWAL_NOTIFICATION", "REVOKE_CONSENT"]
    check, onchain_revoke, _, revoke = rows[-4:]
    assert check["metadata"]["time"]["source"] == "block-timestamp" and check["metadata"]["lifecycle"]["target"] == "REVOKED"
    receipt = onchain.w3.eth.get_transaction_receipt(onchain_revoke["tx_hash"])
    assert (onchain_revoke["result"], receipt["status"], receipt["blockNumber"]) == ("SUCCESS", 1, onchain_revoke["block_number"])
    assert receipt["to"] == onchain.stack["token"] and onchain_revoke["metadata"]["gas_used"] == receipt["gasUsed"]
    (event,) = onchain.token.contract.events.ConsentRevoked().process_receipt(receipt, errors=DISCARD)
    assert dict(event["args"]) == {"tokenId": token} and len(receipt["logs"]) == 1
    # the token is not valid any more and the revocation root has moved to the root the record holds
    assert onchain.token.check_valid(token) is False and onchain.token.consent_of(token)["revoked"] is True
    assert onchain.token.revocation_root() != root and onchain_revoke["metadata"]["revocation_root"] == onchain.token.revocation_root()
    assert "token_id" not in onchain_revoke["metadata"]               # the record names the transaction, not the token
    m = revoke["metadata"]
    assert m["onchain"]["status"] == "SUCCESS" and m["complete"] is True and m["time_source"] == "block-timestamp"
    assert m["link"]["status"] == "DELETED" and set(m["link"]["deleted"]) >= {"commitment_opening", "token_address", "token_id", "commitment"}
    stored = _stored(c.consent_id)
    assert not stored["token_id"] and not stored["token_address"] and not stored["commitment"]
    assert any(s.value == f"Revoked on-chain. Tx: {onchain_revoke['tx_hash']}" for s in at.success)
    assert any(x.value == f"Block {receipt['blockNumber']} - gas used {receipt['gasUsed']} - revocation root updated." for x in at.caption)
    assert not any("Etherscan" in x.value for x in at.markdown)       # the in-memory chain has no public explorer
    assert any(m.value == "REVOKED" for m in at.markdown)


def test_failed_on_chain_revoke_is_shown_as_pending_and_completed_from_the_patient_screen(app_test, onchain, monkeypatch, patients):
    from services import blockchain_service as bc
    patient = patients[6]
    c = _consent(patient)
    token = _anchored(c)["token_id"]
    working = bc.revoke_onchain

    def down(consent):
        raise ConnectionError("the node does not answer")
    monkeypatch.setattr(bc, "revoke_onchain", down)
    # the revoke is retried until it confirms (decision D13); here the application stops after three attempts
    waits = _no_pause(monkeypatch, stop_after=3)
    at = _click(_patient_screen(app_test, patient), key=f"rv_{c.consent_id}")
    assert any(w.value == "Local revoke recorded; on-chain revoke failed: the node does not answer" for w in at.warning)
    assert any(x.value == "Still pending: on-chain revoke, link deletion." for x in at.caption)
    assert waits == [2, 3, 4] and [e["result"] for e in _rows(c.consent_id, "ONCHAIN_REVOKE")] == ["FAILED"] * 3
    failed = _rows(c.consent_id, "ONCHAIN_REVOKE")[-1]
    assert failed["result"] == "FAILED" and failed["tx_hash"] is None
    assert failed["metadata"]["read_before"] == {"revoked": False}    # the chain was read before the retry
    m = _rows(c.consent_id, "REVOKE_CONSENT")[-1]["metadata"]
    assert m["pending"] == ["onchain_revoke", "link_deletion"] and m["complete"] is False and m["shredded"]["shredded"] is True
    stored = _stored(c.consent_id)
    assert stored["revoked"] and stored["token_id"] == f"SBT-{token}" and not stored["commitment_opening"]   # the link is kept for the revoke
    assert onchain.token.check_valid(token) is True                   # the token is still valid on chain
    assert _ask(c)["deny_code"] == "REVOKED"                          # and the consent gives no access all the same
    # the row of the consent offers the completion, which submits the revoke again
    assert f"cr_{c.consent_id}" in [b.key for b in at.button]
    monkeypatch.setattr(bc, "revoke_onchain", working)
    at = _click(at, key=f"cr_{c.consent_id}")
    assert any(s.value == "Revocation completed." for s in at.success)
    assert any(s.value.startswith("Revoked on-chain. Tx: 0x") for s in at.success)
    done = _rows(c.consent_id, "REVOCATION_COMPLETION")[-1]
    assert done["result"] == "SUCCESS" and done["metadata"]["pending"] == [] and done["metadata"]["onchain"]["status"] == "SUCCESS"
    assert (done["metadata"]["onchain"]["attempt"], done["metadata"]["onchain"]["read_before"]) == (4, {"revoked": False})
    assert onchain.token.check_valid(token) is False and not _stored(c.consent_id)["token_id"]
    assert f"cr_{c.consent_id}" not in [b.key for b in at.button]


def test_on_chain_revoke_that_fails_is_retried_until_it_confirms_with_the_keys_destroyed_first(app_test, onchain, monkeypatch,
                                                                                                patients):
    """Decision D13 on the Patient screen: the keys are destroyed before the revoke is submitted, the revoke that fails
    is retried with the chain read before each retry, and the click ends once it confirms."""
    from services import blockchain_service as bc, data_vault, revocation_service
    patient = patients[20]
    _mock_verifier(onchain, monkeypatch)
    c = _consent(patient)
    token = _anchored(c)["token_id"]
    assert _ask(c, source=_source)["outcome"] == "GRANTED"            # a copy sealed under a key, and a recipient
    vault, working, seen = data_vault.default_vault(), bc.revoke_onchain, []

    def down_twice(consent):
        seen.append((vault.key_store.key_ids(c.consent_id), vault.has_copy(c.consent_id)))
        if len(seen) <= 2:
            raise ConnectionError("the node does not answer")
        return working(consent)
    monkeypatch.setattr(bc, "revoke_onchain", down_twice)
    waits = _no_pause(monkeypatch)
    at = _click(_patient_screen(app_test, patient), key=f"rv_{c.consent_id}")
    assert seen == [({}, False)] * 3 and waits == [2, 3]              # every attempt after the keys were destroyed
    attempts = _rows(c.consent_id, "ONCHAIN_REVOKE")
    assert [e["result"] for e in attempts] == ["FAILED", "FAILED", "SUCCESS"]
    assert [e["metadata"]["read_before"] for e in attempts] == [None, {"revoked": False}, {"revoked": False}]
    assert all(e["metadata"]["submitted_at"] for e in attempts) and onchain.token.check_valid(token) is False
    # the confirmed revoke keeps the times the client took for its transaction, a failed attempt none (decision D27)
    assert [e["metadata"]["times"] for e in attempts[:2]] == [None, None]
    sent = attempts[-1]["metadata"]["times"]
    assert 0 < sent["submitted_at"] <= sent["confirmed_at"]
    first = _rows(c.consent_id, "REVOKE_CONSENT")[-1]["metadata"]
    assert first["pending"] == ["onchain_revoke", "link_deletion"] and first["shredded"]["keys_destroyed"] == 1
    done = _rows(c.consent_id, "REVOCATION_COMPLETION")[-1]
    assert done["result"] == "SUCCESS" and done["metadata"]["pending"] == [] and done["metadata"]["onchain"]["attempt"] == 3
    assert any(s.value == f"Revoked on-chain. Tx: {attempts[-1]['tx_hash']}" for s in at.success)
    # the screen shows what this click deleted and destroyed, as its REVOKE_CONSENT record holds it, and not the
    # completion, which found nothing left to delete
    assert first["shredded"]["modules_deleted"] == ["Observation"] and done["metadata"]["shredded"]["keys_destroyed"] == 0
    assert any(i.value == "Consent-bound copy deleted: Observation. Keys destroyed: 1. Recipients notified: "
                          f"{', '.join(first['recipients'])}." for i in at.info) and first["recipients"]
    assert not any(x.value.startswith("Still pending") for x in at.caption)
    assert not _stored(c.consent_id)["token_id"] and revocation_service.pending_steps(c.consent_id) == []
    assert f"cr_{c.consent_id}" not in [b.key for b in at.button]


def test_revoke_whose_receipt_was_lost_is_read_from_the_chain_and_not_sent_again(app_test, onchain, monkeypatch, patients):
    """'Already revoked' counts as success (decision D13): the transaction of the first attempt is mined and its receipt
    does not come back. The chain read before the retry finds the token revoked, and nothing is sent a second time."""
    from services import blockchain_service as bc
    patient = patients[21]
    c = _consent(patient)
    token = _anchored(c)["token_id"]
    working, sent = bc.revoke_onchain, []

    def receipt_lost(consent):
        sent.append(working(consent))                                 # the transaction is mined
        raise TimeoutError("the receipt of the transaction did not arrive in time")
    monkeypatch.setattr(bc, "revoke_onchain", receipt_lost)
    waits = _no_pause(monkeypatch)
    blocks = onchain.w3.eth.block_number
    at = _click(_patient_screen(app_test, patient), key=f"rv_{c.consent_id}")
    assert len(sent) == 1 and waits == [2] and onchain.w3.eth.block_number == blocks + 1      # one transaction
    attempts = _rows(c.consent_id, "ONCHAIN_REVOKE")
    assert [e["result"] for e in attempts] == ["FAILED", "SUCCESS"] and onchain.token.check_valid(token) is False
    found = attempts[-1]
    assert (found["tx_hash"], found["block_number"]) == (sent[0]["tx_hash"], sent[0]["block_number"])
    assert (found["metadata"]["already_revoked"], found["metadata"]["read_before"], found["metadata"]["submitted_at"]) == (
        True, {"revoked": True}, None)
    assert [e["metadata"]["times"] for e in attempts] == [None, None]  # nothing of its own was confirmed: no client times
    assert any(s.value == f"Revoked on-chain: the chain already holds the token as revoked (Tx: {sent[0]['tx_hash']}, "
                          f"block {sent[0]['block_number']})." for s in at.success)
    assert _rows(c.consent_id, "REVOCATION_COMPLETION")[-1]["result"] == "SUCCESS" and not _stored(c.consent_id)["token_id"]


def test_a_record_that_names_the_revoked_token_of_another_consent_is_not_counted_as_revoked(onchain, patients):
    """'Already revoked' counts only for the token of the consent (decision D13): the chain read before a retry counts a
    token as revoked only when the token holds the commitment c of the consent. Here the record of consent A is written
    over to name the token of consent B, which is revoked already. The first attempt reverts, and the read before each
    retry finds a token that holds another commitment: every attempt is recorded FAILED with that reason, nothing is
    counted as revoked, no link is deleted, the on-chain revoke stays pending, and A's own token is still valid."""
    from database import consent_db
    from services import blockchain_service as bc, revocation_service
    patient = patients[24]
    a, b = _consent(patient), _consent(patients[25])
    own, other = _anchored(a)["token_id"], _anchored(b)["token_id"]
    assert bc.revoke_onchain(b)["status"] == 1 and onchain.token.check_valid(other) is False
    a.token_id = f"SBT-{other}"                                       # A's record written over to name B's token
    consent_db.update(a)
    held = {name: getattr(a, name) for name in revocation_service.TOKEN_FIELDS}
    signature, _ = revocation_service.sign_revocation(patient, a.consent_id)
    t, waits = bc.chain_time(), []
    out = revocation_service.revoke(a, patient, signature=signature, now=t["time"], time_label=t["source"],
                                    onchain_revoke=bc.revoke_onchain, onchain_read=bc.revocation_on_chain,
                                    wait=lambda attempt: waits.append(attempt) or attempt <= 3)
    assert out["result"] == "REVOKED" and out["shredded"]["shredded"] is True and waits == [2, 3, 4]
    assert out["complete"] is False and out["pending"] == ["onchain_revoke", "link_deletion"]
    assert out["onchain"]["status"] == "FAILED" and out["onchain"]["already_revoked"] is False
    attempts = _rows(a.consent_id, "ONCHAIN_REVOKE")
    assert [e["result"] for e in attempts] == ["FAILED"] * 3 and all(e["tx_hash"] is None for e in attempts)
    assert not any(e["metadata"]["already_revoked"] for e in attempts)
    assert "already revoked" in attempts[0]["metadata"]["error"]      # the first attempt sent B's token: it reverts
    assert all(e["metadata"]["error"] == "the token the record names holds another commitment than the commitment c of the "
                                         "consent, so it is not counted as the token of the consent"
               and e["metadata"]["read_before"] is None and e["metadata"]["submitted_at"] is None for e in attempts[1:])
    assert {name: getattr(a, name) for name in revocation_service.TOKEN_FIELDS} == held          # no link is deleted
    stored = _stored(a.consent_id)
    assert stored["token_id"] == f"SBT-{other}" and stored["token_address"] and stored["commitment"]
    assert revocation_service.pending_steps(a.consent_id) == ["onchain_revoke", "link_deletion"]
    assert _rows(a.consent_id, "REVOCATION_COMPLETION")[-1]["result"] == "PENDING"
    assert onchain.token.check_valid(own) is True                     # A's own token is not revoked, and not said to be


def test_the_chain_read_before_a_retry_names_the_token_of_the_consent_only(onchain, monkeypatch, patients):
    """blockchain_service.revocation_on_chain, the read before a retry (decision D13): the revoked flag of the token of
    the consent, with the transaction of its ConsentRevoked event; tx_hash and block_number are None when the node does
    not serve the query of the event; and a token that holds another commitment than the c of the consent is never
    counted: the read raises with the reason."""
    from services import blockchain_service as bc
    a, b = _consent(patients[26]), _consent(patients[27])
    own, other = _anchored(a)["token_id"], _anchored(b)["token_id"]
    assert bc.revocation_on_chain(a) == {"revoked": False, "tx_hash": None, "block_number": None}
    sent = bc.revoke_onchain(a)
    assert bc.revocation_on_chain(a) == {"revoked": True, "tx_hash": sent["tx_hash"], "block_number": sent["block_number"]}

    def no_events():
        raise ConnectionError("the node does not serve the query of events")
    monkeypatch.setattr(bc, "deploy_block", no_events)               # the query of the ConsentRevoked event fails
    assert bc.revocation_on_chain(a) == {"revoked": True, "tx_hash": None, "block_number": None}
    a.token_id = f"SBT-{other}"                                       # A's record names B's token, valid or revoked
    with pytest.raises(RuntimeError, match="the token the record names holds another commitment than the commitment c"):
        bc.revocation_on_chain(a)
    assert bc.revoke_onchain(b)["status"] == 1
    with pytest.raises(RuntimeError, match="the token the record names holds another commitment than the commitment c"):
        bc.revocation_on_chain(a)
    a.token_id = f"SBT-{own}"
    a.commitment = b.commitment                                       # and a record whose c is written over as well
    with pytest.raises(RuntimeError, match="the token the record names holds another commitment than the commitment c"):
        bc.revocation_on_chain(a)


def test_revoke_whose_receipt_was_lost_and_whose_event_cannot_be_read_is_shown_without_a_transaction(app_test, onchain,
                                                                                                      monkeypatch, patients):
    """'Already revoked' read from the chain when the node does not serve the query of the ConsentRevoked event: the
    attempt is recorded as confirmed without a transaction, and the screen says so without a Tx (decision D13)."""
    from services import blockchain_service as bc
    patient = patients[28]
    c = _consent(patient)
    token = _anchored(c)["token_id"]
    working, sent = bc.revoke_onchain, []

    def receipt_lost(consent):
        sent.append(working(consent))                                 # the transaction is mined
        raise TimeoutError("the receipt of the transaction did not arrive in time")

    def no_events():
        raise ConnectionError("the node does not serve the query of events")
    monkeypatch.setattr(bc, "revoke_onchain", receipt_lost)
    monkeypatch.setattr(bc, "deploy_block", no_events)
    waits = _no_pause(monkeypatch)
    at = _click(_patient_screen(app_test, patient), key=f"rv_{c.consent_id}")
    assert len(sent) == 1 and waits == [2] and onchain.token.check_valid(token) is False
    attempts = _rows(c.consent_id, "ONCHAIN_REVOKE")
    assert [e["result"] for e in attempts] == ["FAILED", "SUCCESS"]
    found = attempts[-1]
    assert (found["tx_hash"], found["block_number"], found["metadata"]["already_revoked"]) == (None, None, True)
    assert any(s.value == "Revoked on-chain: the chain already holds the token as revoked." for s in at.success)
    assert not any("Tx:" in s.value for s in at.success)
    assert _rows(c.consent_id, "REVOCATION_COMPLETION")[-1]["result"] == "SUCCESS" and not _stored(c.consent_id)["token_id"]


@pytest.mark.parametrize("when", ["before the verification", "after the verification"])
def test_revocation_during_the_request_path_releases_nothing(when, app_test, onchain, monkeypatch, patients):
    """Chapter 6 point 14: a revocation that lands during the request path, after the decision. Before the verification
    the on-chain revoke has not confirmed (the node does not answer it), so the verifier contract accepts the proof; after
    the verification the revoke confirms. Either way the record read again before the vault is opened is REVOKED and no
    data are released (decision D13)."""
    from services import blockchain_service as bc, data_vault, request_service, revocation_service
    patient = patients[22 if when.startswith("before") else 23]
    _mock_verifier(onchain, monkeypatch)
    c = _consent(patient)
    token = _anchored(c)["token_id"]
    vault, verify, working = data_vault.default_vault(), bc.verify_decision, bc.revoke_onchain

    def node_down(consent):
        raise ConnectionError("the node does not answer")

    def withdraw():
        t, _ = request_service.decision_time()
        signature, _ = revocation_service.sign_revocation(patient, c.consent_id)
        out = revocation_service.revoke(c, patient, signature=signature, now=t["time"], time_label=t["source"],
                                        onchain_revoke=node_down if when.startswith("before") else working,
                                        onchain_read=bc.revocation_on_chain, wait=lambda attempt: False)
        assert out["result"] == "REVOKED" and out["shredded"]["shredded"] is True

    def verified_around_a_revocation(presented):
        if when.startswith("before"):
            withdraw()
        answer = verify(presented)
        if not when.startswith("before"):
            withdraw()
        return answer
    monkeypatch.setattr(bc, "verify_decision", verified_around_a_revocation)
    out = _ask(c, source=_source)
    assert out["allow"] is True and out["proof_verified"] is True and out["verification"]["accepted"] is True
    assert out["outcome"] == "DENIED" and out["deny_code"] == "REVOKED" and out["failed_checks"] == ["VL"]
    assert out["data"] == {} and out["modules"] == [] and not vault.has_copy(c.consent_id)
    access = _rows(c.consent_id, "DATA_ACCESS")[-1]
    assert access["result"] == "DENIED" and access["metadata"]["modules_released"] == []
    assert access["metadata"]["proof_reference"]["tx_hash"] == out["verification"]["tx_hash"]          # accepted on chain
    # the proof was accepted on chain while the token was valid; the token is revoked once the revoke confirms
    assert onchain.token.check_valid(token) is (when.startswith("before"))
    assert revocation_service.pending_steps(c.consent_id) == (["onchain_revoke", "link_deletion"] if when.startswith("before") else [])


def _wait_for_anchor(cid):
    for t in threading.enumerate():
        if t.name == f"anchor-{cid[:8]}":
            t.join(timeout=60)
            assert not t.is_alive()


def test_revoke_while_the_anchoring_job_runs_stays_pending_and_the_job_revokes_the_token_it_minted(app_test, onchain, monkeypatch, patients, guardian_of):
    from services import blockchain_service as bc, revocation_service
    patient = patients[13]
    guardian_of(patient)                                              # the guardians of G name the patient (line 18)
    c = _consent(patient, approvals=["did:parent:A"], token=False, majority_in=3000)
    gate, mint = threading.Event(), bc.mint_consent

    def held_mint(consent):                                           # the job runs, and its mint is not on chain yet
        gate.wait(60)
        return mint(consent)
    monkeypatch.setattr(bc, "mint_consent", held_mint)
    at = _click(_guardian_screen(app_test, c.consent_id, "did:parent:B"), "Sign Consent via VC")
    assert any("Anchoring on" in i.value for i in at.info) and _stored(c.consent_id)["token_id"] == f"SBT-LOCAL-{c.consent_id[:8]}"
    # the other guardian revokes while the anchoring job is still under way
    at = _click(_guardian_screen(app_test, c.consent_id, "did:parent:A"), "Revoke Consent (as guardian)")
    assert any(w.value == "Local revoke recorded; on-chain revoke failed: the mint of this consent is not confirmed on chain yet"
               for w in at.warning)
    assert any(x.value == "Still pending: on-chain revoke, link deletion." for x in at.caption)
    assert not any(s.value == "Consent revoked (local ledger)." for s in at.success)
    revoke = _rows(c.consent_id, "REVOKE_CONSENT")[-1]
    m = revoke["metadata"]
    assert revoke["result"] == "SUCCESS" and m["complete"] is False and m["pending"] == ["onchain_revoke", "link_deletion"]
    assert m["onchain"]["status"] == "FAILED" and m["link"]["status"] == "DEFERRED" and m["shredded"]["shredded"] is True
    stored = _stored(c.consent_id)
    assert stored["revoked"] and stored["commitment"] and not stored["commitment_opening"]     # the link is kept for the revoke
    assert revocation_service.pending_steps(c.consent_id) == ["onchain_revoke", "link_deletion"]
    assert f"cr_{c.consent_id}" in [b.key for b in _patient_screen(app_test, patient).button]   # Complete Revocation is offered
    assert onchain.token.consent_count() == 0 and _ask(c)["deny_code"] == "REVOKED"
    # the mint arrives: the job records it and revokes the token at once
    gate.set()
    _wait_for_anchor(c.consent_id)
    (minted,) = _rows(c.consent_id, "ONCHAIN_MINT")
    token = minted["metadata"]["token_id"]
    assert minted["result"] == "SUCCESS" and onchain.token.consent_count() == 1
    assert onchain.token.check_valid(token) is False and onchain.token.consent_of(token)["revoked"] is True
    assert [e["result"] for e in _rows(c.consent_id, "ONCHAIN_REVOKE")] == ["FAILED", "SUCCESS"]
    # the job read the chain before its retry (decision D13): the token of the consent, not revoked yet, so it was sent
    sent = _rows(c.consent_id, "ONCHAIN_REVOKE")[-1]["metadata"]
    assert (sent["read_before"], sent["already_revoked"], sent["attempt"]) == ({"revoked": False}, False, 2) and sent["submitted_at"]
    done = _rows(c.consent_id, "REVOCATION_COMPLETION")[-1]
    assert done["result"] == "SUCCESS" and done["metadata"]["pending"] == [] and done["metadata"]["onchain"]["status"] == "SUCCESS"
    assert done["metadata"]["time_source"] == "block-timestamp" and done["metadata"]["link"]["status"] == "DELETED"
    stored = _stored(c.consent_id)
    assert stored["revoked"] and not stored["token_id"] and not stored["token_address"] and not stored["commitment"]
    assert revocation_service.pending_steps(c.consent_id) == []
    at = _guardian_screen(app_test, c.consent_id, "did:parent:A")
    assert any(i.value == f"Found consent for Patient: `{patient}` (state: REVOKED)" for i in at.info)
    assert not any("Already anchored" in s.value for s in at.success)
    assert f"cr_{c.consent_id}" not in [b.key for b in _patient_screen(app_test, patient).button]


def test_revoke_finds_a_mint_that_is_on_chain_and_not_recorded_yet_and_revokes_its_token(app_test, onchain, monkeypatch, patients, guardian_of):
    from services import blockchain_service as bc, revocation_service
    patient = patients[14]
    guardian_of(patient)                                              # the guardians of G name the patient (line 18)
    c = _consent(patient, approvals=["did:parent:A"], token=False, majority_in=3000)
    gate, mined = threading.Event(), threading.Event()

    def confirmed_late(consent):                                      # the mint is in a block, and its receipt has not come back
        address, _ = bc.chain_v4.derive_consent_address(consent.patient_did, consent.consent_id)
        receipt = bc.token_client().mint_consent(address, consent.commitment)
        mined.set()
        gate.wait(60)
        consent.token_address = receipt["token_address"]
        return receipt
    monkeypatch.setattr(bc, "mint_consent", confirmed_late)
    _click(_guardian_screen(app_test, c.consent_id, "did:parent:B"), "Sign Consent via VC")
    assert mined.wait(60) and onchain.token.consent_count() == 1 and _stored(c.consent_id)["token_id"] == f"SBT-LOCAL-{c.consent_id[:8]}"
    at = _click(_guardian_screen(app_test, c.consent_id, "did:parent:A"), "Revoke Consent (as guardian)")
    assert any(s.value.startswith("Revoked on-chain. Tx: 0x") for s in at.success)
    assert not any(s.value == "Consent revoked (local ledger)." for s in at.success)
    m = _rows(c.consent_id, "REVOKE_CONSENT")[-1]["metadata"]
    assert m["onchain"]["status"] == "SUCCESS" and m["complete"] is True and m["pending"] == []
    assert onchain.token.check_valid(1) is False
    gate.set()
    _wait_for_anchor(c.consent_id)
    # the receipt of the mint arrives after the revocation: nothing of the token is left in the revoked record
    assert [e["result"] for e in _rows(c.consent_id, "ONCHAIN_MINT")] == ["SUCCESS"]
    assert [e["result"] for e in _rows(c.consent_id, "ONCHAIN_REVOKE")] == ["SUCCESS"]       # one revoke, not two
    stored = _stored(c.consent_id)
    assert stored["revoked"] and not stored["token_id"] and not stored["token_address"] and not stored["commitment"]
    assert _rows(c.consent_id, "REVOCATION_COMPLETION")[-1]["result"] == "SUCCESS"
    assert revocation_service.pending_steps(c.consent_id) == [] and onchain.token.check_valid(1) is False


def test_revoke_of_a_consent_whose_mint_no_job_recorded_records_the_mint_and_revokes_on_chain(app_test, onchain, patients,
                                                                                               guardian_of):
    from services import blockchain_service as bc
    patient = patients[15]
    guardian_of(patient, patients[16])                                # Algorithm 5.1 for the guardian who revokes (line 18)
    c = _consent(patient, majority_in=3000)                           # the local token, and no anchoring job in this process
    address, _ = bc.chain_v4.derive_consent_address(c.patient_did, c.consent_id)
    sent = bc.token_client().mint_consent(address, c.commitment)      # the mint is on chain, the record does not know it
    at = _click(_guardian_screen(app_test, c.consent_id, "did:parent:A"), "Revoke Consent (as guardian)")
    assert any(s.value.startswith("Revoked on-chain. Tx: 0x") for s in at.success)
    (minted,) = _rows(c.consent_id, "ONCHAIN_MINT")
    assert minted["tx_hash"] == sent["tx_hash"] and minted["metadata"]["reconciled_from_chain"] is True
    assert [e["action"] for e in _rows(c.consent_id)][-5:] == ["STATE_CHECK", "ONCHAIN_MINT", "IDENTITY_VERIFICATION",
                                                               "ONCHAIN_REVOKE", "REVOKE_CONSENT"]
    assert onchain.token.check_valid(sent["token_id"]) is False and not _stored(c.consent_id)["token_id"]
    # a consent with a local token and no mint on chain is revoked in the local ledger, as before
    other = _consent(patients[16], majority_in=3000)
    at = _click(_guardian_screen(app_test, other.consent_id, "did:parent:A"), "Revoke Consent (as guardian)")
    assert any(s.value == "Consent revoked (local ledger)." for s in at.success)
    assert _rows(other.consent_id, "REVOKE_CONSENT")[-1]["metadata"]["onchain"]["status"] == "NOT_APPLICABLE"
    assert not _rows(other.consent_id, "ONCHAIN_REVOKE")


@pytest.mark.parametrize("failure, index", [("raised", 18), ("not recorded", 19)])
def test_a_mint_on_chain_that_cannot_be_recorded_keeps_the_on_chain_revoke_pending(failure, index, app_test, onchain,
                                                                                    monkeypatch, patients, guardian_of):
    """The mint of the consent is on chain and the record does not name it, and it cannot be recorded now: the chain
    fails while it is asked again for the token (raised), or no longer answers with it (not recorded). The on-chain
    step fails with the reason and stays pending, and the link to the token is kept: the revocation is not completed
    in the local ledger while the token stays valid on chain (fail closed). The error of the chain is shown and
    recorded without the path of its endpoint, where a provider keeps its key."""
    from services import anchor_service, blockchain_service as bc, revocation_service
    from services.safe_text import markdown_text
    key = "made-up-key-0123456789abcdef"
    guardian_of(patients[index])                                      # Algorithm 5.1 for the guardian who revokes (line 18)
    c = _consent(patients[index], majority_in=3000)                   # the local token, and no anchoring job
    address, _ = bc.chain_v4.derive_consent_address(c.patient_did, c.consent_id)
    sent = bc.token_client().mint_consent(address, c.commitment)      # the mint is on chain, the record does not know it

    def unrecorded(consent, audit_db, consent_db):
        if failure == "raised":
            raise RuntimeError(f"Max retries exceeded with url: https://provider.invalid/v3/{key}")
        return {"status": "none"}
    monkeypatch.setattr(anchor_service, "reconcile", unrecorded)
    at = _click(_guardian_screen(app_test, c.consent_id, "did:parent:A"), "Revoke Consent (as guardian)")
    reason = "the token found on chain for this consent could not be recorded" + (
        " (Max retries exceeded with url: https://provider.invalid)" if failure == "raised" else "")
    assert any(w.value == "Local revoke recorded; on-chain revoke failed: " + markdown_text(reason) for w in at.warning)
    assert not any(s.value == "Consent revoked (local ledger)." for s in at.success)
    m = _rows(c.consent_id, "REVOKE_CONSENT")[-1]["metadata"]
    assert m["onchain"]["status"] == "FAILED" and m["onchain"]["error"] == reason and m["complete"] is False
    assert revocation_service.pending_steps(c.consent_id) == ["onchain_revoke", "link_deletion"]
    assert _stored(c.consent_id)["revoked"] and onchain.token.check_valid(sent["token_id"]) is True
    assert key not in str(_rows(c.consent_id)) and key not in _page_text(at)


def test_no_consent_is_revoked_or_taken_over_while_the_time_of_the_chain_cannot_be_read(app_test, onchain, monkeypatch, patients):
    from services import blockchain_service as bc
    patient = patients[7]
    c = _consent(patient, majority_in=-1)
    _anchored(c)

    class Down:                                                       # a node that does not answer
        class w3:
            class eth:
                @staticmethod
                def get_block(_):
                    raise ConnectionError("the node does not answer")
    monkeypatch.setattr(bc, "token_client", lambda read_only=False: Down())
    at = _patient_screen(app_test, patient)
    assert any(e.value.startswith("The time of the chain could not be read (provider failed\\: the node does not answer). "
                                  "In on-chain mode the server clock is not used") for e in at.error)
    assert not {f"rv_{c.consent_id}", f"tr_{c.consent_id}"} & {b.key for b in at.button}
    at = _guardian_screen(app_test, c.consent_id)
    assert "Revoke Consent (as guardian)" not in _labels(at)
    assert any(x.value == "The time of the chain could not be read, so a revocation cannot be requested now." for x in at.caption)
    assert not _rows(c.consent_id, "REVOKE_CONSENT") and not _rows(c.consent_id, "STATE_CHECK")


def test_older_contract_mode_keeps_the_revoke_of_consentsbtv3(app_test, monkeypatch, patients):
    from blockchain import onchain_ui
    from database import consent_db
    from services import blockchain_service as bc
    patient = patients[8]
    c = _consent(patient)
    c.token_id = "SBT-4"                                              # a token of the older contract: no per-consent address
    consent_db.update(c)
    revoked = []

    class Client:                                                     # stands for the client of ConsentSBTv3
        class w3:
            class eth:
                @staticmethod
                def get_block(_):
                    return {"timestamp": int(datetime.now().timestamp()) - 20, "number": 77}

        def revoke(self, token_id):
            revoked.append(token_id)
            return {"tx_hash": "0x" + "ab" * 32, "status": 1, "block_number": 78, "gas_used": 30000, "explorer_tx": ""}

    class Chain:
        ConsentContract = Client

        @staticmethod
        def is_configured():
            return True

        @staticmethod
        def explorer_tx(tx_hash):
            return "https://sepolia.etherscan.io/tx/" + tx_hash
    monkeypatch.setattr(bc, "chain", Chain)                           # CONTRACT_ADDRESS without CONTRACT_V4_ADDRESS
    monkeypatch.setattr(onchain_ui, "_cached_status", lambda: {"mode": "onchain", "chain_id": 1337, "is_sepolia": False, "block": 77,
                                                               "balance_eth": 1.0, "contract": "0x" + "11" * 20,
                                                               "contract_has_code": True, "signer_is_owner": True})
    assert bc.onchain_enabled() and not bc.v4_enabled() and not bc.has_chain_token(c)
    at = _click(_patient_screen(app_test, patient), key=f"rv_{c.consent_id}")
    assert revoked == [4]
    row = _rows(c.consent_id, "ONCHAIN_REVOKE")[-1]
    assert (row["result"], row["tx_hash"], row["block_number"]) == ("SUCCESS", "0x" + "ab" * 32, 78)
    assert any(x.value == "Block 78 - gas used 30000." for x in at.caption)       # the older contract keeps no revocation root
    assert _rows(c.consent_id, "REVOKE_CONSENT")[-1]["metadata"]["time_source"] == "block-timestamp"


# ---- B6: the take-over at majority -------------------------------------------------------------------------------------

def test_take_over_in_demo_mode_reissues_a_committed_consent_signed_by_the_patient_over_its_commitment(app_test, patients):
    from database import consent_db
    from services import commitment_service, identity_service as ids
    from services import data_vault
    from services.key_store import KeyDestroyedError
    patient = patients[9]
    c = _consent(patient, scope=["Observation", "Medication"], majority_in=-1)
    vault = data_vault.default_vault()
    vault.seal_from_source(c, _source)                                # the copy sealed when the consent was issued
    kept, old_keys = vault.export_copy(c.consent_id), vault.key_store.key_ids(c.consent_id)
    at = _patient_screen(app_test, patient)
    assert any(m.value == "**SUSPENDED**" for m in at.markdown)
    assert any(x.value == f"`{c.consent_id[:8]}...`: the patient has reached the age of majority. "
               "The consent is suspended until the patient takes it over." for x in at.caption)
    before = len(_rows(c.consent_id))
    at = _click(at, key=f"tr_{c.consent_id}")
    old = consent_db.get(c.consent_id)
    new = consent_db.get(old.successor_id)
    assert any(s.value == f"Consent re-issued to the patient: {new.consent_id} (guardian set: the patient, threshold 1)." for s in at.success)
    assert any(m.value == f"RE-ISSUED as `{new.consent_id[:8]}...`" for m in at.markdown) and any(m.value == "**ACTIVE**" for m in at.markdown)
    assert f"tr_{c.consent_id}" not in [b.key for b in at.button] and f"rv_{new.consent_id}" in [b.key for b in at.button]
    # the old consent: the transition to REVOKED was checked first, then the consent was retired
    assert [e["action"] for e in _rows(c.consent_id)[before:]] == ["STATE_CHECK", "CAPACITY_TRANSITION"]
    check, transition = _rows(c.consent_id)[before:]
    assert (check["metadata"]["lifecycle"]["target"], check["metadata"]["lifecycle"]["VALID"], check["result"]) == ("REVOKED", True, "SUSPENDED")
    assert check["metadata"]["requested_by"] == patient and transition["result"] == "SUCCESS"
    assert old.revoked and old.revoked_by == "CAPACITY_TRANSITION"
    # decision D15: the copy of the old consent and its keys were destroyed at the take-over, and the row records it;
    # the re-issued consent was sealed from the source record of the application, under keys of its own
    assert not vault.has_copy(c.consent_id) and not vault.key_store.has_key(c.consent_id)
    assert transition["metadata"]["shredded"]["shredded"] is True and transition["metadata"]["shredded"]["keys_destroyed"] == 2
    assert transition["metadata"]["shredded"]["key_ids"] == [old_keys[m] for m in sorted(old_keys)]
    blob = kept["Observation"]
    with pytest.raises(KeyDestroyedError):                            # the ciphertext kept before does not open
        vault.key_store.decrypt(c.consent_id, "Observation", bytes.fromhex(blob["nonce"]), bytes.fromhex(blob["ciphertext"]))
    assert vault.modules(old.successor_id) == ["Medication", "Observation"]
    assert transition["metadata"]["successor_sealed"]["modules"] == ["Observation", "Medication"]
    # the re-issued consent: the patient alone, threshold one, committed and signed over the commitment
    assert (new.guardian_dids, new.threshold, new.signatures, new.predecessor_id) == ([patient], 1, [patient], c.consent_id)
    assert new.commitment and commitment_service.verify_opening(new.commitment, new.commitment_opening)
    assert commitment_service.opening_matches_consent(new, new.commitment_opening) and new.commitment != c.commitment
    entry = _stored(new.consent_id)["signature_data"][patient]
    assert entry["version"] == 2 and ids.verify_signature_v2(patient, new.consent_id, new.commitment, entry["signature"]) is True
    assert ids.verify_signature(patient, new.consent_id, entry["signature"]) is False       # not the older form
    assert new.token_id == f"SBT-LOCAL-{new.consent_id[:8]}"
    assert [e["action"] for e in _rows(new.consent_id)] == ["SIGN_CONSENT", "MINT_SBT"]
    assert _ask(new, scope=["Medication"], source=_source)["outcome"] == "GRANTED"          # the re-issued consent gives access
    assert _ask(old, source=_source)["deny_code"] == "REVOKED"                              # the replaced one gives none


def test_take_over_in_on_chain_mode_mints_the_reissue_on_consentsbtv4_and_revokes_the_old_token(app_test, onchain, patients):
    from database import consent_db
    from services import request_service
    patient = patients[10]
    c = _consent(patient, majority_in=-1)
    old_token = _anchored(c)["token_id"]
    count, root = onchain.token.consent_count(), onchain.token.revocation_root()
    at = _click(_patient_screen(app_test, patient), key=f"tr_{c.consent_id}")
    old = consent_db.get(c.consent_id)
    new = consent_db.get(old.successor_id)
    assert new is not None and new.token_id == f"SBT-{count + 1}" and new.token_address and new.token_address != c.token_address
    # on chain the transition is one mint and one revocation
    assert onchain.token.consent_count() == count + 1
    assert onchain.token.consent_of(count + 1) == {"commitment": int(new.commitment, 16), "revoked": False}
    assert onchain.token.contract.functions.ownerOf(count + 1).call() == new.token_address
    assert onchain.token.check_valid(count + 1) is True and onchain.token.check_valid(old_token) is False
    assert onchain.token.revocation_root() != root
    (mint,) = _rows(new.consent_id, "ONCHAIN_MINT")
    revoke = _rows(c.consent_id, "ONCHAIN_REVOKE")[-1]
    assert mint["result"] == "SUCCESS" and onchain.w3.eth.get_transaction_receipt(mint["tx_hash"])["status"] == 1
    assert revoke["result"] == "SUCCESS" and onchain.w3.eth.get_transaction_receipt(revoke["tx_hash"])["to"] == onchain.stack["token"]
    assert mint["block_number"] < revoke["block_number"]              # minted first, then the old token revoked
    # both rows keep the times the client took when it sent each transaction and read its receipt (decisions D22, D27)
    for row in (mint, revoke):
        times = row["metadata"]["times"]
        assert set(times) == {"submitted_at", "confirmed_at"} and 0 < times["submitted_at"] <= times["confirmed_at"]
    assert mint["metadata"]["times"]["confirmed_at"] <= revoke["metadata"]["times"]["submitted_at"]
    assert not _rows(new.consent_id, "MINT_SBT")                      # no local token for the re-issue
    actions = [e["action"] for e in _rows(c.consent_id)]
    assert actions[-3:] == ["STATE_CHECK", "ONCHAIN_REVOKE", "CAPACITY_TRANSITION"]
    assert _rows(c.consent_id, "STATE_CHECK")[-1]["metadata"]["time"]["source"] == "block-timestamp"
    transition = _rows(c.consent_id, "CAPACITY_TRANSITION")[-1]
    assert transition["result"] == "SUCCESS" and transition["metadata"]["onchain"] == ["mint", "revoke"]
    assert (transition["metadata"]["mint_tx"], transition["metadata"]["revoke_tx"]) == (mint["tx_hash"], revoke["tx_hash"])
    assert _stored(new.consent_id)["signature_data"][patient]["version"] == 2
    assert any(s.value == f"Consent re-issued to the patient: {new.consent_id} (guardian set: the patient, threshold 1)." for s in at.success)
    assert any(x.value == f"New token #{count + 1} minted in block {mint['block_number']} (tx {mint['tx_hash']}). "
               f"Old token revoked in block {revoke['block_number']} (tx {revoke['tx_hash']})." for x in at.caption)
    # the decision rule allows the named clinician on the re-issued consent at the time of the chain, for a request she signed
    t, _ = request_service.decision_time()
    assert request_service.decide(new, CLINICIAN, ["Observation"], "Treatment", "AU", t["time"], signed=True)["ALLOW"] is True
    assert request_service.decide(old, CLINICIAN, ["Observation"], "Treatment", "AU", t["time"], signed=True)["DENY"] == ["REVOKED"]


def test_take_over_waits_in_on_chain_mode_until_the_token_of_the_old_consent_is_confirmed(app_test, onchain, patients):
    from database import consent_db
    patient = patients[11]
    c = _consent(patient, majority_in=-1)                             # threshold met, the mint is not confirmed yet
    count = onchain.token.consent_count()
    at = _click(_patient_screen(app_test, patient), key=f"tr_{c.consent_id}")
    assert any(w.value == "The consent was not re-issued: its own token is not confirmed yet. Try again after the anchoring."
               for w in at.warning)
    assert consent_db.get(c.consent_id).successor_id is None and onchain.token.consent_count() == count
    assert not _rows(c.consent_id, "CAPACITY_TRANSITION") and f"tr_{c.consent_id}" in [b.key for b in at.button]
    _anchored(c)                                                      # once the token is on chain the take-over goes through
    at = _click(at, key=f"tr_{c.consent_id}")
    assert consent_db.get(c.consent_id).successor_id and onchain.token.consent_count() == count + 2


def test_failed_revoke_of_the_old_token_is_submitted_again_by_the_same_click(app_test, onchain, monkeypatch, patients):
    from database import consent_db
    from services import blockchain_service as bc
    patient = patients[12]
    c = _consent(patient, majority_in=-1)
    old_token = _anchored(c)["token_id"]
    working = bc.revoke_onchain

    def down(consent):
        raise ConnectionError("the node does not answer")
    monkeypatch.setattr(bc, "revoke_onchain", down)
    at = _click(_patient_screen(app_test, patient), key=f"tr_{c.consent_id}")
    assert any(w.value == "The consent is re-issued and the old consent gives no access any more. The revocation of its "
               "token on chain failed: click again to submit it." for w in at.warning)
    old = consent_db.get(c.consent_id)
    new = consent_db.get(old.successor_id)
    assert old.revoked and new.token_id.startswith("SBT-") and onchain.token.check_valid(old_token) is True
    assert _rows(c.consent_id, "CAPACITY_TRANSITION")[-1]["result"] == "REVOKE-PENDING"
    assert any(m.value == f"RE-ISSUED as `{new.consent_id[:8]}...`" for m in at.markdown)
    assert f"tr_{c.consent_id}" in [b.key for b in at.button]         # the same click is offered again
    monkeypatch.setattr(bc, "revoke_onchain", working)
    at = _click(at, key=f"tr_{c.consent_id}")
    assert onchain.token.check_valid(old_token) is False and _rows(c.consent_id, "CAPACITY_TRANSITION")[-1]["result"] == "SUCCESS"
    assert len(_rows(new.consent_id, "ONCHAIN_MINT")) == 1            # nothing is minted a second time
    assert f"tr_{c.consent_id}" not in [b.key for b in at.button]
    assert any(x.value.startswith("Old token revoked in block ") for x in at.caption)


# ---- Decision D16 (Chapter 6 point 19): what is kept after a revocation ------------------------------------------------
# Option B of the decision: line 4 of Algorithm 6.4 deletes the link between the token and the patient that is held
# outside the audit ledger, and Section 6.2.4 lists what the ledger keeps after a revocation. The test follows Layan's
# case on the in-memory chain: a consent made in the patient form for a minor, approved by her two guardians and minted,
# used by the clinician, re-issued to the patient at her majority and minted again, used again, and revoked by the
# patient. The ground for keeping the ledger under Article 17(3) of the GDPR is stated in the text, not here.

# The fields of every row of the ledger (database/audit_db.log).
LEDGER_FIELDS = {"event_id", "timestamp", "actor_did", "actor_role", "action", "patient_did", "consent_id", "scope", "purpose",
                 "result", "metadata", "event_digest", "previous_digest", "sequence", "onchain", "tx_hash", "block_number"}
# What the ledger keeps of the two consents after the revocation, as Section 6.2.4 lists it: every row, in its order,
# with the fields of the row that name a token. A field names a token when it holds its number, its per-consent
# address, its commitment c, the transaction of its mint or of its revoke, or a signature over its c (an approval). A row
# that names a transaction keeps its block beside it. Every row also names the patient and the consent.
KEPT_OF_THE_REPLACED_CONSENT = [
    ("CREATE_CONSENT", []), ("SCHEDULE_TRANSITION", []),
    ("IDENTITY_VERIFICATION", []), ("SIGN_CONSENT", ["metadata.signature"]),         # Mr Faisal's approval over c
    ("IDENTITY_VERIFICATION", []), ("SIGN_CONSENT", ["metadata.signature"]),         # Mrs Huda's approval over c
    ("MINT_SBT", []), ("ONCHAIN_MINT", ["metadata.explorer_tx", "metadata.token_id", "tx_hash"]),
    ("IDENTITY_VERIFICATION", []), ("STATE_CHECK", []), ("DATA_ACCESS", []),         # the request of the clinician
    ("STATE_CHECK", []), ("ONCHAIN_REVOKE", ["metadata.token_id", "tx_hash"]),       # the transition at majority
    ("CAPACITY_TRANSITION", ["metadata.mint_tx", "metadata.new_token_id", "metadata.old_token_id", "metadata.revoke_tx"])]
KEPT_OF_THE_REVOKED_CONSENT = [
    ("SIGN_CONSENT", ["metadata.signature"]),                                        # the patient's signature over the new c
    ("ONCHAIN_MINT", ["metadata.token_id", "tx_hash"]),
    ("IDENTITY_VERIFICATION", []), ("STATE_CHECK", []), ("DATA_ACCESS", []),         # the request of the clinician
    ("STATE_CHECK", []), ("ONCHAIN_REVOKE", ["tx_hash"]), ("WITHDRAWAL_NOTIFICATION", []),   # the revocation
    ("REVOKE_CONSENT", ["metadata.onchain.tx_hash"])]
# Keys under which a store gives the number of a token (or its leaf, the number less one).
TOKEN_NUMBER_KEYS = {"token_id", "old_token_id", "new_token_id", "token", "tokenId"}


def _tokens_on_chain(chain):
    """Every token of the contract with what names it: its number (SBT-n in a record), its per-consent address, its
    commitment c and the transactions of its mint and of its revoke, read from the chain."""
    from services import commitment_service as cs
    found = []
    for n in range(1, chain.token.consent_count() + 1):
        issued = chain.token.contract.events.ConsentIssued().get_logs(from_block=0, argument_filters={"tokenId": n})
        revoked = chain.token.contract.events.ConsentRevoked().get_logs(from_block=0, argument_filters={"tokenId": n})
        c = chain.token.consent_of(n)["commitment"]
        found.append({"n": n, "address": chain.token.contract.functions.ownerOf(n).call().lower(),
                      "c": c, "c_hex": cs.commitment_hex(c),
                      "transactions": [chain.Web3.to_hex(e["transactionHash"]).lower() for e in issued + revoked]})
    return found


def _names_a_token(path, value, tokens, parties, consent_ids):
    """True when one value that a store holds names a token: its number under a key of a token number (or its leaf
    index), its label SBT-n, its per-consent address, its commitment c (as hex or as a number), a transaction of its
    mint or of its revoke, or a signature that verifies as an approval over its c of one of the parties of the consents,
    which is how anyone who reads the chain would find the token from a stored approval (Algorithm 5.2)."""
    import re
    from services import identity_service as ids
    key = path.rsplit(".", 1)[-1]
    if isinstance(value, bool) or value is None:
        return False
    if isinstance(value, int):
        return any(value == t["c"] or (key in TOKEN_NUMBER_KEYS and value == t["n"]) or (key == "leaf_index" and value == t["n"] - 1)
                   for t in tokens)
    if not isinstance(value, str):
        return False
    text = value.lower()
    for t in tokens:
        if re.search(rf"\bsbt-{t['n']}\b", text) or t["address"][2:] in text or t["c_hex"][2:].lower() in text \
                or value.strip() == str(t["c"]) or any(tx[2:] in text for tx in t["transactions"]):
            return True
        if key == "signature" and re.fullmatch(r"0x[0-9a-fA-F]{130}", value) and any(
                ids.verify_signature_v2(did, cid, t["c_hex"], value, allow_demo_key=True) for did in parties for cid in consent_ids):
            return True
    return False


def _fields_naming_a_token(value, tokens, parties, consent_ids, path=""):
    """The paths of the fields of a stored value (a row, a record, a job, a notice, a file read as JSON) that name a
    token, sorted."""
    found = []
    if isinstance(value, dict):
        for name, inner in value.items():
            found += _fields_naming_a_token(inner, tokens, parties, consent_ids, f"{path}.{name}" if path else str(name))
    elif isinstance(value, (list, tuple)):
        for inner in value:
            found += _fields_naming_a_token(inner, tokens, parties, consent_ids, path)
    elif _names_a_token(path, value, tokens, parties, consent_ids):
        found.append(path)
    return sorted(set(found))


def test_after_a_revocation_the_ledger_keeps_what_section_6_2_4_lists_and_no_store_outside_it_joins_a_token_to_the_patient(
        app_test, onchain, monkeypatch, patients, guardian_of, caplog):
    import copy, dataclasses, json, logging
    from database import audit_db, consent_db
    from services import anchor_service, credential_status, data_vault, identity_service as ids, notification_service
    from services import revocation_service
    caplog.set_level(logging.DEBUG, logger="halah")                    # the loggers of the application
    patient = patients[29]
    guardian_of(patient, born=_born(1).isoformat())                   # her guardians name her, and she is 18 tomorrow
    _mock_verifier(onchain, monkeypatch)

    # the patient form: a consent of a minor, so her transition at majority is scheduled
    before = set(consent_db.CONSENTS)
    at = app_test.from_file(os.path.join(ROOT, "app.py"), default_timeout=120).run()
    [s for s in at.selectbox if s.label == "Patient DID (Identity Pointer)"][0].set_value(patient).run()
    [m for m in at.multiselect if m.label.startswith("Data Access Scope")][0].set_value(["Observation"]).run()
    [t for t in at.text_input if t.label == "Start Time (YYYY-MM-DD HH:MM:SS)"][0].set_value(
        (datetime.now() - timedelta(days=1)).strftime("%Y-%m-%d %H:%M:%S")).run()
    [t for t in at.text_input if t.label == "Expiry Time (YYYY-MM-DD HH:MM:SS)"][0].set_value(
        (datetime.now() + timedelta(days=30)).strftime("%Y-%m-%d %H:%M:%S")).run()
    at = _click(at, "Initial Consent")
    assert not at.error
    (first,) = set(consent_db.CONSENTS) - before
    # her two guardians approve over c on the Guardian screen, and the anchoring job mints the token
    for guardian in G:
        at = _click(_guardian_screen(app_test, first, guardian), "Sign Consent via VC")
        assert not at.error
    _wait_for_anchor(first)
    assert consent_db.get(first).token_id == "SBT-1" and anchor_service.job_status(first)["status"] == "done"
    assert _ask(consent_db.get(first), source=_source)["outcome"] == "GRANTED"
    # her majority: the chain is two days ahead, and she takes the consent over on the Patient screen
    onchain.tester.time_travel(onchain.w3.eth.get_block("latest").timestamp + 2 * 86400)
    _click(_patient_screen(app_test, patient), key=f"tr_{first}")
    second = consent_db.get(first).successor_id
    assert consent_db.get(second).token_id == "SBT-2"
    assert _ask(consent_db.get(second), source=_source)["outcome"] == "GRANTED"
    kept_before = {e["event_id"]: copy.deepcopy(e) for e in audit_db.get() if e["consent_id"] in (first, second)}

    # the patient revokes the re-issued consent on the Patient screen
    at = _click(_patient_screen(app_test, patient), key=f"rv_{second}")
    assert any(s.value.startswith("Revoked on-chain. Tx: 0x") for s in at.success)
    tokens = _tokens_on_chain(onchain)
    assert [t["n"] for t in tokens] == [1, 2] and all(len(t["transactions"]) == 2 for t in tokens)   # minted, then revoked
    assert onchain.token.check_valid(1) is False and onchain.token.check_valid(2) is False
    parties = [patient] + G
    ids_ = [first, second]

    # ---- the ledger: every row is kept unchanged, and it keeps exactly what Section 6.2.4 lists ----
    rows = {cid: [e for e in audit_db.get() if e["consent_id"] == cid] for cid in ids_}
    assert all(kept_before[e["event_id"]] == e for cid in ids_ for e in rows[cid] if e["event_id"] in kept_before)
    assert set(kept_before) <= {e["event_id"] for cid in ids_ for e in rows[cid]}                 # nothing removed
    assert all(audit_db.event_digest(e) == e["event_digest"] for cid in ids_ for e in rows[cid])
    assert all(set(e) == LEDGER_FIELDS and e["patient_did"] == patient for cid in ids_ for e in rows[cid])
    assert all(e["block_number"] is not None for cid in ids_ for e in rows[cid] if e["tx_hash"])
    assert [(e["action"], _fields_naming_a_token(e, tokens, parties, ids_)) for e in rows[first]] == KEPT_OF_THE_REPLACED_CONSENT
    assert [(e["action"], _fields_naming_a_token(e, tokens, parties, ids_)) for e in rows[second]] == KEPT_OF_THE_REVOKED_CONSENT
    # so anyone who holds the ledger can join each token to the patient: the ledger is what Section 6.2.4 says it keeps
    for t, cid in zip(tokens, ids_):
        assert any(_fields_naming_a_token(e, [t], parties, ids_) for e in rows[cid])

    # ---- every store outside the ledger: none of them joins a token to the patient ----
    retained = {}
    for cid in ids_:
        record = consent_db.get(cid)
        assert record.revoked and record.state == "REVOKED"
        # the link held outside the ledger (unlink_consent): the per-consent address, the token, c and its opening
        assert all(getattr(record, name) in (None, "", {}, []) for name in revocation_service.LINK_FIELDS)
        retained[f"consent record {cid} (in memory)"] = dataclasses.asdict(record)
        retained[f"consent record {cid} (database file)"] = _stored(cid)
        retained[f"anchoring job of {cid}"] = anchor_service.job_status(cid)
        vault = data_vault.default_vault()
        assert vault.modules(cid) == [] and vault.key_store.key_ids(cid) == {} and vault.key_store.is_destroyed(cid)
        retained[f"vault copy of {cid}"] = vault.export_copy(cid)
        retained[f"destruction record of {cid}"] = vault.key_store.destruction_record(cid)
    assert revocation_service.revocation_evidence(consent_db.get(second))["link_deleted"] is True
    retained["notices sent"] = [n for n in notification_service.OUTBOX if n.get("consent_id") in ids_ or n.get("patient_did") == patient]
    assert retained["notices sent"]
    with open(ids.CREDENTIALS_PATH, encoding="utf-8") as f:
        retained["credential store"] = json.load(f)
    if os.path.exists(credential_status.status_list_path()):
        with open(credential_status.status_list_path(), encoding="utf-8") as f:
            retained["status lists"] = json.load(f)
    retained["log records"] = [r.getMessage() for r in caplog.records if r.name.startswith("halah")]
    named = {store: _fields_naming_a_token(value, tokens, parties, ids_) for store, value in retained.items()}
    assert {store: fields for store, fields in named.items() if fields} == {}
    # what the records keep of the approvals: who approved, and the signer and the form of each approval, without its
    # signature. A request that follows is refused for the revocation, and a second revocation changes nothing
    for cid, approvers in ((first, G), (second, [patient])):
        stored = _stored(cid)
        assert stored["signatures"] == approvers
        assert all((stored["signature_data"][d]["signature"], stored["signature_data"][d]["version"]) == (None, 2) for d in approvers)
    refused = _ask(consent_db.get(second))
    assert refused["outcome"] == "DENIED" and refused["deny_code"] == "REVOKED" and refused["failed_checks"] == ["VL"]
    again = revocation_service.revoke(consent_db.get(second), patient, revocation_service.sign_revocation(patient, second)[0],
                                      onchain_revoke=revocation_service.NO_CHAIN)
    assert again["result"] == "ALREADY_REVOKED" and again["complete"] is True
