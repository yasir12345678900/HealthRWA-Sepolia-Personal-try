"""The issuance path as the running application performs it (thesis Chapter 5), with Streamlit's test runner (no browser).

A1 the guardian is verified with Algorithm 5.1 before an approval is accepted, and a refused credential is recorded.
A2 the approval is an EIP-712 signature over the consent commitment c, not over the consent identifier.
A3 the threshold N decides activation: the N-th distinct valid approval from a member of G reaches it.
A4 the mint is the mint of ConsentSBTv4: a per-consent address and the commitment, nothing else, as a background job.
   Decisions D3 and SEC1: with the chain configured and the derived keys refused, as the application refuses them, a
   guardian is the did:key of a wallet, at the creation of the consent and at its approval, and the patient's wallet
   address is bound inside the commitment.
   Decision D9: in on-chain mode the consent becomes ACTIVE when the receipt of its mint is confirmed. From the N-th
   approval to the receipt it is PENDING_TOKEN and a request is refused by VL. A raised, reverted or missing receipt
   is recorded and leaves it pending, and "Anchor now" looks for the commitment on chain before it submits again.
   Decision D10: a consent whose approvals no longer verify over its current commitment is not offered a mint again.
   (The tests of A3 run in demo mode, which keeps the rule of the build: the local identifier issues the consent.)
E  the deployment command deploys the four contracts, reads them back and writes their addresses into the env file.

The chain is an in-memory EVM with the real bytecode of blockchain/abi (no network, no Sepolia). The key of the owner is
derived from a label in this file: it is a test key and holds nothing. Every test that revokes a credential reads and
writes its own status list file."""
import json, os, threading
from web3.logs import DISCARD
from datetime import datetime, timedelta
from types import SimpleNamespace
import pytest
from request_signing import sign_steps, submit_signed

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TEST_KEY_LABEL = "halah issuance wiring test owner"            # the owner key is derived from this label (not a secret)
PATIENT = "did:patient:x"
CLINICIAN = "did:hospital:001"


# ---- fixtures and helpers ----------------------------------------------------------------------------------------------

@pytest.fixture()
def app_test(monkeypatch):
    try:
        from streamlit.testing.v1 import AppTest
    except Exception:
        pytest.skip("streamlit testing API not available")
    monkeypatch.chdir(ROOT)
    return AppTest


@pytest.fixture(autouse=True)
def wards(guardian_of, treating_clinician_of):
    """The demonstration guardians are also the guardians of the test patients (Algorithm 5.1, line 18). The tests of
    this file name all five of them in G, the uncle included. The named clinician treats the test patient (D8)."""
    guardian_of(PATIENT, "did:patient:layan",
                guardians=("did:parent:A", "did:parent:B", "did:parent:C", "did:parent:D", "did:parent:E"))
    treating_clinician_of(PATIENT)


@pytest.fixture()
def anchor_calls(monkeypatch):
    from blockchain import onchain_ui
    calls = []
    monkeypatch.setattr(onchain_ui, "render_onchain_anchor_async", lambda c, a, d: calls.append(c.consent_id))   # no chain is contacted
    return calls


@pytest.fixture()
def status_store(tmp_path, monkeypatch):
    path = tmp_path / "credential_status.json"
    monkeypatch.setenv("HALAH_STATUS_LIST_PATH", str(path))        # a revocation made in one test reaches no other
    return path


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
    return SimpleNamespace(w3=w3, Web3=Web3, v4=v4, deploy=deploy_v4, tester=w3.provider.ethereum_tester, key=key,
                           key_hex=Web3.to_hex(key), signer=signer, stack=stack, chain_id=w3.eth.chain_id)


@pytest.fixture()
def chain(base, monkeypatch):
    """The chain in its fresh state: whatever a test does is undone after it. The expected chain is this one."""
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


def _consent(guardians, threshold=2, commit=True, patient=PATIENT, expiry=None):
    from database import consent_db
    from services import commitment_service
    from services.consent_service import create_consent
    c = create_consent(patient, CLINICIAN, guardians, ["Observation"], "Treatment",
                       (datetime.now() - timedelta(days=1)).isoformat(),
                       (expiry or datetime.now() + timedelta(days=30)).isoformat(), threshold=threshold)
    if commit:
        commitment_service.commit_consent(c)                         # as the patient form does
    consent_db.save(c)
    return c


def _guardian_screen(AppTest, cid):
    at = AppTest.from_file(os.path.join(ROOT, "app.py"), default_timeout=120).run()
    at.sidebar.selectbox[0].set_value("Guardian").run()
    [t for t in at.text_input if t.label == "Enter Target Consent ID"][0].set_value(cid).run()
    return at


def _approve(at, did):
    [s for s in at.selectbox if s.label == "Select Your Guardian DID Identity"][0].set_value(did).run()
    sign_steps(at)                                                    # the guardian signs in the wallet first (D3)
    [b for b in at.button if b.label == "Sign Consent via VC"][0].click().run()
    return at


def _rows(cid, action):
    from database import audit_db
    return [e for e in audit_db.get() if e["consent_id"] == cid and e["action"] == action]


def _stored(cid):
    from database import db
    return [r for r in db.all_rows("consents") if r["consent_id"] == cid][0]                 # the row in SQLite, not the object in memory


def _wait_for_anchor(cid):
    for t in threading.enumerate():
        if t.name == f"anchor-{cid[:8]}":
            t.join(timeout=60)


def _decision(c, requester=CLINICIAN):
    """The decision as the request screen takes it: the approval check that fits the record."""
    from services import identity_service as ids
    from services.access_service import decision_matrix
    return decision_matrix(c, "AU", verify_sig=ids.approval_check(c), verify_did=ids.verify_identity, requester_did=requester,
                           request_purpose="Treatment", request_scope=["Observation"], va_approvals_only=True)


# ---- A1: Algorithm 5.1 before an approval ----------------------------------------------------------------------------

def test_guardian_with_a_revoked_credential_is_refused_and_recorded(app_test, anchor_calls, status_store):
    from services import credential_status
    c = _consent(["did:parent:A", "did:parent:D"])
    credential_status.revoke_credential("did:parent:D")              # the issuer publishes the next status list
    at = _approve(_guardian_screen(app_test, c.consent_id), "did:parent:D")
    errors = [e.value for e in at.error]
    assert any("Guardian credential is not valid (Status_valid: the credential was revoked by its issuer)" in e for e in errors)
    assert not any("CREDENTIAL_REVOKED" in e for e in errors)        # the screen shows words, the ledger the reason code
    rows = _rows(c.consent_id, "SIGN_CONSENT")
    assert len(rows) == 1 and rows[0]["result"] == "REJECTED" and rows[0]["actor_did"] == "did:parent:D"
    assert rows[0]["metadata"]["reason"] == "CREDENTIAL_REVOKED"
    checks = rows[0]["metadata"]["credential_checks"]
    assert checks["Status_valid"] is False and checks["Sig_VC"] is True and checks["DID_resolved"] is True
    assert not _rows(c.consent_id, "IDENTITY_VERIFICATION")           # evidence is recorded for a valid verification only
    stored = _stored(c.consent_id)
    assert stored["signatures"] == [] and not stored["signature_data"] and not stored["token_id"] and not anchor_calls
    at = _approve(at, "did:parent:A")                                 # the other guardian is not touched by it
    assert not at.error and any("Multi-sig: 1/2" in s.value for s in at.success)


def test_guardian_whose_credential_carries_another_role_is_refused(app_test, anchor_calls):
    c = _consent(["did:parent:A", "did:hospital:002"])               # a clinician named as a guardian
    at = _approve(_guardian_screen(app_test, c.consent_id), "did:hospital:002")
    assert any("Role_match: the credential does not carry the role this step requires" in e.value for e in at.error)
    rows = _rows(c.consent_id, "SIGN_CONSENT")
    assert [r["result"] for r in rows] == ["REJECTED"] and rows[0]["metadata"]["reason"] == "AUTHORITY_MISMATCH"
    assert _stored(c.consent_id)["signatures"] == []


def test_accepted_approval_records_the_identity_verification_first(app_test, anchor_calls):
    from database import audit_db
    c = _consent(["did:parent:A", "did:parent:B"])
    at = _approve(_guardian_screen(app_test, c.consent_id), "did:parent:A")
    assert any("Guardian identity and credential verified" in s.value for s in at.success)
    mine = [e for e in audit_db.get() if e["consent_id"] == c.consent_id]
    assert [e["action"] for e in mine] == ["IDENTITY_VERIFICATION", "SIGN_CONSENT"]
    ident, sign = mine
    assert (ident["actor_did"], ident["actor_role"], ident["result"], ident["patient_did"]) == ("did:parent:A", "Guardian", "VALID", PATIENT)
    ev = ident["metadata"]
    assert ev["reason"] == "OK" and ev["required_role"] == "guardian" and ev["claims"]["role"] == "guardian"
    # line 18: the credential names the patient of C; its other wards (did:patient:layan here) do not enter the ledger
    assert ev["claims"]["guardianOf"] == [PATIENT] and "did:patient:layan" not in json.dumps(ident)
    assert all(ev["checks"].values()) and len(ev["checks"]) == 10 and ev["checks"]["Ward_match"] is True
    assert ev["status_sequence"] == 0
    assert sign["metadata"]["credential_id"] == ev["credential_id"] == "urn:halah:vc:guardian:did:parent:A"
    assert sign["metadata"]["credential_issuer"] == ev["issuer"]
    at = _approve(at, "did:parent:A")                                 # the second click writes nothing at all
    assert any("already signed" in w.value for w in at.warning)
    assert len([e for e in audit_db.get() if e["consent_id"] == c.consent_id]) == 2


def test_patient_form_refuses_a_guardian_or_clinician_whose_credential_is_revoked(app_test, status_store):
    from database import consent_db
    from services import credential_status, identity_service as ids

    def create(clinician, guardians):
        at = app_test.from_file(os.path.join(ROOT, "app.py"), default_timeout=120).run()
        at.multiselect[0].set_value(["Observation"]).run()
        [t for t in at.text_input if t.label.startswith("Authorised ") and t.label.endswith(" DID")][0].set_value(clinician).run()
        [t for t in at.text_area if t.label.startswith("Designated Guardian DIDs")][0].set_value(guardians).run()
        [b for b in at.button if b.label == "Initial Consent"][0].click().run()
        return at

    credential_status.revoke_credential("did:parent:D")
    credential_status.revoke_credential("did:hospital:003")
    assert ids.verify_vc("did:parent:D", role="guardian") is True     # the four conditions alone do not see the status list
    before = set(consent_db.CONSENTS)
    at = create(CLINICIAN, "did:parent:A,did:parent:D")
    assert any("valid guardian credential" in e.value for e in at.error)
    at = create("did:hospital:003", "did:parent:A,did:parent:B")
    assert any("The authorised" in e.value and "credential" in e.value for e in at.error)
    assert set(consent_db.CONSENTS) == before                         # nothing was created
    at = create("did:hospital:002", "did:parent:A,did:parent:B")
    assert not at.error and any("created and logged" in s.value for s in at.success)


# ---- A2: the approval is signed over the consent commitment -------------------------------------------------------------

def test_consent_created_in_the_form_carries_a_commitment_and_keeps_its_opening_off_the_ledger(app_test):
    from database import audit_db, consent_db
    from models.consent import Consent
    from services import commitment_service as cs
    before = set(consent_db.CONSENTS)
    at = app_test.from_file(os.path.join(ROOT, "app.py"), default_timeout=120).run()
    at.multiselect[0].set_value(["Observation", "Medication"]).run()
    [b for b in at.button if b.label == "Initial Consent"][0].click().run()
    assert not at.error and any("created and logged" in s.value for s in at.success)
    (cid,) = set(consent_db.CONSENTS) - before
    stored = _stored(cid)
    c = Consent(**stored)
    assert stored["commitment"].startswith("0x") and len(stored["commitment"]) == 66
    assert list(stored["commitment_opening"]) == list(cs.OPENING_FIELDS)
    assert all(isinstance(v, str) and v.isdigit() for v in stored["commitment_opening"].values())
    assert cs.verify_opening(stored["commitment"], stored["commitment_opening"]) is True
    assert cs.opening_matches_consent(c, stored["commitment_opening"]) is True
    assert stored["signatures"] == [] and stored["token_id"] is None and stored["token_address"] is None
    assert any(f"Commitment:</b> {stored['commitment'][:18]}..." in m.value for m in at.markdown)   # shown shortened in the badge
    row = _rows(cid, "CREATE_CONSENT")[0]
    text = json.dumps(row, default=str)
    assert stored["commitment"] not in text and stored["commitment_opening"]["blinding"] not in text
    assert stored["commitment"][2:] not in json.dumps([e for e in audit_db.get() if e["consent_id"] == cid], default=str)


def test_approval_on_the_screen_is_signed_over_the_commitment(app_test, anchor_calls):
    from services import identity_service as ids
    c = _consent(["did:parent:A", "did:parent:B"])
    at = _approve(_guardian_screen(app_test, c.consent_id), "did:parent:A")
    assert any("EIP-712 signature over the consent commitment verified" in s.value and "Multi-sig: 1/2" in s.value for s in at.success)
    stored = _stored(c.consent_id)
    entry = stored["signature_data"]["did:parent:A"]
    assert entry["scheme"] == "EIP-712" and entry["version"] == 2 and entry["signer"] == ids.guardian_address("did:parent:A")
    assert stored["commitment"] == c.commitment                       # the approval did not change what was committed
    assert ids.verify_signature_v2("did:parent:A", c.consent_id, stored["commitment"], entry["signature"]) is True
    assert ids.verify_signature("did:parent:A", c.consent_id, entry["signature"]) is False      # not the older approval
    assert ids.verify_signature_v2("did:parent:A", c.consent_id, int(stored["commitment"], 16) + 1, entry["signature"]) is False
    assert ids.verify_signature_v2("did:parent:B", c.consent_id, stored["commitment"], entry["signature"]) is False
    meta = _rows(c.consent_id, "SIGN_CONSENT")[-1]["metadata"]
    assert meta["version"] == 2 and meta["signature"] == entry["signature"] and meta["guardian_address"] == entry["signer"]
    assert meta["signature_count"] == 1 and meta["threshold"] == 2


def test_record_without_a_commitment_is_committed_at_its_first_approval(app_test, anchor_calls):
    from services import commitment_service as cs, identity_service as ids
    c = _consent(["did:parent:A", "did:parent:B"], commit=False)     # made before the commitment existed, no approval yet
    assert _stored(c.consent_id)["commitment"] is None
    at = _approve(_guardian_screen(app_test, c.consent_id), "did:parent:A")
    stored = _stored(c.consent_id)
    assert not at.error and cs.verify_opening(stored["commitment"], stored["commitment_opening"]) is True
    assert stored["signature_data"]["did:parent:A"]["version"] == 2
    at = _approve(at, "did:parent:B")
    assert _stored(c.consent_id)["commitment"] == stored["commitment"]                       # committed once
    sig = _stored(c.consent_id)["signature_data"]["did:parent:B"]["signature"]
    assert ids.verify_signature_v2("did:parent:B", c.consent_id, stored["commitment"], sig) is True


def test_old_record_with_approvals_over_the_identifier_keeps_that_form(app_test, anchor_calls):
    from database import consent_db
    from services import identity_service as ids
    c = _consent(["did:parent:A", "did:parent:B"], commit=False)
    sig, addr = ids.sign_consent("did:parent:A", c.consent_id)       # an approval of the earlier build
    c.signatures.append("did:parent:A"); c.signature_data["did:parent:A"] = {"signer": addr, "signature": sig}
    consent_db.save(c)
    at = _approve(_guardian_screen(app_test, c.consent_id), "did:parent:B")
    assert not at.error and any("Multi-sig: 2/2" in s.value and "commitment" not in s.value for s in at.success)
    stored = _stored(c.consent_id)
    entry = stored["signature_data"]["did:parent:B"]
    assert stored["commitment"] is None and "version" not in entry
    assert ids.verify_signature("did:parent:B", c.consent_id, entry["signature"]) is True
    assert "version" not in _rows(c.consent_id, "SIGN_CONSENT")[-1]["metadata"]
    m = _decision(consent_db.get(c.consent_id))
    assert m["VI"] is True and m["ALLOW"] is True                     # the old record still opens


def test_guardian_with_a_registered_wallet_address_is_not_approved_by_the_derived_key(app_test, anchor_calls):
    from database import consent_db
    from eth_account import Account
    from eth_utils import keccak
    from services import identity_service as ids
    c = _consent(["did:parent:A", "did:parent:B"])
    wallet = Account.from_key(keccak(text="halah issuance wiring test wallet of guardian A"))   # a key the server does not hold
    c.guardian_addresses = {"did:parent:A": wallet.address}
    consent_db.save(c)
    at = _approve(_guardian_screen(app_test, c.consent_id), "did:parent:A")
    assert any("EIP-712 signature verification failed" in e.value for e in at.error)
    stored = _stored(c.consent_id)
    assert stored["signatures"] == [] and not stored["signature_data"] and not _rows(c.consent_id, "SIGN_CONSENT")
    sig, addr = ids.sign_consent_v2("did:parent:A", c.consent_id, c.commitment, signer=wallet)   # what the wallet itself would sign
    assert addr == wallet.address and ids.verify_signature_v2("did:parent:A", c.consent_id, c.commitment, sig, address=wallet.address) is True
    at = _approve(at, "did:parent:B")                                 # a guardian without a registered address is not affected
    assert not at.error and any("Multi-sig: 1/2" in s.value for s in at.success)


def test_A2_screen_approval_replayed_into_another_consent_fails_VA(app_test, anchor_calls):
    """The approval of another consent does not verify over this commitment: the count of Algorithm 5.2 does not count
    it, so VA fails and the consent reads PENDING_SIGNATURE (decisions D10 and D11); VI, which judges the requester,
    holds."""
    from database import consent_db
    first, second = _consent(["did:parent:A", "did:parent:B"]), _consent(["did:parent:A", "did:parent:B"])
    for c in (first, second):
        at = _guardian_screen(app_test, c.consent_id)
        _approve(_approve(at, "did:parent:A"), "did:parent:B")
    first, second = consent_db.get(first.consent_id), consent_db.get(second.consent_id)
    assert _decision(first)["ALLOW"] is True and _decision(second)["ALLOW"] is True
    own = second.signature_data["did:parent:A"]
    second.signature_data["did:parent:A"] = dict(first.signature_data["did:parent:A"])       # the approval of the other consent
    m = _decision(second)
    assert m["VA"] is False and m["ALLOW"] is False and m["VI"] is True
    assert m["DENY"] == ["APPROVAL-PENDING", "NOT-ISSUED"] and m["REASONS"] == {"APPROVAL-PENDING": "APPROVAL-NOT-VERIFIED"}
    second.signature_data["did:parent:A"] = own
    assert _decision(second)["ALLOW"] is True


def test_approval_check_fits_the_record():
    from models.consent import Consent
    from services import commitment_service as cs, identity_service as ids
    c = Consent("fit-1", PATIENT, CLINICIAN, ["did:parent:A"], "Treatment", ["Observation"], 1,
                start_date=(datetime.now() - timedelta(days=1)).isoformat(), expiry_date=(datetime.now() + timedelta(days=30)).isoformat())
    old, _ = ids.sign_consent("did:parent:A", c.consent_id)
    c.signature_data["did:parent:A"] = {"signature": old}
    assert ids.approval_check(c)("did:parent:A", c.consent_id, old) is True                  # no commitment: the older approval
    cs.commit_consent(c)
    new, addr = ids.sign_consent_v2("did:parent:A", c.consent_id, c.commitment)
    assert ids.approval_check(c)("did:parent:A", c.consent_id, old) is False                 # with a commitment only an approval over it
    c.signature_data["did:parent:A"] = {"scheme": "EIP-712", "version": 2, "signer": addr, "signature": new}
    assert ids.approval_check(c)("did:parent:A", c.consent_id, new) is True
    assert ids.approval_check(c)("did:parent:A", "another-consent", new) is False
    c.commitment = None                                               # the commitment is gone and the consent is not revoked
    assert ids.approval_check(c)("did:parent:A", c.consent_id, new) is False
    c.signature_data["did:parent:A"] = {"signer": addr, "signature": new}                    # passed off as an older approval
    assert ids.approval_check(c)("did:parent:A", c.consent_id, new) is False
    c.signature_data["did:parent:A"] = {"scheme": "EIP-712", "version": 2, "signer": addr, "signature": new}
    c.revoked = True                                                  # a revocation deletes the commitment: nothing is verified again
    assert ids.approval_check(c)("did:parent:A", c.consent_id, new) is True
    assert ids.approval_check(c)("did:parent:Z", c.consent_id, new) is False                 # only for an approval that is recorded


def test_request_screen_accepts_approvals_made_over_the_commitment(app_test, anchor_calls):
    c = _consent(["did:parent:A", "did:parent:B"])
    _approve(_approve(_guardian_screen(app_test, c.consent_id), "did:parent:A"), "did:parent:B")
    at = app_test.from_file(os.path.join(ROOT, "app.py"), default_timeout=120).run()
    at.sidebar.selectbox[0].set_value(at.sidebar.selectbox[0].options[2]).run()               # the role of the requester
    [t for t in at.text_input if t.label == "Enter Authorised Consent ID"][0].set_value(c.consent_id).run()
    [t for t in at.text_input if t.label.endswith("DID (requester)")][0].set_value(CLINICIAN).run()
    assert not any("(VI) failed" in e.value for e in at.error)
    assert any(s.value == "Authorised Data Scope" for s in at.subheader)


# ---- A3: the threshold N decides activation ----------------------------------------------------------------------------

def test_two_of_three_is_issued_at_the_second_approval_and_the_third_mints_nothing(app_test, anchor_calls):
    c = _consent(["did:parent:A", "did:parent:B", "did:parent:C"], threshold=2)
    state_lines = lambda at: [i.value for i in at.info if i.value.startswith("Found consent for Patient")]
    at = _approve(_guardian_screen(app_test, c.consent_id), "did:parent:B")
    assert any("Multi-sig: 1/2" in s.value for s in at.success)
    assert state_lines(at) == [f"Found consent for Patient: `{PATIENT}` (state: PENDING_SIGNATURE)"]
    assert not _rows(c.consent_id, "MINT_SBT") and not _stored(c.consent_id)["token_id"] and anchor_calls == []
    from database import consent_db
    m = _decision(consent_db.get(c.consent_id))                       # a request before the threshold
    assert (m["VI"], m["VA"], m["VL"], m["ALLOW"]) == (True, False, False, False)
    assert m["DENY"] == ["APPROVAL-PENDING", "NOT-ISSUED"]           # the codes of VA and VL, in the order of the table (D11)
    at = _approve(at, "did:parent:C")
    assert any("Multi-sig: 2/2" in s.value for s in at.success)
    assert state_lines(at) == [f"Found consent for Patient: `{PATIENT}` (state: ACTIVE)"]     # the state the click left
    assert len(_rows(c.consent_id, "MINT_SBT")) == 1 and anchor_calls == [c.consent_id]
    assert _stored(c.consent_id)["token_id"] == f"SBT-LOCAL-{c.consent_id[:8]}"
    assert _decision(consent_db.get(c.consent_id))["ALLOW"] is True
    at = _approve(at, "did:parent:A")                                 # the third guardian approves after the threshold
    assert not at.error and any("Multi-sig: 3/2" in s.value for s in at.success)
    assert state_lines(at) == [f"Found consent for Patient: `{PATIENT}` (state: ACTIVE)"]
    assert any("The threshold was reached before this approval" in x.value for x in at.caption)
    stored = _stored(c.consent_id)
    assert stored["signatures"] == ["did:parent:B", "did:parent:C", "did:parent:A"]
    assert stored["signature_data"]["did:parent:A"]["version"] == 2
    assert [r["metadata"]["signature_count"] for r in _rows(c.consent_id, "SIGN_CONSENT")] == [1, 2, 3]
    assert len(_rows(c.consent_id, "MINT_SBT")) == 1 and anchor_calls == [c.consent_id]       # one token, one anchoring
    assert stored["token_id"] == f"SBT-LOCAL-{c.consent_id[:8]}"


def test_three_of_five_stays_pending_at_two_and_is_issued_at_the_third(app_test, anchor_calls):
    guardians = ["did:parent:A", "did:parent:B", "did:parent:C", "did:parent:D", "did:parent:E"]
    c = _consent(guardians, threshold=3)
    at = _guardian_screen(app_test, c.consent_id)
    for n, did in enumerate(["did:parent:E", "did:parent:A"], start=1):
        at = _approve(at, did)
        assert not at.error and any(f"Multi-sig: {n}/3" in s.value for s in at.success)
        assert not _stored(c.consent_id)["token_id"] and anchor_calls == []
    at = _approve(at, "did:parent:C")
    assert any("Multi-sig: 3/3" in s.value for s in at.success)
    stored = _stored(c.consent_id)
    assert stored["signatures"] == ["did:parent:E", "did:parent:A", "did:parent:C"] and stored["threshold"] == 3
    assert stored["token_id"] == f"SBT-LOCAL-{c.consent_id[:8]}" and anchor_calls == [c.consent_id]
    assert len(_rows(c.consent_id, "MINT_SBT")) == 1 and len(_rows(c.consent_id, "IDENTITY_VERIFICATION")) == 3


def test_no_token_is_recorded_for_a_revoked_consent_that_reaches_its_threshold(app_test, anchor_calls):
    from database import consent_db
    c = _consent(["did:parent:A", "did:parent:B"])
    at = _approve(_guardian_screen(app_test, c.consent_id), "did:parent:A")
    consent_db.revoke(c.consent_id)                                   # revoked while it waits for the second approval
    before = _stored(c.consent_id)
    rows = len(_rows(c.consent_id, "SIGN_CONSENT")), len(_rows(c.consent_id, "IDENTITY_VERIFICATION"))
    at = _approve(at, "did:parent:B")
    # an approval is not added to a revoked consent: nothing is signed, committed or recorded
    assert [w.value for w in at.warning] == ["This consent is revoked: an approval cannot be added."]
    assert not any("Multi-sig" in s.value for s in at.success) and not at.error
    assert any(i.value == f"Found consent for Patient: `{PATIENT}` (state: REVOKED)" for i in at.info)
    stored = _stored(c.consent_id)
    assert stored["signatures"] == ["did:parent:A"] and list(stored["signature_data"]) == ["did:parent:A"]
    assert all(stored[name] == before[name] for name in ("signatures", "signature_data", "commitment", "commitment_opening"))
    assert (len(_rows(c.consent_id, "SIGN_CONSENT")), len(_rows(c.consent_id, "IDENTITY_VERIFICATION"))) == rows == (1, 1)
    assert not _rows(c.consent_id, "MINT_SBT") and not _stored(c.consent_id)["token_id"] and anchor_calls == []


def test_consent_revoked_before_any_approval_is_not_committed_again_by_a_click_on_sign(app_test, anchor_calls):
    from database import consent_db
    from services import revocation_service
    c = _consent(["did:parent:A", "did:parent:B"])                    # committed by the form, no approval yet
    assert _stored(c.consent_id)["commitment"] and _stored(c.consent_id)["commitment_opening"]
    at = _guardian_screen(app_test, c.consent_id)
    [s for s in at.selectbox if s.label == "Select Your Guardian DID Identity"][0].set_value("did:parent:A").run()
    sign_steps(at)                                                    # the revoker signs in the wallet first (D3)
    [b for b in at.button if b.label == "Revoke Consent (as guardian)"][0].click().run()
    assert any(s.value.startswith("Consent revoked by guardian did:parent:A.") for s in at.success)
    revoked = _stored(c.consent_id)
    assert revoked["revoked"] and not revoked["commitment"] and not revoked["commitment_opening"]   # deleted with the revocation
    assert _rows(c.consent_id, "REVOKE_CONSENT")[-1]["metadata"]["link"]["status"] == "DELETED"
    # the other guardian clicks Sign on the revoked consent
    at = _approve(_guardian_screen(app_test, c.consent_id), "did:parent:B")
    assert [w.value for w in at.warning] == ["This consent is revoked: an approval cannot be added."]
    assert not at.success and not at.error
    stored = _stored(c.consent_id)
    assert not stored["commitment"] and not stored["commitment_opening"] and stored["signatures"] == [] and not stored["signature_data"]
    assert not stored["token_id"] and anchor_calls == []
    assert not _rows(c.consent_id, "SIGN_CONSENT") and not _rows(c.consent_id, "MINT_SBT")
    # the one verification recorded is Algorithm 5.1 for the guardian who revoked: the click on Sign added none
    assert [e["actor_did"] for e in _rows(c.consent_id, "IDENTITY_VERIFICATION")] == ["did:parent:A"]
    assert revocation_service.revocation_evidence(consent_db.get(c.consent_id))["link_deleted"] is True


# ---- A4: the mint of ConsentSBTv4 -----------------------------------------------------------------------------------

def test_second_approval_mints_on_consentsbtv4_with_a_per_consent_address_and_the_commitment_only(app_test, onchain):
    from blockchain.contract import did_to_address
    c = _consent(["did:parent:A", "did:parent:B"], patient="did:patient:layan")
    at = _guardian_screen(app_test, c.consent_id)
    assert any(f"chain {onchain.chain_id} - block" in s.value for s in at.sidebar.success)
    assert any(x.value == f"Consent contract: ConsentSBTv4 {onchain.stack['token']}" for x in at.sidebar.caption)
    assert any(x.value == f"Decision verifier: {onchain.stack['verifier']}" for x in at.sidebar.caption)
    at = _approve(at, "did:parent:A")
    assert onchain.token.consent_count() == 0 and not _rows(c.consent_id, "ONCHAIN_MINT")     # below the threshold nothing is sent
    at = _approve(at, "did:parent:B")
    assert any("Anchoring on" in i.value for i in at.info)            # the mint is a background job
    assert len(_rows(c.consent_id, "MINT_SBT")) == 1
    _wait_for_anchor(c.consent_id)

    (row,) = _rows(c.consent_id, "ONCHAIN_MINT")
    assert row["result"] == "SUCCESS" and row["onchain"] is True and row["metadata"]["token_id"] == 1
    # the times the client took when it sent the mint and read its receipt (decisions D22 and D27)
    times = row["metadata"]["times"]
    assert set(times) == {"submitted_at", "confirmed_at"} and 0 < times["submitted_at"] <= times["confirmed_at"]
    stored = _stored(c.consent_id)
    assert stored["token_id"] == "SBT-1" and onchain.Web3.is_checksum_address(stored["token_address"])
    assert onchain.token.consent_of(1) == {"commitment": int(stored["commitment"], 16), "revoked": False}
    assert onchain.token.check_valid(1) is True and onchain.token.token_of_commitment(stored["commitment"]) == 1
    assert onchain.token.contract.functions.ownerOf(1).call() == stored["token_address"]
    # the address is per consent: neither the address ConsentSBTv3 gave the patient nor that of any participant
    people = {did_to_address(d) for d in ("did:patient:layan", CLINICIAN, "did:parent:A", "did:parent:B")}
    assert stored["token_address"] not in people
    # the transaction carries the selector, the address and the commitment, and nothing else
    tx = onchain.w3.eth.get_transaction(row["tx_hash"])
    fn, args = onchain.token.contract.decode_function_input(tx["input"])
    assert fn.fn_name == "mintConsent" and args == {"to": stored["token_address"], "commitment": int(stored["commitment"], 16)}
    assert len(bytes(tx["input"])) == 4 + 32 + 32 and tx["to"] == onchain.stack["token"] and tx["from"] == onchain.signer
    assert not any(bytes.fromhex(a[2:]) in bytes(tx["input"]) for a in people)
    receipt = onchain.w3.eth.get_transaction_receipt(row["tx_hash"])
    assert receipt["blockNumber"] == row["block_number"] and row["metadata"]["gas_used"] == receipt["gasUsed"]
    (issued,) = onchain.token.contract.events.ConsentIssued().process_receipt(receipt, errors=DISCARD)
    assert dict(issued["args"]) == {"tokenId": 1, "commitment": int(stored["commitment"], 16)}
    # the opening stays in the record and reaches neither the chain nor the ledger
    assert stored["commitment_opening"]["blinding"] not in json.dumps(_rows(c.consent_id, "ONCHAIN_MINT") + _rows(c.consent_id, "MINT_SBT"))
    assert stored["token_address"] not in json.dumps(row)

    at = _guardian_screen(app_test, c.consent_id)                     # the screen after the confirmation
    assert any(f"Already anchored on chain {onchain.chain_id} - token #1" in s.value for s in at.success)
    assert any(f"Per-consent address: {stored['token_address']}." in x.value for x in at.caption)
    # the transaction of the mint is named with its block and its gas, from the row of the ledger
    assert any(x.value == f"Minted in block {receipt['blockNumber']} (tx {row['tx_hash']}) - gas used {receipt['gasUsed']}."
               for x in at.caption)
    assert not any("Etherscan" in m.value for m in at.markdown)       # the in-memory chain has no public explorer
    from database import consent_db
    assert _decision(consent_db.get(c.consent_id))["ALLOW"] is True


def test_with_a_chain_configured_a_guardian_is_the_did_key_of_a_wallet_at_creation_and_at_approval(app_test, onchain, tmp_path, monkeypatch):
    """Decisions D3 and SEC1 on the in-memory chain, with the derived keys refused as the application refuses them
    (the setting of the test harness off): a guardian named by a demonstration identifier is refused on the Patient
    form and on the Guardian screen, each with its reason, and nothing is signed or recorded for it. The approvals of
    the did:key guardians, signed in their wallets, issue the consent and mint it on ConsentSBTv4, and the wallet
    address of the patient is bound inside the commitment the token carries."""
    from eth_account import Account
    from eth_keys import keys
    from database import consent_db
    from services import commitment_service as cs, did_resolver, identity_service as ids
    from tools.issue_demo_credentials import BIRTH_DATES, LAYAN
    monkeypatch.setattr(ids, "DEMO_KEYS_IN_TESTS", False)
    assert ids.chain_configured() and not ids.demo_key_allowed()

    def wallet(name):
        return Account.from_key(onchain.Web3.keccak(text=f"issuance wiring test wallet: {name}"))        # a test key, holds nothing

    def did_key(account):
        return did_resolver.did_key(keys.PrivateKey(account.key).public_key.to_compressed_bytes())

    def signed(account, typed_data):
        from eth_account.messages import encode_typed_data
        return "0x" + bytes(account.sign_message(encode_typed_data(full_message=typed_data)).signature).hex()

    father_wallet, mother_wallet, doctor_wallet, layan_wallet = (wallet(n) for n in ("Mr Faisal", "Mrs Huda", "Dr Mitchell", "Layan"))
    father, mother, doctor = did_key(father_wallet), did_key(mother_wallet), did_key(doctor_wallet)
    with open(ids.CREDENTIALS_PATH, encoding="utf-8") as f:
        data = json.load(f)
    born = {LAYAN: BIRTH_DATES[LAYAN]}
    path = tmp_path / "credentials.json"
    path.write_text(json.dumps(dict(data, credentials=data["credentials"] + [
        ids.issue_credential(father, "guardian", guardian_of=[LAYAN], ward_birth_dates=born),
        ids.issue_credential(mother, "guardian", guardian_of=[LAYAN], ward_birth_dates=born),
        ids.issue_credential(doctor, "doctor", "Hospital 001", context="AU", treating_clinician_of=[LAYAN])])), encoding="utf-8")
    monkeypatch.setattr(ids, "CREDENTIALS_PATH", str(path))

    def create(clinician, guardians, address):
        at = app_test.from_file(os.path.join(ROOT, "app.py"), default_timeout=120).run()
        [s for s in at.selectbox if s.label == "Patient DID (Identity Pointer)"][0].set_value(LAYAN).run()
        at.multiselect[0].set_value(["Observation"]).run()
        [t for t in at.text_input if t.label == "Authorised Clinician DID"][0].set_value(clinician).run()
        [t for t in at.text_input if t.label.startswith("Patient Wallet Address")][0].set_value(address).run()
        [t for t in at.text_area if t.label.startswith("Designated Guardian DIDs")][0].set_value(guardians).run()
        [b for b in at.button if b.label == "Initial Consent"][0].click().run()
        return at

    # at the creation: a guardian named by a demonstration identifier is refused, and nothing is created
    before = set(consent_db.CONSENTS)
    at = create(doctor, f"{father},did:parent:B", layan_wallet.address)
    assert [e.value for e in at.error] == ["With a chain configured the guardians and the clinician sign with their wallets: "
                                           "each must be the did:key identifier of a wallet (did:parent:B)."]
    assert set(consent_db.CONSENTS) == before
    at = create(doctor, f"{father},{mother}", layan_wallet.address)
    assert not at.error and any("created and logged" in s.value for s in at.success)
    (cid,) = set(consent_db.CONSENTS) - before
    c = consent_db.get(cid)
    assert (c.guardian_dids, c.requester_did, c.patient_address) == ([father, mother], doctor, layan_wallet.address)
    assert int(c.commitment_opening["patient"]) == cs.patient_field(LAYAN, layan_wallet.address)      # bound inside c
    assert cs.patient_address_committed(c) is True

    # at the approval: a consent whose G names a demonstration identifier (made outside the form)
    mixed = _consent([father, "did:parent:B"], patient=LAYAN)
    at = _guardian_screen(app_test, mixed.consent_id)
    [s for s in at.selectbox if s.label == "Select Your Guardian DID Identity"][0].set_value("did:parent:B").run()
    words = ("With a chain configured a guardian signs with its wallet and must be the did:key identifier of that wallet: "
             "did:parent:B is not a did:key, so no key is bound to it and its approval is refused.")
    assert [e.value for e in at.error] == [words]
    assert not [t for t in at.text_input if t.label.startswith("Signature of the approval")]   # no signing step is offered
    assert not [b for b in at.button if "demonstration key" in b.label]
    [b for b in at.button if b.label == "Sign Consent via VC"][0].click().run()
    assert [e.value for e in at.error] == [words] and not any("Multi-sig" in s.value for s in at.success)
    stored = _stored(mixed.consent_id)
    assert stored["signatures"] == [] and not stored["signature_data"] and not stored["token_id"]
    assert not _rows(mixed.consent_id, "SIGN_CONSENT") and not _rows(mixed.consent_id, "IDENTITY_VERIFICATION")
    # the registered wallet of such a guardian does not sign in its place either (identity_service.approval_verifier)
    other = wallet("a wallet registered for did:parent:B")
    mixed.guardian_addresses = {"did:parent:B": other.address}
    sig = signed(other, ids.approval_typed_data("did:parent:B", mixed.consent_id, mixed.commitment))
    assert ids.approval_check(mixed)("did:parent:B", mixed.consent_id, sig) is False
    assert ids.approval_check(mixed, allow_demo_key=True)("did:parent:B", mixed.consent_id, sig) is True

    # the did:key guardians approve in their wallets, and the consent is minted on the chain
    at = _guardian_screen(app_test, cid)
    for n, (did, account) in enumerate(((father, father_wallet), (mother, mother_wallet)), start=1):
        [s for s in at.selectbox if s.label == "Select Your Guardian DID Identity"][0].set_value(did).run()
        assert not at.error and not [b for b in at.button if "demonstration key" in b.label]
        sign_steps(at, signers={did: account})
        [b for b in at.button if b.label == "Sign Consent via VC"][0].click().run()
        assert not at.error and any(f"Multi-sig: {n}/2" in s.value for s in at.success)
    _wait_for_anchor(cid)
    (row,) = _rows(cid, "ONCHAIN_MINT")
    assert row["result"] == "SUCCESS" and row["metadata"]["token_id"] == 1
    stored = _stored(cid)
    assert stored["token_id"] == "SBT-1" and [e["signer"] for e in stored["signature_data"].values()] == [father_wallet.address, mother_wallet.address]
    assert onchain.token.consent_of(1) == {"commitment": int(stored["commitment"], 16), "revoked": False}
    assert int(stored["commitment_opening"]["patient"]) == cs.patient_field(LAYAN, layan_wallet.address)
    from services import access_service as acc
    assert acc.threshold_check(consent_db.get(cid))["result"] == "THRESHOLD-MET"


def test_two_consents_of_one_patient_sit_at_unrelated_addresses(onchain):
    from services import blockchain_service as bc
    first, second = _consent(["did:parent:A"], threshold=1), _consent(["did:parent:A"], threshold=1)
    r1, r2 = bc.mint_consent(first), bc.mint_consent(second)
    assert (r1["status"], r1["token_id"], r2["token_id"], r1["version"]) == (1, 1, 2, 4)
    assert first.token_address == r1["token_address"] != second.token_address == r2["token_address"]
    assert bc.has_chain_token(first) is False                         # the caller records the token number (anchor_service does)
    first.token_id = "SBT-1"
    assert bc.has_chain_token(first) is True
    plain = _consent(["did:parent:A"], threshold=1, commit=False)
    with pytest.raises(RuntimeError, match="no commitment"):
        bc.mint_consent(plain)
    assert onchain.token.consent_count() == 2
    with pytest.raises(Exception, match="commitment already issued"):  # the same commitment is not issued twice
        bc.mint_consent_v4(first)
    assert onchain.token.consent_count() == 2


def test_mint_route_stays_on_consentsbtv3_without_the_new_address(monkeypatch):
    from services import blockchain_service as bc
    calls = {}

    class FakeV3:
        def has_v3(self): return True
        def mint_consent_v3(self, p, r, purpose, nb, exp, jur, burn_auth=2):
            calls["v3"] = (p, r, purpose, jur); return {"token_id": 1, "version": 3}
        def revoke(self, tid): return {"status": 1, "token_id": tid}

    class FakeChain:
        ConsentContract = FakeV3
        @staticmethod
        def is_configured(): return True

    class FakeV4:
        def mint_consent(self, to, commitment):
            calls["v4"] = (to, commitment); return {"status": 1, "token_id": 9, "token_address": to, "version": 4}
        def revoke(self, tid):
            calls["v4_revoke"] = tid; return {"status": 1, "token_id": tid}

    monkeypatch.setattr(bc, "chain", FakeChain)
    monkeypatch.setattr(bc, "token_client", lambda read_only=False: FakeV4())
    c = _consent(["did:parent:A"], threshold=1)
    assert bc.v4_enabled() is False and bc.proof_enabled() is False and bc.onchain_enabled() is True
    assert bc.mint_consent(c)["version"] == 3 and calls["v3"] == (c.patient_did, c.requester_did, "Treatment", "AU") and "v4" not in calls
    assert c.token_address is None and bc.revoke(4) == {"status": 1, "token_id": 4}
    c.token_id = "SBT-4"
    assert bc.has_chain_token(c) is False                             # a ConsentSBTv3 token is not a token of the new contract
    with pytest.raises(RuntimeError, match="no token on ConsentSBTv4"):
        bc.revoke_onchain(c)

    monkeypatch.setenv("CONTRACT_V4_ADDRESS", "0x" + "11" * 20)
    assert bc.v4_enabled() is False                                   # the address alone is not enough: the key is needed
    monkeypatch.setenv("PRIVATE_KEY", "0x" + "22" * 32)
    assert bc.v4_enabled() is True and bc.proof_enabled() is False and bc.onchain_enabled() is True
    monkeypatch.setenv("VERIFIER_ADDRESS", "0x" + "33" * 20)
    assert bc.proof_enabled() is True
    c.token_id = None
    r = bc.mint_consent(c)
    assert r["version"] == 4 and calls["v4"] == (c.token_address, c.commitment) and len(calls) == 2
    assert bc.has_chain_token(c) is False
    c.token_id = "SBT-9"
    assert bc.has_chain_token(c) is True and bc.revoke_onchain(c) == {"status": 1, "token_id": 9} and calls["v4_revoke"] == 9
    with pytest.raises(RuntimeError, match="revoke_onchain"):         # a bare token number is never sent to the older contract
        bc.revoke(9)
    old = _consent(["did:parent:A"], threshold=1); old.token_id = "SBT-9"
    assert bc.has_chain_token(old) is False                           # same number, no per-consent address: an older record


def test_chain_status_in_on_chain_mode_has_what_the_sidebar_reads(onchain):
    s = onchain.status
    assert s["mode"] == "onchain" and s["version"] == 4 and s["chain_id"] == onchain.chain_id and s["is_sepolia"] is False
    assert s["contract"] == onchain.stack["token"] and s["contract_has_code"] is True and s["signer_is_owner"] is True
    assert s["signer"] == onchain.signer and s["balance_eth"] > 0 and s["block"] >= 1 and s["verifier"] == onchain.stack["verifier"]
    assert s["consent_count"] == 0 and onchain.key_hex not in json.dumps(s)


def test_sync_finds_a_consentsbtv4_token_by_the_commitment_of_the_record(app_test, onchain):
    from database import audit_db, consent_db
    from services import anchor_service, blockchain_service as bc, identity_service as ids
    never = _consent(["did:parent:A"], threshold=1)
    assert anchor_service.reconcile(never, audit_db, consent_db) == {"status": "none"}
    c = _consent(["did:parent:A", "did:parent:B"])
    for g in c.guardian_dids:
        sig, addr = ids.sign_consent_v2(g, c.consent_id, c.commitment)
        c.signatures.append(g); c.signature_data[g] = {"scheme": "EIP-712", "version": 2, "signer": addr, "signature": sig}
    c.token_id = f"SBT-LOCAL-{c.consent_id[:8]}"; consent_db.save(c)
    # the mint reached the chain and the application stopped before it recorded it
    address, _ = onchain.v4.derive_consent_address(c.patient_did, c.consent_id)
    sent = bc.token_client().mint_consent(address, c.commitment)
    assert sent["status"] == 1 and _stored(c.consent_id)["token_id"].startswith("SBT-LOCAL-")

    at = _guardian_screen(app_test, c.consent_id)
    assert any("reached but NOT anchored" in w.value for w in at.warning)
    [b for b in at.button if b.label.startswith("Sync from")][0].click().run()
    assert any(f"Found on-chain: token #{sent['token_id']} block {sent['block_number']}" in s.value for s in at.success)
    stored = _stored(c.consent_id)
    assert stored["token_id"] == f"SBT-{sent['token_id']}" and stored["token_address"] == address
    (row,) = _rows(c.consent_id, "ONCHAIN_MINT")
    assert row["result"] == "SUCCESS" and row["tx_hash"] == sent["tx_hash"] and row["block_number"] == sent["block_number"]
    assert row["metadata"]["reconciled_from_chain"] is True and row["metadata"]["token_id"] == sent["token_id"]
    assert anchor_service.reconcile(consent_db.get(c.consent_id), audit_db, consent_db)["status"] == "already"
    assert len(_rows(c.consent_id, "ONCHAIN_MINT")) == 1


def _approved_locally(guardians=("did:parent:A", "did:parent:B"), expiry=None):
    """A consent as the Guardian screen leaves it at the N-th approval: committed, approved over the commitment, and
    with the local identifier, the record that the mint was submitted."""
    from database import consent_db
    from services import identity_service as ids
    c = _consent(list(guardians), threshold=len(guardians), expiry=expiry)
    for g in c.guardian_dids:
        sig, addr = ids.sign_consent_v2(g, c.consent_id, c.commitment)
        c.signatures.append(g); c.signature_data[g] = {"scheme": "EIP-712", "version": 2, "signer": addr, "signature": sig}
    c.token_id = f"SBT-LOCAL-{c.consent_id[:8]}"; consent_db.save(c)
    return c


def _refused_while_pending(c):
    """A request on the consent is refused by VL with the pending code, and no proof is asked for."""
    from database import consent_db
    record = consent_db.get(c.consent_id)
    m = _decision(record)
    out = submit_signed(record, CLINICIAN, ["Observation"], "Treatment")
    return (m["VA"], m["VL"], m["ALLOW"], m["DENY"]) == (True, False, False, ["TOKEN-PENDING"]) \
        and (out["outcome"], out["state"], out["failed_checks"]) == ("DENIED", "PENDING_TOKEN", ["VL"]) \
        and out["lifecycle"]["deny_code"] == "TOKEN-PENDING" and out["proof_error"] is None and out["verification"] is None


def test_consent_is_pending_token_from_the_nth_approval_to_the_receipt_and_active_after_it(app_test, onchain, monkeypatch):
    """Decision D9 (thesis Section 5.2.3): the consent becomes ACTIVE when the receipt of its mint is confirmed. Between
    the N-th approval and the receipt it is PENDING_TOKEN, the screen says that the mint is submitted, not that a token
    is minted, and a request is refused by VL with the pending code."""
    from database import consent_db
    from services import blockchain_service as bc, state_service
    c = _consent(["did:parent:A", "did:parent:B"])
    gate, mint = threading.Event(), bc.mint_consent

    def held_mint(consent):                                           # the receipt of the mint has not come back yet
        gate.wait(60)
        return mint(consent)
    monkeypatch.setattr(bc, "mint_consent", held_mint)
    at = _approve(_approve(_guardian_screen(app_test, c.consent_id), "did:parent:A"), "did:parent:B")
    assert not at.error and any("Multi-sig: 2/2" in s.value for s in at.success)
    assert [i.value for i in at.info if i.value.startswith("Found consent for Patient")] == \
        [f"Found consent for Patient: `{PATIENT}` (state: PENDING_TOKEN)"]
    (badge,) = [m.value for m in at.markdown if "[THRESHOLD REACHED - MINT SUBMITTED]" in m.value]
    assert "stays PENDING_TOKEN until the receipt of the mint" in badge and "ACTIVE" not in badge
    assert not any("[SBT MINTED" in m.value for m in at.markdown)
    assert any("Anchoring on" in i.value and "PENDING_TOKEN until the receipt" in i.value for i in at.info)
    stored = _stored(c.consent_id)
    assert stored["token_id"] == f"SBT-LOCAL-{c.consent_id[:8]}" and not stored["token_address"]
    assert len(_rows(c.consent_id, "MINT_SBT")) == 1 and not _rows(c.consent_id, "ONCHAIN_MINT")   # the mint is submitted
    assert onchain.token.consent_count() == 0
    blocks = onchain.w3.eth.block_number
    assert _refused_while_pending(c) and onchain.w3.eth.block_number == blocks                     # nothing was sent for it
    # the receipt is confirmed: the record holds the token number with its per-consent address
    gate.set()
    _wait_for_anchor(c.consent_id)
    stored = _stored(c.consent_id)
    assert stored["token_id"] == "SBT-1" and onchain.Web3.is_checksum_address(stored["token_address"])
    assert [r["result"] for r in _rows(c.consent_id, "ONCHAIN_MINT")] == ["SUCCESS"]
    record = consent_db.get(c.consent_id)
    assert state_service.lifecycle_state(record) == "ACTIVE" and _decision(record)["ALLOW"] is True
    at = _guardian_screen(app_test, c.consent_id)
    assert any(i.value == f"Found consent for Patient: `{PATIENT}` (state: ACTIVE)" for i in at.info)
    assert any(f"Already anchored on chain {onchain.chain_id} - token #1" in s.value for s in at.success)


@pytest.mark.parametrize("failure", ["raised", "reverted", "no receipt"])
def test_failed_mint_leaves_the_consent_pending_and_anchor_now_looks_on_chain_before_it_submits_again(app_test, onchain, monkeypatch, failure):
    """Decision D9: a raised submission, a reverted receipt and a missing receipt are recorded FAILED and leave the
    consent PENDING_TOKEN. "Anchor now" asks the chain for the token of the commitment first and records what it found.
    A mint that is on chain, whose receipt was lost, is recorded without a second transaction. Otherwise the mint is
    submitted again. The consent is ACTIVE once its token is recorded."""
    from web3.exceptions import TimeExhausted
    from database import audit_db, consent_db
    from services import anchor_service, blockchain_service as bc, state_service
    from services.safe_text import markdown_text                   # the text of the error is drawn as text
    c = _approved_locally()
    mint, owner, wait = bc.mint_consent, bc.token_client, onchain.w3.eth.wait_for_transaction_receipt
    if failure == "raised":
        def down(consent):
            raise RuntimeError("rpc down")
        monkeypatch.setattr(bc, "mint_consent", down)
    elif failure == "reverted":
        # sent from a key that does not own the contract, with a gas limit: mined, and reverted on chain
        stranger = onchain.Web3.keccak(text=TEST_KEY_LABEL + " stranger")
        onchain.w3.eth.send_transaction({"from": onchain.w3.eth.accounts[0], "value": 10 ** 18, "gas": 21000,
                                         "to": onchain.w3.eth.account.from_key(stranger).address})
        monkeypatch.setattr(bc, "token_client", lambda read_only=False: owner(read_only=True) if read_only else
                            onchain.v4.ConsentContractV4(w3=onchain.w3, address=onchain.stack["token"], private_key=stranger,
                                                         gas_limit=1_000_000))
    else:
        def lost(tx_hash, timeout=120, poll_latency=0.1):              # the transaction is mined, its receipt never comes back
            raise TimeExhausted(f"Transaction {onchain.Web3.to_hex(tx_hash)} is not in the chain after {timeout} seconds")
        monkeypatch.setattr(onchain.w3.eth, "wait_for_transaction_receipt", lost)
    job = anchor_service.anchor_async(consent_db.get(c.consent_id), audit_db, consent_db)
    _wait_for_anchor(c.consent_id)
    assert job["status"] == "failed"
    (row,) = _rows(c.consent_id, "ONCHAIN_MINT")
    assert row["result"] == "FAILED" and row["metadata"]["error"] == job["error"]
    assert "times" not in row["metadata"]                             # a mint that is not confirmed has no client times
    expected = {"raised": "rpc down", "reverted": "the mint transaction reverted (receipt status 0)",
                "no receipt": "is not in the chain after 240 seconds"}[failure]
    assert expected in job["error"]
    if failure == "reverted":
        assert onchain.w3.eth.get_transaction_receipt(row["tx_hash"])["status"] == 0
    assert onchain.token.consent_count() == (1 if failure == "no receipt" else 0)
    stored = _stored(c.consent_id)
    assert stored["token_id"] == f"SBT-LOCAL-{c.consent_id[:8]}" and not stored["token_address"]
    assert state_service.lifecycle_state(consent_db.get(c.consent_id)) == "PENDING_TOKEN" and _refused_while_pending(c)
    # the Guardian screen names the state and the failure, and offers the anchoring again
    at = _guardian_screen(app_test, c.consent_id)
    assert any(i.value == f"Found consent for Patient: `{PATIENT}` (state: PENDING_TOKEN)" for i in at.info)
    assert any("reached but NOT anchored" in w.value and "stays PENDING_TOKEN" in w.value for w in at.warning)
    assert any(w.value == f"The last mint of this consent was not confirmed: {markdown_text(job['error'])}." for w in at.warning)
    monkeypatch.setattr(bc, "mint_consent", mint)                    # the endpoint answers again
    monkeypatch.setattr(bc, "token_client", owner)
    monkeypatch.setattr(onchain.w3.eth, "wait_for_transaction_receipt", wait)
    blocks = onchain.w3.eth.block_number
    [b for b in at.button if b.label.startswith("Anchor on")][0].click().run()
    (lookup,) = _rows(c.consent_id, "ONCHAIN_LOOKUP")
    assert lookup["metadata"]["before"] == "resubmission" and lookup["tx_hash"] is None
    if failure == "no receipt":
        # the mint is on chain: it is found by the commitment of the record and recorded, and nothing is sent
        assert lookup["result"] == "FOUND" and lookup["metadata"]["token_id"] == 1
        assert any(s.value.startswith(f"The mint is on chain {onchain.chain_id} already: token #1") for s in at.success)
        assert onchain.w3.eth.block_number == blocks and onchain.token.consent_count() == 1
        assert _rows(c.consent_id, "ONCHAIN_MINT")[-1]["metadata"]["reconciled_from_chain"] is True
    else:
        # nothing is on chain: the mint is submitted again
        assert lookup["result"] == "NOT_FOUND" and lookup["metadata"]["token_id"] is None
        assert any("Anchoring on" in i.value for i in at.info)
        _wait_for_anchor(c.consent_id)
        assert onchain.token.consent_count() == 1
    assert [r["result"] for r in _rows(c.consent_id, "ONCHAIN_MINT")] == ["FAILED", "SUCCESS"]
    stored = _stored(c.consent_id)
    assert stored["token_id"] == "SBT-1" and stored["token_address"] == onchain.token.contract.functions.ownerOf(1).call()
    record = consent_db.get(c.consent_id)
    assert state_service.lifecycle_state(record) == "ACTIVE" and _decision(record)["ALLOW"] is True
    at = _guardian_screen(app_test, c.consent_id)
    assert any(i.value == f"Found consent for Patient: `{PATIENT}` (state: ACTIVE)" for i in at.info)


def test_mint_not_confirmed_inside_the_window_is_not_submitted_again_after_it(app_test, onchain):
    """Decision D12 (Chapter 6, point 9): the threshold of the consent was reached inside its window and the receipt of
    its mint never came. Once the end te of the window has passed (at the time of the chain) the consent is EXPIRED and
    its mint is not submitted again: the Guardian screen does not offer "Anchor now", nothing is sent to the chain, and
    a request is refused with EXPIRED."""
    from database import consent_db
    from services import state_service
    c = _approved_locally(expiry=datetime.now() - timedelta(hours=1))
    blocks = onchain.w3.eth.block_number
    at = _guardian_screen(app_test, c.consent_id)
    assert [i.value for i in at.info if i.value.startswith("Found consent for Patient")] == \
        [f"Found consent for Patient: `{PATIENT}` (state: EXPIRED)"]
    assert [w.value for w in at.warning if "reached but NOT anchored" in w.value] == [
        f"Threshold 2/2 reached but NOT anchored on chain {onchain.chain_id} before the end of the validity window "
        f"({c.expiry_date}): the consent is EXPIRED and its mint is not submitted again."]
    assert not [b for b in at.button if b.label.startswith("Anchor on")]
    assert onchain.w3.eth.block_number == blocks and onchain.token.consent_count() == 0
    assert not _rows(c.consent_id, "ONCHAIN_MINT") and not _rows(c.consent_id, "ONCHAIN_LOOKUP")
    record = consent_db.get(c.consent_id)
    assert state_service.lifecycle_state(record) == "EXPIRED" and _decision(record)["DENY"] == ["EXPIRED", "POST-VALIDITY"]


def test_resubmission_is_sent_when_the_chain_cannot_be_asked_and_cannot_issue_a_second_token(onchain, monkeypatch):
    """A lookup that fails is recorded and does not hold the mint back. ConsentSBTv4 refuses a second mint of the same
    commitment, so a resubmission of a mint that is on chain already is refused and the consent stays pending until the
    lookup can be made."""
    from database import audit_db, consent_db
    from services import anchor_service, blockchain_service as bc, state_service
    c = _approved_locally()
    address, _ = onchain.v4.derive_consent_address(c.patient_did, c.consent_id)
    assert bc.token_client().mint_consent(address, c.commitment)["status"] == 1          # on chain, and not recorded

    find = anchor_service.find_onchain_token_v4

    def unreadable(consent, lookback_blocks=60000):
        raise RuntimeError("the node did not answer")
    monkeypatch.setattr(anchor_service, "find_onchain_token_v4", unreadable)
    anchor_service.anchor_again(consent_db.get(c.consent_id), audit_db, consent_db)
    _wait_for_anchor(c.consent_id)
    (lookup,) = _rows(c.consent_id, "ONCHAIN_LOOKUP")
    assert lookup["result"] == "FAILED" and lookup["metadata"]["error"] == "the node did not answer"
    (row,) = _rows(c.consent_id, "ONCHAIN_MINT")
    assert row["result"] == "FAILED" and "commitment already issued" in row["metadata"]["error"]
    assert onchain.token.consent_count() == 1 and _stored(c.consent_id)["token_id"].startswith("SBT-LOCAL-")
    assert state_service.lifecycle_state(consent_db.get(c.consent_id)) == "PENDING_TOKEN"
    monkeypatch.setattr(anchor_service, "find_onchain_token_v4", find)    # the node answers again: the token is found
    job = anchor_service.anchor_again(consent_db.get(c.consent_id), audit_db, consent_db)
    assert job["status"] == "done" and job["found_on_chain"] is True and job["result"]["token_id"] == 1
    assert [r["result"] for r in _rows(c.consent_id, "ONCHAIN_LOOKUP")] == ["FAILED", "FOUND"]
    assert state_service.lifecycle_state(consent_db.get(c.consent_id)) == "ACTIVE"


def test_no_mint_is_offered_again_for_a_consent_changed_after_its_approvals_and_nothing_is_sent(app_test, onchain):
    """Decision D10: the mint of a consent reached its threshold and was not confirmed, and a committed field (the scope)
    is then changed and c computed again. The approvals do not verify over the current c, so the Guardian screen offers
    no mint again, neither "Anchor now" nor the lookup of the stored c, and nothing is sent to the chain."""
    from database import consent_db
    from services import commitment_service, state_service
    c = _approved_locally()
    at = _guardian_screen(app_test, c.consent_id)
    assert [b.label for b in at.button if b.label.startswith(("Anchor on", "Sync from"))]            # before the change
    record = consent_db.get(c.consent_id)
    record.scope = ["Observation", "Medication"]
    commitment_service.commit_consent(record)
    consent_db.update(record)
    blocks = onchain.w3.eth.block_number
    at = _guardian_screen(app_test, c.consent_id)
    assert [e.value for e in at.error] == [
        "Threshold not met: the approval of did:parent:A, did:parent:B does not verify over the current commitment c of "
        "this consent: a committed field was changed after it was given, and it is not counted. The consent is not issued "
        "and no mint is submitted."]
    assert not [b for b in at.button if b.label.startswith(("Anchor on", "Sync from"))]
    assert not any("reached but NOT anchored" in w.value for w in at.warning)
    assert onchain.w3.eth.block_number == blocks and onchain.token.consent_count() == 0
    assert not _rows(c.consent_id, "ONCHAIN_MINT") and not _rows(c.consent_id, "ONCHAIN_LOOKUP")
    # the approvals no longer verify over the current c, so the lifecycle state reads PENDING_SIGNATURE (decision D11)
    record = consent_db.get(c.consent_id)
    assert state_service.lifecycle_state(record) == "PENDING_SIGNATURE" and _decision(record)["ALLOW"] is False
    assert _decision(record)["DENY"] == ["APPROVAL-PENDING", "NOT-ISSUED"]


# ---- E: the deployment command -----------------------------------------------------------------------------------------

def test_deploy_command_deploys_the_four_contracts_and_writes_their_addresses(chain, circuit_build, tmp_path, capsys):
    d, v4, w3 = chain.deploy, chain.v4, chain.w3
    env = tmp_path / "deploy.env"
    kept = "# settings of the older contract\nRPC_URL=http://127.0.0.1:1\nCONTRACT_ADDRESS=0x0EC3617581DEC63A7f2bb162DC14d088916ADc73\nCONTRACT_VERSION=3\n"
    env.write_text(kept)
    blocks = w3.eth.block_number
    out = d.main(["--env-file", str(env)], w3=w3, private_key=chain.key)
    printed = capsys.readouterr().out
    assert out["sent"] == 4 and w3.eth.block_number == blocks + 4 and out["deployer"] == chain.signer
    assert all(len(w3.eth.get_code(out[k])) > 0 for k in ("groth16", "poseidon", "token", "verifier"))
    assert len({out[k] for k in ("groth16", "poseidon", "token", "verifier")}) == 4 and out["token"] != chain.stack["token"]
    # read back from the chain
    token = v4.ConsentContractV4(w3=w3, address=out["token"], private_key=chain.key)
    verifier = v4.DecisionVerifierContract(w3=w3, address=out["verifier"], private_key=chain.key)
    assert token.status()["signer_is_owner"] is True and token.contract.functions.hasher().call() == out["poseidon"]
    assert verifier.status()["proof_verifier"] == out["groth16"] and verifier.status()["consent_token"] == out["token"]
    assert out["read_back"] == {"owner": chain.signer, "hasher": out["poseidon"], "consent_count": 0,
                                "proof_verifier": out["groth16"], "consent_token": out["token"]}
    assert token.mint_consent(v4.derive_consent_address("did:patient:x", "after-deploy")[0], 12345)["token_id"] == 1
    # the env file: the six lines are added and every earlier line is as it was
    text = env.read_text()
    assert text.startswith(kept)
    lines = dict(line.split("=", 1) for line in text[len(kept):].splitlines())
    assert lines == {"CONTRACT_V4_ADDRESS": out["token"], "VERIFIER_ADDRESS": out["verifier"], "POSEIDON_ADDRESS": out["poseidon"],
                     "GROTH16_VERIFIER_ADDRESS": out["groth16"], "CHAIN_ID": str(chain.chain_id),
                     "CONTRACT_V4_DEPLOY_BLOCK": str(out["receipts"]["token"]["block_number"])} == out["env"]
    # every address, transaction and block is printed, and the key is neither printed nor written
    for k in ("groth16", "poseidon", "token", "verifier"):
        assert out[k] in printed and out["receipts"][k]["tx_hash"] in printed and "block %s" % out["receipts"][k]["block_number"] in printed
    assert "Deployer          " + chain.signer in printed and "Gas price" in printed and "Estimated cost" in printed and "READY" in printed
    assert "Verification key  zk/build matches blockchain/abi/HalahDecisionVerifier.json" in printed
    # what was printed is kept beside the env file: the deployer, and each address with its transaction, block and gas
    first = min(r["block_number"] for r in out["receipts"].values())
    assert out["record"] == str(tmp_path / f"deployment_chain{chain.chain_id}_block{first}.txt") and ("Record of this deployment: " + out["record"]) in printed
    record = open(out["record"]).read()
    assert record.startswith("Deployment of 20") and "Deployer          " + chain.signer in record and "READY" in record
    for name, k in d.ORDER:
        r = out["receipts"][k]
        assert f"{name:<24} {out[k]}  tx {r['tx_hash']}  block {r['block_number']}  gas {r['gas_used']:,}" in record
    assert "Total gas         " in record and ("CONTRACT_V4_ADDRESS=" + out["token"]) in record
    for secret in (chain.key_hex, chain.key_hex[2:], chain.key_hex.upper()):
        assert secret not in printed and secret not in text and secret not in json.dumps(out, default=str) and secret not in record
    # a second start does not deploy again by accident
    with pytest.raises(d.DeployError, match="already"):
        d.main(["--env-file", str(env)], w3=w3, private_key=chain.key)
    assert w3.eth.block_number == blocks + 5                           # the one block is the mint above
    again = d.main(["--env-file", str(env), "--force"], w3=w3, private_key=chain.key)
    assert again["token"] != out["token"] and ("CONTRACT_V4_ADDRESS=" + again["token"]) in env.read_text()
    assert env.read_text().count("CONTRACT_V4_ADDRESS=") == 1 and env.read_text().startswith(kept)


def test_deploy_command_reads_the_key_and_the_expected_chain_from_the_env_file(chain, circuit_build, tmp_path, monkeypatch, capsys):
    d = chain.deploy
    env = tmp_path / "own.env"
    env.write_text(f"PRIVATE_KEY={chain.key_hex}\nCHAIN_ID={chain.chain_id}\n")
    monkeypatch.delenv("CHAIN_ID")                                    # the file gives the expected chain
    out = d.main(["--env-file", str(env), "--dry-run"], w3=chain.w3)
    assert out["deployer"] == chain.signer and out["sent"] == 0
    assert env.read_text() == f"PRIVATE_KEY={chain.key_hex}\nCHAIN_ID={chain.chain_id}\n"     # a dry run writes nothing
    assert os.environ.get("PRIVATE_KEY") is None                      # and the file is not loaded into the process
    assert chain.key_hex not in capsys.readouterr().out


def test_deploy_command_stops_with_a_plain_message_before_anything_is_sent(chain, circuit_build, tmp_path, monkeypatch, capsys):
    d, w3 = chain.deploy, chain.w3
    env = tmp_path / "deploy.env"
    blocks = w3.eth.block_number
    with pytest.raises(d.DeployError, match="PRIVATE_KEY is not set"):
        d.main(["--env-file", str(env)], w3=w3)
    with pytest.raises(d.DeployError, match="not a usable key"):
        d.main(["--env-file", str(env)], w3=w3, private_key="0x1234")
    poor = chain.Web3.keccak(text="halah issuance wiring test key without funds")
    with pytest.raises(d.DeployError, match="balance is below twice the estimated cost"):
        d.main(["--env-file", str(env)], w3=w3, private_key=poor)
    assert d.ESTIMATED_GAS >= 36_760_859                              # the sum of the four receipts of 24 December 2026 on Sepolia
    monkeypatch.setenv("CHAIN_ID", "11155111")                        # the default: Sepolia is expected
    with pytest.raises(d.DeployError, match=f"chain {chain.chain_id} and chain 11155111 is expected"):
        d.main(["--env-file", str(env)], w3=w3, private_key=chain.key)
    monkeypatch.setenv("CHAIN_ID", str(chain.chain_id))
    out = d.main(["--env-file", str(env), "--dry-run"], w3=w3, private_key=chain.key)
    printed = capsys.readouterr().out
    assert out["sent"] == 0 and "DRY RUN: nothing was sent." in printed and chain.signer in printed
    assert w3.eth.block_number == blocks and not env.exists()         # nothing was mined and nothing was written
    assert [name for name in os.listdir(tmp_path) if name.startswith("deployment_")] == []    # and there is nothing to keep a record of


def test_deploy_command_stops_when_the_verification_key_is_not_the_one_of_the_verifier(chain, circuit_build, tmp_path, monkeypatch):
    d, w3 = chain.deploy, chain.w3
    code = bytes.fromhex(chain.v4.load_artifact("HalahDecisionVerifier")["bytecode"][2:])
    built = d.verification_key_constants()                            # the key of the committed verifier (fixture circuit_build)
    assert len(built) == 30 and d.holds_constants(code, built) is True
    key = {"vk_alpha_1": ["11", "12", "1"], "vk_beta_2": [["13", "14"], ["15", "16"], ["1", "0"]], "vk_gamma_2": [["17", "18"], ["19", "20"], ["1", "0"]],
           "vk_delta_2": [["21", "22"], ["23", "24"], ["1", "0"]], "IC": [[str(2 ** 200 + i), str(2 ** 201 + i), "1"] for i in range(8)]}
    other = tmp_path / "verification_key.json"
    other.write_text(json.dumps(key))
    constants = d.verification_key_constants(str(other))
    assert len(constants) == 30 and d.holds_constants(code, constants) is False and d.holds_constants(code, []) is False
    assert d.verification_key_constants(str(tmp_path / "missing.json")) is None
    monkeypatch.setattr(d, "VERIFICATION_KEY", str(other))            # another build of the circuit lies in zk/build
    blocks = w3.eth.block_number
    with pytest.raises(d.DeployError, match="verification key of zk/build is not the one inside"):
        d.main(["--env-file", str(tmp_path / "deploy.env")], w3=w3, private_key=chain.key)
    with pytest.raises(d.DeployError, match="does not hold the verification key"):
        d.check_deployment(w3, chain.stack, key_constants=constants)
    assert w3.eth.block_number == blocks and not (tmp_path / "deploy.env").exists()


def test_deploy_command_stops_when_zk_build_holds_no_circuit_build(chain, tmp_path, monkeypatch, capsys):
    """zk/build is not in the repository. On a machine without the build no proof can be made for the contracts that
    would be deployed, and a new build would make another key: the command sends nothing and says what to bring."""
    d, w3, s = chain.deploy, chain.w3, chain.stack
    env = tmp_path / "deploy.env"
    monkeypatch.setattr(d, "VERIFICATION_KEY", str(tmp_path / "zk_build" / "halah_decision_verification_key.json"))   # no such file
    blocks = w3.eth.block_number
    given = ["--check", "--poseidon", s["poseidon"], "--token", s["token"], "--groth16", s["groth16"], "--verifier", s["verifier"]]
    for arguments in ([], ["--dry-run"], given):
        with pytest.raises(d.DeployError) as stopped:
            d.main(["--env-file", str(env)] + arguments, w3=w3, private_key=chain.key)
        message = str(stopped.value)
        assert message.startswith("zk/build holds no circuit build: bring zk/build/halah_decision.zkey, ")
        assert "zk/build/halah_decision_js/halah_decision.wasm" in message and "zk/build/halah_decision_verification_key.json" in message
        assert "Do not run zk/build_decision.sh without PTAU and ZKEY: it makes a new key." in message
        assert message.endswith("Nothing was sent.")
    assert w3.eth.block_number == blocks and os.listdir(tmp_path) == []        # nothing was mined, no env file, no record
    assert "READY" not in capsys.readouterr().out
    # the one option that lets the command go on, for a dry run only: a check and a deployment read the Groth16 verifier
    # back, and it is not compared with a verification key that is not there (it is not skipped either)
    out = d.main(["--env-file", str(env), "--dry-run", "--without-circuit-build"], w3=w3, private_key=chain.key)
    assert out["sent"] == 0 and "a dry run only, nothing is read back (--without-circuit-build)" in capsys.readouterr().out
    for arguments in (given, ["--force"], given + ["--dry-run"]):
        with pytest.raises(d.DeployError) as stopped:
            d.main(["--env-file", str(env), "--without-circuit-build"] + arguments, w3=w3, private_key=chain.key)
        assert str(stopped.value) == d.NO_KEY_TO_CHECK and "halah_decision_verification_key.json" in str(stopped.value)
    assert w3.eth.block_number == blocks and os.listdir(tmp_path) == [] and "READY" not in capsys.readouterr().out
    with pytest.raises(d.DeployError, match="compared with the verification key of zk/build"):
        d.check_deployment(w3, s, signer=chain.signer)                    # the check itself refuses without the key


def test_deployment_that_breaks_off_keeps_the_record_of_what_was_sent(chain, circuit_build, tmp_path, monkeypatch, capsys):
    d, v4, w3 = chain.deploy, chain.v4, chain.w3
    env = tmp_path / "deploy.env"
    deploy, sent = v4.deploy_contract, []

    def third_fails(w3_, key, name, *arguments, **options):
        if len(sent) == 2:
            raise RuntimeError("the node did not answer")
        sent.append(name)
        return deploy(w3_, key, name, *arguments, **options)
    monkeypatch.setattr(v4, "deploy_contract", third_fails)
    with pytest.raises(d.DeployError, match="the deployment of ConsentSBTv4 failed: the node did not answer"):
        d.main(["--env-file", str(env)], w3=w3, private_key=chain.key)
    assert sent == ["HalahDecisionVerifier", "PoseidonT3"] and not env.exists()
    (name,) = [n for n in os.listdir(tmp_path) if n.startswith("deployment_")]
    record = open(tmp_path / name).read()
    printed = capsys.readouterr().out
    assert f"Record of this deployment: {tmp_path / name}" in printed
    # the two contracts that were deployed stand in the record with their transactions, and so does the reason of the stop
    assert record.count("  tx 0x") == 2 and "HalahDecisionVerifier    0x" in record and "PoseidonT3               0x" in record
    assert "STOPPED: the deployment of ConsentSBTv4 failed: the node did not answer. Deployed before it: HalahDecisionVerifier 0x" in record
    assert "READY" not in record and chain.key_hex[2:] not in record


def test_deploy_check_accepts_a_correct_deployment_and_refuses_a_wrong_one(chain, circuit_build, tmp_path, capsys):
    d, v4, w3, s = chain.deploy, chain.v4, chain.w3, chain.stack
    env = tmp_path / "remix.env"
    env.write_text("RPC_URL=http://127.0.0.1:1\n")
    blocks = w3.eth.block_number
    given = ["--poseidon", s["poseidon"], "--token", s["token"], "--groth16", s["groth16"], "--verifier", s["verifier"]]
    out = d.main(["--env-file", str(env), "--check", "--deploy-block", "7"] + given, w3=w3)   # no key is needed to check
    printed = capsys.readouterr().out
    assert out["sent"] == 0 and w3.eth.block_number == blocks and "READY" in printed and "no key configured" in printed
    assert out["read_back"]["owner"] == chain.signer and out["read_back"]["consent_token"] == s["token"]
    assert env.read_text().splitlines() == ["RPC_URL=http://127.0.0.1:1", "CONTRACT_V4_ADDRESS=" + s["token"], "VERIFIER_ADDRESS=" + s["verifier"],
                                            "POSEIDON_ADDRESS=" + s["poseidon"], "GROTH16_VERIFIER_ADDRESS=" + s["groth16"],
                                            "CONTRACT_V4_DEPLOY_BLOCK=7", f"CHAIN_ID={chain.chain_id}"]
    # without the block of the token deployment the check asks for it (a request reads the events of the token from it),
    # and a value that is not a block number stops the check before the env file is written
    bare = tmp_path / "bare.env"
    bare.write_text(f"CHAIN_ID={chain.chain_id}\n")
    assert d.main(["--env-file", str(bare), "--check"] + given, w3=w3)["env"].get("CONTRACT_V4_DEPLOY_BLOCK") is None
    assert "Deploy block      not known: give --deploy-block" in capsys.readouterr().out and "DEPLOY_BLOCK" not in bare.read_text()
    for arguments, text in ((["--deploy-block", "-1"], f"CHAIN_ID={chain.chain_id}\n"), ([], "CONTRACT_V4_DEPLOY_BLOCK=not a block\n"),
                            ([], "CONTRACT_V4_DEPLOY_BLOCK=²\n")):      # a digit to str.isdigit, not a number to int()
        bad = tmp_path / "bad.env"
        bad.write_text(text, encoding="utf-8")
        with pytest.raises(d.DeployError, match="is not a block number: give it with --deploy-block. The env file was not changed."):
            d.main(["--env-file", str(bad), "--check"] + arguments + given, w3=w3)
        assert bad.read_text(encoding="utf-8") == text
    assert d.main(["--env-file", str(env), "--check"], w3=w3, private_key=chain.key)["read_back"]["owner"] == chain.signer   # from the file
    assert "Deploy block" not in capsys.readouterr().out                                          # the file names it
    stranger = chain.Web3.keccak(text="halah issuance wiring test key that owns nothing")
    with pytest.raises(d.DeployError, match="is not the owner of ConsentSBTv4"):
        d.main(["--env-file", str(env), "--check"], w3=w3, private_key=stranger)
    with pytest.raises(d.DeployError, match="no address given for: verifier"):
        d.main(["--env-file", str(tmp_path / "empty.env"), "--check"] + given[:6], w3=w3)

    # a second token, and a decision verifier that reads its roots from it
    token2, _ = v4.deploy_contract(w3, chain.key, "ConsentSBTv4", s["poseidon"])
    wrapper2, _ = v4.deploy_contract(w3, chain.key, "ConsentDecisionVerifier", s["groth16"], token2)
    mock, _ = v4.deploy_contract(w3, chain.key, "MockDecisionVerifier")
    wrapper3, _ = v4.deploy_contract(w3, chain.key, "ConsentDecisionVerifier", mock, s["token"])
    wrong = {"reads its roots from another token": dict(s, verifier=wrapper2),
             "calls another Groth16 verifier": dict(s, verifier=wrapper3),
             "uses another Poseidon contract": dict(s, poseidon=s["groth16"]),
             "is not the HalahDecisionVerifier of this repository": dict(s, groth16=mock, verifier=wrapper3),
             "no contract code at": dict(s, poseidon=chain.signer),
             "did not answer as ConsentSBTv4": dict(s, token=s["poseidon"]),
             "four addresses are needed": {k: v for k, v in s.items() if k != "groth16"}}
    key = d.verification_key_constants()                              # the key of the committed verifier (fixture circuit_build)
    for message, addresses in wrong.items():
        with pytest.raises(d.DeployError, match=message):
            d.check_deployment(w3, addresses, key_constants=key)
    assert d.check_deployment(w3, dict(s, token=token2, verifier=wrapper2), key_constants=key)["consent_token"] == token2
    for missing in (None, []):                                        # the Groth16 verifier is never checked without the key
        with pytest.raises(d.DeployError, match="compared with the verification key of zk/build"):
            d.check_deployment(w3, s, key_constants=missing)


def test_deployed_code_is_compared_without_the_compiler_metadata(chain, circuit_build):
    """The same contract compiled from another path (as in Remix) ends in another metadata hash and is still accepted.
    A contract with one changed instruction is not."""
    d, v4, w3 = chain.deploy, chain.v4, chain.w3
    art = v4.load_artifact("ConsentSBTv4")
    creation = bytearray.fromhex(art["bytecode"][2:])
    size = int.from_bytes(creation[-2:], "big")
    assert creation[-size - 2] == 0xA2 and b"ipfs" in creation[-size - 2:] and b"solc" in creation[-size - 2:]
    creation[-size + 10] ^= 0xFF                                      # one byte of the hash inside the metadata record
    account = w3.eth.account.from_key(chain.key)

    def deploy(code):
        factory = w3.eth.contract(abi=art["abi"], bytecode="0x" + bytes(code).hex())
        _, receipt = v4._sign_and_send(w3, account, factory.constructor(chain.stack["poseidon"]))
        return receipt["contractAddress"]

    moved = deploy(creation)
    code = bytes(w3.eth.get_code(moved))
    assert code != bytes(w3.eth.get_code(chain.stack["token"]))
    assert d.code_matches(code, "ConsentSBTv4", (chain.stack["poseidon"],)) is True
    assert d.code_matches(code, "ConsentSBTv4") is False              # the Poseidon address in the code must be the one given
    assert d.code_matches(code, "ConsentDecisionVerifier", (chain.stack["poseidon"],)) is False
    assert d.code_matches(b"", "ConsentSBTv4") is False
    changed = bytearray(code); changed[len(changed) // 2] ^= 0x01
    assert d.code_matches(bytes(changed), "ConsentSBTv4", (chain.stack["poseidon"],)) is False
    wrapper, _ = v4.deploy_contract(w3, chain.key, "ConsentDecisionVerifier", chain.stack["groth16"], moved)
    assert d.check_deployment(w3, dict(chain.stack, token=moved, verifier=wrapper), signer=chain.signer,
                              key_constants=d.verification_key_constants())["owner"] == chain.signer


def _deploy_runtime(chain, runtime):
    """A contract whose code is `runtime`, deployed with a loader of 12 bytes: PUSH2 n DUP1 PUSH1 12 PUSH1 0 CODECOPY
    PUSH1 0 RETURN, then the code."""
    n = len(runtime)
    loader = bytes([0x61, n >> 8, n & 0xFF, 0x80, 0x60, 0x0C, 0x60, 0x00, 0x39, 0x60, 0x00, 0xF3])
    tx = chain.w3.eth.send_transaction({"from": chain.w3.eth.accounts[0], "data": loader + bytes(runtime), "gas": 8_000_000})
    receipt = chain.w3.eth.get_transaction_receipt(tx)
    assert receipt["status"] == 1 and bytes(chain.w3.eth.get_code(receipt["contractAddress"])) == bytes(runtime)
    return receipt["contractAddress"]


def test_deployed_code_is_the_runtime_code_exactly_and_not_a_part_of_the_creation_code(chain, circuit_build):
    """The check of before took any code that stood inside the creation code for the contract: a one-byte contract
    (STOP) passed as the Groth16 verifier. Now the code at each address must be the runtime code of the artefact
    (deployedBytecode), byte for byte apart from the metadata record, with each immutable at the positions the compiler
    gives, holding the address given for it."""
    d, v4, w3, s = chain.deploy, chain.v4, chain.w3, chain.stack
    wiring = {"groth16": (), "poseidon": (), "token": (s["poseidon"],), "verifier": (s["groth16"], s["token"])}
    # the artefacts: the runtime code ends the creation code, with 32 zero bytes at each position of an immutable
    names = {"HalahDecisionVerifier": [], "PoseidonT3": [], "ConsentSBTv4": ["hasher"],
             "ConsentDecisionVerifier": ["proofVerifier", "consentToken"]}
    for name, k in d.ORDER:
        art = v4.load_artifact(name)
        creation, runtime = bytes.fromhex(art["bytecode"][2:]), bytes.fromhex(art["deployedBytecode"][2:])
        assert creation.endswith(runtime) and len(runtime) < len(creation)
        assert [slot["name"] for slot in art["immutables"]] == names[name]
        assert all(runtime[p:p + 32] == bytes(32) for slot in art["immutables"] for p in slot["positions"])
        # the four contracts as deployed: the runtime code with the addresses of the constructor at those positions
        code, expected = bytes(w3.eth.get_code(s[k])), bytearray(runtime)
        for slot, address in zip(art["immutables"], wiring[k]):
            for p in slot["positions"]:
                expected[p:p + 32] = bytes(12) + bytes.fromhex(address[2:])
        assert code == bytes(expected) and d.code_matches(code, name, wiring[k]) is True
        # every suffix of the creation code that the check of before accepted: only the runtime code itself is left
        if not wiring[k]:
            assert [i for i in range(len(creation)) if d.code_matches(creation[i:], name)] == [len(creation) - len(runtime)]
        # a code that stops, returns nothing or returns true is not the contract, nor is the code with a byte added
        for stub in (b"\x00", bytes.fromhex("5f5ff3"), bytes.fromhex("600160005260206000f3"), code + b"\x00", code[:-1]):
            assert d.code_matches(stub, name, wiring[k]) is False
    # the immutables must be the addresses given, in the order the contract declares them
    verifier_code = bytes(w3.eth.get_code(s["verifier"]))
    assert d.code_matches(verifier_code, "ConsentDecisionVerifier", (s["token"], s["groth16"])) is False
    assert d.code_matches(verifier_code, "ConsentDecisionVerifier", (s["groth16"],)) is False
    assert d.code_matches(verifier_code, "ConsentDecisionVerifier", (s["groth16"], s["token"], s["token"])) is False
    # the STOP contract at the address of the Groth16 verifier, with a decision verifier wired to it
    stop = _deploy_runtime(chain, b"\x00")
    wrapper, _ = v4.deploy_contract(w3, chain.key, "ConsentDecisionVerifier", stop, s["token"])
    forged = dict(s, groth16=stop, verifier=wrapper)
    with pytest.raises(d.DeployError, match="is not the HalahDecisionVerifier of this repository"):
        d.check_deployment(w3, forged, signer=chain.signer, key_constants=d.verification_key_constants())
    with pytest.raises(d.DeployError, match="compared with the verification key of zk/build"):
        d.check_deployment(w3, forged, signer=chain.signer, key_constants=None)
    # the runtime code of the real verifier at another address, with a decision verifier wired to it, is accepted
    copy = _deploy_runtime(chain, bytes.fromhex(v4.load_artifact("HalahDecisionVerifier")["deployedBytecode"][2:]))
    wrapper, _ = v4.deploy_contract(w3, chain.key, "ConsentDecisionVerifier", copy, s["token"])
    read = d.check_deployment(w3, dict(s, groth16=copy, verifier=wrapper), signer=chain.signer, key_constants=d.verification_key_constants())
    assert read["proof_verifier"] == copy
