'''
Wallet Signing for HALAH
History Access Link for Authorised Healthcare Version 1
Authors: Charles, Yasir, Daniel, Kejia, Yasmin, Farookh
Date: 2026-12-12, 2026-12-17
'''
# One signing step for every signature a party makes (decisions D3 and D4): the guardian's approval (Algorithm 5.2),
# the patient's signature of the re-issued consent (Algorithm 6.3), the clinician's attestation (Algorithm 6.3), the
# revocation request (Algorithm 6.4, line 1) and the access request (Algorithm 6.1, line 1). The step shows the EIP-712
# typed data that the services produce, and the party signs it in the wallet of the browser:
#   - "Sign with wallet" asks the wallet (MetaMask) for its account, moves it to the chain of the typed data (Sepolia,
#     11155111) and calls eth_signTypedData_v4. The signature and the account return to the server, and the signature
#     is put in the field of the step.
#   - the field also takes a signature pasted by hand: the replay of a signature, and a run tool that signs with test
#     wallets held outside the application, use it.
#   - with no chain configured, a button labelled as a demonstration signs with the key derived from the identifier.
#     It is offered only to a signer bound to that key: not a did:key, and no wallet address registered for it.
#     Anyone can derive that key from the identifier, so it shows the path of a signature and not control of a key.
#     With a chain configured the button is not offered and the derived keys are refused wherever a signature is
#     verified (identity_service.demo_key_allowed).
# The server holds no key of a party. It verifies what returns: the signature must recover to the key bound to the
# identifier of the party (identity_service.bound_address: the key of a did:key, or the wallet address registered for
# the patient in the consent record).
#
# The wallet control is a component of the st.components.v2 API of Streamlit (1.68.0, pinned in requirements.txt). Its
# JavaScript runs in the page of the application, without an iframe, so it reaches the provider that the wallet injects
# (window.ethereum), and it returns the answer of the wallet as a trigger value.
#
# signing_step(typed_data, signer_did, key)   the step of one signature; returns the signature in its field, or None
# wallet_identifier()                         the did:key of a wallet, from a first signature (decision D3)
import functools
import json

import streamlit as st

from services import identity_service as ids, safe_text

WALLET_LABEL = "Sign with wallet"
FIELD_LABEL = "Signature (0x...)"
# Session state: the key of each signature field -> the typed data shown beside it and the identifier that signs it.
STEPS = "signing_steps"

_HTML = """<div class="halah-wallet"><button type="button" class="halah-wallet-button"></button>
<span class="halah-wallet-note"></span></div>"""

_CSS = """
.halah-wallet { display: flex; align-items: center; gap: 0.75rem; margin: 0.25rem 0; }
.halah-wallet-button {
  border: none; border-radius: var(--st-button-radius); padding: 0.5rem 1.25rem; font-weight: 600;
  color: white; background-color: var(--st-primary-color); cursor: pointer;
}
.halah-wallet-button:disabled { opacity: 0.6; cursor: wait; }
.halah-wallet-note { color: var(--st-text-color); font-family: var(--st-font); }
"""

# eth_requestAccounts, then the chain of the typed data, then eth_signTypedData_v4 with the JSON of the typed data. The
# answer goes back once, as the trigger value "signed": the signature and the account, or the error of the wallet.
_JS = """
export default function (component) {
  const { data, parentElement, setTriggerValue } = component;
  const button = parentElement.querySelector(".halah-wallet-button");
  const note = parentElement.querySelector(".halah-wallet-note");
  button.textContent = data.label;
  button.onclick = async () => {
    const provider = window.ethereum;
    if (!provider || typeof provider.request !== "function") {
      setTriggerValue("signed", { error: "no wallet was found in this browser" });
      return;
    }
    button.disabled = true;
    note.textContent = "Confirm the signature in your wallet.";
    try {
      const accounts = await provider.request({ method: "eth_requestAccounts" });
      const current = await provider.request({ method: "eth_chainId" });
      if (parseInt(current, 16) !== Number(data.chainId)) {
        await provider.request({ method: "wallet_switchEthereumChain",
                                 params: [{ chainId: "0x" + Number(data.chainId).toString(16) }] });
      }
      const signature = await provider.request({ method: "eth_signTypedData_v4",
                                                 params: [accounts[0], JSON.stringify(data.typedData)] });
      setTriggerValue("signed", { signature: signature, account: accounts[0] });
    } catch (failure) {
      setTriggerValue("signed", { error: String((failure && failure.message) || failure) });
    } finally {
      note.textContent = "";
      button.disabled = false;
    }
  };
  return () => { button.onclick = null; };
}
"""

_wallet = st.components.v2.component("halah_wallet_signing", html=_HTML, css=_CSS, js=_JS)


def _plain(text):
    """A string that came from the browser (the error of the wallet, the account it named), shown as it is: st.warning
    renders Markdown, so every ASCII punctuation character is escaped and no link, image or emphasis is made of it, and
    a line break is drawn as a space (services/safe_text.markdown_text, the rule of every screen)."""
    return safe_text.markdown_text(text)


def _demo_key_signs(signer_did, address=None):
    """True when the key derived from `signer_did` is the key bound to it (identity_service.bound_address): the signer
    is not a did:key, and no wallet address is registered for it, or the one registered is the derived key's. A
    signature of the derived key would be refused for any other signer, so the button is not offered to it."""
    if not signer_did or str(signer_did).startswith("did:key:"):
        return False
    bound = ids.bound_address(signer_did, address, allow_demo_key=True)
    return isinstance(bound, str) and bound.lower() == ids.guardian_address(signer_did).lower()


def _returned(key):
    """The wallet answered: its signature is put in the field of the step and the account it named is kept, or the
    error of the wallet is kept to be shown."""
    answer = getattr(st.session_state.get(f"{key}:wallet"), "signed", None)
    answer = answer if isinstance(answer, dict) else {}
    if isinstance(answer.get("signature"), str) and answer["signature"]:
        st.session_state[key] = answer["signature"]
        st.session_state[f"{key}:account"] = answer.get("account")
        st.session_state.pop(f"{key}:error", None)
    else:
        st.session_state[f"{key}:error"] = str(answer.get("error") or "the wallet gave no signature")[:200]


def _sign_with_demo_key(key, signer_did, typed_data):
    """Demonstration only, offered when no chain is configured: the key derived from the identifier signs the typed
    data, and the signature is put in the field of the step."""
    st.session_state[key] = ids.sign_typed_data(signer_did, typed_data)[0]
    st.session_state[f"{key}:account"] = None


def _show_signer(typed_data, signature, account):
    """Who signed: the address the signature recovers to, and the did:key of that wallet. The server verifies the
    signature against the key bound to the identifier when the step is submitted."""
    signer = ids.recover_signer(typed_data, signature)
    if signer is None:
        st.warning("The signature in the field is not a signature of this typed data.")
        return
    st.caption(f"The signature recovers to {signer} (wallet identifier {ids.did_key_from_signature(typed_data, signature)}).")
    if isinstance(account, str) and account.lower() != signer.lower():
        st.warning(f"The wallet named the account {_plain(account)}, and the signature recovers to {signer}.")


def signing_step(typed_data, signer_did, key, demo_label=None, field_label=FIELD_LABEL, wallet_label=WALLET_LABEL,
                 address=None):
    """Draw the step of one signature and return the signature in its field, or None.
    typed_data   the EIP-712 typed data that the services produce for this signature, as eth_signTypedData_v4 takes it
    signer_did   the identifier of the party who signs
    key          the key of the signature field. The wallet control and the demonstration button take keys made from
                 it, and the typed data is kept under it in st.session_state[STEPS]
    demo_label   the label of the button that signs with the derived demonstration key. It is offered only when no
                 chain is configured and the derived key is the key bound to the signer (not a did:key, and no other
                 wallet address registered for it). None offers no button
    field_label  the label of the field that holds the signature
    wallet_label the label of the wallet control
    address      the wallet address registered for the signer in the consent record (identity_service.party_address),
                 or None"""
    st.session_state.setdefault(STEPS, {})[key] = {"typed_data": typed_data, "signer": signer_did}
    st.code(json.dumps(typed_data, indent=2), language="json")
    _wallet(key=f"{key}:wallet", data={"typedData": typed_data, "chainId": int(typed_data["domain"]["chainId"]),
                                       "label": wallet_label},
            on_signed_change=functools.partial(_returned, key))
    if demo_label and not ids.chain_configured() and _demo_key_signs(signer_did, address):
        st.button(demo_label, key=f"{key}:demo", on_click=_sign_with_demo_key, args=(key, signer_did, typed_data))
    error = st.session_state.get(f"{key}:error")
    if error:
        st.warning(f"The wallet gave no signature: {_plain(error)}.")
    signature = (st.text_input(field_label, key=key) or "").strip() or None
    if signature:
        _show_signer(typed_data, signature, st.session_state.get(f"{key}:account"))
    return signature


def wallet_identifier(key="wallet_identifier"):
    """Decision D3: the did:key identifier of a wallet, made from its public key, which is recovered once from a first
    signature over a statement that approves nothing. A guardian, a clinician or an attesting clinician gives this
    identifier to the issuer of the credentials, and every later signature must recover to its key."""
    typed = ids.identifier_typed_data()
    signature = signing_step(typed, None, key, field_label="Signature of the identifier statement (0x...)")
    did = ids.did_key_from_signature(typed, signature) if signature else None
    if did:
        st.code(did, language=None)
    return did
