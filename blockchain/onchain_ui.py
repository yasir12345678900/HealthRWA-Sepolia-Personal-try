'''Streamlit widgets for HALAH on-chain mode (Sepolia) - v3
2026-12-17: the text of an error of the chain is shown and recorded without the RPC endpoint (services/safe_text), and
a consent contract that is configured and cannot be used is named as such, never shown as demo mode (fail closed).
2026-12-22 (decisions D22 and D27): the ONCHAIN_MINT row of a confirmed mint keeps the times of its transaction as the
client of the chain took them (services/time_source.transaction_times).'''
import streamlit as st
from services import blockchain_service as bc
from services.safe_text import markdown_text, redact
from services.time_source import transaction_times


@st.cache_data(ttl=30, show_spinner=False)
def _cached_status():
    return bc.chain_status()


def network_label():
    """'Sepolia' on chainId 11155111, otherwise 'chain <id>' - so UI text never claims Sepolia on another network."""
    s = _cached_status()
    if s.get("mode") == "demo" or "error" in s:
        return "Sepolia"
    return "Sepolia" if s.get("is_sepolia") else f"chain {s.get('chain_id')}"


def has_explorer():
    s = _cached_status()
    return s.get("mode") == "onchain" and bool(s.get("is_sepolia"))


def render_chain_badge():
    s = _cached_status()
    if s.get("mode") == "demo":
        st.sidebar.caption("Chain: Demo mode (local ledger)")
        st.sidebar.caption("Time source: server clock (demo mode, no chain is configured)")
        return
    if s.get("unusable"):
        # fail closed: a chain is configured and cannot be used. No decision falls back to the server clock
        st.sidebar.error(f"On-chain mode cannot be used: {markdown_text(s['error'])}. Every decision is refused until "
                         "the settings are complete.")
        return
    if "error" in s:
        st.sidebar.warning(f"Sepolia: not reachable - {markdown_text(redact(s['error'])[:90])}")
        return
    net = "Sepolia" if s.get("is_sepolia") else f"chain {s.get('chain_id')}"
    st.sidebar.success(f"{net} - block {s['block']:,}\n\nSigner balance: {s['balance_eth']:.4f} ETH")
    v4 = s.get("version") == 4          # the thesis design: ConsentSBTv4 and the decision verifier
    if v4:
        st.sidebar.caption(f"Consent contract: ConsentSBTv4 {s['contract']}")
        if s.get("verifier"):
            st.sidebar.caption(f"Decision verifier: {s['verifier']}")
        else:
            st.sidebar.caption("Decision verifier: not configured. A request is refused, naming the proof.")
    # with a chain configured the time of every decision is the timestamp of the latest block
    st.sidebar.caption("Time source: block timestamp")
    if not s.get("contract_has_code"):
        st.sidebar.error(f"Contract address has no code - check {'CONTRACT_V4_ADDRESS' if v4 else 'CONTRACT_ADDRESS'}")
    elif s.get("signer_is_owner") is False:
        st.sidebar.error("Signer is not the contract owner - mint will revert")
    if s.get("is_sepolia"):
        st.sidebar.markdown(f"[View contract on Etherscan]({s['explorer_contract']})")
    else:
        st.sidebar.caption(f"Contract {s['contract']} (no public explorer for this network)")


def render_onchain_mint(consent, audit_db):
    '''Called right after the local SBT mint. Anchors on Sepolia when configured.'''
    if bc.configuration_problem():
        return _no_mint_here(consent, audit_db) and None      # fail closed: refused with its reason, and recorded
    if not bc.onchain_enabled():
        st.caption("Demo mode - on-chain anchoring skipped. Set RPC_URL / CONTRACT_ADDRESS / PRIVATE_KEY in .env to mint on Sepolia.")
        return None
    with st.spinner("Anchoring consent SBT on Sepolia - waiting for block confirmation..."):
        try:
            r = bc.mint_consent(consent)
        except Exception as e:
            audit_db.log(actor_did="Blockchain", actor_role="SmartContract", action="ONCHAIN_MINT",
                         patient_did=consent.patient_did, consent_id=consent.consent_id,
                         scope=consent.scope, purpose=consent.purpose, result="FAILED",
                         metadata={"error": redact(e)[:300]})
            st.warning(f"On-chain anchoring failed - SBT kept in the local demo ledger. Reason: {markdown_text(redact(e))}")
            return None
    consent.tx_hash = r["tx_hash"]
    if r.get("token_id") is not None:
        consent.token_id = f"SBT-{r['token_id']}"
    audit_db.log(actor_did="Blockchain", actor_role="SmartContract", action="ONCHAIN_MINT",
                 patient_did=consent.patient_did, consent_id=consent.consent_id,
                 scope=consent.scope, purpose=consent.purpose, result="SUCCESS",
                 tx_hash=r["tx_hash"], block_number=r["block_number"],
                 metadata={"tx_hash": r["tx_hash"], "token_id": r.get("token_id"),
                           "block": r["block_number"], "gas_used": r["gas_used"],
                           "contract": r["contract"], "explorer": r["explorer_tx"],
                           "times": transaction_times(r)})        # the submit-to-confirmation time (decision D27)
    st.markdown(f"""
    <div class="blockchain-badge">
        <b>[ON-CHAIN ANCHOR - SEPOLIA]</b><br>
        &bull; <b>Tx hash:</b> {r['tx_hash']}<br>
        &bull; <b>Block:</b> {r['block_number']} &nbsp;&bull;&nbsp; <b>Gas used:</b> {r['gas_used']}<br>
        &bull; <b>Token ID:</b> {r.get('token_id')} &nbsp;&bull;&nbsp; <b>Contract:</b> {r['contract']}
    </div>""", unsafe_allow_html=True)
    c1, c2 = st.columns(2)
    with c1:
        st.link_button("View transaction on Etherscan", r["explorer_tx"])
    with c2:
        if r.get("explorer_token"):
            st.link_button("View SBT token on Etherscan", r["explorer_token"])
        else:
            st.link_button("View contract on Etherscan", r["explorer_contract"])
    return r


def _no_mint_here(consent=None, audit_db=None):
    """True, with the line the screen shows, when no mint can be submitted from here. A consent contract configured
    without the key that signs its mints, or whose client could not be loaded, is not demo mode (fail closed): the mint
    is refused with the reason, the refusal is recorded as an ONCHAIN_MINT row with no transaction, and the consent
    waits for a mint that this application cannot send."""
    problem = bc.configuration_problem()
    if problem:
        from services import state_service
        # PENDING_TOKEN is the state of the consent only where the token counts once it is on chain (ConsentSBTv4)
        st.error(f"The mint is not submitted: {markdown_text(problem)}."
                 + (" The consent stays PENDING_TOKEN until the receipt of its mint is confirmed."
                    if state_service.onchain_mode() else ""))
        if consent is not None and audit_db is not None:
            audit_db.log(actor_did="Blockchain", actor_role="SmartContract", action="ONCHAIN_MINT",
                         patient_did=consent.patient_did, consent_id=consent.consent_id, scope=consent.scope,
                         purpose=consent.purpose, result="FAILED",
                         metadata={"error": problem, "submitted": False})
        return True
    if bc.onchain_enabled():
        return False
    from services import state_service
    if state_service.onchain_mode():
        st.warning("ConsentSBTv4 is configured without the key that signs its mints: the mint is not submitted from "
                   "here, and the consent stays PENDING_TOKEN until its receipt is confirmed.")
    else:
        st.caption("Demo mode - on-chain anchoring skipped")
    return True


def _render_job(job):
    """The state of an anchoring job, as the Guardian screen shows it."""
    from services import state_service
    if job.get("status") == "running":
        st.info(f"Anchoring on {network_label()} in the background (15-30 s). You may navigate away - the result is written to the ledger automatically. Refresh or open Auditor to see it."
                + (" The consent stays PENDING_TOKEN until the receipt of the mint is confirmed." if state_service.onchain_mode() else ""))
    elif job.get("status") == "done":
        r = job["result"]
        if job.get("found_on_chain"):
            st.success(f"The mint is on {network_label()} already: token #{r.get('token_id')} - block {r.get('block_number')} - "
                       "found by the commitment of the record and recorded. No new mint was sent.")
        else:
            st.success(f"On-chain anchor confirmed - token #{r.get('token_id')} - block {r.get('block_number')}")
        if has_explorer() and r.get("explorer_tx"):
            st.markdown(f"[View transaction on Etherscan]({r.get('explorer_tx')})")
        elif r.get("tx_hash"):
            st.caption(f"Tx {r.get('tx_hash')}")
    elif job.get("status") == "failed":
        st.warning(f"On-chain anchoring failed: {markdown_text(redact(job.get('error')))}"
                   + (" The consent stays PENDING_TOKEN." if state_service.onchain_mode() else ""))
    return job


def render_onchain_anchor_async(consent, audit_db, consent_db):
    """The mint of Algorithm 5.3, submitted at the N-th approval as a background job."""
    from services import anchor_service
    if _no_mint_here(consent, audit_db):
        return None
    job = anchor_service.job_status(consent.consent_id)
    if job is None or job.get("status") == "failed":
        job = anchor_service.anchor_async(consent, audit_db, consent_db)
    return _render_job(job)


def render_anchor_again(consent, audit_db, consent_db):
    """The button "Anchor on <network> now" of the Guardian screen: the mint submitted again. With ConsentSBTv4 the
    chain is asked first for the token of the commitment of the record (anchor_service.anchor_again): a token that is
    found is recorded, and only when none is found is the mint sent."""
    from services import anchor_service
    if _no_mint_here(consent, audit_db):
        return None
    return _render_job(anchor_service.anchor_again(consent, audit_db, consent_db))
