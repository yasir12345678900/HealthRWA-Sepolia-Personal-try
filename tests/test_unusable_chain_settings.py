"""A consent contract that the settings name and that cannot be used is not demo mode: the application fails closed.
The two switches: ConsentSBTv4 named (CONTRACT_V4_ADDRESS) without the key that signs its transactions
(PRIVATE_KEY), and a client of the chain that could not be loaded (blockchain/contract_v4 failing to import, here put in
its place as the import leaves it). identity_service and state_service read the setting and take it as on-chain mode,
so blockchain_service must not take it as demo mode: the time of a decision is not the server clock, an allowed
request does not get the local placeholder proof, the mint and the revoke are not left to the local ledger, and each
refusal names its reason and is recorded in the audit ledger. The older contract (CONTRACT_ADDRESS) follows the same
rule. No chain is contacted: nothing here has a node behind it."""
import os
from datetime import datetime
import pytest
from request_signing import sign, sign_steps
from test_request_path import app_test, wards, CLINICIAN, ROOT, _consent, _rows, _source          # fixtures and helpers

ADDRESS = "0x" + "11" * 20                 # the setting that names ConsentSBTv4 (no chain is behind it here)
PER_CONSENT = "0x" + "5a" * 20             # the per-consent address that a confirmed mint records
MADE_UP_KEY = "0x" + "22" * 32             # a made-up key that nothing is signed with: no chain is reached here


def no_key(monkeypatch):
    monkeypatch.setenv("CONTRACT_V4_ADDRESS", ADDRESS)
    return "without the key that signs its transactions (PRIVATE_KEY)"


def not_loaded(monkeypatch):
    from services import blockchain_service as bc
    monkeypatch.setenv("CONTRACT_V4_ADDRESS", ADDRESS)
    monkeypatch.setenv("VERIFIER_ADDRESS", "0x" + "33" * 20)
    monkeypatch.setenv("PRIVATE_KEY", MADE_UP_KEY)
    monkeypatch.setattr(bc, "chain_v4", None)
    monkeypatch.setitem(bc.LOAD_ERRORS, "contract_v4", "ImportError: cannot import name 'Web3' from 'web3'")
    return "and its client could not be loaded (ImportError: cannot import name 'Web3' from 'web3')"


SWITCHES = {"a consent contract without its key": no_key, "a client that could not be loaded": not_loaded}


def _on_chain(c):
    """The record of a consent whose mint is confirmed on ConsentSBTv4: the token number and its per-consent address."""
    from database import consent_db
    c.token_id, c.token_address = "SBT-7", PER_CONSENT
    consent_db.update(c)
    return c


@pytest.mark.parametrize("switch", SWITCHES)
def test_the_reason_is_named_and_the_server_clock_is_never_the_time(switch, monkeypatch):
    from services import blockchain_service as bc, identity_service as ids, request_service, state_service, time_source
    words = SWITCHES[switch](monkeypatch)
    # the screens and the identity checks take the setting as on-chain mode, as before: the derived keys are refused
    # wherever a signature is verified, and a token counts only once it is on chain
    assert ids.chain_configured() and state_service.onchain_mode() and not bc.v4_enabled() and not bc.onchain_enabled()
    problem = bc.configuration_problem()
    assert problem == f"ConsentSBTv4 is configured (CONTRACT_V4_ADDRESS) {words}"
    with pytest.raises(time_source.TimeSourceError) as raised:
        bc.chain_time()
    assert str(raised.value) == f"the on-chain mode cannot be used: {problem}"
    assert request_service.decision_time() == (None, f"the on-chain mode cannot be used: {problem}")
    status = bc.chain_status()                                        # the sidebar: not "Demo mode"
    assert status == {"mode": "onchain", "error": problem, "unusable": True}


@pytest.mark.parametrize("switch", SWITCHES)
def test_a_request_is_refused_and_recorded_when_no_time_can_be_read(switch, monkeypatch):
    from services import blockchain_service as bc, request_service
    c = _on_chain(_consent())
    SWITCHES[switch](monkeypatch)
    problem = bc.configuration_problem()
    out = request_service.submit_request(c, CLINICIAN, ["Observation"], "Treatment", source=_source)
    assert (out["outcome"], out["deny_code"], out["failed_checks"], out["time_source"]) == (
        "DENIED", "RECORD-INVALID", ["time source"], request_service.TIME_UNAVAILABLE)
    assert out["data"] == {} and out["state_check_event"] is None
    (row,) = _rows(c.consent_id, "DATA_ACCESS")
    assert row["result"] == "DENIED" and row["metadata"]["reason"] == (
        f"the time of the chain could not be read: the on-chain mode cannot be used: {problem}")
    assert row["metadata"]["time_source"] == request_service.TIME_UNAVAILABLE and row["metadata"]["modules_released"] == []
    # the request is not prepared either: no statement is built with roots of 0 in place of the roots of the chain
    held = request_service.time_source.read_time(lambda: datetime.now())
    with pytest.raises(RuntimeError, match="the on-chain mode that the settings name cannot be used"):
        request_service.prepare_request(c, CLINICIAN, ["Observation"], "Treatment", time=held)


@pytest.mark.parametrize("switch", SWITCHES)
def test_an_allowed_request_with_a_time_in_hand_gets_no_local_proof(switch, monkeypatch):
    """A caller that holds a time of its own (the run tool passes one) and a request prepared and signed before the
    settings changed: the rule allows the request, and the proof condition of Algorithm 6.5 refuses it with the reason.
    The local placeholder proof of services/zk_service is never made in its place."""
    from database import audit_db
    from services import blockchain_service as bc, request_service, zk_service
    c = _on_chain(_consent())
    prepared = request_service.prepare_request(c, CLINICIAN, ["Observation"], "Treatment")     # demo mode, signed
    signature = sign(prepared)
    SWITCHES[switch](monkeypatch)
    problem = bc.configuration_problem()
    monkeypatch.setattr(zk_service, "generate_proof", lambda *a, **k: pytest.fail("the local proof was made"))
    out = request_service.submit_request(c, CLINICIAN, ["Observation"], "Treatment", source=_source, prepared=prepared,
                                         signature=signature)
    assert out["decision"]["ALLOW"] is True                           # the rule allows it: only the proof is refused
    assert (out["outcome"], out["deny_code"], out["failed_checks"]) == ("DENIED", "PROOF-FAILED", ["proof"])
    assert out["proof_error"] == request_service.CHAIN_NOT_USABLE and out["data"] == {} and out["modules"] == []
    row = _rows(c.consent_id, "DATA_ACCESS")[-1]
    assert row["result"] == "DENIED" and row["metadata"]["deny_code"] == "PROOF-FAILED"
    reference = row["metadata"]["proof_reference"]["reference"]
    assert reference == {"error": request_service.CHAIN_NOT_USABLE, "detail": problem}
    assert "placeholder" not in str(row["metadata"]) and row in audit_db.get()


def test_the_mint_is_refused_with_its_reason_and_recorded(monkeypatch):
    """The N-th approval submits the mint (Algorithm 5.3). With the key missing the mint is not sent, and the refusal is
    an ONCHAIN_MINT row with no transaction. No anchoring job is started, and the consent stays PENDING_TOKEN."""
    from blockchain import onchain_ui
    from database import audit_db, consent_db
    from services import anchor_service, blockchain_service as bc, state_service
    c = _consent()
    no_key(monkeypatch)
    assert onchain_ui.render_onchain_anchor_async(c, audit_db, consent_db) is None
    (row,) = _rows(c.consent_id, "ONCHAIN_MINT")
    assert row["result"] == "FAILED" and row["tx_hash"] is None
    assert row["metadata"] == {"error": bc.configuration_problem(), "submitted": False}
    assert anchor_service.job_status(c.consent_id) is None
    assert state_service.lifecycle_state(consent_db.get(c.consent_id), datetime.now()) == "PENDING_TOKEN"
    assert onchain_ui.render_anchor_again(c, audit_db, consent_db) is None and len(_rows(c.consent_id, "ONCHAIN_MINT")) == 2


@pytest.fixture()
def patient(guardian_of):
    """A patient of the source record, whose consents the Patient screen lists, with the demonstration guardians."""
    import database.repository as repository
    did = repository.SyntheaRepository(os.path.join(ROOT, "data", "synthea")).get_patient_dids()["DID"].tolist()[-2]
    guardian_of(did)
    return did


def test_patient_screen_refuses_and_a_revocation_keeps_the_link_until_the_token_is_revoked(app_test, patient, monkeypatch):
    """The Patient screen with the key missing: the time of the chain is not read, so no revocation is offered. With a
    time in hand (the check below puts one there), the revocation is made off chain and its on-chain step fails with
    the reason: the ONCHAIN_REVOKE row records it, the step stays pending and the link to the token is kept, so the
    token is not left valid on chain behind a record that says it was revoked."""
    from blockchain import onchain_ui
    from database import consent_db
    from services import blockchain_service as bc, revocation_service, time_source
    c = _on_chain(_consent(patient=patient))
    no_key(monkeypatch)
    problem = bc.configuration_problem()
    onchain_ui._cached_status.clear()
    try:
        at = app_test.from_file(os.path.join(ROOT, "app.py"), default_timeout=120).run()
        [s for s in at.selectbox if s.label == "Patient DID (Identity Pointer)"][0].set_value(patient).run()
        assert any(e.value.startswith(f"The time of the chain could not be read (the on-chain mode cannot be used: {problem})")
                   for e in at.error)
        assert any(e.value.startswith("On-chain mode cannot be used: ") for e in at.sidebar.error)
        assert not [b for b in at.button if b.key == f"rv_{c.consent_id}"]
        monkeypatch.setattr(bc, "chain_time", lambda: time_source.read_time(lambda: datetime.now()))
        at = app_test.from_file(os.path.join(ROOT, "app.py"), default_timeout=120).run()
        [s for s in at.selectbox if s.label == "Patient DID (Identity Pointer)"][0].set_value(patient).run()
        sign_steps(at)
        at.button(key=f"rv_{c.consent_id}").click().run()
        assert not at.exception
    finally:
        onchain_ui._cached_status.clear()
    (row,) = _rows(c.consent_id, "ONCHAIN_REVOKE")
    assert row["result"] == "FAILED" and row["tx_hash"] is None
    assert row["metadata"]["error"] == f"the on-chain revoke cannot be submitted: {problem}"
    stored = consent_db.get(c.consent_id)
    assert stored.revoked and (stored.token_id, stored.token_address) == ("SBT-7", PER_CONSENT)
    assert revocation_service.pending_steps(c.consent_id)


def test_the_older_contract_follows_the_same_rule(monkeypatch):
    from services import blockchain_service as bc, time_source
    monkeypatch.setenv("CONTRACT_ADDRESS", ADDRESS)
    assert bc.configuration_problem() == ("ConsentSBTv3 is configured (CONTRACT_ADDRESS) without the key that signs its "
                                          "transactions (PRIVATE_KEY)")
    with pytest.raises(time_source.TimeSourceError):
        bc.chain_time()
    monkeypatch.setenv("PRIVATE_KEY", MADE_UP_KEY)
    monkeypatch.setattr(bc, "chain", None)
    monkeypatch.setitem(bc.LOAD_ERRORS, "contract", "ModuleNotFoundError: No module named 'web3'")
    assert bc.configuration_problem() == ("ConsentSBTv3 is configured (CONTRACT_ADDRESS) and its client could not be "
                                          "loaded (ModuleNotFoundError: No module named 'web3')")


def test_demo_mode_and_complete_settings_have_no_problem(monkeypatch):
    """No chain setting is demo mode, labelled as such, and a contract named with its key is the on-chain mode: neither
    is refused by the rule. The text of a load error is kept without an RPC endpoint."""
    from services import blockchain_service as bc
    assert bc.configuration_problem() is None
    t = bc.chain_time()
    assert t["source"] == "system-clock-fallback" and t["reason"] == "no provider configured"
    monkeypatch.setenv("CONTRACT_V4_ADDRESS", ADDRESS)
    monkeypatch.setenv("PRIVATE_KEY", MADE_UP_KEY)
    assert bc.v4_enabled() and bc.configuration_problem() is None
    monkeypatch.setattr(bc, "chain_v4", None)
    monkeypatch.setitem(bc.LOAD_ERRORS, "contract_v4", "OSError: no answer from https://node.invalid/v3/made-up-key-0123")
    assert "made-up-key" not in bc.configuration_problem() and "https://node.invalid" in bc.configuration_problem()
