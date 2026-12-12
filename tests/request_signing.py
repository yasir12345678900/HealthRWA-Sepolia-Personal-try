"""Signed access requests in the tests (decision D5): a request is prepared (services/request_service.prepare_request),
the typed data of the prepared request is signed, and the request is submitted with the signature, through the
function the clinician screen calls or on the screen itself.

In the tests the derived demonstration key of an identifier signs, as in the test harness of the approvals. Anyone can
derive it from the identifier, so it stands for a wallet and holds nothing."""
from services import identity_service as ids, request_service, time_source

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
