"""A consent contract that the settings name and that cannot be used is not demo mode: the application fails closed.
The two switches: ConsentSBTv4 named (CONTRACT_V4_ADDRESS) without the key that signs its transactions
(PRIVATE_KEY), and a client of the chain that could not be loaded (blockchain/contract_v4 failing to import, here put in
its place as the import leaves it). identity_service and state_service read the setting and take it as on-chain mode,
so blockchain_service must not take it as demo mode: the time of a decision is not the server clock, an allowed
request does not get the local placeholder proof, the mint and the revoke are not left to the local ledger, and each
refusal names its reason and is recorded in the audit ledger. The older contract (CONTRACT_ADDRESS) follows the same
rule. No chain is contacted: nothing here has a node behind it.
The settings are normally in the .env file of the repository, where the deployment command writes them. That file is
read before any client of the chain is loaded and without web3 (services/chain_settings), so a client that cannot be
loaded does not leave a chain configured in the file unseen; a settings file that is there and cannot be read is a
setting that cannot be used. The last tests start a fresh interpreter with the settings in a file of the test only."""
import json
import os
import subprocess
import sys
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


@pytest.mark.parametrize("setting", ["CONTRACT_V4_ADDRESS", "CONTRACT_ADDRESS"])
def test_the_refused_mint_names_pending_token_only_where_a_token_counts_once_it_is_on_chain(setting, monkeypatch):
    """With ConsentSBTv4 a consent is PENDING_TOKEN until its mint is confirmed, and the screen says so. With
    ConsentSBTv3 the local token counts (state_service.onchain_mode is False), so the refusal does not name a state the
    consent is not in. Both are refused with the reason and recorded."""
    from blockchain import onchain_ui
    from database import audit_db
    shown = []
    monkeypatch.setattr(onchain_ui.st, "error", shown.append)
    c = _consent()
    monkeypatch.setenv(setting, ADDRESS)
    assert onchain_ui._no_mint_here(c, audit_db) is True
    (row,) = _rows(c.consent_id, "ONCHAIN_MINT")
    assert row["result"] == "FAILED" and row["metadata"]["submitted"] is False
    assert len(shown) == 1 and shown[0].startswith("The mint is not submitted: ")
    assert ("stays PENDING_TOKEN" in shown[0]) is (setting == "CONTRACT_V4_ADDRESS")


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
    from services.safe_text import markdown_text
    c = _on_chain(_consent(patient=patient))
    no_key(monkeypatch)
    problem = bc.configuration_problem()
    onchain_ui._cached_status.clear()
    try:
        at = app_test.from_file(os.path.join(ROOT, "app.py"), default_timeout=120).run()
        [s for s in at.selectbox if s.label == "Patient DID (Identity Pointer)"][0].set_value(patient).run()
        reason = markdown_text(f"the on-chain mode cannot be used: {problem}")          # drawn as text
        assert any(e.value.startswith(f"The time of the chain could not be read ({reason})")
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


# ---- the settings in the settings file (.env), read before the clients of the chain are loaded ---------------------------

@pytest.fixture()
def settings_read(monkeypatch):
    """services/chain_settings for one test: its record of the last read is the test's own, and the names that a
    settings file of the test sets are taken out of the environment again after the test."""
    from services import chain_settings
    monkeypatch.setattr(chain_settings, "_STATE", {"read": True, "problem": None})
    for name in ("HALAH_SETTINGS_PROBE", "HALAH_SETTINGS_GIVEN"):
        monkeypatch.setenv(name, "")
        monkeypatch.delenv(name)                       # recorded, so that a value read from a file is removed after
    return chain_settings


def test_a_settings_file_is_read_without_overriding_the_environment(settings_read, tmp_path, monkeypatch):
    path = tmp_path / ".env"
    path.write_text("HALAH_SETTINGS_PROBE=from-the-file\nHALAH_SETTINGS_GIVEN=from-the-file\n", encoding="utf-8")
    monkeypatch.setenv("HALAH_SETTINGS_GIVEN", "given to the process")
    assert settings_read.read(str(path)) is None and settings_read.problem() is None
    assert os.environ["HALAH_SETTINGS_PROBE"] == "from-the-file"
    assert os.environ["HALAH_SETTINGS_GIVEN"] == "given to the process"
    assert settings_read.read(str(tmp_path / "no_such_file")) is None        # no file is no problem


def _unreadable(kind, tmp_path, monkeypatch):
    """A settings file that is there and cannot be read, in one of four ways. Returns its path."""
    path = tmp_path / ".env"
    if kind == "python-dotenv not installed":
        path.write_text(f"CONTRACT_V4_ADDRESS={ADDRESS}\n", encoding="utf-8")
        monkeypatch.setitem(sys.modules, "dotenv", None)
    elif kind == "not text in UTF-8":
        path.write_bytes(b"PRIVATE_KEY=0x\xff\xfe" + b"22" * 31 + b"\n")
    elif kind == "a folder":
        path.mkdir()
    else:                                                                   # a link that leads nowhere
        path.symlink_to(tmp_path / "moved_away")
    return path


UNREADABLE = {"python-dotenv not installed": "ModuleNotFoundError: import of dotenv halted; None in sys.modules",
              "not text in UTF-8": "UnicodeDecodeError: it is not text in UTF-8",
              "a folder": "it is not a file that can be read",
              "a link that leads nowhere": "it is not a file that can be read"}


@pytest.mark.parametrize("kind", UNREADABLE)
def test_a_settings_file_that_cannot_be_read_is_not_demo_mode(kind, settings_read, tmp_path, monkeypatch):
    """No chain setting is in the environment, and the settings file is there and cannot be read: what it holds is
    unknown, so the application takes the chain as configured and refuses every decision with the reason. The derived
    keys are refused, a token of the local ledger is not taken for the token on chain, the time of the chain is not
    replaced by the server clock and the sidebar names the reason. No value of the file is named."""
    from services import blockchain_service as bc, identity_service as ids, request_service, state_service, time_source
    monkeypatch.setattr(ids, "DEMO_KEYS_IN_TESTS", False)
    assert ids.demo_key_allowed() and not state_service.onchain_mode()      # demo mode before the file is read
    reason = settings_read.read(str(_unreadable(kind, tmp_path, monkeypatch)))
    assert reason == UNREADABLE[kind] and "22" * 4 not in reason
    problem = bc.configuration_problem()
    assert problem == f"the settings file .env is there and could not be read ({reason})"
    assert ids.chain_configured() and not ids.demo_key_allowed() and state_service.onchain_mode()
    with pytest.raises(time_source.TimeSourceError, match="the on-chain mode cannot be used: the settings file"):
        bc.chain_time()
    assert bc.chain_status() == {"mode": "onchain", "error": problem, "unusable": True}
    c = _on_chain(_consent())
    out = request_service.submit_request(c, CLINICIAN, ["Observation"], "Treatment", source=_source)
    assert (out["outcome"], out["deny_code"]) == ("DENIED", "RECORD-INVALID")
    (row,) = _rows(c.consent_id, "DATA_ACCESS")
    assert row["metadata"]["reason"] == f"the time of the chain could not be read: the on-chain mode cannot be used: {problem}"


# A fresh interpreter, as `streamlit run app.py` starts one: the settings are only in a settings file of the test, put in
# place of the .env file of the repository before the first service is loaded, and the clients of the chain cannot be
# loaded. "web3.logs": a release of web3 whose web3.Web3 imports and whose web3.logs does not (the clients import it
# before they read anything). "python-dotenv": python-dotenv is not installed (the clients import it first as well).
# "complete": both load, the control. Nothing here opens a connection: RPC_URL and every proxy name a closed local port.
FRESH_PROCESS = r"""
import json, os, sys
repository, settings, broken = sys.argv[1:4]
sys.path.insert(0, repository)
if broken == "web3.logs":
    import web3
    sys.modules["web3.logs"] = None
elif broken == "python-dotenv":
    sys.modules["dotenv"] = None
from services import chain_settings
chain_settings.SETTINGS_FILE = settings
from services import blockchain_service as bc, identity_service as ids, state_service
out = {"load_errors": sorted(bc.LOAD_ERRORS), "problem": bc.configuration_problem(), "v4_enabled": bc.v4_enabled(),
       "chain_configured": ids.chain_configured(), "demo_keys": ids.demo_key_allowed(),
       "onchain_mode": state_service.onchain_mode(), "in_environment": "CONTRACT_V4_ADDRESS" in os.environ}
if broken != "complete":
    from datetime import datetime, timedelta
    from database import audit_db, consent_db
    from services import commitment_service, request_service, time_source
    from services.consent_service import create_consent
    try:
        bc.chain_time()
        out["time"] = "read"
    except time_source.TimeSourceError as error:
        out["time"] = str(error)
    out["status"] = bc.chain_status()
    c = create_consent("did:patient:x", "did:hospital:001", ["did:parent:A", "did:parent:B"], ["Observation"],
                       "Treatment", (datetime.now() - timedelta(days=1)).isoformat(),
                       (datetime.now() + timedelta(days=30)).isoformat(), threshold=2, context="AU")
    commitment_service.commit_consent(c)
    c.token_id, c.token_address = "SBT-7", "0x" + "5a" * 20
    consent_db.save(c)
    signature, _address = ids.sign_consent_v2("did:parent:A", c.consent_id, c.commitment)
    out["demo_approval_verified"] = ids.verify_signature_v2("did:parent:A", c.consent_id, c.commitment, signature)
    answer = request_service.submit_request(c, "did:hospital:001", ["Observation"], "Treatment",
                                            source=lambda patient, scope: {m: [{"module": m}] for m in scope})
    out["outcome"] = [answer["outcome"], answer["deny_code"], answer["time_source"]]
    out["rows"] = [[e["action"], e["result"], e["metadata"].get("reason")] for e in audit_db.get()
                   if e["consent_id"] == c.consent_id]
print("RESULT " + json.dumps(out))
"""

BROKEN = {"web3.logs": "ConsentSBTv4 is configured (CONTRACT_V4_ADDRESS) and its client could not be loaded "
                       "(ModuleNotFoundError: import of web3.logs halted; None in sys.modules)",
          "python-dotenv": "the settings file .env is there and could not be read (ModuleNotFoundError: import of "
                           "dotenv halted; None in sys.modules)"}


def _fresh_process(broken, tmp_path):
    from conftest import CHAIN_SETTINGS
    settings = tmp_path / "settings.env"
    settings.write_text(f"CONTRACT_V4_ADDRESS={ADDRESS}\nVERIFIER_ADDRESS={'0x' + '33' * 20}\nPRIVATE_KEY={MADE_UP_KEY}\n",
                        encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if k not in CHAIN_SETTINGS and k != "PYTHON_DOTENV_DISABLED"}
    # a setting the file does not hold is set, and empty: no other .env file of the machine fills it
    env.update({name: "" for name in CHAIN_SETTINGS + ("SEPOLIA_RPC_URL",)
                if name not in ("CONTRACT_V4_ADDRESS", "VERIFIER_ADDRESS", "PRIVATE_KEY")})
    env.update(RPC_URL="http://127.0.0.1:9", CHAIN_ID="11155111", CONTRACT_VERSION="2", HALAH_DB_PATH=str(tmp_path / "halah.db"), HALAH_VAULT_PATH=":memory:",
               HALAH_KEYSTORE_PATH=":memory:", HALAH_STATUS_LIST_PATH=str(tmp_path / "credential_status.json"),
               PYTHONDONTWRITEBYTECODE="1")
    for name in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy"):
        env[name] = "http://127.0.0.1:9"
    for name in ("NO_PROXY", "no_proxy"):
        env.pop(name, None)
    done = subprocess.run([sys.executable, "-c", FRESH_PROCESS, ROOT, str(settings), broken], cwd=tmp_path, env=env,
                          capture_output=True, text=True, timeout=300)
    lines = [line for line in done.stdout.splitlines() if line.startswith("RESULT ")]
    assert done.returncode == 0 and lines, done.stderr[-3000:]
    return json.loads(lines[-1][len("RESULT "):])


@pytest.mark.parametrize("broken", BROKEN)
def test_settings_in_the_file_and_a_client_that_cannot_be_loaded_fail_closed(broken, tmp_path):
    """The case of the review: CONTRACT_V4_ADDRESS, VERIFIER_ADDRESS and PRIVATE_KEY only in the settings file, and
    the clients of the chain that read it before could not be loaded. Before, the file was never read, and the
    application ran as demo mode (no problem named, the derived keys accepted, the server clock, "Demo mode")."""
    out = _fresh_process(broken, tmp_path)
    problem = BROKEN[broken]
    assert out["load_errors"] == ["contract", "contract_v4"] and out["problem"] == problem
    assert out["in_environment"] is (broken == "web3.logs")             # read without web3, when it can be read
    assert out["chain_configured"] and not out["demo_keys"] and out["onchain_mode"] and not out["v4_enabled"]
    assert out["time"] == f"the on-chain mode cannot be used: {problem}"
    assert out["status"] == {"mode": "onchain", "error": problem, "unusable": True}
    assert out["demo_approval_verified"] is False                       # the derived key is refused
    assert out["outcome"] == ["DENIED", "RECORD-INVALID", "unavailable"]
    assert out["rows"] == [["DATA_ACCESS", "DENIED",
                            f"the time of the chain could not be read: the on-chain mode cannot be used: {problem}"]]


def test_settings_in_the_file_with_clients_that_load_are_the_on_chain_mode(tmp_path):
    """The control: the same settings file with clients that load is the on-chain mode, not refused by the rule. No
    connection is opened (the time of the chain is not read here)."""
    out = _fresh_process("complete", tmp_path)
    assert out["load_errors"] == [] and out["problem"] is None and out["v4_enabled"] and out["in_environment"]
    assert out["chain_configured"] and not out["demo_keys"] and out["onchain_mode"]
