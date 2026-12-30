'''
HALAH: A Blockchain-Based Patient Consent Management System
History Access Link for Authorised Healthcare Version 1
Authors: Charles, Yasir, Daniel, Kejia, Yasmin, Farookh
Date (YYYY-MM-DD): 2026-06-08, 2026-08-02, 2026-11-17, 2026-12-12, 2026-12-16, 2026-12-17, 2026-12-18, 2026-12-30
'''
from datetime import datetime, date, time, timedelta
import functools
import streamlit as st
from blockchain import onchain_ui  # on-chain mode (Sepolia)
from services import blockchain_service as bc
import pandas as pd
from services.consent_service import *
from services.identity_service import *
from services.state_service import *
from services.zk_service import *
from services.access_service import *
from database.consent_db import *
import database.repository as repository
import database.consent_db as consent_db
import database.audit_db as audit_db
from services import capacity_service, trigger_service, time_source
from services import commitment_service, did_resolver, identity_service
from services import data_vault, request_service
from services import notification_service, revocation_service, safe_text, wallet_signing

# A value from a record of E or of the consent store, or from typed input, as text that Streamlit's Markdown draws as it
# is (st.markdown, st.write, st.caption): no link, image, code span or emphasis is made of it (services/safe_text).
_md = safe_text.markdown_text

# ==========================================
# MEDICAL & BLOCKCHAIN THEME CSS INJECTION
# ==========================================
st.set_page_config(page_title="HALAH Consent Management", page_icon="", layout="wide")
import halah_theme
halah_theme.apply_theme()

st.markdown("""
<style>
    /* 全局背景与字体优化 */
    .stApp {
        background-color: #f8f9fa;
        font-family: 'Inter', -apple-system, BlinkMacSystemFont, sans-serif;
    }
    
    /* 标题样式设计 */
    .main-title {
        color: #0b2545;
        font-size: 2.5rem !important;
        font-weight: 800;
        margin-bottom: 5px;
        text-shadow: 1px 1px 2px rgba(0,0,0,0.05);
    }
    .subtitle {
        color: #00b4d8;
        font-size: 1.1rem;
        font-weight: 600;
        margin-bottom: 25px;
        text-transform: uppercase;
        letter-spacing: 1px;
    }
    
    /* 项目学术信息面板 */
    .info-panel {
        background: linear-gradient(135deg, #0b2545 0%, #134074 100%);
        color: white;
        padding: 20px;
        border-radius: 12px;
        margin-bottom: 30px;
        box-shadow: 0 4px 15px rgba(11, 37, 69, 0.2);
    }
    .info-panel p { margin: 4px 0; font-size: 0.9rem; opacity: 0.9; }
    .info-panel .authors { font-style: italic; color: #8ecae6; }
    
    /* 侧边栏美化 */
    [data-testid="stSidebar"] {
        background-color: #134074 !important;
        color: white !important;
    }
    [data-testid="stSidebar"] .stSelectbox label {
        color: #8ecae6 !important;
        font-weight: 600;
    }
    
    /* 表单与卡片容器 */
    div.stButton > button {
        background: linear-gradient(90deg, #00b4d8 0%, #0077b6 100%) !important;
        color: white !important;
        font-weight: 600 !important;
        border: none !important;
        padding: 10px 25px !important;
        border-radius: 8px !important;
        box-shadow: 0 4px 10px rgba(0, 180, 216, 0.3) !important;
        transition: all 0.3s ease !important;
        width: 100%;
    }
    div.stButton > button:hover {
        transform: translateY(-2px);
        box-shadow: 0 6px 15px rgba(0, 180, 216, 0.4) !important;
    }
    
    /* 区块链凭证状态徽章样式 */
    .blockchain-badge {
        background-color: #212529;
        color: #00f5d4;
        padding: 12px 18px;
        border-radius: 6px;
        font-family: 'Courier New', monospace;
        font-size: 0.95rem;
        border-left: 4px solid #00b4d8;
        margin-top: 10px;
        word-break: break-all;
    }
    
    /* 下拉框与输入框聚焦美化 */
    .stSelectbox, .stTextInput, .stTextArea {
        border-radius: 8px;
    }
    
    /* 状态显示框增强 */
    .stAlert {
        border-radius: 8px !important;
    }
</style>
""", unsafe_allow_html=True)

# ==========================================
# HEADER & SYSTEM INFO
# ==========================================
st.markdown('<h1 class="main-title">HALAH System</h1>', unsafe_allow_html=True)
st.markdown('<div class="subtitle">Patient Consent Management Platform</div>', unsafe_allow_html=True)

# 用优雅的面板展示学术元数据
st.markdown("""
<div class="info-panel">
    <strong>History Access Link for Authorised Healthcare (Version 1)</strong>
</div>
""", unsafe_allow_html=True)

# 初始化数据仓库
@st.cache_resource(show_spinner="Loading Synthea EMR data...")
def _load_repo():
    return repository.SyntheaRepository("data/synthea")


repo = _load_repo()

# 侧边栏角色切换
role = st.sidebar.selectbox(
    "Select Access Role",
    ["Patient", "Guardian", "Clinician", "Auditor"]
)
# The answer to a submitted request that was not drawn (see _request) waits only for a run that a click on the button of
# the request started. Any other run takes it out here, so no record stays in the session.
_sent = st.session_state.setdefault("submitted_request", {})
if not any(st.session_state.get(_k) for _k in ("request_vi_fail", "request_active", "request_inactive")):
    _sent.pop("answer", None)
onchain_ui.render_chain_badge()
# Decision D3: a guardian, a clinician or an attesting clinician learns the did:key identifier of its wallet from one
# signature over a statement that approves nothing. The credential of the party is issued to that identifier.
with st.sidebar.expander("Wallet identifier (did:key)"):
    st.caption("Sign the statement with your wallet: the did:key identifier of the wallet is made from its public key, "
               "which the signature reveals. Your credential is issued to this identifier.")
    wallet_signing.wallet_identifier()

# ==========================
# Revocation (Algorithm 6.4) and capacity transition (Algorithm 6.3), as the Patient and Guardian screens call them
# ==========================
def _show_notes(_key):
    """A message that follows a click which ends in a rerun is kept in the session and shown once after it."""
    for _kind, _text in st.session_state.pop(_key, []):
        getattr(st, _kind)(_text)


def _revoke_not_possible(_why):
    """An on-chain revoke that cannot be submitted now. The step fails with its reason, so the revocation records it
    as pending and keeps the link to the token until it is done. Nothing is sent, so the click does not retry it
    (revocation_service.CannotSubmit): Complete Revocation, or the anchoring job when the mint arrives, submits it."""
    def _refuse(_old):
        raise revocation_service.CannotSubmit(_why)
    return _refuse


def _onchain_revoke(_c):
    """The on-chain step of a revocation for one consent: the ConsentSBTv4 revoke for a token of that contract, the
    ConsentSBTv3 revoke for a token of the older contract, and no chain step for a token of the local ledger.
    With ConsentSBTv4 configured, a consent that still holds its local token may have a mint under way. The chain is
    asked for the token of its commitment: a token that is found is recorded and revoked, and while the anchoring
    job runs without a confirmed mint the on-chain step stays pending.
    A consent contract that is configured and cannot be used (no key that signs its transactions, or a client that
    could not be loaded) is not demo mode: the on-chain step of a consent with a token fails with the reason, so the
    revocation records it as pending and keeps the link to the token, and nothing falls back to the local ledger."""
    _problem = bc.configuration_problem()
    if _problem and str(_c.token_id or "").startswith("SBT-"):
        return _revoke_not_possible(f"the on-chain revoke cannot be submitted: {_problem}")
    if bc.has_chain_token(_c):
        return bc.revoke_onchain
    _t = str(_c.token_id or "")
    if bc.v4_enabled() and _t.startswith("SBT-LOCAL-"):
        from services import anchor_service
        _running = (anchor_service.job_status(_c.consent_id) or {}).get("status") == "running"
        try:
            _found = anchor_service.find_onchain_token_v4(_c)
        except Exception as _e:
            return _revoke_not_possible("the chain could not be asked for the token of this consent "
                                        f"({safe_text.redact(_e)[:120]})")
        if _found and _running:
            # the anchoring job records the mint itself when its receipt arrives
            _c.token_id, _c.token_address = f"SBT-{_found[0]}", _found[1]
            consent_db.update(_c)
        elif _found:
            try:
                anchor_service.reconcile(_c, audit_db, consent_db)   # a mint that no job recorded is recorded now
            except Exception as _e:                                  # the error of the chain without the RPC endpoint
                return _revoke_not_possible("the token found on chain for this consent could not be recorded "
                                            f"({safe_text.redact(_e)[:120]})")
        if bc.has_chain_token(_c):
            return bc.revoke_onchain
        if _running:
            return _revoke_not_possible("the mint of this consent is not confirmed on chain yet")
        if _found:
            # fail closed: a token of this consent is on chain and the record does not name it, so it is not left valid
            return _revoke_not_possible("the token found on chain for this consent could not be recorded")
    if bc.onchain_enabled() and not bc.v4_enabled() and _t.startswith("SBT-") and _t[4:].isdigit():
        return lambda _old: bc.revoke(int(str(_old.token_id)[4:]))
    return revocation_service.NO_CHAIN


def _revoke(_c, _did, _t, _sig):
    """One click of Revoke (Algorithm 6.4). The requested transition to REVOKED is checked against the transition
    policy and recorded first (Algorithm 6.2, lines 16 to 20). `_sig` is the revoker's signature of the revocation
    request, made in the revoker's wallet (or None): the service verifies it against the key bound to the revoker,
    checks the authority of the revoker, deletes the consent-bound copy and destroys its keys, submits the on-chain
    revoke, deletes the link to the token and notifies every requester who received data, and retries the on-chain
    revoke until it confirms (decision D13). A request that is not signed by that key is refused and recorded. `_t` is
    the trusted time. The link to the token deleted with the record includes the receipt of the mint that the anchoring
    job keeps (decision D16, anchor_service.forget_receipt)."""
    from services import anchor_service
    request_service.lifecycle_check(_c, _t, target="REVOKED", requested_by=_did)
    _how = _onchain_revoke(_c)
    if _how == revocation_service.NO_CHAIN:
        return revocation_service.revoke(_c, _did, signature=_sig, now=_t["time"], time_label=_t["source"], onchain_revoke=_how,
                                         delete_link=anchor_service.forget_receipt)
    with st.spinner(f"Revoking on {onchain_ui.network_label()} - waiting for block confirmation..."):
        return revocation_service.revoke(_c, _did, signature=_sig, now=_t["time"], time_label=_t["source"], onchain_revoke=_how,
                                         delete_link=anchor_service.forget_receipt, onchain_read=bc.revocation_on_chain)


def _revocation_notes(_r):
    """What a revocation did, as the lines a screen shows: the on-chain revoke, the deletion of the consent-bound
    copy and its keys, the recipients who were notified, and the steps that are still pending."""
    _oc, _sh, _notes = _r["onchain"], _r["shredded"], []
    if _oc["status"] == "SUCCESS" and _oc.get("already_revoked"):
        # read from the chain before a retry (decision D13): the token was revoked by an earlier transaction
        _notes.append(("success", "Revoked on-chain: the chain already holds the token as revoked"
                                  + (f" (Tx: {_oc['tx_hash']}, block {_oc['block_number']})." if _oc.get("tx_hash") else ".")))
    elif _oc["status"] == "SUCCESS":
        _notes.append(("success", f"Revoked on-chain. Tx: {_oc['tx_hash']}"))
        _notes.append(("caption", f"Block {_oc['block_number']} - gas used {_oc['gas_used']}"
                                  + (" - revocation root updated." if _oc.get("revocation_root") is not None else ".")))
        if onchain_ui.has_explorer():
            _notes.append(("markdown", f"[View revoke transaction on Etherscan]({bc.explorer_tx(_oc['tx_hash'])})"))
    elif _oc["status"] in ("FAILED", "NOT_SUBMITTED"):
        _notes.append(("warning", f"Local revoke recorded; on-chain revoke failed: {safe_text.markdown_text(_oc.get('error'))}"))
    elif _oc["status"] == "NOT_APPLICABLE" and _r.get("result") == "REVOKED":
        _notes.append(("success", "Consent revoked (local ledger)."))
    _notes.append(("info", f"Consent-bound copy deleted: {', '.join(_sh['modules_deleted']) or 'no copy was held'}. "
                           f"Keys destroyed: {_sh['keys_destroyed']}. "
                           f"Recipients notified: {', '.join(_r['recipients']) or 'none'}."))
    if _r["pending"]:
        _notes.append(("caption", f"Still pending: {revocation_service.pending_words(_r['pending'])}."))
    return _notes


def _revocation_step(_c, _did):
    """The signing step of a revocation request (Algorithm 6.4, line 1): the typed data of the request of `_did` to
    revoke `_c`, signed in the revoker's wallet. Returns the signature, or None."""
    return wallet_signing.signing_step(
        revocation_service.revocation_typed_data(_did, _c.consent_id), _did, f"wallet_sig:revoke:{_c.consent_id}:{_did}",
        demo_label="Sign the revocation request with the demonstration key (demonstration only: no chain is configured)",
        field_label="Signature of the revocation request (0x...)", wallet_label="Sign the revocation request with wallet",
        address=identity_service.party_address(_c, _did))


def _prepared_successor(_c, _t):
    """The consent as it is re-issued at majority (Algorithm 6.3), prepared and committed once and kept for this
    session, so that the patient's wallet signs the consent that is then minted: the typed data names its identifier
    and its commitment. None when no transition is due or the record cannot be committed."""
    _key = f"successor_{_c.consent_id}"
    _new = st.session_state.get(_key)
    if _new is None or getattr(_new, "predecessor_id", None) != _c.consent_id:
        try:
            _new = capacity_service.prepare_successor(_c, _t["time"])
            commitment_service.commit_consent(_new)
        except ValueError:
            return None                            # no transition is due, or a record that cannot be committed
        st.session_state[_key] = _new
    return _new


# The reason of a take-over refused because the consent contract that the settings name cannot be used.
_CHAIN_NOT_USABLE = "CHAIN-NOT-USABLE"


def _take_over(_c, _patient, _t, _successor=None, _signature=None):
    """One click of the take-over at majority (Algorithm 6.3). The retirement of the old consent is a requested
    transition to REVOKED, checked and recorded first (Algorithm 6.2, lines 16 to 20). The re-issued consent has the
    patient as its sole guardian and a threshold of one. `_successor` is that consent as _prepared_successor gave it,
    committed like every consent, and `_signature` the patient's signature over its commitment, made in her wallet:
    it is verified against the wallet address registered for the patient, and nothing is signed here. The re-issued
    consent is sealed from the source record, and the copy of the old consent and its keys are destroyed before its
    token is revoked (decision D15). With ConsentSBTv4 configured the new consent is minted on chain and the old token
    is revoked on chain. A consent contract that is configured and cannot be used refuses the take-over with the reason:
    the re-issued consent is not given a token of the local ledger in place of its mint. Only an issued consent is taken
    over (decision Q3): one that was never issued is refused by execute_transition with NOT-ISSUED, and nothing is
    minted, revoked or destroyed."""
    _problem = bc.configuration_problem()
    if _problem:
        return {"status": capacity_service.REFUSED, "reason": _CHAIN_NOT_USABLE, "error": _problem}
    _now = _t["time"]
    if bc.v4_enabled() and str(_c.token_id or "").startswith("SBT-LOCAL-") and not getattr(_c, "successor_id", None):
        # the mint of the old consent may still arrive, and its token would then stay valid on chain
        return {"status": capacity_service.REFUSED, "reason": capacity_service.TOKEN_PENDING}
    request_service.lifecycle_check(_c, _t, target="REVOKED", requested_by=_patient)

    def _mint(_new):
        if bc.v4_enabled():
            return bc.mint_consent_v4(_new)
        # the local ledger token of the re-issued consent. execute_transition records the mint.
        _new.token_id = f"SBT-LOCAL-{_new.consent_id[:8]}"
        return _new.token_id

    _again = bool(getattr(_c, "successor_id", None))          # a click that completes a transition left at REVOKE-PENDING

    def _revoke_old(_old):
        _how = _onchain_revoke(_old)
        if _how == revocation_service.NO_CHAIN:
            return {"token_id": _old.token_id, "status": 1}
        # before a retry the chain is read (decision D13): a revoke that was mined and whose receipt was lost is not sent again
        _found = bc.revocation_on_chain(_old) if _again else None
        return {**_found, "token_id": _old.token_id, "status": 1} if _found and _found["revoked"] else _how(_old)

    # The signature is always passed, so the service never signs in the patient's place: a missing one is refused.
    # Decision D15: the re-issued consent is sealed from the source record as a new snapshot, and the copy of the old
    # consent and its keys are destroyed at once (the vault of the Controller).
    _prepared = {"signature": _signature or "", "source": repo.query_patient}
    if not getattr(_c, "successor_id", None) and _successor is not None:
        _prepared.update(successor=_successor, verify_sig=identity_service.approval_verifier(_successor))

    def _transition():
        _tr = capacity_service.execute_transition(_c, _mint, _revoke_old, now=_now, **_prepared)
        _new = _tr.get("successor")
        if "successor" in _prepared and _new is not None and _patient in (_new.signature_data or {}):
            _new.signature_data[_patient]["version"] = 2      # signed over the commitment, like every approval
            consent_db.update(_new)
        return _tr

    if not bc.v4_enabled():
        return _transition()
    # A second click ends this run where the spinner closes, so the re-issued consent is stored complete before that.
    with st.spinner(f"Re-issuing on {onchain_ui.network_label()} - waiting for block confirmation (mint, then revoke)..."):
        return _transition()


def _transition_notes(_tr):
    """The outcome of a take-over as the lines the Patient screen shows."""
    if _tr.get("reason") == _CHAIN_NOT_USABLE:
        return [("error", f"The consent was not re-issued: the on-chain mode cannot be used ({_md(_tr.get('error'))}).")]
    if _tr["status"] != capacity_service.COMPLETED:
        return [("warning", capacity_service.outcome_words(_tr))]
    _notes = [("success", f"Consent re-issued to the patient: {_tr['successor_id']} (guardian set: the patient, threshold 1).")]
    _mint, _rev = _tr.get("mint"), _tr.get("revoke")
    _mint = _mint if isinstance(_mint, dict) and _mint.get("tx_hash") else None
    _rev = _rev if isinstance(_rev, dict) and _rev.get("tx_hash") else None
    _parts = ([f"New token #{_mint.get('token_id')} minted in block {_mint.get('block_number')} (tx {_mint['tx_hash']})."] if _mint else []) \
        + ([f"Old token revoked in block {_rev.get('block_number')} (tx {_rev['tx_hash']})."] if _rev else [])
    if _parts:
        _notes.append(("caption", " ".join(_parts)))
    if onchain_ui.has_explorer():
        if _mint:
            _notes.append(("markdown", f"[View mint transaction on Etherscan]({bc.explorer_tx(_mint['tx_hash'])})"))
        if _rev:
            _notes.append(("markdown", f"[View revoke transaction on Etherscan]({bc.explorer_tx(_rev['tx_hash'])})"))
    return _notes


# ==========================
# ROLE: Patient (SRQ1)
# ==========================
if role == "Patient":
    st.header("Create Smart Consent Contract")
    
    # 使用两列布局提高表单表单美观度
    col1, col2 = st.columns(2)
    with col1:
        patients = repo.get_patient_dids()
        patient_did = st.selectbox("Patient DID (Identity Pointer)", patients["DID"].tolist())
        # The patient keeps the identifier of the record and signs with the wallet registered here (decision D3).
        patient_wallet = st.text_input("Patient Wallet Address (0x..., for the patient's own signatures)", value="",
                                       help="The patient's revocation and her signature of the consent re-issued at "
                                            "majority must recover to this address.")
        clinician = st.text_input("Authorised Clinician DID", "did:hospital:001")
        # the context of the consent, which VP compares with the context of a request
        jurisdiction = st.selectbox("Consent Context (jurisdiction code)", ["AU", "SA", "GB", "US"], index=0)
        scope = st.multiselect("Data Access Scope (EMR Modules)", ["Observation", "Medication", "Condition", "Procedure"])
        # No date of birth is typed here (Chapter 6 point 11(b), decision D7): it is taken from the guardians'
        # credentials when the consent is created, below.
        trigger_event = st.text_input("Conditional Trigger Event (optional)", value="",
                                      help="An event that a clinician must attest before the consent becomes active.")
        
    with col2:
        guardians = st.text_area("Designated Guardian DIDs (Comma Separated)", "did:parent:A,did:parent:B")
        _g_count = len({g.strip() for g in guardians.split(",") if g.strip()}) or 1
        # Patient-defined threshold N with 1 <= N <= |G| (thesis Section 3.2.4). The default N = |G| is the N-of-N rule.
        threshold_n = st.number_input("Approval Threshold N (guardians who must approve)", min_value=1,
                                      max_value=_g_count, value=_g_count, step=1)
        st.markdown("**Contract Temporal Validity**")
        # The default start is the time at which this session opened the form, and it is kept for the session. A
        # default that changed with every run of the page would replace a start time that the patient typed.
        # The default expiry is 365 days after that start: a fixed date would one day lie before it.
        if "expiry_default" not in st.session_state:
            _opened = datetime.now()
            st.session_state["start_default"] = _opened.strftime("%Y-%m-%d %H:%M:%S")
            st.session_state["expiry_default"] = (_opened + timedelta(days=365)).strftime("%Y-%m-%d %H:%M:%S")
        start_text = st.text_input("Start Time (YYYY-MM-DD HH:MM:SS)", value=st.session_state["start_default"])
        expiry_text = st.text_input("Expiry Time (YYYY-MM-DD HH:MM:SS)", value=st.session_state["expiry_default"])

    # 时间合法性检查
    try:
        start_datetime = datetime.strptime(start_text, "%Y-%m-%d %H:%M:%S")
        expiry_datetime = datetime.strptime(expiry_text, "%Y-%m-%d %H:%M:%S")
        if expiry_datetime <= start_datetime:
            st.error("Expiry time must be later than start time.")
            st.stop()
    except ValueError:
        st.error("Datetime format must be YYYY-MM-DD HH:MM:SS")
        st.stop()

    # The guardian set G is built in one form of each identifier (did_resolver.canonical_did): a did:key is written
    # did:key:<multibase>, so one key is one guardian, and two identifiers of one key are a guardian named twice.
    guardian_list = [did_resolver.canonical_did(g.strip()) for g in guardians.split(",") if g.strip()]

    st.markdown("---")
    # One form makes one consent: a second click on the same form names the consent that it made and creates none.
    _form = (patient_did, patient_wallet.strip(), clinician.strip(), *guardian_list, tuple(scope), jurisdiction,
             int(threshold_n), start_text, expiry_text, trigger_event.strip())
    _made = st.session_state.setdefault("consents_of_forms", {})
    _create, _same = st.button("Initial Consent"), consent_db.get(_made.get(_form))
    if _create and _same is not None and not getattr(_same, "revoked", False):
        st.success(f"This form created the consent {_same.consent_id}. This click created nothing: change the form (for "
                   "example the start time) to create another consent.")
    elif _create:
        if not scope:
            st.error("Select at least one EMR module for the data access scope.")
            st.stop()
        # The time of the checks below: the block timestamp when a chain is configured, the server clock in demo
        # mode. With a chain configured there is no fall-back to the server clock: the creation is refused.
        _ct, _ct_error = request_service.decision_time()
        if _ct is None:
            st.error(f"The time of the chain could not be read ({safe_text.markdown_text(_ct_error)}). "
                     "In on-chain mode the server clock is not used, so the consent cannot be created now.")
            st.stop()
        # Validate the authorised clinician D and the guardian set G (Algorithm 1, lines 5-6) with Algorithm 5.1:
        # the identifier resolved, the credential verified with its status, the role matched.
        if not identity_service.verify_identity(clinician.strip(), role="doctor", now=_ct["time"]):
            st.error("The authorised clinician must be one valid DID that holds a valid clinician credential.")
            st.stop()
        if not guardian_list:
            st.error("Enter at least one guardian DID; each must be a valid DID that holds a valid guardian credential.")
            st.stop()
        # Line 18 of Algorithm 5.1 against I of C: each guardian's credential must name this patient as a ward.
        _guardian_claims = {}
        for _g in guardian_list:
            _gid = identity_service.verify_identity(_g, role="guardian", now=_ct["time"], patient=patient_did)
            if not _gid:
                st.error("Each guardian must be a valid DID that holds a valid guardian credential for this patient "
                         f"({_g}: {identity_service.refusal_words(_gid)}).")
                st.stop()
            _guardian_claims[_g] = _gid.claims
        if len(set(guardian_list)) != len(guardian_list):
            st.error("Each guardian DID may appear only once.")
            st.stop()
        # Chapter 6 point 11(b) (decision D7): the date of birth is taken from the guardians' credentials, which carry
        # it beside the ward, and it is required whenever G is not the patient alone. The credentials must agree.
        try:
            birth_date = birth_date_from_credentials(patient_did, guardian_list, _guardian_claims)
        except ValueError as _e:
            st.error(f"Consent specification rejected: {_e}")
            st.stop()
        # With a chain configured every party signs with a key held in its own wallet (decisions D3 and D4): the
        # guardians and the clinician have did:key identifiers made from their wallet keys, and the patient's wallet
        # address is registered with the consent. A derived demonstration key would be refused at every signature.
        if not identity_service.demo_key_allowed():
            _no_key = [d for d in [clinician.strip()] + guardian_list if identity_service.did_key_required(d)]
            if _no_key:
                st.error("With a chain configured the guardians and the clinician sign with their wallets: each must be "
                         f"the did:key identifier of a wallet ({', '.join(_no_key)}).")
                st.stop()
            if not patient_wallet.strip():
                st.error("With a chain configured the patient signs with her wallet: enter the patient's wallet address.")
                st.stop()
        try:
            consent = create_consent(
                patient_did,
                clinician.strip(),
                guardian_list,
                scope,
                "Treatment",
                start_datetime.isoformat(),
                expiry_datetime.isoformat(),
                threshold=int(threshold_n),
                context=jurisdiction,
                patient_birth_date=birth_date,
                patient_address=patient_wallet.strip() or None
            )
            # The consent commitment c (Section 7.2.3): the value the guardians sign and the token carries.
            # Its opening stays in the record, off chain.
            commitment_service.commit_consent(consent)
        except ValueError as _e:
            st.error(f"Consent specification rejected: {_e}")
            st.stop()
        consent_db.save(consent)
        _made[_form] = consent.consent_id

        # 触发审计日志并捕获返回值记录虚拟交易
        log_entry = audit_db.log(
            actor_did=patient_did,
            actor_role="Patient",
            action="CREATE_CONSENT",
            patient_did=patient_did,
            consent_id=consent.consent_id,
            scope=scope,
            purpose="Treatment",
            result="SUCCESS"
        )
        # Algorithm 6.3: the capacity transition at the age of majority and the conditional trigger are
        # recorded with the consent, and a consent that waits on either of them is SUSPENDED.
        if birth_date is not None:
            # The trusted time says whether the patient has reached majority already.
            capacity_service.schedule_majority_transition(consent, _ct["time"])
        if trigger_event.strip():
            trigger_service.add_trigger(consent, trigger_event.strip(), attester_role="doctor",
                                        actor_did=patient_did, actor_role="Patient")
        
        st.success("Consent contract created and logged (off-chain).")
        # 视觉渲染渲染区块链生成的哈希结果
        st.markdown(f"""
        <div class="blockchain-badge">
            <b>[CONSENT CREATED - OFF-CHAIN]</b><br>
            • <b>Consent ID:</b> {consent.consent_id}<br>
            • <b>Commitment:</b> {consent.commitment[:18]}... (its opening stays off chain)<br>
            • <b>TxHash:</b> OFF-CHAIN - anchoring happens after {consent.threshold} of {len(consent.guardian_dids)} guardian approvals <br>
            • <b>Block Number:</b> pending
        </div>
        """, unsafe_allow_html=True)


    # ---- My Consents / Revoke (additive) ----
    st.markdown("---")
    st.subheader("My Consents")
    _show_notes("consent_notes")
    _mine = consent_db.get_patient_consent(patient_did)
    if not _mine:
        st.caption("No consents yet for this patient DID.")
    # The time of the states, of a revocation and of a take-over: the block timestamp when a chain is configured,
    # the server clock in demo mode. With a chain configured there is no fall-back to the server clock.
    _pt, _pt_error = request_service.decision_time() if _mine else (None, None)
    if _mine and _pt is None:
        st.error(f"The time of the chain could not be read ({safe_text.markdown_text(_pt_error)}). In on-chain mode the server clock is not used, "
                 "so no consent can be revoked or taken over until the chain can be read.")
    for _c in _mine:
        # the state at the trusted time. lifecycle_state changes nothing in the record
        _state = lifecycle_state(_c, _pt["time"]) if _pt else (_c.state or "not derived")
        _cols = st.columns([3, 2, 3, 2])
        _cols[0].markdown(f"`{_c.consent_id[:8]}...` -> {_md(_c.requester_did)}")
        _cols[1].markdown(f"**{_state}**")
        _cols[2].markdown(f"{len(guardian_approvals(_c))}/{_c.threshold} sigs - token: {_c.token_id or '-'}")
        _replaced = getattr(_c, "successor_id", None)
        _due = bool(_pt) and bool(capacity_service.pending_transitions(_c, _pt["time"]))
        if getattr(_c, "revoked", False) or _state == "REVOKED":
            _cols[3].markdown(f"RE-ISSUED as `{_replaced[:8]}...`" if _replaced else "REVOKED")
            if _pt is None:
                continue
            if _replaced and _due:
                # re-issued, and the destruction of the old copy and its keys (SHRED-FAILED) or the revocation of the old
                # token on chain (REVOKE-FAILED) is still outstanding: the same click repeats the destruction and then
                # submits the revocation
                if st.button("Take over this consent (age of majority)", key=f"tr_{_c.consent_id}"):
                    st.session_state["consent_notes"] = _transition_notes(_take_over(_c, patient_did, _pt))
                    st.rerun()
            elif not _replaced and revocation_service.pending_steps(_c.consent_id):
                # a step of Algorithm 6.4 failed (for example the on-chain revoke): it is finished here
                if _cols[3].button("Complete Revocation", key=f"cr_{_c.consent_id}"):
                    from services import anchor_service
                    with st.spinner(f"Completing the revocation on {onchain_ui.network_label()}..."):
                        _r = revocation_service.complete_revocation(_c, onchain_revoke=_onchain_revoke(_c),
                                                                    now=_pt["time"], time_label=_pt["source"],
                                                                    delete_link=anchor_service.forget_receipt,
                                                                    onchain_read=bc.revocation_on_chain)
                    st.session_state["consent_notes"] = ([("success", "Revocation completed.")] if _r["complete"] else []) \
                        + _revocation_notes(_r)
                    st.rerun()
            continue
        if _pt is None:
            continue
        if _due:
            _succ, _tsig = None, None
            if _state == "PENDING_SIGNATURE":
                # Decision Q3: a pending consent was never issued (capacity_service.issued_for_take_over is false for
                # it), so no re-issued consent is offered for signing. The Take-over button stays: its click is refused
                # with NOT-ISSUED, or with the reason of a refused count, and recorded in the audit ledger.
                st.caption(f"`{_c.consent_id[:8]}...`: the patient has reached the age of majority. This consent was "
                           "never issued (NOT-ISSUED): " + capacity_service.outcome_words(
                               {"status": capacity_service.REFUSED, "reason": capacity_service.NOT_ISSUED}))
            else:
                st.caption(f"`{_c.consent_id[:8]}...`: the patient has reached the age of majority. "
                           "The consent is suspended until the patient takes it over.")
                # the patient signs the re-issued consent, over its commitment, in her wallet
                _succ = _prepared_successor(_c, _pt)
            if _succ is not None:
                with st.expander(f"Sign the re-issued consent of `{_c.consent_id[:8]}...` before taking it over"):
                    _tsig = wallet_signing.signing_step(
                        identity_service.approval_typed_data(patient_did, _succ.consent_id, _succ.commitment), patient_did,
                        f"wallet_sig:reissue:{_succ.consent_id}",
                        demo_label="Sign the re-issued consent with the demonstration key (demonstration only: no chain is configured)",
                        field_label="Signature of the re-issued consent (0x...)",
                        wallet_label="Sign the re-issued consent with wallet",
                        address=identity_service.party_address(_succ, patient_did))
            if st.button("Take over this consent (age of majority)", key=f"tr_{_c.consent_id}"):
                st.session_state["consent_notes"] = _transition_notes(_take_over(_c, patient_did, _pt, _succ, _tsig))
                # a consent re-issued or refused is not offered again: a new one is prepared, and signed again
                st.session_state.pop(f"successor_{_c.consent_id}", None)
                st.rerun()
        with st.expander(f"Sign the revocation request of `{_c.consent_id[:8]}...` before revoking"):
            _rsig = _revocation_step(_c, patient_did)
        if _cols[3].button("Revoke", key=f"rv_{_c.consent_id}"):
            _r = _revoke(_c, patient_did, _pt, _rsig)
            if _r["result"] == "DENIED":
                st.session_state["consent_notes"] = [("error", f"Revocation refused: {revocation_service.refusal_words(_r['reason'])}. "
                                                               "The refused request is recorded in the audit ledger.")]
            else:
                st.session_state["consent_notes"] = _revocation_notes(_r)
            st.rerun()


# ==========================
# ROLE: Guardian (SRQ2)
# ==========================
if role == "Guardian":
    st.header("Guardian Cryptographic Approval")
    cid = st.text_input("Enter Target Consent ID")
    consent = consent_db.get(cid)
    
    if consent:
        # The lifecycle state at the trusted time: the block timestamp when a chain is configured.
        _gt, _gt_error = request_service.decision_time()
        # The line stands in one place of the page. It is drawn here, and drawn again after an accepted approval,
        # so that the page of a click shows the state that the click left.
        _state_line = st.empty()

        def _draw_state():
            try:
                _gstate = lifecycle_state(consent, _gt["time"]) if _gt else "not derived, the time of the chain could not be read"
            except Exception:
                _gstate = "not derived, the record cannot be read"
            _state_line.info(f"Found consent for Patient: `{consent.patient_did}` (state: {_gstate})")
        _draw_state()
        _tid = str(consent.token_id or "")
        _anchored = _tid.startswith("SBT-") and _tid[4:].isdigit()
        # The count of Algorithm 5.2 for a consent whose threshold is reached and whose token is not on chain: before a
        # mint is offered again, every recorded approval is verified again over the current c (decision D10).
        _held = (threshold_check(consent) if not _anchored and not getattr(consent, "revoked", False)
                 and len(guardian_approvals(consent)) >= consent.threshold else None)
        if _anchored:
            st.success(f"Already anchored on {onchain_ui.network_label()} - token #{_tid[4:]}")
            if consent.token_address:
                st.caption("The token carries the commitment and the revocation state only. "
                           f"Per-consent address: {consent.token_address}.")
            # the transaction of the mint, from its record in the audit ledger
            _mint = next((e for e in reversed(audit_db.get()) if e.get("consent_id") == consent.consent_id
                          and e.get("action") == "ONCHAIN_MINT" and e.get("result") == "SUCCESS" and e.get("tx_hash")), None)
            if _mint:
                _gas = (_mint.get("metadata") or {}).get("gas_used")
                st.caption(f"Minted in block {_mint.get('block_number')} (tx {_mint['tx_hash']})"
                           + (f" - gas used {_gas}." if _gas else "."))
                if onchain_ui.has_explorer():
                    st.markdown(f"[View mint transaction on Etherscan]({bc.explorer_tx(_mint['tx_hash'])})")
        elif _held is not None and _held["result"] == APPROVAL_REJECTED:
            # Decision D10: the recorded approvals do not all verify over the current commitment c of the record (a
            # committed field was changed after an approval). The consent is not issued, so no mint is offered: neither
            # a new one nor the lookup of the stored c on chain.
            st.error(f"Threshold not met: {count_refusal_words(_held)}. The consent is not issued and no mint is submitted.")
        elif len(guardian_approvals(consent)) >= consent.threshold and not getattr(consent, "revoked", False):
            # (a revoked consent is not anchored again: its revocation deleted the link to the token)
            # Decision D12: after the end te of the window a mint that is not confirmed is not submitted again, because
            # the consent is EXPIRED from te. The end is checked at the trusted time of the page. When that time or the
            # end of the window cannot be read, the mint is not submitted again either. The lookup sends nothing.
            try:
                _resubmit = _gt is not None and not window_ended(consent, _gt["time"])
            except ValueError:
                _resubmit = False
            if _resubmit:
                st.warning(f"Threshold {len(guardian_approvals(consent))}/{consent.threshold} reached but NOT anchored on {onchain_ui.network_label()} yet (token: {consent.token_id or '-'}). "
                           + ("The consent stays PENDING_TOKEN until the receipt of its mint is confirmed. " if onchain_mode() else "")
                           + "Click below and wait ~30 s without touching anything.")
            elif _gt is None:
                st.warning(f"Threshold {len(guardian_approvals(consent))}/{consent.threshold} reached but NOT anchored on {onchain_ui.network_label()} (token: {consent.token_id or '-'}). "
                           "The time of the chain could not be read, so the mint cannot be submitted again now.")
            else:
                st.warning(f"Threshold {len(guardian_approvals(consent))}/{consent.threshold} reached but NOT anchored on {onchain_ui.network_label()} before the end of the validity window ({consent.expiry_date}): "
                           "the consent is EXPIRED and its mint is not submitted again.")
            _c1, _c2 = st.columns(2)
            if _c1.button(f"Sync from {onchain_ui.network_label()} (find existing mint)", key=f"sync_{consent.consent_id}"):
                from services import anchor_service
                try:
                    _res = anchor_service.reconcile(consent, audit_db, consent_db)
                    if _res["status"] == "reconciled":
                        st.success(f"Found on-chain: token #{_res['token_id']} block {_res['block_number']} - ledger updated ({_res['duplicates']} duplicate mint(s))")
                        if onchain_ui.has_explorer() and _res.get("tx_hash"):
                            st.markdown(f"[View transaction on Etherscan]({bc.explorer_tx(_res['tx_hash'])})")
                    elif _res["status"] == "none":
                        st.info("No matching mint found on-chain for this consent.")
                except Exception as _e:
                    st.warning(f"Sync failed: {safe_text.markdown_text(safe_text.redact(_e))}")   # without the RPC endpoint
            if _resubmit and _c2.button(f"Anchor on {onchain_ui.network_label()} now (background)", type="primary", key=f"anchor_{consent.consent_id}"):
                # a mint submitted again: the chain is asked first for the token of the commitment (decision D9)
                onchain_ui.render_anchor_again(consent, audit_db, consent_db)
            from services import anchor_service as _as
            _j = _as.job_status(consent.consent_id)
            if _j and _j.get("status") == "done":
                st.success(f"Anchored - token #{_j['result'].get('token_id')} block {_j['result'].get('block_number')}")
            elif _j and _j.get("status") == "running":
                st.info("Anchoring in progress - refresh in ~30 s.")
            elif _j and _j.get("status") == "failed":
                # a raised, reverted or missing receipt: the failure is in the ledger and the consent stays pending
                st.warning(f"The last mint of this consent was not confirmed: {safe_text.markdown_text(_j.get('error'))}.")
        did = st.selectbox("Select Your Guardian DID Identity", consent.guardian_dids)

        # Decisions D3 and SEC1: with a chain configured a guardian signs with its wallet and is named by the did:key
        # of that wallet, which binds its own key. Any other identifier would be bound only by an address the record
        # registers, which whoever writes the record can change, so its approval is refused before anything is signed;
        # so is a did:key of a key that is not secp256k1 (Ed25519), which has no address of its own.
        # The patient, the sole guardian of a re-issued consent, keeps the address bound inside the commitment.
        _no_did_key = did != consent.patient_did and identity_service.did_key_required(did)
        if _no_did_key:
            st.error("With a chain configured a guardian signs with its wallet and must be the did:key identifier of that "
                     f"wallet: {did} is not " + ("the did:key of a wallet (a secp256k1 key)" if str(did).startswith("did:key:")
                                                 else "a did:key") + ", so no key is bound to it and its approval is refused.")

        # Algorithm 5.2: the approval is an EIP-712 signature over the consent commitment c, made in the guardian's own
        # wallet (decisions D3 and D4): the signature must recover to the key of the guardian identifier. A record made
        # before the commitment existed is committed before its first approval, so that the typed data names c. A record
        # that already carries approvals over the consent identifier keeps that form, so that old records still open.
        if not consent.commitment and not consent.signatures and not getattr(consent, "revoked", False):
            try:
                commitment_service.commit_consent(consent)
                consent_db.update(consent)
            except ValueError:
                pass
        # What the approval signs (Algorithm 5.2): before the guardian signs, the terms that the commitment c commits to
        # are shown, read from the opening held in the record and checked against c (commitment_service.
        # committed_terms): the patient with the patient's wallet address, the requester, the role, the purpose, the
        # context, the scope, the window, the guardian set G and the threshold N. The typed data below is unchanged: the
        # signature is over c alone, and c binds every term shown. Each value is drawn as text. A revoked consent takes no
        # approval, and its revocation deleted the opening, so nothing is shown for it.
        if consent.commitment and not getattr(consent, "revoked", False):
            _terms = commitment_service.committed_terms(consent)
            st.markdown("**What your approval signs: the consent commitment c and the terms it binds**")
            if _terms["terms"]:
                st.table(pd.DataFrame([{"Term": _term, "Value": _md(_value)} for _term, _value in _terms["terms"]]))
            st.caption(f"Your signature is over c = {consent.commitment}, which binds all of these terms: a change to any "
                       "of them changes c, and an approval over this c does not verify for a consent with other terms.")
            if not _terms["bound"]:
                st.error(f"These are not the terms that c commits to: {_md(_terms['problem'])}. Do not sign this consent.")
        _approval_sig = None
        if consent.commitment and not _no_did_key:
            _approval_sig = wallet_signing.signing_step(
                identity_service.approval_typed_data(did, consent.consent_id, consent.commitment), did,
                f"wallet_sig:approval:{consent.consent_id}:{did}",
                demo_label="Sign the approval with the demonstration key (demonstration only: no chain is configured)",
                field_label="Signature of the approval (0x...)", wallet_label="Sign the approval with wallet",
                address=identity_service.party_address(consent, did))

        if st.button("Sign Consent via VC"):
            # one key is one approval: the identifiers that have signed are compared in one form (canonical_did)
            if did_resolver.canonical_did(did) in {did_resolver.canonical_did(_s) for _s in consent.signatures}:
                st.warning("This guardian has already signed this consent (one signature per guardian).")
                st.stop()
            if _no_did_key:
                st.stop()                  # refused above, with its reason: nothing is signed, verified or recorded
            # With a chain configured there is no fall-back to the server clock: nothing is signed or recorded.
            if _gt is None:
                st.error(f"The time of the chain could not be read ({safe_text.markdown_text(_gt_error)}). "
                         "In on-chain mode the server clock is not used, so the approval cannot be accepted now.")
                st.stop()
            # An approval is not added to a revoked consent: nothing is signed, committed or recorded.
            if getattr(consent, "revoked", False) or lifecycle_state(consent, _gt["time"]) == "REVOKED":
                st.warning("This consent is revoked: an approval cannot be added.")
                st.stop()
            # Decision D12 (Chapter 6, point 9): an approval made after the end te of the window is refused, and the
            # refusal is recorded with its reason. The approval is not added to the record, so it issues nothing: no
            # token, no copy and no mint. A consent that was not issued inside its window is EXPIRED from te.
            if window_ended(consent, _gt["time"]):
                audit_db.log(actor_did=did, actor_role="Guardian", action="SIGN_CONSENT",
                             patient_did=consent.patient_did, consent_id=consent.consent_id,
                             scope=consent.scope, purpose=consent.purpose, result="REJECTED",
                             metadata={"reason": APPROVAL_AFTER_WINDOW, "state": lifecycle_state(consent, _gt["time"]),
                                       "window_end": consent.expiry_date, "decision_time": _gt["time"].isoformat(),
                                       "time_source": _gt["source"]})
                st.error(f"The validity window of this consent ended at {consent.expiry_date}: an approval after the end "
                         "of the window is refused and nothing is issued. The refusal is recorded in the audit ledger.")
                st.stop()
            # Algorithm 5.1: the guardian's identifier is resolved, the credential is verified with its status, the
            # role is matched and the credential must name the patient of this consent as a ward (line 18, against
            # I of C) before the approval is accepted. The evidence of a valid verification (line 21) is recorded
            # only once the wallet signature below has verified: the signature is the proof that the guardian
            # controls the identifier, so a click without it, or with the signature of another wallet, leaves no
            # IDENTITY_VERIFICATION row.
            def _identity_rejected(_id):
                audit_db.log(actor_did=did, actor_role="Guardian", action="SIGN_CONSENT",
                             patient_did=consent.patient_did, consent_id=consent.consent_id,
                             scope=consent.scope, purpose=consent.purpose, result="REJECTED",
                             metadata={"reason": _id.reason, "credential_checks": dict(_id.checks),
                                       "time_source": _gt["source"]})
                st.error(f"Guardian credential is not valid ({identity_service.refusal_words(_id)}) - approval rejected.")
                st.stop()

            _id = identity_service.verify_identity(did, role="guardian", now=_gt["time"], patient=consent.patient_did)
            if not _id.valid:
                _identity_rejected(_id)
            # Algorithm 5.2: the signature made in the guardian's wallet is verified against the key bound to the
            # guardian identifier (the key of a did:key). The server signs nothing, except the approval over the
            # consent identifier of a record made before the commitment existed, in demo mode only (below).
            try:
                if consent.commitment:
                    if not _approval_sig:
                        st.error(f"The approval is not signed: sign the typed data above with the wallet of {did} first.")
                        st.stop()
                    _sig = _approval_sig
                    _addr = identity_service.recover_signer_v2(did, consent.consent_id, consent.commitment, _sig)
                    _signed = identity_service.verify_signature_v2(did, consent.consent_id, consent.commitment, _sig,
                                                                   address=identity_service.party_address(consent, did))
                    _approval = {"scheme": "EIP-712", "version": 2, "signer": _addr, "signature": _sig}
                else:
                    # a record approved over its consent identifier before the commitment existed: that approval has
                    # the derived demonstration key only, which the server signs here and verify_signature refuses
                    # when a chain is configured, so this form is accepted in demo mode only
                    _sig, _addr = sign_consent(did, consent.consent_id)
                    _signed = verify_signature(did, consent.consent_id, _sig)
                    _approval = {"scheme": "EIP-712", "signer": _addr, "signature": _sig}
            except ValueError:
                _signed = False
            if not _signed:
                st.error("EIP-712 signature verification failed - approval rejected.")
                st.stop()
            # From here until the mint is submitted nothing is drawn: a second click ends this run at its next use of the
            # page, and it would leave an approval without its record, or a consent at its threshold without its mint.
            _said = st.container()
            # Line 21 of Algorithm 5.1, now that the approval is signed by the key bound to the guardian: the evidence
            # of the verification is recorded, and an approval whose evidence cannot be recorded is refused.
            _id = identity_service.record_verification(_id, functools.partial(
                identity_service.record_identity_evidence, consent_id=consent.consent_id,
                patient_did=consent.patient_did, actor_role="Guardian"))
            if not _id.valid:
                _identity_rejected(_id)
            if not hasattr(consent, "signature_data") or consent.signature_data is None:
                consent.signature_data = {}
            consent.signature_data[did] = _approval
            consent.signatures.append(did)
            consent_db.update(consent)

            # 记录审计并回填链上凭证
            _meta = {
                "threshold": consent.threshold,
                "signature_count": len(guardian_approvals(consent)),
                "scheme": "EIP-712",
                "guardian_address": _addr,
                "signature": _sig,
                "credential_id": _id.evidence["credential_id"],
                "credential_issuer": _id.evidence["issuer"],
                "time_source": _gt["source"]
            }
            if _approval.get("version"):
                _meta["version"] = _approval["version"]
            log_entry = audit_db.log(
                actor_did=did,
                actor_role="Guardian",
                action="SIGN_CONSENT",
                patient_did=consent.patient_did,
                consent_id=consent.consent_id,
                scope=consent.scope,
                purpose=consent.purpose,
                result="SUCCESS",
                metadata=_meta
            )

            # 如果多签满足阈值，铸造SBT令牌
            # The threshold N decides issuance (Algorithm 5.2): the N-th distinct valid approval from a member of G
            # submits the mint. The local identifier and its MINT_SBT row are the record that the mint was
            # submitted. In on-chain mode the consent stays PENDING_TOKEN until the receipt of the mint is confirmed
            # (decision D9, state_service.token_confirmed). In demo mode no receipt can come, and the local identifier
            # issues the consent as before. A later approval is recorded and mints nothing, and a revoked consent is
            # not issued.
            # Decision D10: before THRESHOLD-MET every recorded approval is verified again over the current commitment
            # c of the record (access_service.threshold_check). A committed field changed after an approval changes c:
            # that approval is not counted, the result is REJECTED, nothing is issued and no mint is submitted, and the
            # refusal is recorded with its reason as a THRESHOLD_CHECK row.
            _count = (threshold_check(consent) if not consent.token_id and lifecycle_state(consent) != "REVOKED" else None)
            if _count is not None and _count["result"] == APPROVAL_REJECTED:
                audit_db.log(actor_did="System", actor_role="ConsentEngine", action="THRESHOLD_CHECK",
                             patient_did=consent.patient_did, consent_id=consent.consent_id, scope=consent.scope,
                             purpose=consent.purpose, result=APPROVAL_REJECTED,
                             metadata=dict(_count, algorithm="5.2", approval_by=did, time_source=_gt["source"]))
            elif _count is not None and _count["result"] == APPROVAL_THRESHOLD_MET:
                consent.token_id = f"SBT-LOCAL-{consent.consent_id[:8]}"
                consent_db.update(consent)
                mint_log = audit_db.log(
                    actor_did="Blockchain",
                    actor_role="SmartContract",
                    action="MINT_SBT",
                    patient_did=consent.patient_did,
                    consent_id=consent.consent_id,
                    scope=consent.scope,
                    purpose=consent.purpose,
                    metadata={"token_id": consent.token_id}
                )
                # Algorithm 6.5 releases from the consent-bound encrypted copy. The consented modules are sealed
                # now, each under its own key (one key per consent and module). A consent that has no copy yet
                # is sealed at its first use.
                try:
                    data_vault.default_vault().seal_from_source(consent, repo.query_patient)
                except Exception:
                    pass
                onchain_ui.render_onchain_anchor_async(consent, audit_db, consent_db)

            _draw_state()                                  # the state that the approval and the token leave
            with _said:
                _over = " over the consent commitment" if _approval.get("version") else ""
                st.success(f"Guardian identity and credential verified; EIP-712 signature{_over} verified (signer {_addr[:10]}...). Multi-sig: {len(guardian_approvals(consent))}/{consent.threshold}")
                if _count is not None and _count["result"] == APPROVAL_REJECTED:
                    st.error(f"Threshold not met: {count_refusal_words(_count)}. The consent is not issued and no mint "
                             "is submitted. The refusal is recorded in the audit ledger.")
                elif _count is not None and _count["result"] == APPROVAL_THRESHOLD_MET and onchain_mode():
                    # nothing is minted yet: the token exists once the receipt of the mint is confirmed
                    st.markdown(f"""
                    <div class="blockchain-badge" style="border-left-color: #00f5d4;">
                        <b>[THRESHOLD REACHED - MINT SUBMITTED]</b><br>
                        • <b>Local identifier:</b> {consent.token_id} (the record that the mint was submitted)<br>
                        • <b>Status:</b> {len(guardian_approvals(consent))}/{consent.threshold} guardian approval reached - the consent stays PENDING_TOKEN until the receipt of the mint on {onchain_ui.network_label()} is confirmed, and until then a request is refused.
                    </div>
                    """, unsafe_allow_html=True)
                elif _count is not None and _count["result"] == APPROVAL_THRESHOLD_MET:
                    st.balloons()
                    st.markdown(f"""
                    <div class="blockchain-badge" style="border-left-color: #00f5d4;">
                        <b>[SBT MINTED - LOCAL LEDGER]</b><br>
                        • <b>Soulbound Token ID:</b> {consent.token_id}<br>
                        • <b>Status:</b> {len(guardian_approvals(consent))}/{consent.threshold} guardian approval reached - on-chain anchoring result shown below.
                    </div>
                    """, unsafe_allow_html=True)
                elif len(guardian_approvals(consent)) > consent.threshold:
                    st.caption("The threshold was reached before this approval: it is recorded, and no new token is minted.")

        # ---- Revocation by a guardian (Algorithm 6.4) ----
        # The control is offered for every consent that is found, also a revoked or a re-issued one, so that a
        # refused request is answered and recorded. The guardian is the one chosen in the selector above.
        st.markdown("---")
        st.caption("Revocation: before the patient's majority any one guardian may revoke alone. "
                   "After it only the patient may revoke.")
        if _gt is None:
            st.caption("The time of the chain could not be read, so a revocation cannot be requested now.")
        else:
            with st.expander("Sign the revocation request before revoking"):
                _rv_sig = _revocation_step(consent, did)
        if _gt is not None and st.button("Revoke Consent (as guardian)", key=f"grv_{consent.consent_id}"):
            _r = _revoke(consent, did, _gt, _rv_sig)
            if _r["result"] == "DENIED":
                st.session_state["guardian_notes"] = [("error", f"Revocation refused: {revocation_service.refusal_words(_r['reason'])}. "
                                                                "The refused request is recorded in the audit ledger.")]
            elif _r["result"] == "ALREADY_REVOKED":
                # a step of the earlier revocation that this request carried out on chain, or tried to, is shown
                st.session_state["guardian_notes"] = [("info", "This consent is already revoked.")] + (
                    _revocation_notes(_r) if _r["onchain"]["status"] in ("SUCCESS", "FAILED") else [])
            elif _r["revoker_role"] == "Patient":
                # the patient is the sole guardian of a re-issued consent, so the selector offers the patient
                st.session_state["guardian_notes"] = [("success", f"Consent revoked by the patient {did}.")] + _revocation_notes(_r)
            else:
                st.session_state["guardian_notes"] = [("success", f"Consent revoked by guardian {did}. One guardian may revoke "
                                                                  "alone before the patient's majority.")] + _revocation_notes(_r)
            st.rerun()
        _show_notes("guardian_notes")

# ==========================
# ROLE: Clinician (SRQ3, SRQ4, SRQ5)
# ==========================
def _answer_words(_out):
    """The answer to one submitted request in a few words: the outcome, the first deny code, and the transaction in
    which the verifier contract accepted the proof."""
    _tx = (_out.get("verification") or {}).get("tx_hash")
    if _out["outcome"] == request_service.GRANTED:
        return "Access Granted" + (f" (tx {_tx})" if _tx else "")
    return "Access Denied" + (f" (deny code {_out['deny_code']})" if _out["deny_code"] else "")


def _show_request_outcome(_out, _empty_scope=False):
    """The answer to one submitted request (Algorithm 6.5): the released modules, or one line that names the
    failed checks and the deny code, the first code of the table of Section 6.3.1 that applies (decision D11); the
    whole list is in the DATA_ACCESS record."""
    if _out["outcome"] == request_service.GRANTED:
        st.success("Cryptographic Verification Successful — Access Granted.")
        _ref = _out.get("proof_reference") or {}
        _v = _out.get("verification")
        if _v:
            # The proof of the decision rule was accepted by the verifier contract before anything was decrypted.
            st.markdown(f"""
            <div class="blockchain-badge" style="border-left-color: #00f5d4;">
                <b>[DECISION PROOF VERIFIED ON CHAIN]</b><br>
                • <b>Tx hash:</b> {_v['tx_hash']}<br>
                • <b>Block:</b> {_v['block_number']} • <b>Gas used:</b> {_v['gas_used']}<br>
                • <b>Request tag:</b> {_ref.get('tag')}
            </div>
            """, unsafe_allow_html=True)
            _own = _v.get("own_transaction")
            if _own:
                # the server's transaction reverted on the request tag: the same proof, with the same seven public inputs,
                # was sent first by another account, and its verification is the one above (request_service.VERIFIED_ELSEWHERE)
                st.caption(f"This verification is the transaction of another account ({_md(_v.get('submitted_by'))}), which "
                           f"sent the same proof first. The server's own transaction {_md(_own.get('tx_hash'))} reverted on "
                           "the request tag.")
            if onchain_ui.has_explorer():
                st.markdown(f"[View verification transaction on Etherscan]({_v['explorer_tx']})")
        else:
            st.caption(f"Proof mode: {_ref.get('mode')} (demo mode: checked locally, not on chain)")
        _when = _out["time"]
        _src = (f"block timestamp, block {_when['block_number']}" if _when["source"] == time_source.SOURCE_BLOCK
                else "server clock, demo mode")
        st.caption(f"Decision time {_when['time']:%Y-%m-%d %H:%M:%S} ({_src}). "
                   f"Released from the consent-bound encrypted copy: {', '.join(_out['modules'])}.")

        # ---------------------------------
        # Display EMR
        # ---------------------------------
        st.subheader("Authorised Medical Records")
        for module, records in _out["data"].items():
            with st.expander(module.upper(), expanded=True):
                if records.empty:
                    st.warning("No records found for this patient in this module.")
                else:
                    st.dataframe(records, use_container_width=True)
                    # a text cell that a spreadsheet would read as a formula is written as text (safe_text.csv_cell)
                    st.download_button(
                        "Download CSV",
                        safe_text.csv_frame(records).to_csv(index=False).encode("utf-8"),
                        file_name=f"{module.lower()}_records.csv",
                        mime="text/csv",
                        key=f"download_{module.lower()}",
                    )
        return

    _line = "Access Denied. Failed checks: " + ", ".join(_out["failed_checks"]) + "."
    if _out["deny_code"]:
        _line += f" Deny code: {_out['deny_code']}."
    if (_out.get("decision") or {}).get("VI") and _out.get("state") not in (None, "ACTIVE"):
        _line += f" Consent state: {_out['state']}."
    st.error(_line + " The denied request is recorded in the audit ledger.")
    if _empty_scope:
        st.warning("Please select at least one data module.")
    _signed = _out.get("request_signature") or {}
    if _signed and not _signed.get("verified"):
        # line 1 of Algorithm 6.1: the request is not signed with the key of the requester identifier, so VI fails
        st.caption(f"Signature of the request: {_signed.get('reason')}.")
    if request_service.CHECK_PROOF in _out["failed_checks"]:
        _refused = (_out.get("verification") or {}).get("reason_text")
        if _out.get("proof_error"):
            _again = (" Repeat the request when the anchoring is confirmed."
                      if _out["proof_error"] == request_service.TOKEN_NOT_CONFIRMED else "")
            st.caption(f"No proof could be made: {_out['proof_error']}.{_again}")
        elif _refused:
            # a revoke on the consent contract, or more than eight mints, since the roots were read voids the proof
            st.caption(f"The verifier contract did not accept the proof: {_refused}. Repeat the request: prepare it, "
                       "sign it and submit it again.")


if role == "Clinician":
    st.header("Secure Patient Data Access")

    cid = st.text_input(
        "Enter Authorised Consent ID",
        placeholder="e.g. CONSENT-001"
    )

    if cid:
        consent = consent_db.get(cid)

        if consent is None:
            st.error("Consent record not found.")

        else:
            # ---------------------------------
            # Consent Information
            # ---------------------------------
            st.subheader("Consent Information")

            c1, c2, c3 = st.columns(3)

            with c1:
                st.metric(
                    "Patient",
                    consent.patient_did
                )

            with c2:
                st.metric(
                    "Consent ID",
                    consent.consent_id
                )

            with c3:
                st.metric(
                    "Purpose",
                    consent.purpose
                )

            # ---------------------------------
            # Requester identity and credential (VI)
            # ---------------------------------
            requester = st.text_input("Your Clinician DID (requester)", key="requester_did").strip()
            if not requester:
                st.info("Enter your clinician DID. Your DID and credential are checked as part of VI.")
                st.stop()

            # The time t of the decision: the block timestamp when a chain is configured, the server clock in demo
            # mode. With a chain configured there is no fall-back to the server clock: a request is refused.
            _t, _t_error = request_service.decision_time()
            if _t is None:
                st.error(f"The time of the chain could not be read ({safe_text.markdown_text(_t_error)}). "
                         "In on-chain mode the server clock is not used, so the request is refused.")
                if st.button("Request Data Access", type="primary", key="request_no_time"):
                    _show_request_outcome(request_service.submit_request(consent, requester, [], "", None))
                st.stop()
            _now = _t["time"]

            # Algorithm 5.1 for the requester: the identifier resolved, the credential verified with its status,
            # the role matched. The evidence is recorded when the request is submitted.
            _rid = identity_service.verify_identity(requester, role="doctor", now=_now)
            if _rid.valid:
                st.caption(f"Clinician credential verified: {_rid.evidence['credential_id']} (issuer {_rid.evidence['issuer']}).")
            else:
                st.warning(f"No valid clinician credential for this DID ({identity_service.refusal_words(_rid)}).")
            if requester != consent.requester_did:
                st.warning("This DID is not the clinician authorised by this consent.")

            # The notices of withdrawal sent to this clinician (Algorithm 6.4, the notification step), read from E.
            _notices = notification_service.inbox(requester) if _rid.valid else []
            if _notices:
                with st.expander(f"Withdrawal notices for this clinician ({len(_notices)})"):
                    for _n in _notices:
                        # the fields of the notice come from E: drawn as text, outside any code span
                        st.write(f"Consent {_md(_n.get('consent_id'))} - withdrawn at "
                                 f"{_md(str(_n.get('withdrawn_at'))[:19].replace('T', ' '))} - "
                                 f"modules received: {_md(', '.join(str(m) for m in (_n.get('modules') or [])))} - "
                                 f"releases: {_md(_n.get('releases'))}")
                        st.caption(_md(_n.get("message")))

            if _t["source"] == time_source.SOURCE_BLOCK:
                st.caption(f"Decision time: {_now:%Y-%m-%d %H:%M:%S} - source: block timestamp (block {_t['block_number']})")
            else:
                st.caption(f"Decision time: {_now:%Y-%m-%d %H:%M:%S} - source: server clock (demo mode)")

            # ---------------------------------
            # Conditional triggers (Algorithm 6.3)
            # ---------------------------------
            # The answer to an attestation is kept for the run that follows it, which draws the page again.
            _note = st.session_state.pop("attestation_note", None)
            if _note:
                (st.success if _note[0] else st.error)(_note[1])
            _waiting = trigger_service.waiting_triggers(consent)
            if _waiting and _rid.valid:
                with st.expander(f"Conditional triggers waiting for an attestation ({len(_waiting)})", expanded=True):
                    for _tr in _waiting:
                        _tev = _tr.get("event") if isinstance(_tr, dict) else str(_tr)
                        _trole = _tr.get("attester_role", "doctor") if isinstance(_tr, dict) else "doctor"
                        # the event is free text typed on the Patient screen: drawn as text
                        st.write(f"Event: **{_md(_tev)}** (attester role: {'clinician' if _trole == 'doctor' else _md(_trole)})")
                        # The attestation is prepared at the trusted time and kept for this session, and the attester
                        # signs its typed data in the wallet of the identifier (decisions D3 and D4). The signature
                        # must recover to the key of the attester: the server signs nothing.
                        _tid = _tr.get("id") if isinstance(_tr, dict) else _tev
                        _akey = f"attestation_{consent.consent_id}_{_tid}"
                        _att = st.session_state.get(_akey)
                        if not (isinstance(_att, dict) and _att.get("attester_did") == requester and _att.get("event") == _tev):
                            _att = trigger_service.prepare_attestation(requester, consent, _tev, signed_at=_now)
                            st.session_state[_akey] = _att
                        _asig = wallet_signing.signing_step(
                            trigger_service.attestation_typed_data(_att, consent.patient_did), requester,
                            f"wallet_sig:attestation:{_att['id']}",
                            demo_label="Sign the attestation with the demonstration key (demonstration only: no chain is configured)",
                            field_label="Signature of the attestation (0x...)", wallet_label="Sign the attestation with wallet")
                        if st.button(f"Attest this event as {requester}", key=f"att_{_tid}"):
                            # the signed attestation is presented at the trusted time; a new one is prepared after it
                            st.session_state.pop(_akey, None)
                            _pr = trigger_service.present_attestation(consent, dict(_att, signature=_asig or ""),
                                                                      trigger_id=_tr.get("id"), now=_now,
                                                                      verify_did=identity_service.verify_identity)
                            if _pr["VALID"]:
                                st.session_state["attestation_note"] = (True, "Attestation verified and recorded. The trigger is satisfied.")
                            else:
                                st.session_state["attestation_note"] = (False, f"Attestation refused: {trigger_service.refusal_words(_pr['reason'])}.")
                            st.rerun()
            # Algorithm 6.3: triggers and capacity transitions are evaluated before the decision.
            capacity_service.evaluate_conditions(consent, _now)
            state = evaluate_state(consent, _now)

            # ---------------------------------
            # The request as the clinician declares it
            # ---------------------------------
            # The purpose and the scope of the request, and its context. VP compares the three with the consent. The
            # context is not typed: it is the context claim of the clinician's credential (decision D8). The purpose
            # Treatment needs the credential's treating-clinician claim for the patient of the consent. The selector
            # offers every record module, so a request outside the consented scope can be made: it is refused and
            # recorded.
            st.subheader("Request Patient Data")
            _req_jur = request_service.requester_context(_rid)
            if not _rid.valid:
                st.caption("Request context: none (no valid clinician credential for this DID)")
            else:
                st.caption(f"Request context: {_req_jur} (from your clinician credential)" if _req_jur
                           else "Request context: none (your clinician credential carries no context)")
            _purposes = sorted(ALLOWED_PURPOSES)
            _req_purpose = st.selectbox("Purpose of this request", _purposes,
                                        index=_purposes.index("Treatment") if "Treatment" in _purposes else 0, key="req_purpose")
            scope = st.multiselect(
                "Select Request Scope",
                options=["Observation", "Medication", "Condition", "Procedure"],
                help="Select the EMR modules you request. A request outside the consented scope is refused and recorded."
            )
            if scope:
                st.info(
                    f"Requested Modules: {', '.join(scope)}"
                )

            # ---------------------------------
            # Decision matrix (Algorithm 6.1)
            # ---------------------------------
            # The matrix of the request as declared so far. VA counts the approvals alone, and the token and
            # revocation conditions are reported by VL. The scope is compared once a module is chosen. The request is
            # not signed yet, so the signature of line 1 is left out of this matrix (signed=None).
            _full = request_service.decide(consent, requester, scope or None, _req_purpose, None, _now, identity=_rid,
                                           signed=None)
            _m = {k: _full[k] for k in MATRIX_KEYS}
            st.markdown("**Decision matrix - ALLOW = VI AND VA AND VP AND VT AND VL**")
            # The table and its caption stand in one place of the page. Before a click they show the request as
            # declared so far. After a click they are drawn again from the decision of the submitted request.
            _matrix_place = st.empty()

            def _draw_matrix(_decision, _failed_checks, _deny_code):
                with _matrix_place.container():
                    st.table(pd.DataFrame([{k: ("PASS" if _decision[k] else "FAIL") for k in MATRIX_KEYS}]))
                    if _failed_checks:
                        st.caption("Failed checks: " + ", ".join(_failed_checks)
                                   + (f" | Deny code: {_deny_code}" if _deny_code else ""))
            # The deny code shown is the first of the table of Section 6.3.1 (decision D11); the failed checks are named
            # beside it, and every code of the list is recorded with the request.
            _failed = request_service.failed_checks(_full)
            _code = request_service.shown_code(_full)
            _draw_matrix(_full, _failed, _code)

            # ---------------------------------
            # The signature of the request (Algorithm 6.1, line 1)
            # ---------------------------------
            # The request is prepared for its one signature (decision D5): the time t and the two roots are read and a
            # fresh nonce is drawn, and the requester signs the typed data of the request with the key of the
            # identifier. The prepared request is kept in this session until it is submitted, and the same statement
            # is proved on ALLOW. A request declared again is prepared again.
            st.markdown("**Sign the request**")
            _prepared = st.session_state.get("prepared_request")
            if not request_service.is_prepared_for(_prepared, consent, requester, scope, _req_purpose):
                _prepared = None
            if st.button("Prepare the request for signing", key="prepare_request"):
                try:
                    _prepared = request_service.prepare_request(consent, requester, scope, _req_purpose, time=_t, identity=_rid)
                except Exception as error:
                    _prepared = None
                    st.error(f"The request could not be prepared: {safe_text.markdown_text(safe_text.redact(error)[:200])}")
                st.session_state["prepared_request"] = _prepared
            _signature = None
            if _prepared is None:
                st.caption("Prepare the request, sign its typed data with the key of your clinician DID, then submit it. "
                           "A request without a valid signature is refused (VI).")
            else:
                st.caption("Typed data of the request (EIP-712, eth_signTypedData_v4): the requester, the consent, the "
                           "scope, the nonce of the request tag and the seven public inputs of the decision proof.")
                # the requester's wallet signs (decisions D3 and D4). Without a chain the demonstration key is offered as
                # well, except to a did:key clinician, which has no demonstration key
                _signature = wallet_signing.signing_step(
                    _prepared["typed_data"], requester, f"request_signature_{_prepared['request_id']}",
                    demo_label="Sign with the demonstration key (demonstration only: no chain is configured)",
                    field_label="Signature of the request (0x...)", wallet_label="Sign the request with wallet")

            # A signed request is submitted once. A second click on the button during the submission ends the run that
            # submits, at its next use of the page or of the session, so the answer is put in _sent before that and the
            # run of the second click draws it. After that only the words of the answer are kept.
            _undrawn = _sent.pop("answer", None)

            def _request():
                # One click: the request path runs once, from the signature of the request (line 1) and the lifecycle
                # check (STATE_CHECK) to the release by Algorithm 6.5 (DATA_ACCESS). On ALLOW the signed statement is
                # proved and verified before anything is decrypted. The prepared request is taken out of the session
                # before it is submitted.
                _out = _undrawn
                if _prepared is not None or not request_service.is_prepared_for(_sent.get("request"), consent, requester,
                                                                                scope, _req_purpose):
                    with st.spinner("Submitting the request - one click is enough, wait for the answer..."):
                        st.session_state.pop("prepared_request", None)
                        # These words stay when the submission stops with an error, and the next click shows them.
                        _sent.update(words="no answer was recorded", request=_prepared and {
                            _k: _prepared[_k] for _k in ("consent_id", "requester_did", "scope", "purpose")})
                        _out = request_service.submit_request(consent, requester, scope, _req_purpose, source=repo.query_patient,
                                                              time=_t, prepared=_prepared, signature=_signature)
                        _sent.update(answer=_out, words=f"answered: {_answer_words(_out)}")
                elif _out is None:
                    st.info(f"This request was submitted once and {_sent['words']}. This click submitted nothing. "
                            "To make another request, prepare it and sign it again.")
                    return
                if _out.get("decision"):
                    _draw_matrix(_out["decision"], _out["failed_checks"], _out["deny_code"])
                _show_request_outcome(_out, _empty_scope=not scope)
                _sent.pop("answer", None)

            # A requester who fails VI is refused before any consent detail or data is shown (Algorithm 4).
            if not _m["VI"]:
                st.error("Identity and authority check (VI) failed: this requester cannot access this consent.")
                if st.button("Request Data Access", type="primary", key="request_vi_fail"):
                    _request()
                st.stop()

            if state.upper() in ["ACTIVE", "SUCCESS"]:

                st.success(
                    f"🟢 Consent State: {state}"
                )

                # ---------------------------------
                # Authorized Scope
                # ---------------------------------
                st.subheader("Authorised Data Scope")

                st.write(
                    "The following EMR modules are authorised "
                    "under the patient's consent:"
                )

                st.write(consent.scope)

                # ---------------------------------
                # Access with the proof of the decision
                # ---------------------------------
                if bc.v4_enabled():
                    _label = "Request Data Access (decision proof, verified on chain)"
                else:
                    _label = ("Request Data Access (Groth16 ZK proof)" if zk_available()
                              else "Request Data Access (integrity proof - ZK placeholder)")
                if st.button(_label, type="primary", key="request_active"):
                    _request()

            else:

                st.error(
                    f"Consent is not active. Current state: {state}"
                    + (f" (deny code: {_code})" if _code else "")
                )

                st.warning(
                    "The Clinician cannot access patient data "
                    "because the consent is not currently valid."
                )

                # A request on a consent that is not ACTIVE is denied and recorded,
                # like every other denied request (lifecycle-based denial).
                if st.button("Request Data Access", type="primary", key="request_inactive"):
                    _request()




# ==========================
# ROLE: Auditor (SRQ6)
# ==========================
if role == "Auditor":

    st.header("Blockchain Audit & Consent Lifecycle")

    raw_audit_data = audit_db.get()

    if not raw_audit_data:
        st.info("No audit records found.")
        st.stop()

    audit_df = pd.DataFrame(raw_audit_data)
    # dict/list cells (metadata, scope) have mixed shapes -> render as JSON text so Arrow can serialise them
    import json as _json
    for _col in ("metadata", "scope"):
        if _col in audit_df.columns:
            audit_df[_col] = audit_df[_col].apply(lambda v: None if v is None else _json.dumps(v, default=str))
    # The role of the clinician is stored under the key "Doctor", which the earlier records carry. It is shown as Clinician.
    if "actor_role" in audit_df.columns:
        audit_df["actor_role"] = audit_df["actor_role"].replace("Doctor", "Clinician")
    _first_cols = [c for c in ["timestamp", "action", "actor_role", "onchain", "tx_hash", "block_number", "consent_id", "result"] if c in audit_df.columns]
    if _first_cols:
        audit_df = audit_df[_first_cols + [c for c in audit_df.columns if c not in _first_cols]]

    # ---------------------------------
    # Dashboard Metrics
    # ---------------------------------
    m1, m2, m3, m4 = st.columns(4)

    m1.metric(
        "Total Events",
        len(audit_df)
    )

    m2.metric(
        "Consent Events",
        audit_df["action"].eq("CREATE_CONSENT").sum()
        if "action" in audit_df.columns else 0
    )

    m3.metric(
        "Access Requests",
        audit_df["action"].eq("DATA_ACCESS").sum()
        if "action" in audit_df.columns else 0
    )

    m4.metric(
        "On-chain Anchors",
        int(audit_df["onchain"].fillna(False).sum()) if "onchain" in audit_df.columns else 0
    )

    # ---------------------------------
    # Select Consent
    # ---------------------------------
    if "consent_id" in audit_df.columns:

        consent_ids = (
            audit_df["consent_id"]
            .dropna()
            .astype(str)
            .unique()
            .tolist()
        )

        selected_cid = st.selectbox(
            "Select Consent to Audit",
            consent_ids
        )

        consent_events = audit_df[
            audit_df["consent_id"].astype(str)
            == selected_cid
        ].copy()

        # ---------------------------------
        # Consent Lifecycle
        # ---------------------------------
        st.subheader("🔗 Consent Lifecycle")

        for _, event in consent_events.iterrows():

            actor = event.get(
                "actor_did",
                "Unknown"
            )

            role_name = event.get(
                "actor_role",
                "Unknown"
            )

            action = event.get(
                "action",
                "Unknown"
            )

            result = event.get(
                "result",
                "Unknown"
            )

            timestamp = event.get(
                "timestamp",
                "Unknown"
            )

            # Every field of the row comes from E, and the actor of a refused request is the requester as it was typed:
            # each is drawn as text, outside any code span, so that no image, link or second result is made of it. A
            # line break inside a value is drawn as a space.
            st.markdown(
                f"**{_md(timestamp)}**\n\n"
                f"Actor: {_md(actor)}  \n"
                f"Role: {_md(role_name)}  \n"
                f"Action: {_md(action)}  \n"
                f"Result: {_md(result)}"
            )

            st.divider()

        # ---------------------------------
        # Detailed Event Records
        # ---------------------------------
        st.subheader("Detailed Audit Records")

        st.dataframe(
            consent_events,
            use_container_width=True
        )

    # ---------------------------------
    # Complete Ledger
    # ---------------------------------
    st.subheader("Audit Ledger - local events (tx_hash = None) + on-chain anchors (onchain = True)")

    st.dataframe(
        audit_df,
        use_container_width=True
    )