"""The decision path as the running application performs it (thesis Chapters 6 and 7), with Streamlit's test runner
(no browser) and with the function the clinician screen calls, services/request_service.submit_request.

B1 VA counts the approvals alone, the token and revocation conditions are reported by VL, and every evaluation runs
   Algorithm 6.2 (validate_lifecycle), whose evidence is the STATE_CHECK record.
B2 the time of a decision is the block timestamp when a chain is configured, its source is recorded, and a chain that
   cannot be read refuses the request. Demo mode uses the server clock and says so.
B3 the clinician declares the context, the purpose and the scope. A refused request is recorded with every code of the
   table of Section 6.3.1 that applies, in the order VI, VA, VL, VT, VP, the first code is shown, the failed checks are
   named beside it, and the reason beside a code (the Algorithm 5.1 check or the request signature that failed) is
   recorded (decision D11).
B4 on ALLOW the data are delivered by Algorithm 6.5 from the consent-bound encrypted copy, and the DATA_ACCESS record
   is written by release().
C  the proof of the decision is verified on chain after the matrix and before any data are delivered, and the
   transaction of the ConsentVerified event is stored with the DATA_ACCESS record.
D  the role and the labels say Clinician, the context is the context of the clinician's credential, and the rows carry
   what Section 6.4.3 says they carry.
E  each request is signed once by the requester over the consent, the scope, the nonce and the seven public inputs
   (decision D5), the signature is verified at line 1 of Algorithm 6.1 and kept in E, and the same statement is proved.
   The context comes from the credential, and Treatment needs the treating-clinician claim (decision D8).

The chain is an in-memory EVM with the real bytecode of blockchain/abi (no network, no Sepolia). The key of the owner is
derived from a label in this file: it is a test key and holds nothing. The proof tests that need the built circuit
(zk/build) are skipped without it. The others replace the Groth16 verifier by MockDecisionVerifier, which proves nothing."""
import os
from datetime import datetime, timedelta
from types import SimpleNamespace
import pytest
from web3.logs import DISCARD
from request_signing import sign, sign_on_screen, sign_steps, submit_signed

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TEST_KEY_LABEL = "halah request path test owner"               # the owner key is derived from this label (not a secret)
PATIENT = "did:patient:x"                                       # holds no record: its modules are empty tables
CLINICIAN, REGISTRAR = "did:hospital:001", "did:hospital:002"   # the named clinician, and another valid clinician
G = ["did:parent:A", "did:parent:B"]
FOUR = ["Observation", "Medication", "Condition", "Procedure"]
RECORDED = " The denied request is recorded in the audit ledger."


# ---- fixtures and helpers ----------------------------------------------------------------------------------------------

@pytest.fixture(autouse=True)
def wards(guardian_of, treating_clinician_of):
    """The demonstration guardians are also the guardians of the test patient (Algorithm 5.1, line 18), and the named
    clinician is its treating clinician (decision D8)."""
    guardian_of(PATIENT)
    treating_clinician_of(PATIENT)


@pytest.fixture()
def app_test(monkeypatch):
    try:
        from streamlit.testing.v1 import AppTest
    except Exception:
        pytest.skip("streamlit testing API not available")
    monkeypatch.chdir(ROOT)
    return AppTest


@pytest.fixture()
def anchor_calls(monkeypatch):
    from blockchain import onchain_ui
    calls = []
    monkeypatch.setattr(onchain_ui, "render_onchain_anchor_async", lambda c, a, d: calls.append(c.consent_id))   # no chain is contacted
    return calls


@pytest.fixture(scope="module")
def records():
    """The source record of the treating institution (the Synthea subset of the repository)."""
    import database.repository as repository
    repo = repository.SyntheaRepository(os.path.join(ROOT, "data", "synthea"))
    return SimpleNamespace(repo=repo, patient=repo.get_patient_dids()["DID"].tolist()[0])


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


def _consent(scope=("Observation",), approvals=None, token=True, patient=PATIENT, guardians=G, threshold=None,
             start=None, expiry=None, context="AU", requester=CLINICIAN, purpose="Treatment"):
    """A consent as the form and the guardian screen leave it: committed, approved over the commitment, and with the
    local token once the threshold is met. `approvals` names the guardians who have approved (default: all)."""
    from database import consent_db
    from services import commitment_service, identity_service as ids
    from services.consent_service import create_consent
    c = create_consent(patient, requester, list(guardians), list(scope), purpose,
                       (start or datetime.now() - timedelta(days=1)).isoformat(),
                       (expiry or datetime.now() + timedelta(days=30)).isoformat(),
                       threshold=threshold or len(guardians), context=context)
    commitment_service.commit_consent(c)
    for g in (guardians if approvals is None else approvals):
        signature, address = ids.sign_consent_v2(g, c.consent_id, c.commitment)
        c.signatures.append(g)
        c.signature_data[g] = {"scheme": "EIP-712", "version": 2, "signer": address, "signature": signature}
    if token:
        c.token_id = f"SBT-LOCAL-{c.consent_id[:8]}"
    consent_db.save(c)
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


def _clinician_screen(AppTest, cid, requester=CLINICIAN):
    at = AppTest.from_file(os.path.join(ROOT, "app.py"), default_timeout=120).run()
    at.sidebar.selectbox[0].set_value("Clinician").run()
    [t for t in at.text_input if t.label == "Enter Authorised Consent ID"][0].set_value(cid).run()
    [t for t in at.text_input if t.label == "Your Clinician DID (requester)"][0].set_value(requester).run()
    return at


def _declare(at, scope=None, purpose=None):
    if purpose is not None:
        [s for s in at.selectbox if s.label == "Purpose of this request"][0].set_value(purpose).run()
    if scope is not None:
        [m for m in at.multiselect if m.label == "Select Request Scope"][0].set_value(list(scope)).run()
    return at


def _submit(at, signer=None):
    """Prepare the request as declared, sign it (decision D5) and submit it."""
    sign_on_screen(at, signer)
    [b for b in at.button if b.label.startswith("Request Data Access")][0].click().run()
    assert not at.exception
    return at


def _matrix(at):
    return at.table[0].value.to_dict("records")[0]


def _failed(at):
    return [name for name, value in _matrix(at).items() if value == "FAIL" and name != "ALLOW"]


def _rows(cid, action=None):
    from database import audit_db
    return [e for e in audit_db.get() if e["consent_id"] == cid and (action is None or e["action"] == action)]


def _module_expanders(at):
    """The expanders of the delivered modules, not the notices that earlier requests may have left on the page."""
    return [e.label for e in at.expander if e.label in [m.upper() for m in FOUR]]


def _last(cid):
    """The two records of the last submitted request: (STATE_CHECK, DATA_ACCESS)."""
    return _rows(cid, "STATE_CHECK")[-1], _rows(cid, "DATA_ACCESS")[-1]


def _code_fields(row):
    """Every string that a row holds in a field for deny codes."""
    m = row["metadata"]
    found = []
    for holder in (m, m.get("decision_matrix") or {}, m.get("lifecycle") or {}):
        for name in ("deny_code", "deny_codes", "DENY"):
            value = holder.get(name)
            found += value if isinstance(value, list) else ([value] if value else [])
    return found


def _page_text(at):
    groups = (at.error, at.warning, at.caption, at.info, at.success, at.markdown, at.subheader, at.header)
    return " | ".join(str(e.value) for group in groups for e in group)


def _source(patient_did, scope):
    """Stands for the source record: one row for each module asked for."""
    return {module: [{"module": module, "patient": patient_did}] for module in scope}


def _ask(c, requester=CLINICIAN, scope=("Observation",), purpose="Treatment", context=None, **kw):
    """One request through the function the clinician screen calls, prepared and signed by the requester first."""
    return submit_signed(c, requester, list(scope) if scope is not None else None, purpose, context, **kw)


# ---- B1: VA over the approvals alone, the token and the revocation under VL, Algorithm 6.2 ------------------------------

def test_revoked_consent_shows_va_pass_and_vl_fail_on_the_screen_and_in_the_rows(app_test):
    from database import consent_db
    c = _consent()
    consent_db.revoke(c.consent_id)                                   # approved by both guardians, then revoked
    at = _clinician_screen(app_test, c.consent_id)
    assert _matrix(at) == {"VI": "PASS", "VA": "PASS", "VP": "PASS", "VT": "PASS", "VL": "FAIL", "ALLOW": "FAIL"}
    assert any(x.value == "Failed checks: VL | Deny code: REVOKED" for x in at.caption)
    assert any(e.value == "Consent is not active. Current state: REVOKED (deny code: REVOKED)" for e in at.error)
    at = _submit(_declare(at, scope=["Observation"]))
    assert any(e.value == "Access Denied. Failed checks: VL. Deny code: REVOKED. Consent state: REVOKED." + RECORDED for e in at.error)
    check, access = _last(c.consent_id)
    assert check["result"] == "REVOKED" and (check["metadata"]["VA"], check["metadata"]["VL"]) == (True, False)
    m = access["metadata"]
    assert (m["decision_matrix"]["VA"], m["decision_matrix"]["VL"]) == (True, False) and access["result"] == "DENIED"
    assert m["deny_code"] == "REVOKED" and m["deny_codes"] == ["REVOKED"] and m["failed_checks"] == ["VL"]


def test_consent_without_its_token_shows_va_pass_and_vl_fail_with_token_pending(app_test):
    c = _consent(token=False)                                         # the threshold is met and no token is recorded
    at = _clinician_screen(app_test, c.consent_id)
    assert _failed(at) == ["VL"] and _matrix(at)["VA"] == "PASS"
    assert any(x.value == "Failed checks: VL | Deny code: TOKEN-PENDING" for x in at.caption)   # the code of the state (D11)
    assert any(e.value == "Consent is not active. Current state: PENDING_TOKEN (deny code: TOKEN-PENDING)" for e in at.error)
    assert any(w.value == "The Clinician cannot access patient data because the consent is not currently valid." for w in at.warning)
    assert [b.label for b in at.button] == ["Prepare the request for signing", "Request Data Access"]
    at = _submit(_declare(at, scope=["Observation"]))
    assert any(e.value == "Access Denied. Failed checks: VL. Deny code: TOKEN-PENDING. Consent state: PENDING_TOKEN." + RECORDED for e in at.error)
    check, access = _last(c.consent_id)
    assert check["result"] == "PENDING_TOKEN" and check["metadata"]["DENY"] == ["TOKEN-PENDING"] and check["metadata"]["failed_checks"] == ["VL"]
    assert check["metadata"]["lifecycle"]["VALID"] is False and check["metadata"]["lifecycle"]["deny_code"] == "TOKEN-PENDING"
    assert "PENDING_TOKEN" in check["metadata"]["lifecycle"]["reason"]
    m = access["metadata"]
    assert m["deny_code"] == "TOKEN-PENDING" and m["deny_codes"] == ["TOKEN-PENDING"] and m["failed_checks"] == ["VL"]
    assert m["decision_matrix"]["DENY"] == ["TOKEN-PENDING"] and m["deny_reasons"] == {}
    assert set(_code_fields(check)) == set(_code_fields(access)) == {"TOKEN-PENDING"}


def test_request_before_the_threshold_names_va_and_vl_with_approval_pending_first(app_test):
    c = _consent(approvals=["did:parent:A"], token=False)             # one approval of two
    at = _submit(_declare(_clinician_screen(app_test, c.consent_id), scope=["Observation"]))
    # the table of Section 6.3.1 (decision D11): VA before VL, so APPROVAL-PENDING is shown and NOT-ISSUED recorded beside it
    assert any(e.value == "Access Denied. Failed checks: VA, VL. Deny code: APPROVAL-PENDING. Consent state: PENDING_SIGNATURE." + RECORDED
               for e in at.error)
    check, access = _last(c.consent_id)
    assert check["result"] == "PENDING_SIGNATURE" and access["metadata"]["failed_checks"] == ["VA", "VL"]
    m = access["metadata"]
    assert (m["deny_code"], m["deny_codes"], m["deny_reasons"]) == ("APPROVAL-PENDING", ["APPROVAL-PENDING", "NOT-ISSUED"],
                                                                     {"APPROVAL-PENDING": "1 of 2 approvals"})
    assert check["metadata"]["DENY"] == ["APPROVAL-PENDING", "NOT-ISSUED"] and check["metadata"]["lifecycle"]["deny_code"] == "NOT-ISSUED"
    assert m["modules_released"] == []


def test_lifecycle_check_records_the_evidence_of_algorithm_6_2_for_an_access_and_for_a_transition():
    from database import consent_db
    from services import request_service
    c = _consent()
    t, _ = request_service.decision_time()
    before = len(_rows(c.consent_id))
    evidence, row = request_service.lifecycle_check(c, t)             # a data access on an ACTIVE consent
    assert evidence["VALID"] is True and evidence["operation"] == "ACCESS" and evidence["state"] == "ACTIVE"
    assert row["action"] == "STATE_CHECK" and row["result"] == "ACTIVE" and row["actor_role"] == "ConsentEngine"
    assert row["metadata"]["lifecycle"] == evidence and row["metadata"]["time"]["source"] == t["source"]
    # lines 16 to 20: the requested transition to REVOKED, checked against the policy and recorded without a matrix
    evidence, row = request_service.lifecycle_check(c, t, target="REVOKED", requested_by="did:parent:B")
    assert evidence["VALID"] is True and evidence["operation"] == "TRANSITION" and evidence["target"] == "REVOKED"
    assert row["result"] == "ACTIVE" and row["metadata"]["requested_by"] == "did:parent:B" and "VI" not in row["metadata"]
    evidence, row = request_service.lifecycle_check(c, t, target="ACTIVE")       # ACTIVE to ACTIVE is no transition of the policy
    assert evidence["VALID"] is False and row["metadata"]["lifecycle"]["deny_code"] == "TRANSITION-NOT-PERMITTED"
    assert "does not permit" in row["metadata"]["lifecycle"]["reason"]
    consent_db.revoke(c.consent_id)
    evidence, row = request_service.lifecycle_check(c, t, target="REVOKED")      # revocation is irreversible
    assert evidence["VALID"] is False and row["result"] == "REVOKED" and row["metadata"]["lifecycle"]["deny_code"] == "REVOKED"
    assert len(_rows(c.consent_id)) == before + 4


# ---- B2: the time of the decision -------------------------------------------------------------------------------------

def test_demo_mode_uses_the_server_clock_and_says_so(app_test):
    c = _consent()
    at = _clinician_screen(app_test, c.consent_id)
    assert any(x.value == "Time source: server clock (demo mode, no chain is configured)" for x in at.sidebar.caption)
    assert any(x.value.startswith("Decision time: ") and x.value.endswith(" - source: server clock (demo mode)") for x in at.caption)
    at = _submit(_declare(at, scope=["Observation"]))
    assert any("Access Granted" in s.value for s in at.success)
    check, access = _last(c.consent_id)
    assert access["metadata"]["time_source"] == "system-clock-fallback"
    assert check["metadata"]["time"]["source"] == "system-clock-fallback" and check["metadata"]["time"]["block_number"] is None
    assert abs((datetime.fromisoformat(access["metadata"]["decision_time"]) - datetime.now()).total_seconds()) < 120


def test_on_chain_the_time_of_the_decision_is_the_block_timestamp_and_not_the_server_clock(app_test, onchain):
    c = _consent()
    _anchored(c)
    onchain.tester.time_travel(onchain.w3.eth.get_block("latest").timestamp + 86400)     # the chain is a day ahead of the server
    block = onchain.w3.eth.get_block("latest")
    moment = datetime.fromtimestamp(block.timestamp)
    at = _clinician_screen(app_test, c.consent_id)
    assert any(x.value == "Time source: block timestamp" for x in at.sidebar.caption)
    assert any(x.value == f"Decision time: {moment:%Y-%m-%d %H:%M:%S} - source: block timestamp (block {block.number})" for x in at.caption)
    at = _submit(_declare(at, scope=["Procedure"]))                   # outside the consented scope: refused, no proof is made
    check, access = _last(c.consent_id)
    assert access["result"] == "DENIED" and access["metadata"]["deny_code"] == "OUT-OF-SCOPE"
    assert access["metadata"]["time_source"] == "block-timestamp" and access["metadata"]["decision_time"] == moment.isoformat()
    t = check["metadata"]["time"]
    assert (t["source"], t["unix"], t["block_number"]) == ("block-timestamp", block.timestamp, block.number)
    assert abs(t["clock_skew_seconds"] - 86400) < 3600                # the server clock was not used
    assert check["metadata"]["lifecycle"]["time"] == moment.isoformat()


def test_request_is_refused_and_recorded_when_the_time_of_the_chain_cannot_be_read(app_test, onchain, monkeypatch):
    from services import blockchain_service as bc, data_vault, time_source

    class Down:                                                       # a node that does not answer
        class w3:
            class eth:
                @staticmethod
                def get_block(_):
                    raise ConnectionError("the node does not answer")

    c = _consent()
    monkeypatch.setattr(bc, "token_client", lambda read_only=False: Down())
    with pytest.raises(time_source.TimeSourceError):                  # no fall-back to the server clock
        bc.chain_time()
    at = _clinician_screen(app_test, c.consent_id)
    assert any(e.value == "The time of the chain could not be read (provider failed\\: the node does not answer). "
               "In on-chain mode the server clock is not used, so the request is refused." for e in at.error)
    assert [b.label for b in at.button] == ["Request Data Access"] and not at.table     # nothing is evaluated
    assert not any(s.value == "Request Patient Data" for s in at.subheader)
    at = _submit(at)
    # nothing is evaluated, and the refusal fails closed with the code of the table for a block time that cannot be read
    assert any(e.value == "Access Denied. Failed checks: time source. Deny code: RECORD-INVALID." + RECORDED for e in at.error)
    (row,) = _rows(c.consent_id)                                      # one DATA_ACCESS record and no STATE_CHECK
    assert (row["action"], row["result"], row["actor_did"], row["actor_role"]) == ("DATA_ACCESS", "DENIED", CLINICIAN, "Doctor")
    m = row["metadata"]
    assert m["deny_code"] == "RECORD-INVALID" and m["deny_codes"] == ["RECORD-INVALID"] and m["failed_checks"] == ["time source"]
    assert m["deny_reasons"] == {"RECORD-INVALID": m["reason"]}
    assert m["time_source"] == "unavailable" and m["reason"].startswith("the time of the chain could not be read: ")
    assert "the node does not answer" in m["reason"] and m["modules_released"] == []
    assert not data_vault.default_vault().has_copy(c.consent_id)
    at = _guardian_screen(app_test, c.consent_id)                     # the guardian screen derives no state without the time
    assert any(i.value == f"Found consent for Patient: `{PATIENT}` (state: not derived, the time of the chain could not be read)" for i in at.info)


def test_guardian_approval_is_checked_at_the_block_time_and_names_its_time_source(app_test, onchain, monkeypatch):
    from blockchain import onchain_ui
    monkeypatch.setattr(onchain_ui, "render_onchain_anchor_async", lambda c, a, d: None)       # nothing is sent in this test
    c = _consent(approvals=[], token=False)
    onchain.tester.time_travel(onchain.w3.eth.get_block("latest").timestamp + 5 * 86400)        # the chain is five days ahead
    block = datetime.fromtimestamp(onchain.w3.eth.get_block("latest").timestamp)
    assert (block - datetime.now()).days >= 4
    at = _approve(_guardian_screen(app_test, c.consent_id), "did:parent:A")
    assert not at.error and any("Multi-sig: 1/2" in s.value for s in at.success)
    identity, signed = _rows(c.consent_id)
    assert (identity["action"], identity["result"], identity["actor_did"]) == ("IDENTITY_VERIFICATION", "VALID", "did:parent:A")
    assert identity["metadata"]["checked_at"] == block.isoformat()    # Algorithm 5.1 ran at the block time, not at the server clock
    assert (signed["action"], signed["result"], signed["metadata"]["time_source"]) == ("SIGN_CONSENT", "SUCCESS", "block-timestamp")
    # a refused approval names the source of its time as well (a clinician named as a guardian)
    other = _consent(approvals=[], token=False, guardians=["did:parent:A", REGISTRAR])
    at = _approve(_guardian_screen(app_test, other.consent_id), REGISTRAR)
    assert any("approval rejected" in e.value for e in at.error)
    (rejected,) = _rows(other.consent_id)
    assert (rejected["action"], rejected["result"], rejected["metadata"]["time_source"]) == ("SIGN_CONSENT", "REJECTED", "block-timestamp")


def test_patient_form_checks_the_credentials_and_the_majority_at_the_block_time(app_test, onchain, monkeypatch, guardian_of):
    from database import consent_db
    from services import identity_service as ids
    from tools.issue_demo_credentials import LAYAN
    onchain.tester.time_travel(onchain.w3.eth.get_block("latest").timestamp + 5 * 86400)        # the chain is five days ahead
    block = datetime.fromtimestamp(onchain.w3.eth.get_block("latest").timestamp)
    # eighteen in three days by the server clock, and two days ago by the time of the chain: the date of birth is the
    # one her parents' credentials carry beside her (Chapter 6 point 11(b)), not a date typed into the form
    day = datetime.now().date() + timedelta(days=3)
    born = day.replace(year=day.year - 18, day=28) if (day.month, day.day) == (2, 29) else day.replace(year=day.year - 18)
    guardian_of(LAYAN, born=born.isoformat())
    checked, verify = [], ids.verify_identity

    def seen(did, **more):
        checked.append((did, more.get("now")))
        return verify(did, **more)
    monkeypatch.setattr(ids, "verify_identity", seen)
    before = set(consent_db.CONSENTS)
    at = app_test.from_file(os.path.join(ROOT, "app.py"), default_timeout=120).run()
    [s for s in at.selectbox if s.label == "Patient DID (Identity Pointer)"][0].set_value(LAYAN).run()
    at.multiselect[0].set_value(["Observation"]).run()
    assert not [t for t in at.text_input if "Date of Birth" in t.label]          # no date of birth is typed
    [b for b in at.button if b.label == "Initial Consent"][0].click().run()
    assert not at.error and any("created and logged" in s.value for s in at.success)
    assert checked == [(CLINICIAN, block), ("did:parent:A", block), ("did:parent:B", block)]
    (cid,) = set(consent_db.CONSENTS) - before
    assert consent_db.get(cid).patient_birth_date == born.isoformat()
    # by the time of the chain the patient is of age already, so no transition is scheduled
    assert consent_db.get(cid).transitions == [] and not _rows(cid, "SCHEDULE_TRANSITION")


def test_no_approval_and_no_consent_is_recorded_while_the_time_of_the_chain_cannot_be_read(app_test, onchain, monkeypatch):
    from database import audit_db, consent_db, db
    from services import blockchain_service as bc

    class Down:                                                       # a node that does not answer
        class w3:
            class eth:
                @staticmethod
                def get_block(_):
                    raise ConnectionError("the node does not answer")
    c = _consent(approvals=[], token=False)
    monkeypatch.setattr(bc, "token_client", lambda read_only=False: Down())
    cannot = "The time of the chain could not be read (provider failed\\: the node does not answer). In on-chain mode the server clock is not used, "
    at = _approve(_guardian_screen(app_test, c.consent_id), "did:parent:A")
    assert [e.value for e in at.error] == [cannot + "so the approval cannot be accepted now."]
    assert not any("Multi-sig" in s.value for s in at.success)
    assert not _rows(c.consent_id)                                    # no IDENTITY_VERIFICATION and no SIGN_CONSENT row
    stored = [r for r in db.all_rows("consents") if r["consent_id"] == c.consent_id][0]      # the row in SQLite
    assert stored["signatures"] == [] and not stored["signature_data"]
    # the form: nothing is created, also for Layan, a minor whose date of birth her parents' credentials carry
    from tools.issue_demo_credentials import LAYAN
    before, rows = set(consent_db.CONSENTS), len(audit_db.get())
    at = app_test.from_file(os.path.join(ROOT, "app.py"), default_timeout=120).run()
    [s for s in at.selectbox if s.label == "Patient DID (Identity Pointer)"][0].set_value(LAYAN).run()
    at.multiselect[0].set_value(["Observation"]).run()
    [b for b in at.button if b.label == "Initial Consent"][0].click().run()
    assert cannot + "so the consent cannot be created now." in [e.value for e in at.error]
    assert not any("created and logged" in s.value for s in at.success)
    assert set(consent_db.CONSENTS) == before and len(audit_db.get()) == rows     # no CREATE_CONSENT, no SCHEDULE_TRANSITION


def test_chain_time_is_the_latest_block_with_a_chain_and_the_labelled_server_clock_without(onchain, monkeypatch):
    from services import blockchain_service as bc, time_source
    block = onchain.w3.eth.get_block("latest")
    provider, read_through = time_source.block_provider, []
    monkeypatch.setattr(time_source, "block_provider", lambda w3: read_through.append(w3) or provider(w3))
    t = bc.chain_time()
    assert (t["source"], t["unix"], t["block_number"]) == ("block-timestamp", block.timestamp, block.number)
    assert t["time"] == datetime.fromtimestamp(block.timestamp) and t["reason"] is None
    assert len(read_through) == 1                                     # the block provider of services/time_source
    monkeypatch.delenv("CONTRACT_V4_ADDRESS")                         # no chain is configured: demo mode
    t = bc.chain_time()
    assert t["source"] == "system-clock-fallback" and t["block_number"] is None and t["reason"] == "no provider configured"
    assert len(read_through) == 1


def test_older_contract_mode_takes_the_block_time_as_well_and_keeps_the_local_proof(monkeypatch):
    from services import blockchain_service as bc, time_source
    stamp = int(datetime.now().timestamp()) - 40                      # the latest block, a little behind the server clock

    class Client:                                                     # stands for the client of ConsentSBTv3
        class w3:
            class eth:
                @staticmethod
                def get_block(_):
                    return {"timestamp": stamp, "number": 77}

    class Down:
        def __init__(self):
            raise ConnectionError("the node does not answer")

    class Chain:
        ConsentContract = Client

        @staticmethod
        def is_configured():
            return True
    monkeypatch.setattr(bc, "chain", Chain)                           # CONTRACT_ADDRESS without CONTRACT_V4_ADDRESS
    assert bc.onchain_enabled() and not bc.v4_enabled()
    t = bc.chain_time()
    assert (t["source"], t["unix"], t["block_number"]) == ("block-timestamp", stamp, 77)
    out = _ask(_consent(), source=_source)
    assert out["outcome"] == "GRANTED" and out["time_source"] == "block-timestamp" and out["verification"] is None
    assert out["decided_at"] == datetime.fromtimestamp(stamp).isoformat()
    assert out["audit_event"]["metadata"]["proof_mode"] in ("placeholder", "groth16") and "tx_hash" not in out["proof_reference"]
    Chain.ConsentContract = Down
    with pytest.raises(time_source.TimeSourceError):
        bc.chain_time()
    refused = _ask(_consent(), source=_source)
    assert refused["outcome"] == "DENIED" and refused["failed_checks"] == ["time source"] and refused["state_check_event"] is None


# ---- B3: the declared request and the deny codes of the table ----------------------------------------------------------

def test_over_scope_request_made_on_the_screen_is_refused_with_out_of_scope(app_test):
    c = _consent(scope=["Observation"])
    at = _clinician_screen(app_test, c.consent_id)
    selector = [m for m in at.multiselect if m.label == "Select Request Scope"][0]
    assert list(selector.options) == FOUR                             # the record modules, not the consented scope
    at = _declare(at, scope=["Observation", "Procedure"])
    assert _failed(at) == ["VP"] and any(x.value == "Failed checks: VP | Deny code: OUT-OF-SCOPE" for x in at.caption)
    assert any(i.value == "Requested Modules: Observation, Procedure" for i in at.info)
    at = _submit(at)
    assert any(e.value == "Access Denied. Failed checks: VP. Deny code: OUT-OF-SCOPE." + RECORDED for e in at.error)
    assert not any(s.value == "Authorised Medical Records" for s in at.subheader) and not at.dataframe
    check, access = _last(c.consent_id)
    assert access["scope"] == ["Observation", "Procedure"] and access["result"] == "DENIED"
    m = access["metadata"]
    assert m["deny_code"] == "OUT-OF-SCOPE" and m["failed_checks"] == ["VP"] and m["modules_released"] == []
    assert m["zk_proof_verified"] is None and m["proof_reference"] is None        # no proof is made for a denied request
    assert check["metadata"]["VS"] is False and check["metadata"]["request_scope"] == ["Observation", "Procedure"]


def test_empty_selection_is_refused_with_out_of_scope_and_a_hint(app_test):
    c = _consent()
    at = _clinician_screen(app_test, c.consent_id)
    assert _failed(at) == []                                          # the scope is compared once a module is chosen
    assert not any(x.value.startswith("Failed checks") for x in at.caption)
    at = _submit(at)
    assert any(e.value == "Access Denied. Failed checks: VP. Deny code: OUT-OF-SCOPE." + RECORDED for e in at.error)
    assert any(w.value == "Please select at least one data module." for w in at.warning)
    _, access = _last(c.consent_id)
    assert access["scope"] == [] and access["metadata"]["deny_code"] == "OUT-OF-SCOPE"
    # after the click the page holds one matrix, and it is the matrix of the submitted request
    assert len(at.table) == 1 and _failed(at) == ["VP"] and _matrix(at)["ALLOW"] == "FAIL"
    assert _matrix(at) == {name: ("PASS" if access["metadata"]["decision_matrix"][name] else "FAIL") for name in _matrix(at)}
    assert [x.value for x in at.caption if x.value.startswith("Failed checks")] == ["Failed checks: VP | Deny code: OUT-OF-SCOPE"]


def test_matrix_on_the_page_of_a_click_is_the_matrix_of_the_submitted_request(app_test, monkeypatch):
    from services import zk_service
    c = _consent()
    # a request the rule refuses: the table and its caption are the same before and after the click
    at = _declare(_clinician_screen(app_test, c.consent_id), scope=["Procedure"])
    before, caption = _matrix(at), [x.value for x in at.caption if x.value.startswith("Failed checks")]
    assert caption == ["Failed checks: VP | Deny code: OUT-OF-SCOPE"]
    at = _submit(at)
    assert len(at.table) == 1 and _matrix(at) == before
    assert [x.value for x in at.caption if x.value.startswith("Failed checks")] == caption
    # a granted request: every check passes, before and after, and no failed check is named
    at = _declare(_clinician_screen(app_test, c.consent_id), scope=["Observation"])
    at = _submit(at)
    assert any("Access Granted" in s.value for s in at.success)
    assert len(at.table) == 1 and set(_matrix(at).values()) == {"PASS"}
    assert not any(x.value.startswith("Failed checks") for x in at.caption)
    # the rule allows and the proof fails: the matrix stays, and the caption names the proof as the answer does
    monkeypatch.setattr(zk_service, "verify_proof", lambda proof: False)
    at = _submit(_declare(_clinician_screen(app_test, c.consent_id), scope=["Observation"]))
    assert any(e.value == "Access Denied. Failed checks: proof. Deny code: PROOF-FAILED." + RECORDED for e in at.error)
    assert len(at.table) == 1 and set(_matrix(at).values()) == {"PASS"}
    assert [x.value for x in at.caption if x.value.startswith("Failed checks")] == ["Failed checks: proof | Deny code: PROOF-FAILED"]


def test_mismatched_purpose_and_context_are_refused_with_their_codes(app_test):
    c = _consent()
    at = _clinician_screen(app_test, c.consent_id)
    assert [s.label for s in at.selectbox if "jurisdiction" in s.label or "Context" in s.label] == []     # the context is not typed
    assert any(x.value == "Request context: AU (from your clinician credential)" for x in at.caption)
    at = _submit(_declare(at, scope=["Observation"], purpose="Research"))
    assert any(e.value == "Access Denied. Failed checks: VP. Deny code: PURPOSE-MISMATCH." + RECORDED for e in at.error)
    _, access = _last(c.consent_id)
    assert (access["purpose"], access["metadata"]["consent_purpose"], access["metadata"]["deny_code"]) == ("Research", "Treatment", "PURPOSE-MISMATCH")
    other = _consent(context="GB")                                    # a consent for another context than the credential's
    at = _submit(_declare(_clinician_screen(app_test, other.consent_id), scope=["Observation"]))
    assert any(e.value == "Access Denied. Failed checks: VP. Deny code: CONTEXT-MISMATCH." + RECORDED for e in at.error)
    check, access = _last(other.consent_id)
    assert access["metadata"]["context"] == "AU" and access["metadata"]["deny_code"] == "CONTEXT-MISMATCH"
    assert (check["metadata"]["VU"], check["metadata"]["VS"], check["metadata"]["VX"]) == (True, True, False)
    at = _submit(_declare(at, purpose="Research", scope=["Procedure"]))      # all three wrong: the purpose is reported
    assert any(e.value == "Access Denied. Failed checks: VP. Deny code: PURPOSE-MISMATCH." + RECORDED for e in at.error)
    assert _last(other.consent_id)[1]["metadata"]["deny_codes"] == ["PURPOSE-MISMATCH", "CONTEXT-MISMATCH", "OUT-OF-SCOPE"]


def test_failure_of_vi_alone_by_the_named_requester_is_coded_requester_not_named(app_test, treating_clinician_of):
    treating_clinician_of(PATIENT, clinicians=(REGISTRAR,))           # Treatment is open to him (D8): VI alone fails
    c = _consent()
    at = _declare(_clinician_screen(app_test, c.consent_id, requester=REGISTRAR), scope=["Observation"])
    assert any(w.value == "This DID is not the clinician authorised by this consent." for w in at.warning)
    assert _failed(at) == ["VI"] and any(x.value == "Failed checks: VI | Deny code: REQUESTER-NOT-NAMED" for x in at.caption)
    assert not any(s.value == "Authorised Data Scope" for s in at.subheader)
    at = _submit(at)
    assert any(e.value == "Access Denied. Failed checks: VI. Deny code: REQUESTER-NOT-NAMED." + RECORDED for e in at.error)
    check, access = _last(c.consent_id)
    m = access["metadata"]
    assert access["actor_did"] == REGISTRAR and m["deny_code"] == "REQUESTER-NOT-NAMED" and m["failed_checks"] == ["VI"]
    assert m["deny_codes"] == ["REQUESTER-NOT-NAMED"] and m["deny_reasons"] == {}
    assert set(_code_fields(check)) == set(_code_fields(access)) == {"REQUESTER-NOT-NAMED"}


def test_registrar_requesting_procedure_for_research_is_coded_requester_not_named_with_a_valid_identity_record(app_test):
    """Chapter 6 point 7 (decision D11): the registrar holds a valid clinician credential and is not the clinician the
    consent names. The identity record says VALID (Algorithm 5.1 passed), VI is false because of the second condition
    of VI, and the code says which: REQUESTER-NOT-NAMED stands first, the two policy codes follow in the list."""
    c = _consent(scope=FOUR)
    at = _declare(_clinician_screen(app_test, c.consent_id, requester=REGISTRAR), purpose="Research", scope=["Procedure"])
    assert _failed(at) == ["VI", "VP"] and any(x.value == "Failed checks: VI, VP | Deny code: REQUESTER-NOT-NAMED" for x in at.caption)
    at = _submit(at)
    assert any(e.value == "Access Denied. Failed checks: VI, VP. Deny code: REQUESTER-NOT-NAMED." + RECORDED for e in at.error)
    check, access = _last(c.consent_id)
    assert (access["actor_did"], access["scope"], access["purpose"], access["result"]) == (REGISTRAR, ["Procedure"], "Research", "DENIED")
    m = access["metadata"]
    assert m["deny_code"] == "REQUESTER-NOT-NAMED" and m["failed_checks"] == ["VI", "VP"] and m["modules_released"] == []
    assert m["deny_codes"] == ["REQUESTER-NOT-NAMED", "PURPOSE-MISMATCH"] == m["decision_matrix"]["DENY"]    # Procedure is consented here
    assert m["deny_reasons"] == {} and "IDENTITY-INVALID" not in _code_fields(check) + _code_fields(access)
    assert (m["decision_matrix"]["VI"], m["decision_matrix"]["VU"], m["decision_matrix"]["VS"]) == (False, False, True)
    # the identity record is VALID and VI is false: the two rows agree, because the part of VI that failed is the name
    assert check["metadata"]["requester_identity"]["result"] == "VALID" and check["metadata"]["VI"] is False
    assert check["metadata"]["DENY"] == m["deny_codes"] and check["metadata"]["REASONS"] == {}


def test_requester_without_a_credential_is_refused_in_plain_words(app_test):
    c = _consent()
    at = _clinician_screen(app_test, c.consent_id, requester="did:hospital:999")
    assert any(w.value == "No valid clinician credential for this DID (VC_found: no credential is held for this identifier)." for w in at.warning)
    assert any(x.value == "Request context: none (no valid clinician credential for this DID)" for x in at.caption)
    at = _submit(_declare(at, scope=["Observation"]))
    # without a credential nothing is attested: VI fails alone, with the exit of Algorithm 5.1 beside its code (D11),
    # and no claim is judged for VP
    assert any(e.value == "Access Denied. Failed checks: VI. Deny code: IDENTITY-INVALID." + RECORDED for e in at.error)
    check, access = _last(c.consent_id)
    assert access["metadata"]["failed_checks"] == ["VI"] and access["metadata"]["deny_codes"] == ["IDENTITY-INVALID"]
    assert access["metadata"]["deny_reasons"] == {"IDENTITY-INVALID": "CREDENTIAL_NOT_FOUND"}
    assert check["metadata"]["REASONS"] == {"IDENTITY-INVALID": "CREDENTIAL_NOT_FOUND"} and check["metadata"]["DENY"] == ["IDENTITY-INVALID"]
    assert check["metadata"]["requester_identity"] == {"result": "INVALID", "reason": "CREDENTIAL_NOT_FOUND", "credential_id": None, "issuer": None}
    assert not _rows(c.consent_id, "IDENTITY_VERIFICATION")          # evidence is recorded for a valid verification only
    assert "CREDENTIAL_NOT_FOUND" not in _page_text(at)


def test_failed_proof_is_named_and_nothing_is_released(app_test, monkeypatch):
    from services import request_service
    c = _consent()
    monkeypatch.setattr(request_service.zk_service, "verify_proof", lambda proof: False)     # the verifier does not accept the proof
    at = _clinician_screen(app_test, c.consent_id)
    assert _failed(at) == []                                          # the decision rule allows the request
    at = _submit(_declare(at, scope=["Observation"]))
    assert any(e.value == "Access Denied. Failed checks: proof. Deny code: PROOF-FAILED." + RECORDED for e in at.error)
    assert not any(s.value == "Authorised Medical Records" for s in at.subheader) and not at.dataframe
    check, access = _last(c.consent_id)
    m = access["metadata"]
    assert access["result"] == "DENIED" and m["deny_code"] == "PROOF-FAILED" and m["deny_codes"] == ["PROOF-FAILED"]
    assert m["failed_checks"] == ["proof"] and m["deny_reasons"] == {"PROOF-FAILED": "the proof did not verify"}
    assert m["decision_matrix"]["ALLOW"] is True and m["zk_proof_verified"] is False and m["modules_released"] == []
    assert _code_fields(access) == ["PROOF-FAILED", "PROOF-FAILED"] and _code_fields(check) == [] and check["result"] == "ACTIVE"


def test_missing_copy_is_named_and_recorded_with_its_code():
    from services.data_vault import DataVault
    from services.key_store import KeyStore
    c = _consent()
    out = _ask(c, vault=DataVault(KeyStore()))                        # a vault without the copy, and no source to seal it from
    assert out["outcome"] == "DENIED" and out["failed_checks"] == ["copy"] and out["deny_code"] == "COPY-UNAVAILABLE" and out["data"] == {}
    m = out["audit_event"]["metadata"]
    assert m["deny_code"] == "COPY-UNAVAILABLE" and m["deny_codes"] == ["COPY-UNAVAILABLE"] and m["failed_checks"] == ["copy"]
    assert "could not be opened" in m["reason"] and m["deny_reasons"] == {"COPY-UNAVAILABLE": m["reason"]}


def test_request_without_a_scope_or_without_a_purpose_is_denied():
    c = _consent()
    out = _ask(c, scope=None)
    assert (out["outcome"], out["deny_code"], out["failed_checks"]) == ("DENIED", "OUT-OF-SCOPE", ["VP"])
    assert out["audit_event"]["scope"] == [] and out["state_check_event"]["metadata"]["request_scope"] == []
    out = _ask(c, purpose=None)
    assert (out["outcome"], out["deny_code"], out["failed_checks"]) == ("DENIED", "PURPOSE-MISMATCH", ["VP"])
    assert out["audit_event"]["purpose"] == "" and out["data"] == {}
    out = _ask(c, scope=["Observation", 7])                           # a scope that is not a list of module names
    assert (out["outcome"], out["deny_code"]) == ("DENIED", "OUT-OF-SCOPE")
    assert _ask(c, source=_source)["outcome"] == "GRANTED"            # the same consent allows the complete request


def test_code_shown_is_the_first_of_the_table_and_the_window_code_is_recorded_beside_the_state_code():
    """Decision D11, Chapter 6 point 7: the state code (VL) stands before the window code (VT) in the list, and both
    are recorded, so POST-VALIDITY is reached by every expired consent and PRE-VALIDITY by every one before its start."""
    from services import access_service
    now = datetime.now()
    expired = _consent(start=now - timedelta(days=3), expiry=now - timedelta(days=1))        # issued, and its window has passed
    out = _ask(expired)
    assert (out["deny_code"], out["failed_checks"], out["state"]) == ("EXPIRED", ["VT", "VL"], "EXPIRED")
    assert out["deny_codes"] == ["EXPIRED", "POST-VALIDITY"]
    out = _ask(expired, purpose="Research")
    assert out["deny_code"] == "EXPIRED" and out["deny_codes"] == ["EXPIRED", "POST-VALIDITY", "PURPOSE-MISMATCH"]
    never = _consent(approvals=["did:parent:A"], token=False, start=now - timedelta(days=3), expiry=now - timedelta(days=1))
    out = _ask(never)                        # never issued: EXPIRED once its window has passed (decision D12); VA stands first
    assert (out["deny_code"], out["failed_checks"], out["state"]) == ("APPROVAL-PENDING", ["VA", "VT", "VL"], "EXPIRED")
    assert out["deny_codes"] == ["APPROVAL-PENDING", "EXPIRED", "POST-VALIDITY"]
    early = _consent(start=now + timedelta(days=2), expiry=now + timedelta(days=30))
    out = _ask(early)
    assert (out["deny_code"], out["failed_checks"], out["state"]) == ("NOT-STARTED", ["VT", "VL"], "NOT_STARTED")
    assert out["deny_codes"] == ["NOT-STARTED", "PRE-VALIDITY"] and out["lifecycle"]["deny_code"] == "NOT-STARTED"
    for out in (_ask(expired), _ask(never), _ask(early)):
        for row in (out["state_check_event"], out["audit_event"]):
            assert all(code in access_service.DENY_CODES for code in _code_fields(row))
            assert _code_fields(row)[0] == out["deny_code"]


def test_release_keyword_names_the_failed_checks_and_the_codes_are_the_same_with_and_without_it():
    from services.data_vault import DataVault
    from services.key_store import KeyStore
    from services.release_service import release
    c = _consent()
    vault = DataVault(KeyStore())
    vault.seal(c, {"Observation": [{"code": "8302-2"}]})
    ask = lambda **kw: release(c, kw.pop("requester", CLINICIAN), ["Observation"], "Treatment", "AU", vault=vault,
                               proof={"mode": "test"}, verify_proof=kw.pop("verify", lambda proof: True), **kw)
    plain = ask(requester=REGISTRAR)                                  # the default call
    assert plain["deny_code"] == "REQUESTER-NOT-NAMED" and "failed_checks" not in plain and "failed_checks" not in plain["audit_event"]["metadata"]
    named = ask(requester=REGISTRAR, section_codes_only=True)         # the form the application records: the failed checks are named
    assert named["deny_code"] == "REQUESTER-NOT-NAMED" and named["deny_codes"] == ["REQUESTER-NOT-NAMED"] and named["failed_checks"] == ["VI"]
    assert named["decision"]["DENY"] == ["REQUESTER-NOT-NAMED"] == named["audit_event"]["metadata"]["decision_matrix"]["DENY"]
    assert named["state_check_event"]["metadata"]["DENY"] == ["REQUESTER-NOT-NAMED"] and named["reason"] == plain["reason"]
    assert ask(verify=lambda proof: False)["deny_code"] == "PROOF-FAILED"
    refused = ask(verify=lambda proof: False, section_codes_only=True)
    assert refused["deny_code"] == "PROOF-FAILED" and refused["failed_checks"] == ["proof"] and refused["reason"] == "the proof did not verify"
    assert refused["deny_reasons"] == {"PROOF-FAILED": "the proof did not verify"}
    granted = ask(section_codes_only=True)
    assert granted["outcome"] == "GRANTED" and granted["failed_checks"] == [] and granted["audit_event"]["metadata"]["failed_checks"] == []
    assert granted["deny_codes"] == [] and granted["deny_reasons"] == {}
    vault.key_store.destroy(c.consent_id)                             # the keys are destroyed and the record still reads ACTIVE
    gone = ask(section_codes_only=True)
    assert gone["outcome"] == "DENIED" and gone["deny_code"] == "REVOKED" and gone["failed_checks"] == ["copy"] and gone["data"] == {}
    assert gone["deny_reasons"] == {"REVOKED": "the keys of the consent were destroyed"}


# ---- B4: the release by Algorithm 6.5 from the consent-bound copy -----------------------------------------------------

def test_copy_is_sealed_at_issuance_with_one_key_for_each_consented_module(app_test, anchor_calls, records, treating_clinician_of):
    from database import consent_db
    from services import commitment_service, data_vault
    from services.consent_service import create_consent
    treating_clinician_of(records.patient)
    c = create_consent(records.patient, CLINICIAN, G, ["Observation", "Medication"], "Treatment",
                       (datetime.now() - timedelta(days=1)).isoformat(), (datetime.now() + timedelta(days=30)).isoformat())
    commitment_service.commit_consent(c)
    consent_db.save(c)
    vault = data_vault.default_vault()
    at = _approve(_guardian_screen(app_test, c.consent_id), "did:parent:A")
    assert not vault.has_copy(c.consent_id) and vault.key_store.key_ids(c.consent_id) == {}   # nothing before the threshold
    at = _approve(at, "did:parent:B")
    assert any("Multi-sig: 2/2" in s.value for s in at.success)
    assert vault.modules(c.consent_id) == ["Medication", "Observation"]       # the consented scope, and no other module
    keys = vault.key_store.key_ids(c.consent_id)
    assert set(keys) == {"Observation", "Medication"} and len(set(keys.values())) == 2      # one key per consent and module
    blob = vault.export_copy(c.consent_id)["Observation"]
    assert blob["key_id"] == keys["Observation"] and "Body Height" not in str(blob)         # ciphertext, and no key in the vault
    out = _ask(c, scope=["Medication"])                               # released from that copy, without a source record
    assert out["outcome"] == "GRANTED" and list(out["data"]) == ["Medication"]
    assert len(out["data"]["Medication"]) == len(records.repo.query_patient(records.patient, ["Medication"])["Medication"])


def test_granted_request_delivers_only_the_requested_modules_from_the_sealed_copy(app_test, records, treating_clinician_of):
    from services import data_vault, revocation_service
    treating_clinician_of(records.patient)
    c = _consent(scope=["Observation", "Medication"], patient=records.patient)
    vault = data_vault.default_vault()
    assert not vault.has_copy(c.consent_id)                           # a consent without a copy is sealed at its first use
    at = _clinician_screen(app_test, c.consent_id)
    assert any(s.value == "Authorised Data Scope" for s in at.subheader)
    assert any(b.label == "Request Data Access (integrity proof - ZK placeholder)" or b.label == "Request Data Access (Groth16 ZK proof)" for b in at.button)
    at = _submit(_declare(at, scope=["Observation"]))
    assert any(s.value == "Cryptographic Verification Successful — Access Granted." for s in at.success)
    assert any(x.value.endswith("Released from the consent-bound encrypted copy: Observation.") for x in at.caption)
    assert any(x.value.startswith("Proof mode: ") and x.value.endswith("(demo mode: checked locally, not on chain)") for x in at.caption)
    assert any(s.value == "Authorised Medical Records" for s in at.subheader)
    source = records.repo.query_patient(records.patient, ["Observation"])["Observation"]
    assert _module_expanders(at) == ["OBSERVATION"] and len(at.dataframe) == 1     # the requested module and no other
    shown = at.dataframe[0].value
    assert len(shown) == len(source) > 0 and list(shown.columns) == list(source.columns)
    assert vault.modules(c.consent_id) == ["Medication", "Observation"]
    keys = vault.key_store.key_ids(c.consent_id)
    _, access = _last(c.consent_id)
    m = access["metadata"]
    assert access["result"] == "GRANTED" and access["scope"] == ["Observation"] and m["modules_released"] == ["Observation"]
    assert m["key_references"] == {"Observation": keys["Observation"]}        # a reference to the key, never the key
    # The delivery depends on the copy and its keys, not on the source record: once they are gone the same request
    # delivers nothing, although the source record is unchanged.
    revocation_service.crypto_shred(c.consent_id)
    at = _submit(at)
    assert any(e.value == "Access Denied. Failed checks: copy. Deny code: REVOKED." + RECORDED for e in at.error)
    assert not at.dataframe and _last(c.consent_id)[1]["metadata"]["modules_released"] == []
    assert len(records.repo.query_patient(records.patient, ["Observation"])["Observation"]) == len(source)


def test_every_submitted_request_writes_state_check_and_then_data_access(app_test):
    c = _consent()
    at = _declare(_clinician_screen(app_test, c.consent_id), scope=["Observation"])
    assert _rows(c.consent_id) == []                                  # a page that is only drawn records nothing
    at = _submit(at)
    assert [e["action"] for e in _rows(c.consent_id)] == ["IDENTITY_VERIFICATION", "STATE_CHECK", "DATA_ACCESS"]
    at = _submit(_declare(at, purpose="Emergency"))                   # a denied request is recorded in the same way
    assert [e["action"] for e in _rows(c.consent_id)][3:] == ["IDENTITY_VERIFICATION", "STATE_CHECK", "DATA_ACCESS"]
    assert [e["result"] for e in _rows(c.consent_id, "DATA_ACCESS")] == ["GRANTED", "DENIED"]
    identity = _rows(c.consent_id, "IDENTITY_VERIFICATION")[0]
    assert (identity["actor_did"], identity["actor_role"], identity["result"]) == (CLINICIAN, "Doctor", "VALID")
    assert identity["metadata"]["required_role"] == "doctor" and identity["metadata"]["reason"] == "OK"
    # of the patients the clinician treats, only the patient of this consent is written into its ledger
    assert identity["metadata"]["claims"] == {"role": "doctor", "organisation": "Hospital 001", "context": "AU",
                                              "guardianOf": [], "treatingClinicianOf": [PATIENT], "wardBirthDates": {}}


# ---- D2: what the two records carry -----------------------------------------------------------------------------------

def test_rows_of_a_granted_and_of_a_denied_request_carry_the_fields_of_section_6_4_3():
    c = _consent(scope=["Observation", "Medication"])
    granted = _ask(c, scope=["Observation"], source=_source)
    denied = _ask(c, scope=["Observation"], purpose="Research", context="US")      # a declared context is not compared
    for out, result, code, failed in ((granted, "GRANTED", None, []), (denied, "DENIED", "PURPOSE-MISMATCH", ["VP"])):
        check, access = out["state_check_event"], out["audit_event"]
        # STATE_CHECK: the lifecycle state, with the evidence of Algorithm 6.2 and the request it was evaluated for
        assert (check["action"], check["actor_did"], check["actor_role"], check["result"]) == ("STATE_CHECK", "System", "ConsentEngine", "ACTIVE")
        assert check["scope"] == ["Observation", "Medication"] and check["purpose"] == "Treatment"
        m = check["metadata"]
        assert set(m) == {"VI", "VA", "VP", "VT", "VL", "ALLOW", "VU", "VS", "VX", "DENY", "REASONS", "failed_checks", "lifecycle",
                          "requester_did", "request_purpose", "request_scope", "context", "time", "requester_identity"}
        assert m["context"] == "AU"                                   # the context of the clinician's credential
        assert set(m["lifecycle"]) == {"consent_id", "time", "operation", "target", "recorded_state", "state", "window", "revoked",
                                       "VALID", "result", "deny_code", "reason"}
        assert m["lifecycle"]["state"] == "ACTIVE" and m["lifecycle"]["operation"] == "ACCESS" and m["failed_checks"] == failed
        assert set(m["time"]) == {"source", "unix", "block_number", "clock_skew_seconds"} and m["requester_did"] == CLINICIAN
        assert m["requester_identity"]["credential_id"] == "urn:halah:vc:doctor:did:hospital:001"
        # DATA_ACCESS: the requester, the requested scope, the matrix, the declared purpose, the time source, the deny code
        assert (access["action"], access["actor_did"], access["actor_role"], access["result"]) == ("DATA_ACCESS", CLINICIAN, "Doctor", result)
        assert access["scope"] == ["Observation"] and access["purpose"] == out["audit_event"]["purpose"]
        m = access["metadata"]
        assert set(m) == {"consent_state", "decision_matrix", "deny_code", "deny_codes", "deny_reasons", "failed_checks", "reason",
                          "context", "consent_purpose", "decision_time", "time_source", "zk_proof_verified", "proof_mode",
                          "proof_reference", "modules_released", "key_references", "request_signature"}
        assert m["request_signature"]["verified"] is True and m["request_signature"]["signature"].startswith("0x")
        assert set(m["decision_matrix"]) == {"VI", "VA", "VP", "VT", "VL", "ALLOW", "VU", "VS", "VX", "DENY", "REASONS"}
        assert m["deny_code"] == code and m["failed_checks"] == failed and m["consent_purpose"] == "Treatment"
        assert m["time_source"] == check["metadata"]["time"]["source"] and m["decision_time"] == check["metadata"]["lifecycle"]["time"]
        assert not access["onchain"] and access["tx_hash"] is None    # neither record goes on chain
    assert granted["audit_event"]["purpose"] == "Treatment" and denied["audit_event"]["purpose"] == "Research"
    assert denied["audit_event"]["metadata"]["context"] == "AU" and denied["audit_event"]["metadata"]["proof_reference"] is None
    reference = granted["audit_event"]["metadata"]["proof_reference"]
    assert reference["digest"].startswith("0x") and reference["mode"] == granted["audit_event"]["metadata"]["proof_mode"]


# ---- C: the proof of the decision, verified on chain before any data are delivered -------------------------------------

def _order_of_events(monkeypatch):
    """Records when the verifier contract is asked and when the vault decrypts."""
    from services import blockchain_service as bc, data_vault
    events, verify, opened = [], bc.verify_decision, data_vault.DataVault.open

    def verify_first(proof):
        events.append("verify")
        return verify(proof)

    def open_later(self, consent_id, modules):
        events.append("open")
        return opened(self, consent_id, modules)
    monkeypatch.setattr(bc, "verify_decision", verify_first)
    monkeypatch.setattr(data_vault.DataVault, "open", open_later)
    return events


def _mock_verifier(chain, monkeypatch):
    """A wrapper whose Groth16 verifier is MockDecisionVerifier, and a prover that gives the one "proof" the mock accepts
    for the public inputs of the signed statement. It proves nothing: it lets the path around the proof run without the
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


def test_allowed_request_is_proved_and_verified_on_chain_before_any_data_are_delivered(app_test, onchain, monkeypatch, records,
                                                                                      treating_clinician_of):
    from services import commitment_service as cs, identity_service as ids, zk_decision_service
    if not zk_decision_service.decision_available():
        pytest.skip("the decision circuit is not built (zk/build)")
    treating_clinician_of(records.patient)
    c = _consent(scope=["Observation", "Medication"], patient=records.patient)
    _anchored(c)
    events = _order_of_events(monkeypatch)
    at = _clinician_screen(app_test, c.consent_id)
    assert _failed(at) == [] and [b.label for b in at.button] == ["Prepare the request for signing",
                                                                  "Request Data Access (decision proof, verified on chain)"]
    at = _submit(_declare(at, scope=["Observation"]))
    assert any(s.value == "Cryptographic Verification Successful — Access Granted." for s in at.success)
    assert events == ["verify", "open"]                               # verified on chain first, then decrypted
    check, access = _last(c.consent_id)
    m = access["metadata"]
    assert access["result"] == "GRANTED" and m["modules_released"] == ["Observation"] and _module_expanders(at) == ["OBSERVATION"]
    assert m["time_source"] == "block-timestamp" and m["proof_mode"] == "groth16" and m["zk_proof_verified"] is True
    reference = m["proof_reference"]
    assert set(reference) == {"digest", "mode", "tag", "tx_hash", "block_number", "reference"}
    assert reference["reference"]["verifier"] == onchain.stack["verifier"] and reference["reference"]["chain_id"] == onchain.chain_id
    assert reference["reference"]["signer"] == ids.requester_address(CLINICIAN) == m["request_signature"]["signer"]
    # the reference is the transaction of the ConsentVerified event
    receipt = onchain.w3.eth.get_transaction_receipt(reference["tx_hash"])
    assert receipt["status"] == 1 and receipt["blockNumber"] == reference["block_number"] and receipt["to"] == onchain.stack["verifier"]
    assert receipt["gasUsed"] == reference["reference"]["gas_used"]
    (event,) = onchain.v4.DecisionVerifierContract(w3=onchain.w3, address=onchain.stack["verifier"], read_only=True) \
        .contract.events.ConsentVerified().process_receipt(receipt, errors=DISCARD)
    args = dict(event["args"])
    assert args["result"] is True and args["tag"] == int(reference["tag"]) and args["t"] == check["metadata"]["time"]["unix"]
    assert args["consentRoot"] == onchain.token.consent_root() and args["revocationRoot"] == onchain.token.revocation_root()
    assert set(args) == {"tag", "t", "role", "purpose", "context", "consentRoot", "revocationRoot", "result"}
    # the signature kept beside the nonce verifies against the public inputs of the event (decision D5)
    typed = ids.request_typed_data(CLINICIAN, c.consent_id, ["Observation"], reference["reference"]["nonce"],
                                   [args[name] for name in ids.REQUEST_PUBLIC_INPUTS])
    assert ids.verify_request_signature(CLINICIAN, typed, reference["reference"]["signature"]) is True
    # with the nonce of the record the auditor opens the tag to the requester, and to nobody else
    assert cs.open_tag(reference["tag"], CLINICIAN, reference["reference"]["nonce"]) is True
    assert cs.open_tag(reference["tag"], REGISTRAR, reference["reference"]["nonce"]) is False
    badge = " ".join(x.value for x in at.markdown)
    assert "[DECISION PROOF VERIFIED ON CHAIN]" in badge and reference["tx_hash"] in badge and str(reference["tag"]) in badge
    assert any(x.value.startswith("Decision time ") and f"(block timestamp, block {check['metadata']['time']['block_number']})" in x.value for x in at.caption)


def test_proof_reference_of_an_accepted_verification_is_stored_with_the_data_access_record(onchain, monkeypatch):
    wrapper = _mock_verifier(onchain, monkeypatch)
    c = _consent()
    _anchored(c)
    events = _order_of_events(monkeypatch)
    out = _ask(c, source=_source)
    assert out["outcome"] == "GRANTED" and events == ["verify", "open"] and out["proof_error"] is None
    answer = out["verification"]
    assert answer["accepted"] is True and answer["contract"] == wrapper and answer["event"]["result"] is True
    reference = out["audit_event"]["metadata"]["proof_reference"]
    assert (reference["tx_hash"], reference["block_number"]) == (answer["tx_hash"], answer["block_number"])
    signed = out["audit_event"]["metadata"]["request_signature"]
    times = reference["reference"]["times"]                           # the times of the request (decision D19)
    assert reference["reference"] == {"nonce": reference["reference"]["nonce"], "signature": signed["signature"],
                                      "signer": signed["signer"], "gas_used": answer["gas_used"], "verifier": wrapper,
                                      "chain_id": onchain.chain_id, "times": times}
    assert (times["submitted_at"], times["confirmed_at"]) == (round(answer["submitted_at"], 6), round(answer["confirmed_at"], 6))
    assert answer["event"]["t"] == out["time"]["unix"] and out["time"]["source"] == "block-timestamp"
    assert onchain.w3.eth.get_transaction_receipt(reference["tx_hash"])["status"] == 1


def _holds_times(value):
    """Whether a stored value holds a field named times, at any depth."""
    if isinstance(value, dict):
        return "times" in value or any(_holds_times(inner) for inner in value.values())
    if isinstance(value, list):
        return any(_holds_times(inner) for inner in value)
    return False


def test_granted_request_keeps_the_times_of_its_path_its_proof_and_its_verification(onchain, monkeypatch):
    """Chapter 7, point 13 (decisions D19 and D22): the DATA_ACCESS record of a granted request keeps, in its proof
    reference, the times of the path from the identity check to the confirmation of the verification: when the signed
    request reached the path, when its identity check and its decision ended and when its proof was made, the time of
    the statement with its two roots, of the two trees built again from the chain and of the prover, and the times the
    verification was sent and its receipt returned, as the client of the verifier took them. The trees and the prover
    are timed by blockchain_service.prove_statement itself: only the Groth16 prover is replaced, by the one "proof" that
    MockDecisionVerifier accepts. The proof presented to the chain, and its digest in the record, hold no time."""
    from services import blockchain_service as bc, release_service, request_service, zk_decision_service
    real = bc.prove_statement
    _mock_verifier(onchain, monkeypatch)
    mock = bc.prove_statement
    monkeypatch.setattr(bc, "prove_statement", real)
    monkeypatch.setattr(zk_decision_service, "prove_decision", lambda statement, consent_tree, revocation_tree: mock(statement))
    presented, verify = [], bc.verify_decision
    monkeypatch.setattr(bc, "verify_decision", lambda proof: presented.append(dict(proof)) or verify(proof))
    c = _consent()
    _anchored(c)
    out = _ask(c, source=_source)
    assert out["outcome"] == "GRANTED" and out["verification"]["accepted"] is True and out["proof_error"] is None
    check, access = _last(c.consent_id)
    reference = access["metadata"]["proof_reference"]
    times = reference["reference"]["times"]
    assert list(times) == list(request_service.PROOF_TIMES) and all(isinstance(value, float) for value in times.values())
    assert times["statement_ms"] > 0 and times["trees_ms"] > 0 and times["proving_ms"] > 0
    path = [times[name] for name in ("request_received_at", "identity_checked_at", "decision_made_at", "proof_made_at",
                                     "submitted_at", "confirmed_at")]
    assert path == sorted(path)                                       # the stages in their order: submitted, then confirmed
    answer = out["verification"]
    assert (times["submitted_at"], times["confirmed_at"]) == (round(answer["submitted_at"], 6), round(answer["confirmed_at"], 6))
    assert datetime.fromisoformat(access["timestamp"]).timestamp() >= times["confirmed_at"]    # the record comes after it
    assert times["trees_ms"] + times["proving_ms"] <= (times["proof_made_at"] - times["decision_made_at"]) * 1000 + 1
    # the proof as it was presented holds no time, and the digest of the record is the digest of that proof
    assert len(presented) == 1 and "times" not in presented[0]
    again = release_service.proof_reference(dict(presented[0], tx_hash=reference["tx_hash"], block_number=reference["block_number"]))
    assert again["digest"] == reference["digest"]
    assert not _holds_times(check["metadata"])                        # the STATE_CHECK record keeps none


def test_refusal_without_a_proof_keeps_no_times(onchain, monkeypatch):
    """Decision D19: only a request with a proof keeps times. A request the rule refuses, and a request the rule allows
    whose proof the prover did not give, are recorded without any, in the DATA_ACCESS and the STATE_CHECK record."""
    from services import blockchain_service as bc, request_service, zk_decision_service
    _mock_verifier(onchain, monkeypatch)
    c = _consent()
    _anchored(c)
    refused = _ask(c, purpose="Research", source=_source)            # the consent permits Treatment only
    assert refused["outcome"] == "DENIED" and refused["decision"]["ALLOW"] is False

    def no_proof(statement):
        raise zk_decision_service.DecisionProofError([], "the prover stopped")
    monkeypatch.setattr(bc, "prove_statement", no_proof)
    unproved = _ask(c, source=_source)
    assert unproved["outcome"] == "DENIED" and unproved["decision"]["ALLOW"] is True and unproved["deny_code"] == "PROOF-FAILED"
    assert refused["audit_event"]["metadata"]["proof_reference"] is None
    assert unproved["audit_event"]["metadata"]["proof_reference"] == {
        "reference": {"error": request_service.PROVER_FAILED, "detail": "the prover stopped"}}
    for out in (refused, unproved):
        assert not _holds_times(out["audit_event"]["metadata"]) and not _holds_times(out["state_check_event"]["metadata"])


def test_a_time_that_is_not_a_finite_number_of_zero_or_more_is_kept_as_not_measured():
    """A field of the times that holds anything but a finite number of zero or more is None, an int too large for a
    float included, so that the record of the request is written all the same."""
    from services import request_service
    assert request_service._measured(1.23456789, 3) == 1.235 and request_service._measured(7, 6) == 7.0
    for value in (10 ** 400, -1, float("nan"), float("inf"), True, "1.5", None):
        assert request_service._measured(value, 6) is None


@pytest.fixture(scope="module")
def generated(tmp_path_factory):
    """The Groth16 verifier generated from the key of zk/build and compiled (tests/generated_verifier.py), so that a proof
    the decision circuit makes here is accepted whatever key zk/build holds. Skips without Node, the build, snarkjs or
    solc 0.8.24."""
    import generated_verifier
    return generated_verifier.generate(tmp_path_factory.mktemp("generated_verifier"))


def test_granted_request_with_a_real_proof_keeps_its_proving_time(onchain, monkeypatch, generated):
    """Chapter 7, point 13 (decision D19), with the decision circuit of zk/build: the signed statement is proved by the
    Groth16 prover as the application runs it and verified on the in-memory chain by ConsentDecisionVerifier wired to the
    verifier generated from the same key. The DATA_ACCESS record keeps the proving time and the times the verification
    was sent and its receipt returned."""
    from services import blockchain_service as bc, request_service
    w3 = onchain.w3
    sent = w3.eth.contract(abi=generated["abi"], bytecode=generated["bytecode"]).constructor().transact(
        {"from": w3.eth.accounts[0], "gas": 6_000_000})
    groth16 = w3.eth.get_transaction_receipt(sent)["contractAddress"]
    wrapper, _ = onchain.v4.deploy_contract(w3, onchain.key, "ConsentDecisionVerifier", groth16, onchain.stack["token"])
    monkeypatch.setattr(bc, "verifier_client", lambda read_only=False: onchain.v4.DecisionVerifierContract(
        w3=w3, address=wrapper, private_key=None if read_only else onchain.key, read_only=read_only))
    c = _consent()
    _anchored(c)
    out = _ask(c, source=_source)
    assert out["outcome"] == "GRANTED" and out["verification"]["accepted"] is True and out["verification"]["contract"] == wrapper
    assert out["audit_event"]["metadata"]["proof_mode"] == "groth16" and list(out["data"]) == ["Observation"]
    times = out["audit_event"]["metadata"]["proof_reference"]["reference"]["times"]
    assert list(times) == list(request_service.PROOF_TIMES)
    assert times["proving_ms"] > 0 and times["trees_ms"] > 0 and times["statement_ms"] > 0
    assert times["decision_made_at"] <= times["proof_made_at"] <= times["submitted_at"] <= times["confirmed_at"]
    assert times["trees_ms"] + times["proving_ms"] <= (times["proof_made_at"] - times["decision_made_at"]) * 1000 + 1


def test_granted_request_on_sepolia_links_the_verification_transaction(app_test, onchain, monkeypatch):
    from blockchain import onchain_ui
    _mock_verifier(onchain, monkeypatch)
    c = _consent()
    _anchored(c)
    at = _submit(_declare(_clinician_screen(app_test, c.consent_id), scope=["Observation"]))
    assert any("Access Granted" in s.value for s in at.success)
    reference = _last(c.consent_id)[1]["metadata"]["proof_reference"]
    shown = " ".join(x.value for x in at.markdown)
    assert "[DECISION PROOF VERIFIED ON CHAIN]" in shown and reference["tx_hash"] in shown
    assert "View verification transaction on Etherscan" not in shown          # this chain has no public explorer
    status = dict(onchain.status, is_sepolia=True)                    # the same screen when the chain is Sepolia
    monkeypatch.setattr(onchain_ui, "_cached_status", lambda: status)
    at = _submit(at)
    reference = _last(c.consent_id)[1]["metadata"]["proof_reference"]
    link = f"[View verification transaction on Etherscan](https://sepolia.etherscan.io/tx/{reference['tx_hash']})"
    assert any(x.value == link for x in at.markdown)
    assert len({r["metadata"]["proof_reference"]["tag"] for r in _rows(c.consent_id, "DATA_ACCESS")}) == 2      # a fresh tag for each request


def test_granted_request_whose_verification_was_copied_first_names_the_other_account_on_screen(app_test, onchain, monkeypatch):
    """A verification copied from the public pool and mined first by another account (DecisionVerifierContract.
    accepted_elsewhere): the screen shows the verification of the copy, and says that it is the transaction of another
    account and that the server's own transaction reverted on the request tag."""
    from eth_account.typed_transactions import TypedTransaction
    from hexbytes import HexBytes
    _mock_verifier(onchain, monkeypatch)
    c = _consent()
    _anchored(c)
    at = _declare(_clinician_screen(app_test, c.consent_id), scope=["Observation"])
    w3, original, copies = onchain.w3, onchain.w3.eth.send_raw_transaction, []
    other = w3.eth.accounts[5]

    def copied_first(raw):
        # the input of the server's pending transaction is sent unchanged by another account, and mined first
        tx = TypedTransaction.from_bytes(HexBytes(raw)).as_dict()
        copies.append(w3.eth.get_transaction_receipt(w3.eth.send_transaction(
            {"from": other, "to": onchain.Web3.to_checksum_address(tx["to"]), "data": HexBytes(tx["data"]), "gas": 1_000_000})))
        monkeypatch.setattr(w3.eth, "send_raw_transaction", original)
        return original(raw)
    monkeypatch.setattr(w3.eth, "send_raw_transaction", copied_first)
    at = _submit(at)
    (copy,) = copies
    copy_tx = onchain.Web3.to_hex(copy["transactionHash"])
    assert copy["status"] == 1 and any("Access Granted" in s.value for s in at.success)
    reference = _last(c.consent_id)[1]["metadata"]["proof_reference"]
    own = reference["reference"]["verified_by_another_transaction"]["own_tx_hash"]
    assert reference["tx_hash"] == copy_tx and w3.eth.get_transaction_receipt(own)["status"] == 0
    shown = " ".join(x.value for x in at.markdown)
    assert "[DECISION PROOF VERIFIED ON CHAIN]" in shown and copy_tx in shown
    (said,) = [x.value for x in at.caption if x.value.startswith("This verification is the transaction of another account")]
    assert other in said and own in said and said.endswith("reverted on the request tag.")


def test_refusal_of_the_verifier_contract_is_named_in_its_own_words_and_nothing_is_released(onchain, monkeypatch):
    from services import blockchain_service as bc, request_service
    _mock_verifier(onchain, monkeypatch)
    c, other = _consent(), _consent()
    _anchored(c)
    minted = _anchored(other)
    verify = bc.verify_decision

    def revoked_in_between(proof):                                    # another consent is revoked after the proof was made
        bc.token_client().revoke(minted["token_id"])
        return verify(proof)
    monkeypatch.setattr(bc, "verify_decision", revoked_in_between)
    blocks = onchain.w3.eth.block_number
    out = _ask(c, source=_source)
    assert out["outcome"] == "DENIED" and out["failed_checks"] == ["proof"] and out["deny_code"] == "PROOF-FAILED" and out["data"] == {}
    assert out["verification"]["accepted"] is False and out["verification"]["reason_text"] == "revocation root is not current"
    assert onchain.w3.eth.block_number == blocks + 1                  # the revocation, and no transaction for the refused proof
    m = out["audit_event"]["metadata"]
    assert m["zk_proof_verified"] is False and m["deny_code"] == "PROOF-FAILED" and m["modules_released"] == []
    reference = m["proof_reference"]["reference"]
    assert {k: v for k, v in reference.items() if k != "times"} == {"reason_text": "revocation root is not current"}
    assert "tx_hash" not in m["proof_reference"]
    # a proof was made, so the record keeps its times; the call refused it, so no transaction was sent (decision D19)
    assert set(reference["times"]) == set(request_service.PROOF_TIMES)
    assert reference["times"]["submitted_at"] is None and reference["times"]["confirmed_at"] is None
    assert _code_fields(out["audit_event"]) == ["PROOF-FAILED", "PROOF-FAILED"]      # the code shown and the list, nothing else


def test_request_at_the_local_token_is_refused_by_vl_until_the_receipt_of_the_mint_is_confirmed(app_test, onchain, monkeypatch):
    """Decision D9: in on-chain mode the consent becomes ACTIVE when the receipt of its mint is confirmed. With the local
    identifier alone it is PENDING_TOKEN, and a request is refused by VL with the pending code, before any proof."""
    from services import request_service, state_service
    c = _consent()                                                    # the threshold is met and the mint is not confirmed yet
    blocks = onchain.w3.eth.block_number
    proofs = []
    monkeypatch.setattr(request_service, "_decision_proof", lambda *a: proofs.append(a))
    at = _clinician_screen(app_test, c.consent_id)
    assert _failed(at) == ["VL"] and _matrix(at)["VA"] == "PASS"
    assert any(e.value == "Consent is not active. Current state: PENDING_TOKEN (deny code: TOKEN-PENDING)" for e in at.error)
    at = _submit(_declare(at, scope=["Observation"]))
    assert any(e.value == "Access Denied. Failed checks: VL. Deny code: TOKEN-PENDING. Consent state: PENDING_TOKEN." + RECORDED for e in at.error)
    assert not any(x.value.startswith("No proof could be made") for x in at.caption)
    check, access = _last(c.consent_id)
    m = access["metadata"]
    assert check["result"] == "PENDING_TOKEN" and "PENDING_TOKEN" in check["metadata"]["lifecycle"]["reason"]
    assert access["result"] == "DENIED" and m["failed_checks"] == ["VL"] and m["deny_code"] == "TOKEN-PENDING" and m["modules_released"] == []
    assert m["proof_reference"] is None and m["time_source"] == "block-timestamp"
    out = _ask(c, source=_source)
    assert out["state"] == "PENDING_TOKEN" and out["failed_checks"] == ["VL"] and out["lifecycle"]["deny_code"] == "TOKEN-PENDING"
    assert request_service.decide(c, CLINICIAN, ["Observation"], "Treatment", "AU", out["time"]["time"],
                                  signed=True)["DENY"] == ["TOKEN-PENDING"]      # a request she signed
    assert proofs == [] and onchain.w3.eth.block_number == blocks     # no proof was asked for and nothing was sent
    # the receipt of the mint is confirmed: the record holds the token number with its per-consent address
    _anchored(c)
    assert state_service.lifecycle_state(c, out["time"]["time"]) == "ACTIVE"
    assert _failed(_clinician_screen(app_test, c.consent_id)) == []


def test_request_is_refused_naming_the_proof_when_the_circuit_is_not_built(onchain, monkeypatch):
    from services import zk_decision_service
    c = _consent()
    _anchored(c)
    monkeypatch.setattr(zk_decision_service, "decision_available", lambda depth=16: False)
    out = _ask(c)
    assert out["outcome"] == "DENIED" and out["failed_checks"] == ["proof"] and out["deny_code"] == "PROOF-FAILED"
    assert out["proof_error"] == "the decision circuit is not built on this machine" and out["verification"] is None
    assert out["audit_event"]["metadata"]["proof_reference"] == {"reference": {"error": "the decision circuit is not built on this machine"}}


def test_request_is_refused_naming_the_proof_when_the_prover_cannot_run(app_test, onchain, monkeypatch):
    import json
    from services import blockchain_service as bc, zk_decision_service
    c = _consent()
    _anchored(c)

    def prover_cannot_run(statement):
        # what prove_decision raises when node fails: no predicate of the statement is named
        raise zk_decision_service.DecisionProofError([], "Cannot find module 'snarkjs'" + " x" * 200)
    monkeypatch.setattr(bc, "prove_statement", prover_cannot_run)
    blocks = onchain.w3.eth.block_number
    out = _ask(c)
    assert out["outcome"] == "DENIED" and out["failed_checks"] == ["proof"] and out["deny_code"] == "PROOF-FAILED"
    assert out["proof_error"] == "the prover gave no proof on this machine" and out["verification"] is None
    reference = out["audit_event"]["metadata"]["proof_reference"]["reference"]
    assert reference["error"] == "the prover gave no proof on this machine" and "predicates" not in reference
    assert reference["detail"].startswith("Cannot find module 'snarkjs'") and len(reference["detail"]) == 200
    # the record of the consent agrees with the chain, and nothing says otherwise
    row = json.dumps(out["audit_event"], default=str)
    assert "does not match what the chain holds" not in row and "does not match what the chain holds" not in str(out["reason"])
    assert out["audit_event"]["metadata"]["modules_released"] == [] and onchain.w3.eth.block_number == blocks
    # the screen says the same
    at = _submit(_declare(_clinician_screen(app_test, c.consent_id), scope=["Observation"]))
    assert any(e.value == "Access Denied. Failed checks: proof. Deny code: PROOF-FAILED." + RECORDED for e in at.error)
    assert any(x.value == "No proof could be made: the prover gave no proof on this machine." for x in at.caption)
    assert not any("does not match what the chain holds" in x.value for x in at.caption)


def _prover_gives_no_proof(app_test, onchain, monkeypatch, node, detail):
    """The real proof path with node replaced: the request is refused naming the prover, not the chain."""
    import json
    from services import zk_decision_service
    c = _consent()
    _anchored(c)
    monkeypatch.setattr(zk_decision_service, "decision_available", lambda depth=16: True)
    monkeypatch.setattr(zk_decision_service, "_node", node)
    blocks = onchain.w3.eth.block_number
    out = _ask(c)
    assert out["outcome"] == "DENIED" and out["failed_checks"] == ["proof"] and out["deny_code"] == "PROOF-FAILED"
    assert out["proof_error"] == "the prover gave no proof on this machine" and out["verification"] is None
    m = out["audit_event"]["metadata"]
    assert m["proof_reference"] == {"reference": {"error": "the prover gave no proof on this machine", "detail": detail}}
    assert "the chain could not be read" not in json.dumps(out["audit_event"], default=str)
    assert m["deny_code"] == "PROOF-FAILED" and m["modules_released"] == [] and out["data"] == {}
    assert onchain.w3.eth.block_number == blocks                      # nothing was sent
    at = _submit(_declare(_clinician_screen(app_test, c.consent_id), scope=["Observation"]))
    assert any(e.value == "Access Denied. Failed checks: proof. Deny code: PROOF-FAILED." + RECORDED for e in at.error)
    assert any(x.value == "No proof could be made: the prover gave no proof on this machine." for x in at.caption)
    assert not any("the chain could not be read" in x.value for x in at.caption) and not at.dataframe
    return out


def test_request_is_refused_naming_the_prover_when_it_does_not_answer_in_time(app_test, onchain, monkeypatch):
    import subprocess
    witnesses = []

    def node(script, arg, name, timeout=120):
        witnesses.append(arg)
        raise subprocess.TimeoutExpired(["node", script, arg, name], timeout)
    out = _prover_gives_no_proof(app_test, onchain, monkeypatch, node, "the prover did not answer within 120 seconds")
    assert witnesses and witnesses[0] not in str(out["audit_event"])  # the witness is not written into the record


def test_request_is_refused_naming_the_prover_when_its_output_is_not_json(app_test, onchain, monkeypatch):
    _prover_gives_no_proof(app_test, onchain, monkeypatch, lambda script, arg, name, timeout=120: "not json",
                           "the prover printed no proof: Expecting value: line 1 column 1 (char 0)")


def test_request_is_refused_naming_the_prover_when_its_output_is_not_a_proof_of_the_circuit(app_test, onchain, monkeypatch):
    _prover_gives_no_proof(app_test, onchain, monkeypatch,
                           lambda script, arg, name, timeout=120: '{"proof": {"protocol": "groth16"}, "publicSignals": ["1", "2", "3"]}',
                           "the prover printed no proof: the output is not a proof of this circuit")


def test_request_is_refused_naming_the_proof_when_no_verifier_is_configured(app_test, onchain, monkeypatch):
    from blockchain import onchain_ui
    c = _consent()
    _anchored(c)
    monkeypatch.delenv("VERIFIER_ADDRESS")
    status = dict(onchain.status, verifier=None)
    monkeypatch.setattr(onchain_ui, "_cached_status", lambda: status)
    at = _clinician_screen(app_test, c.consent_id)
    assert any(x.value == "Decision verifier: not configured. A request is refused, naming the proof." for x in at.sidebar.caption)
    at = _submit(_declare(at, scope=["Observation"]))
    assert any(e.value == "Access Denied. Failed checks: proof. Deny code: PROOF-FAILED." + RECORDED for e in at.error)
    assert any(x.value == "No proof could be made: no decision verifier is configured." for x in at.caption)
    m = _last(c.consent_id)[1]["metadata"]
    assert m["proof_reference"] == {"reference": {"error": "no decision verifier is configured"}} and m["modules_released"] == []


def test_trees_rebuilt_from_the_chain_have_the_roots_of_the_contract(onchain):
    from services import blockchain_service as bc
    first, second, third = _consent(), _consent(), _consent()
    for c in (first, second, third):
        _anchored(c)
    bc.revoke_onchain(second)
    consent_tree, revocation_tree = bc.chain_trees()
    assert consent_tree.root == onchain.token.consent_root() and revocation_tree.root == onchain.token.revocation_root()
    assert consent_tree.count == 3 and revocation_tree.revoked() == [1]
    assert consent_tree.index_of(third.commitment) == 2 and consent_tree.index_of(_consent().commitment) is None


# ---- E: the signed request (decision D5) and the context and purpose from the credential (decision D8) ----------------

MITCHELL = CLINICIAN                                                  # Dr Mitchell, the clinician the consents name


def test_stored_signature_verifies_against_the_public_inputs_of_the_consent_verified_event(onchain, monkeypatch):
    from services import commitment_service as cs, identity_service as ids
    _mock_verifier(onchain, monkeypatch)
    c = _consent(scope=["Observation", "Medication"])
    _anchored(c)
    out = _ask(c, scope=["Medication", "Observation"], source=_source)
    assert out["outcome"] == "GRANTED"
    row = out["audit_event"]
    reference, event = row["metadata"]["proof_reference"], out["verification"]["event"]
    nonce, signature = reference["reference"]["nonce"], reference["reference"]["signature"]
    # what an auditor holds: the row of E (requester, consent, scope, nonce, signature) and the event on chain
    public = [event[name] for name in ids.REQUEST_PUBLIC_INPUTS]
    typed = ids.request_typed_data(row["actor_did"], row["consent_id"], row["scope"], nonce, public)
    assert ids.verify_request_signature(MITCHELL, typed, signature) is True
    assert ids.recover_request_signer(typed, signature) == reference["reference"]["signer"] == ids.requester_address(MITCHELL)
    assert event["tag"] == int(reference["tag"]) and cs.open_tag(event["tag"], MITCHELL, nonce)      # the signed tag is on chain
    # the same signature over the inputs of another request does not verify
    for name in ("tag", "t", "consentRoot"):
        changed = [value + 1 if field == name else value for field, value in zip(ids.REQUEST_PUBLIC_INPUTS, public)]
        other = ids.request_typed_data(row["actor_did"], row["consent_id"], row["scope"], nonce, changed)
        assert ids.verify_request_signature(MITCHELL, other, signature) is False, name
    assert ids.verify_request_signature(MITCHELL, ids.request_typed_data(MITCHELL, row["consent_id"], ["Observation"], nonce, public),
                                        signature) is False      # another scope


def test_signature_over_another_tag_or_another_time_is_refused_and_recorded():
    from services import identity_service as ids, request_service
    c = _consent()
    prepared = request_service.prepare_request(c, MITCHELL, ["Observation"], "Treatment")
    other = request_service.prepare_request(c, MITCHELL, ["Observation"], "Treatment")       # a fresh nonce: another tag
    assert other["statement"]["public"]["tag"] != prepared["statement"]["public"]["tag"]
    later = dict(prepared["typed_data"], message=dict(prepared["typed_data"]["message"], t=str(int(prepared["typed_data"]["message"]["t"]) + 60)))
    for signed_over in (other["typed_data"], later):
        signature = ids.sign_request(MITCHELL, signed_over)[0]       # her own key, over another request
        out = request_service.submit_request(c, MITCHELL, ["Observation"], "Treatment", prepared=prepared, signature=signature,
                                             source=_source)
        assert (out["outcome"], out["failed_checks"], out["deny_code"], out["data"]) == ("DENIED", ["VI"], "IDENTITY-INVALID", {})
        assert out["deny_reasons"] == {"IDENTITY-INVALID": request_service.SIGNATURE_INVALID}      # line 1 beside the code (D11)
        m = out["audit_event"]["metadata"]
        assert m["request_signature"] == {"signature": signature, "signer": out["request_signature"]["signer"], "verified": False,
                                          "reason": request_service.SIGNATURE_INVALID}
        assert m["request_signature"]["signer"] != ids.requester_address(MITCHELL) and m["proof_reference"] is None
    # a time of the prepared request changed after its signature: the statement is not the one that was signed
    signature = sign(prepared)
    moved = dict(prepared, time=dict(prepared["time"], unix=prepared["time"]["unix"] + 60))
    out = request_service.submit_request(c, MITCHELL, ["Observation"], "Treatment", prepared=moved, signature=signature)
    assert out["failed_checks"] == ["VI"] and out["request_signature"]["reason"] == request_service.NOT_THIS_REQUEST
    assert out["deny_reasons"] == {"IDENTITY-INVALID": request_service.NOT_THIS_REQUEST}
    # the request as it was signed is granted
    assert request_service.submit_request(c, MITCHELL, ["Observation"], "Treatment", prepared=prepared, signature=signature,
                                          source=_source)["outcome"] == "GRANTED"


def test_unsigned_request_is_refused_with_vi_and_recorded():
    from services import request_service
    c = _consent()
    out = request_service.submit_request(c, MITCHELL, ["Observation"], "Treatment", source=_source)
    assert (out["outcome"], out["failed_checks"], out["deny_code"], out["data"]) == ("DENIED", ["VI"], "IDENTITY-INVALID", {})
    assert out["decision"]["VI"] is False and out["identity"].valid      # her credential verifies, and she did not sign
    m = out["audit_event"]["metadata"]
    assert m["request_signature"] == {"signature": None, "signer": None, "verified": False, "reason": "the request is not signed"}
    assert m["failed_checks"] == ["VI"] and m["deny_codes"] == ["IDENTITY-INVALID"]
    assert m["deny_reasons"] == {"IDENTITY-INVALID": "the request is not signed"}      # the check of VI that failed (D11)
    assert set(_code_fields(out["audit_event"])) == {"IDENTITY-INVALID"}
    assert not _rows(c.consent_id, "IDENTITY_VERIFICATION")          # no identity evidence for a request she did not sign
    # the full matrix keeps the identity code that VI has
    from services import access_service
    t, _ = request_service.decision_time()
    full = request_service.decide(c, MITCHELL, ["Observation"], "Treatment", None, t["time"], signed=False)
    assert full["DENY"] == [access_service.DENY_IDENTITY_INVALID] and full["VI"] is False
    # decide() without the result of line 1 is the decision of a request that is not signed; None leaves line 1 out
    assert request_service.decide(c, MITCHELL, ["Observation"], "Treatment", None, t["time"])["VI"] is False
    assert request_service.decide(c, MITCHELL, ["Observation"], "Treatment", None, t["time"], signed=None)["VI"] is True


def test_requester_who_types_dr_mitchells_identifier_without_her_key_is_refused_and_recorded(app_test):
    from services import identity_service as ids
    c = _consent()
    # on the screen: the identifier is hers, and the signature is made by the key of another identifier
    at = _submit(_declare(_clinician_screen(app_test, c.consent_id, requester=MITCHELL), scope=["Observation"]),
                 signer="did:hospital:003")
    assert any(e.value == "Access Denied. Failed checks: VI. Deny code: IDENTITY-INVALID." + RECORDED for e in at.error)
    assert any(x.value == "Signature of the request: the signature does not recover to the key of the requester identifier." for x in at.caption)
    assert not any(s.value == "Authorised Medical Records" for s in at.subheader) and not at.dataframe
    check, access = _last(c.consent_id)
    m = access["metadata"]
    assert (access["actor_did"], access["result"], m["failed_checks"], m["deny_code"]) == (MITCHELL, "DENIED", ["VI"], "IDENTITY-INVALID")
    assert m["deny_reasons"] == {"IDENTITY-INVALID": "the signature does not recover to the key of the requester identifier"}
    assert m["request_signature"]["verified"] is False and m["request_signature"]["signer"] == ids.requester_address("did:hospital:003")
    assert check["metadata"]["VI"] is False and m["modules_released"] == []
    assert not _rows(c.consent_id, "IDENTITY_VERIFICATION")          # nothing is recorded as her verified identity
    # without any signature
    at = _declare(_clinician_screen(app_test, c.consent_id, requester=MITCHELL), scope=["Observation"])
    [b for b in at.button if b.label.startswith("Request Data Access")][0].click().run()
    assert any(e.value == "Access Denied. Failed checks: VI. Deny code: IDENTITY-INVALID." + RECORDED for e in at.error)
    assert any(x.value == "Signature of the request: the request is not signed." for x in at.caption)
    assert [r["result"] for r in _rows(c.consent_id, "DATA_ACCESS")] == ["DENIED", "DENIED"]


def test_clinician_whose_credential_is_issued_for_us_declaring_au_is_refused(tmp_path, monkeypatch):
    import json
    from services import identity_service as ids, request_service
    us = "did:hospital:004"                                           # a clinician whose credential carries the context US
    with open(ids.CREDENTIALS_PATH, encoding="utf-8") as f:
        store = json.load(f)
    store["credentials"].append(ids.issue_credential(us, "doctor", "Hospital 004", context="US", treating_clinician_of=[PATIENT]))
    (tmp_path / "store.json").write_text(json.dumps(store), encoding="utf-8")
    monkeypatch.setattr(ids, "CREDENTIALS_PATH", str(tmp_path / "store.json"))
    c = _consent(requester=us)                                       # the consent names this clinician, for the context AU
    prepared = request_service.prepare_request(c, us, ["Observation"], "Treatment")
    assert prepared["context"] == "US" and prepared["statement"]["public"]["context"] == str(0x5553)
    out = request_service.submit_request(c, us, ["Observation"], "Treatment", "AU", prepared=prepared, signature=sign(prepared),
                                         source=_source)
    assert (out["outcome"], out["failed_checks"], out["deny_code"], out["data"]) == ("DENIED", ["VP"], "CONTEXT-MISMATCH", {})
    assert out["request_signature"]["verified"] is True and out["decision"]["VX"] is False
    check, access = out["state_check_event"], out["audit_event"]
    assert (check["metadata"]["context"], access["metadata"]["context"]) == ("US", "US")     # not the context she typed


def test_clinician_without_the_treating_claim_is_refused_for_treatment_and_not_for_another_purpose(app_test):
    c = _consent(requester=REGISTRAR)                                 # the consent names the registrar, who treats nobody
    out = _ask(c, requester=REGISTRAR, source=_source)
    assert (out["outcome"], out["failed_checks"], out["deny_code"]) == ("DENIED", ["VP"], "PURPOSE-MISMATCH")
    assert (out["decision"]["VI"], out["decision"]["VU"], out["decision"]["VX"]) == (True, False, True)
    at = _submit(_declare(_clinician_screen(app_test, c.consent_id, requester=REGISTRAR), scope=["Observation"]))
    assert any(e.value == "Access Denied. Failed checks: VP. Deny code: PURPOSE-MISMATCH." + RECORDED for e in at.error)
    # another purpose keeps the rule of before: the purpose of the consent, with no claim needed
    research = _consent(requester=REGISTRAR, purpose="Research")
    assert _ask(research, requester=REGISTRAR, purpose="Research", source=_source)["outcome"] == "GRANTED"


def test_demonstration_key_is_offered_only_without_a_chain_and_says_so(app_test, onchain):
    c = _consent()
    _anchored(c)
    at = _declare(_clinician_screen(app_test, c.consent_id), scope=["Observation"])
    [b for b in at.button if b.label == "Prepare the request for signing"][0].click().run()
    assert any(t.label == "Signature of the request (0x...)" for t in at.text_input)
    assert not any("demonstration key" in b.label for b in at.button)          # a chain is configured
    assert any('"primaryType": "AccessRequest"' in x.value for x in at.code)


def test_screen_prepares_shows_the_typed_data_and_signs_with_the_demonstration_key_in_demo_mode(app_test):
    from services import identity_service as ids
    c = _consent()
    at = _declare(_clinician_screen(app_test, c.consent_id), scope=["Observation"])
    assert not any(t.label == "Signature of the request (0x...)" for t in at.text_input)     # nothing is prepared yet
    [b for b in at.button if b.label == "Prepare the request for signing"][0].click().run()
    prepared = at.session_state["prepared_request"]
    assert prepared["consent_id"] == c.consent_id and prepared["scope"] == ["Observation"] and prepared["context"] == "AU"
    shown = [x.value for x in at.code if '"primaryType": "AccessRequest"' in x.value]
    assert len(shown) == 1 and shown[0] == __import__("json").dumps(prepared["typed_data"], indent=2)
    (demo,) = [b for b in at.button if "demonstration key" in b.label]
    assert demo.label == "Sign with the demonstration key (demonstration only: no chain is configured)"
    demo.click().run()
    (field,) = [t for t in at.text_input if t.label == "Signature of the request (0x...)"]
    assert ids.verify_request_signature(CLINICIAN, prepared["typed_data"], field.value) is True
    # a request declared again is prepared again: the signed one is not used for it
    at = _declare(at, scope=["Observation", "Medication"])
    assert not any(t.label == "Signature of the request (0x...)" for t in at.text_input)
    at = _submit(_declare(at, scope=["Observation"]))
    assert any("Access Granted" in s.value for s in at.success)
    _, access = _last(c.consent_id)
    assert access["metadata"]["request_signature"]["verified"] is True
    assert "prepared_request" not in at.session_state or at.session_state["prepared_request"] is None    # submitted once


def test_statement_prepared_for_another_scope_or_another_consent_is_refused_with_vi_and_recorded():
    """The signature covers the request as it is submitted, and the statement must be the statement of that request:
    the same consent, requester, scope and purpose, the same opening and requested scope in its witness, and one time.
    A statement prepared for another request fails line 1, and no verified identity is recorded for it."""
    from services import identity_service as ids, request_service
    from services.commitment_service import scope_mask
    c = _consent(scope=["Observation", "Medication"])
    prepared = request_service.prepare_request(c, MITCHELL, ["Observation"], "Treatment")
    st = prepared["statement"]
    assert st["private"]["requestedScope"] == str(scope_mask(["Observation"]))

    def signed_over(consent, scope):
        # her own key over the submitted request, with the nonce and the public inputs of the prepared statement
        typed = ids.request_typed_data(MITCHELL, consent.consent_id, scope, st["audit"]["nonce"], st["publicSignals"])
        return ids.sign_request(MITCHELL, typed)[0]

    wider = ["Observation", "Medication"]
    other = _consent(scope=["Observation"])
    for consent, scope in ((c, wider), (other, ["Observation"])):
        out = request_service.submit_request(consent, MITCHELL, scope, "Treatment", prepared=prepared,
                                             signature=signed_over(consent, scope), source=_source)
        assert (out["outcome"], out["failed_checks"], out["deny_code"], out["data"]) == ("DENIED", ["VI"], "IDENTITY-INVALID", {})
        assert out["request_signature"]["reason"] == request_service.NOT_THIS_REQUEST and out["proof_reference"] is None
        m = out["audit_event"]["metadata"]
        assert m["request_signature"]["verified"] is False and m["modules_released"] == []
        assert not _rows(consent.consent_id, "IDENTITY_VERIFICATION")    # line 1 failed: no verified identity is recorded
    # the same statement with its private part changed after the signature: the witness is not the one prepared
    changed = dict(prepared, statement=dict(st, private=dict(st["private"], requestedScope=str(scope_mask(wider)))))
    assert request_service.statement_of_this_request(c, MITCHELL, ["Observation"], "Treatment", "AU", changed) is False
    # a prepared request whose two forms of the time differ
    later = dict(prepared, time=dict(prepared["time"], time=prepared["time"]["time"] + timedelta(days=1)))
    assert request_service.statement_of_this_request(c, MITCHELL, ["Observation"], "Treatment", "AU", later) is False
    # the request as it was prepared and signed is granted, and only then is her verified identity recorded
    assert request_service.statement_of_this_request(c, MITCHELL, ["Observation"], "Treatment", "AU", prepared) is True
    out = request_service.submit_request(c, MITCHELL, ["Observation"], "Treatment", prepared=prepared, signature=sign(prepared),
                                         source=_source)
    assert out["outcome"] == "GRANTED" and out["modules"] == ["Observation"]
    assert [r["result"] for r in _rows(c.consent_id, "IDENTITY_VERIFICATION")] == ["VALID"]


def test_granted_request_in_demo_mode_keeps_the_signature_in_its_proof_reference():
    """Without a chain the proof is the local one, and the reference of the DATA_ACCESS record keeps the nonce of the
    signed statement, the signature and its signer. With them and the row the signature is checked again."""
    from services import commitment_service as cs, identity_service as ids
    c = _consent()
    out = _ask(c, source=_source)
    assert out["outcome"] == "GRANTED"
    check, access = out["state_check_event"], out["audit_event"]
    reference, signed = access["metadata"]["proof_reference"]["reference"], access["metadata"]["request_signature"]
    assert reference == {"nonce": reference["nonce"], "signature": signed["signature"], "signer": ids.requester_address(MITCHELL)}
    # what an auditor holds: the requester, the consent, the scope, the time of the decision and the nonce (no roots read)
    public = [check["metadata"]["time"]["unix"], cs.role_code("doctor"), cs.purpose_code("Treatment"), cs.context_code("AU"),
              cs.request_tag(MITCHELL, reference["nonce"])[0], 0, 0]
    typed = ids.request_typed_data(access["actor_did"], access["consent_id"], access["scope"], reference["nonce"], public)
    assert ids.verify_request_signature(MITCHELL, typed, reference["signature"]) is True


def test_statement_prepared_before_other_mints_is_proved_against_the_tree_of_its_root(onchain):
    """The consent contract accepts its current root and the eight before it, so a mint between the preparation of a
    request and its proof does not void the request: the prover takes the consent tree as it stood at the root of the
    statement. After a ninth mint the contract no longer accepts that root, and after a revoke the revocation root has
    moved: the statement then fails ISSUED or NOT_REVOKED and the request is made again."""
    from services import blockchain_service as bc, request_service, zk_decision_service as z
    c = _consent()
    _anchored(c)
    statement = request_service.prepare_request(c, MITCHELL, ["Observation"], "Treatment")["statement"]
    root = statement["public"]["consentRoot"]
    for mints in range(1, 10):
        _anchored(_consent())                                         # another consent is issued in between
        known = onchain.token.is_known_consent_root(root)
        assert known is (mints <= 8), mints
        _, held = z.assemble_witness(statement, *bc.chain_trees(root))
        assert (held["ISSUED"], held["NOT_REVOKED"]) == (known, True), mints
        if mints == 1:
            try:
                bc.prove_statement(statement)                         # the statement holds: no predicate fails
            except z.ProofUnavailable:
                pass                                                  # the circuit is not built on this machine
    with pytest.raises(z.DecisionProofError) as refused:
        bc.prove_statement(statement)
    assert refused.value.failed == ["ISSUED"]
    # a revoke between the preparation and the proof
    fresh = request_service.prepare_request(c, MITCHELL, ["Observation"], "Treatment")["statement"]
    other = _consent()
    _anchored(other)
    bc.revoke_onchain(other)
    _, held = z.assemble_witness(fresh, *bc.chain_trees(fresh["public"]["consentRoot"]))
    assert (held["ISSUED"], held["NOT_REVOKED"]) == (True, False)
    with pytest.raises(z.DecisionProofError) as refused:
        bc.prove_statement(fresh)
    assert refused.value.failed == ["NOT_REVOKED"]
    # without a root the trees are the current ones, as before
    consent_tree, _ = bc.chain_trees()
    assert consent_tree.root == onchain.token.consent_root() == bc.chain_trees(consent_tree.root)[0].root


def test_did_key_clinician_is_not_offered_the_demonstration_key(app_test):
    """A did:key identifier has no demonstration key: its wallet signs. The screen does not offer the button for it."""
    from eth_account import Account
    from eth_keys import keys
    from eth_utils import keccak
    from services import did_resolver
    wallet = Account.from_key(keccak(text="test wallet of a did:key clinician"))
    did = did_resolver.did_key(keys.PrivateKey(wallet.key).public_key.to_compressed_bytes())
    c = _consent()
    at = _declare(_clinician_screen(app_test, c.consent_id, requester=did), scope=["Observation"])
    [b for b in at.button if b.label == "Prepare the request for signing"][0].click().run()
    assert not at.exception and at.session_state["prepared_request"]["requester_did"] == did
    assert any(t.label == "Signature of the request (0x...)" for t in at.text_input)
    assert not any("demonstration key" in b.label for b in at.button)


def test_proof_step_is_the_statement_then_its_proof(monkeypatch):
    """The split keeps the behaviour of decision_proof: the statement with the time, a fresh nonce and the roots of the
    consent contract, then the proof of that statement."""
    from services import blockchain_service as bc
    calls = []
    monkeypatch.setattr(bc, "request_statement", lambda *request: calls.append(("statement", request)) or {"statement": request})
    monkeypatch.setattr(bc, "prove_statement", lambda statement: calls.append(("prove", statement)) or "proof")
    request = ("consent", CLINICIAN, "Treatment", "AU", ["Observation"], 1797000000)
    assert bc.decision_proof(*request) == "proof"
    assert calls == [("statement", request), ("prove", {"statement": request})]


# ---- D1: the words --------------------------------------------------------------------------------------------------

def test_role_and_labels_say_clinician_and_the_jurisdiction_field_is_the_context(app_test):
    c = _consent()
    at = app_test.from_file(os.path.join(ROOT, "app.py"), default_timeout=120).run()
    assert list(at.sidebar.selectbox[0].options) == ["Patient", "Guardian", "Clinician", "Auditor"]
    labels = lambda page: [w.label for group in (page.text_input, page.text_area, page.selectbox, page.multiselect,
                                                 page.number_input, page.button) for w in group]
    patient = labels(at)
    assert "Authorised Clinician DID" in patient and "Consent Context (jurisdiction code)" in patient
    seen = patient + [_page_text(at)]
    at = _declare(_clinician_screen(app_test, c.consent_id), scope=["Observation"])
    clinician = labels(at)
    assert "Your Clinician DID (requester)" in clinician and "Request Context (jurisdiction code)" not in clinician
    assert any(x.value == "Request context: AU (from your clinician credential)" for x in at.caption)
    assert any(x.value.startswith("Clinician credential verified: ") for x in at.caption)
    at = _submit(at)
    seen += clinician + [_page_text(at)]
    at.sidebar.selectbox[0].set_value("Auditor").run()
    seen += labels(at) + [_page_text(at)]
    # the identifier of the demonstration credential is data of the issuer and keeps its form
    text = " | ".join(seen).replace("urn:halah:vc:doctor:", "")
    assert "doctor" not in text.lower() and "Jurisdiction (policy context)" not in text
    assert "Decision matrix - ALLOW = VI AND VA AND VP AND VT AND VL" in text


def test_auditor_screen_shows_the_stored_role_key_as_clinician(app_test):
    c = _consent()
    _ask(c, source=_source)
    stored = _rows(c.consent_id, "DATA_ACCESS")[-1]
    assert stored["actor_role"] == "Doctor"                           # the key of the stored record is unchanged
    at = app_test.from_file(os.path.join(ROOT, "app.py"), default_timeout=120).run()
    at.sidebar.selectbox[0].set_value("Auditor").run()
    [s for s in at.selectbox if s.label == "Select Consent to Audit"][0].set_value(c.consent_id).run()
    lifecycle = " ".join(x.value for x in at.markdown)
    # every field of the row is drawn as text, outside a code span (a value from E makes no Markdown of its own)
    assert "Role: Clinician" in lifecycle and "Role: Doctor" not in lifecycle and "Role: `" not in lifecycle
    for table in at.dataframe:
        roles = set(table.value["actor_role"])
        assert "Clinician" in roles and "Doctor" not in roles


def test_guardian_screen_names_the_consent_with_its_state(app_test, anchor_calls):
    c = _consent(approvals=[], token=False)
    at = _guardian_screen(app_test, c.consent_id)
    assert any(i.value == f"Found consent for Patient: `{PATIENT}` (state: PENDING_SIGNATURE)" for i in at.info)
    lines = lambda at: [i.value for i in at.info if i.value.startswith("Found consent for Patient")]
    at = _approve(at, "did:parent:A")                                 # the page of a click names the state the click left
    assert lines(at) == [f"Found consent for Patient: `{PATIENT}` (state: PENDING_SIGNATURE)"]
    at = _approve(at, "did:parent:B")
    assert lines(at) == [f"Found consent for Patient: `{PATIENT}` (state: ACTIVE)"]
    assert any("Multi-sig: 2/2" in s.value for s in at.success) and any("[SBT MINTED - LOCAL LEDGER]" in m.value for m in at.markdown)
    at = _guardian_screen(app_test, c.consent_id)
    assert any(i.value == f"Found consent for Patient: `{PATIENT}` (state: ACTIVE)" for i in at.info)


# ---- the trigger of Algorithm 6.3 on the clinician screen ------------------------------------------------------------

def test_attestation_is_signed_at_the_trusted_time_and_its_answer_is_shown_after_the_rerun(app_test, monkeypatch):
    from services import blockchain_service as bc, time_source, trigger_service
    c = _consent()
    trigger_service.add_trigger(c, "Hospital admission confirmed", attester_role="doctor", actor_did=PATIENT, actor_role="Patient")
    # the trusted time lies ten minutes behind the server clock, as the latest block of a slow chain does
    monkeypatch.setattr(bc, "chain_time", lambda: time_source.read_time(lambda: datetime.now() - timedelta(minutes=10)))
    at = _clinician_screen(app_test, c.consent_id)
    assert _failed(at) == ["VL"] and any(x.value == "Failed checks: VL | Deny code: AWAITING-TRIGGER" for x in at.caption)
    assert any(x.value == "Event: **Hospital admission confirmed** (attester role: clinician)" for x in at.markdown)
    sign_steps(at)                                                    # the attester signs in the wallet first (D3)
    [b for b in at.button if b.label == f"Attest this event as {CLINICIAN}"][0].click().run()
    assert not at.exception
    assert any(s.value == "Attestation verified and recorded. The trigger is satisfied." for s in at.success)
    (row,) = _rows(c.consent_id, "PRESENT_ATTESTATION")
    assert row["result"] == "SUCCESS" and row["actor_did"] == CLINICIAN
    assert datetime.fromisoformat(row["metadata"]["signed_at"]) <= datetime.fromisoformat(row["metadata"]["presented_at"])
    assert _failed(at) == [] and not trigger_service.waiting_triggers(c)
    at.run()                                                          # the answer is shown once
    assert not any("Attestation verified" in s.value for s in at.success)


def test_refused_attestation_is_explained_in_plain_words():
    from services import trigger_service
    assert trigger_service.refusal_words(trigger_service.ATTESTATION_SIGNATURE_INVALID) == "the attestation is not signed by the attester for this consent"
    assert trigger_service.refusal_words(trigger_service.ATTESTER_NOT_AUTHORISED) == "the attester holds no valid credential with the required role"
    assert trigger_service.refusal_words(trigger_service.CONSENT_REVOKED) == trigger_service.refusal_words(trigger_service.CONSENT_EXPIRED)
    for reason, words in trigger_service.REFUSAL_WORDS.items():
        assert reason not in words and words == words.lower()
    assert trigger_service.refusal_words("SOMETHING-ELSE") == "the attestation could not be verified"
