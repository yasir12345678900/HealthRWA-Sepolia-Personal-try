"""Signed access requests in the tests (decision D5): a request is prepared (services/request_service.prepare_request),
the typed data of the prepared request is signed, and the request is submitted with the signature, through the
function the clinician screen calls or on the screen itself. The other signatures of the screens (the approval, the
revocation request, the attestation and the re-issued consent) are signed the same way, through their signing steps
(services/wallet_signing.signing_step, decisions D3 and D4): sign_steps.

In the tests the derived demonstration key of an identifier signs, as in the test harness of the approvals
(tests/conftest.py, demo_keys_in_tests). Anyone can derive it from the identifier, so it stands for a wallet and holds
nothing."""
from services import identity_service as ids, request_service, time_source

STEPS = "signing_steps"                 # services/wallet_signing.STEPS: field key -> typed data and signer

PREPARE = "Prepare the request for signing"
SIGN_DEMO = "Sign with the demonstration key"
SIGNATURE = "Signature of the request (0x...)"


def sign(prepared, signer=None):
    """The signature of a prepared request. `signer` is the identifier whose demonstration key signs (default: the
    requester's own) or an eth_account LocalAccount."""
    if signer is None or isinstance(signer, str):
        return ids.sign_request(signer or prepared["requester_did"], prepared["typed_data"])[0]
    return ids.sign_request(prepared["requester_did"], prepared["typed_data"], signer=signer)[0]


def submit_signed(consent, requester_did, scope, purpose, context=None, signer=None, **kw):
    """services/request_service.submit_request for a request prepared and signed first. A `time` in kw is the time
    the request is prepared at. A request whose time cannot be read is submitted as it is, and is refused for it."""
    try:
        prepared = request_service.prepare_request(consent, requester_did, scope, purpose, time=kw.pop("time", None))
    except time_source.TimeSourceError:
        return request_service.submit_request(consent, requester_did, scope, purpose, context, **kw)
    return request_service.submit_request(consent, requester_did, scope, purpose, context, prepared=prepared,
                                          signature=sign(prepared, signer), **kw)


def sign_on_screen(at, signer=None):
    """On the Clinician screen: prepare the request as it is declared and sign it. Without a chain the page offers the
    button of the demonstration key, which signs. With a chain configured it does not, and the signature made here is
    put into the signature field, as a wallet's would be. A page that offers no preparation is returned as it is."""
    prepare = [b for b in at.button if b.label == PREPARE]
    if not prepare:
        return at
    prepare[0].click().run()
    prepared = at.session_state["prepared_request"] if "prepared_request" in at.session_state else None
    if prepared is None:
        return at
    demo = [b for b in at.button if b.label.startswith(SIGN_DEMO)]
    if demo and signer is None:
        demo[0].click().run()
    else:
        [t for t in at.text_input if t.label == SIGNATURE][0].set_value(sign(prepared, signer)).run()
    return at


def sign_steps(at, signers=None):
    """On any screen: every signing step on the page whose field is empty is signed, as the wallet of its party would
    sign it, and the signature is put in its field. The value is set without running the page, so the click that
    follows submits it. `signers` maps an identifier to an eth_account LocalAccount that signs for it; any other
    identifier signs with its derived demonstration key. A did:key without a signer is left unsigned. Returns the
    page."""
    steps = at.session_state[STEPS] if STEPS in at.session_state else {}
    for field in at.text_input:
        step = steps.get(field.key) if field.key else None
        if not step or (field.value or "").strip() or not step.get("signer"):
            continue
        signer = (signers or {}).get(step["signer"])
        if signer is None and str(step["signer"]).startswith("did:key:"):
            continue
        field.set_value(ids.sign_typed_data(step["signer"], step["typed_data"], signer)[0])
    return at
