"""An RPC endpoint can hold the key of its provider in its path, its query or its user part (https://<host>/v3/<key>),
and an error of web3 or of requests names that URL, or its path alone. Only the scheme and the host of an endpoint are
shown or recorded (services/safe_text.endpoint), and every error of the chain passes through one rule
(services/safe_text.redact) before it reaches a screen, the audit ledger E, the database, a log or an evidence file.

The chain here is a local stand-in that answers 401 to every call, as a provider does for a key it refuses, and a
closed local port; the key in the URL is made up. The real web3 and requests give the text of the error. The services
run in on-chain mode against it: the time of a request, the mint of the anchoring job, the sidebar status. Then the key
is looked for in every row of E, in the bytes of the database file, in the log and in the evidence the run tool writes
from E."""
import http.server, json, logging, os, socket, threading
import pytest
from test_request_path import wards, CLINICIAN, _consent, _source          # fixtures and helpers

KEY, QUERY_KEY = "made-up-path-key-0123456789abcdef", "made-up-query-key-fedcba9876543210"


class Refusing(http.server.BaseHTTPRequestHandler):
    """A JSON-RPC endpoint that refuses every call with 401 Unauthorized."""
    def do_POST(self):
        self.send_response(401)
        self.send_header("Content-Type", "text/plain")
        self.end_headers()
        self.wfile.write(b"unauthorized")

    def log_message(self, *args):
        pass


@pytest.fixture()
def refusing_endpoint():
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Refusing)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield server.server_address[1]
    finally:
        server.shutdown()
        server.server_close()


def _closed_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _on_chain(monkeypatch, port):
    """The settings of on-chain mode with an endpoint whose path and query hold a key. The signer key is made up and
    nothing is signed with it: the endpoint refuses before any transaction."""
    url = f"http://127.0.0.1:{port}/v3/{KEY}?apikey={QUERY_KEY}"
    monkeypatch.setenv("RPC_URL", url)
    monkeypatch.setenv("CONTRACT_V4_ADDRESS", "0x" + "11" * 20)
    monkeypatch.setenv("VERIFIER_ADDRESS", "0x" + "33" * 20)
    monkeypatch.setenv("PRIVATE_KEY", "0x" + "22" * 32)
    for name in ("NO_PROXY", "no_proxy"):                             # the local endpoint is asked directly
        monkeypatch.setenv(name, "127.0.0.1,localhost")
    return url


def _no_key(text):
    return KEY not in text and QUERY_KEY not in text and "made-up" not in text


def test_endpoint_and_redact_keep_the_scheme_and_the_host_only(monkeypatch):
    from services import safe_text
    url = f"https://user:{KEY}@sepolia.provider.invalid:8545/v3/{KEY}?apikey={QUERY_KEY}#{KEY}"
    assert safe_text.endpoint(url) == "https://sepolia.provider.invalid:8545"
    assert safe_text.endpoint("https://rpc.node.invalid") == "https://rpc.node.invalid"           # nothing to leave out
    assert safe_text.endpoint("not a url") == safe_text.endpoint(f"localhost/{KEY}") == "<endpoint not shown>"
    assert safe_text.endpoint(None) == safe_text.endpoint("") == ""
    monkeypatch.setenv("RPC_URL", f"https://sepolia.provider.invalid/v3/{KEY}?apikey={QUERY_KEY}")
    forms = [f"401 Client Error: Unauthorized for url: https://sepolia.provider.invalid/v3/{KEY}?apikey={QUERY_KEY}",
             f"HTTPSConnectionPool(host='sepolia.provider.invalid', port=443): Max retries exceeded with url: "
             f"/v3/{KEY}?apikey={QUERY_KEY} (Caused by NewConnectionError)",
             f"read v3/{KEY} then {QUERY_KEY}", f"wss://other.invalid/ws/{KEY}x/again"]
    for text in forms:
        assert _no_key(safe_text.redact(text))
    assert safe_text.redact(forms[0]) == "401 Client Error: Unauthorized for url: https://sepolia.provider.invalid"
    assert "host='sepolia.provider.invalid'" in safe_text.redact(forms[1])          # the host is kept
    assert safe_text.redact(forms[3]) == "wss://other.invalid"
    # the text is redacted before it is cut, so no part of a key survives the cut
    assert _no_key(safe_text.redact(forms[0])[:60]) and safe_text.redact(None) == ""
    assert safe_text.redact("plain error") == "plain error"


def test_a_revert_reason_keeps_its_words_and_a_sentence_keeps_its_punctuation(monkeypatch):
    """A word of the reason of a revert can equal a segment of the path of the RPC endpoint ("proof", "time"). The
    reason is taken from the error before anything is hidden, so it is still found among the refusals the client
    knows and the run tool compares the words the contract gave. Any other error, and a reason that names a URL, pass
    through redact. A colon or a full stop after a URL in a text stays in the text."""
    from web3.exceptions import ContractLogicError
    from blockchain import contract_v4 as v4
    from services import safe_text
    url = f"https://sepolia.provider.invalid/proof/time/{KEY}"
    monkeypatch.setenv("RPC_URL", url)
    assert v4.REJECTIONS[v4.revert_reason(ContractLogicError("execution reverted: proof is not valid"))] == "PROOF_NOT_VALID"
    assert v4.revert_reason(ContractLogicError("execution reverted: time is too old", "0x08c379a0")) == "time is too old"
    assert v4.revert_reason(Exception(f"execution reverted: see {url}")) == "see https://sepolia.provider.invalid"
    other = v4.revert_reason(Exception(f"connection to {url}: refused"))
    assert _no_key(other) and other.endswith("https://sepolia.provider.invalid: refused")
    assert safe_text.redact(f"error at https://node.invalid/v3/{KEY}: boom.") == "error at https://node.invalid: boom."
    assert safe_text.redact(f"see https://node.invalid:8545/v3/{KEY}.") == "see https://node.invalid:8545."


@pytest.mark.parametrize("answer", ["401 Unauthorized", "connection refused"])
def test_a_keyed_endpoint_never_reaches_the_ledger_the_database_the_log_or_the_evidence(answer, refusing_endpoint, monkeypatch,
                                                                                         tmp_path, caplog):
    from database import audit_db, consent_db, db
    from services import anchor_service, blockchain_service as bc, request_service
    from tools import final_run
    url = _on_chain(monkeypatch, refusing_endpoint if answer == "401 Unauthorized" else _closed_port())
    assert bc.v4_enabled() and bc.configuration_problem() is None
    c = _consent()
    caplog.set_level(logging.WARNING)

    # the time of a request: refused, and the reason recorded in E (DATA_ACCESS)
    t, reason = request_service.decision_time()
    assert t is None and reason.startswith("provider failed: ") and _no_key(reason)
    out = request_service.submit_request(c, CLINICIAN, ["Observation"], "Treatment", source=_source)
    assert out["outcome"] == "DENIED" and out["deny_code"] == "RECORD-INVALID" and _no_key(out["reason"])
    if answer == "401 Unauthorized":                                   # the error of requests names the URL; only its host is left
        assert f"for url: http://127.0.0.1:{refusing_endpoint}" in out["reason"]

    # the mint of the anchoring job: the failure is recorded in E as an ONCHAIN_MINT row and logged
    c.token_id = f"SBT-LOCAL-{c.consent_id[:8]}"
    consent_db.update(c)
    anchor_service.anchor_async(c, audit_db, consent_db)
    for thread in threading.enumerate():
        if thread.name == f"anchor-{c.consent_id[:8]}":
            thread.join(timeout=60)
    job = anchor_service.job_status(c.consent_id)
    assert job["status"] == "failed" and _no_key(job["error"])
    (mint,) = [e for e in audit_db.get() if e["consent_id"] == c.consent_id and e["action"] == "ONCHAIN_MINT"]
    assert mint["result"] == "FAILED" and _no_key(json.dumps(mint, default=str))

    # the sidebar status
    status = bc.chain_status()
    assert status["mode"] == "onchain" and "error" in status and _no_key(json.dumps(status, default=str))

    # E, the database file and the log hold no part of the key
    rows = [e for e in audit_db.get() if e["consent_id"] == c.consent_id]
    assert {e["action"] for e in rows} >= {"DATA_ACCESS", "ONCHAIN_MINT"}
    assert _no_key(json.dumps(audit_db.get(), default=str))
    for path in (db.db_path(), db.db_path() + "-wal", db.db_path() + "-journal"):
        if os.path.exists(path):
            with open(path, "rb") as f:
                stored = f.read()
            assert KEY.encode() not in stored and QUERY_KEY.encode() not in stored
    assert _no_key(caplog.text)

    # the evidence that the run tool writes from E: the ledger as JSON and as CSV
    final_run.write_json(str(tmp_path / "ledger" / "audit_ledger.json"), rows)
    final_run.write_csv(str(tmp_path / "ledger" / "audit_ledger.csv"), ["action", "result", "metadata"],
                        [dict(e, metadata=json.dumps(e.get("metadata"), default=str)) for e in rows])
    for name in ("audit_ledger.json", "audit_ledger.csv"):
        assert _no_key((tmp_path / "ledger" / name).read_text(encoding="utf-8"))
    assert url not in json.dumps(rows, default=str)
