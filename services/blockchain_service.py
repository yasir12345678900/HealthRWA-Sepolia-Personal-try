'''
blockchain for HALAH
History Access Link for Authorised Healthcare Version 1
Authors: Charles, Yasir, Daniel, Kejia, Yasmin, Farookh
v3 (2026-09-20): real on-chain mode through blockchain.contract (Sepolia).
Demo mode (no .env) keeps working exactly as before.
2026-11-17: the thesis design. With CONTRACT_V4_ADDRESS set, the mint goes to ConsentSBTv4 through
blockchain.contract_v4: a per-consent address and the consent commitment, nothing else. The screens call the
functions below and never build a client themselves, so the tests can put a client on an in-memory chain in
their place. Without CONTRACT_V4_ADDRESS the ConsentSBTv3 path of before is used.
The time of a decision is read here as well (chain_time): the timestamp of the latest block when a chain is
configured, and the labelled server clock in demo mode. The decision proof is made against the two trees of the
consent contract (chain_trees, decision_proof) and verified by the verifier contract (verify_decision).
2026-12-12: the proof step in two calls (decision D5): request_statement builds the statement that the requester
signs, and prove_statement proves that same statement, against the consent tree as it stood at the root the statement
was built with (chain_trees with the root, consent_tree_at).
2026-12-17 (fail closed): one function says whether the on-chain mode that the settings name can be used
(configuration_problem). A consent contract named without the key that signs its transactions, or a client of the
chain that could not be loaded, is not demo mode: the time of the chain is not read and nothing falls back to the
server clock or to the local proof; every decision is refused and the reason is named. The error of a client that
could not be loaded is kept and named, not swallowed. The RPC endpoint is shown and kept as its scheme and host only.
The settings file of the repository (.env) is read here, before the clients of the chain are loaded and without web3
(services/chain_settings): before, it was read only by blockchain/contract.py, after its imports of web3, so a client
that could not be loaded left a chain configured in the file unseen, and the application ran as demo mode. A settings
file that is there and cannot be read is named by configuration_problem like any other setting that cannot be used.
2026-12-17: the two trees of a request are built from the ConsentIssued and ConsentRevoked events read at one block, in
one request (chain_trees), and must give the two roots of the contract at that block. Before, consents(i) was read once
for each token after the time t of the request was fixed, so the proof came later with every token issued.
2026-12-17 (decision D13): revocation_on_chain reads whether the token of a consent is revoked, the chain read that
comes before each retry of the on-chain revoke of Algorithm 6.4. The token counts as the token of the consent only when
it holds the commitment c of the record: a record whose token identifier names another consent's token is never counted
as revoked.
2026-12-17 (Chapter 7, point 13; decision D19): the two steps of the decision proof are timed. request_statement keeps
the time of the statement with its two roots read (statement_ms) in the field times of the statement, and prove_statement
keeps it, with the time of the two trees built again from the chain (trees_ms) and the time of the prover (proving_ms),
in the field times of the proof. The times are in milliseconds, measured with a monotonic clock; the request path puts
them in the proof reference of the DATA_ACCESS record (services/request_service).
'''
import logging
import os
import time
log = logging.getLogger("halah.service")
from datetime import datetime, timedelta

from services import chain_settings, safe_text

# The settings of the chain, read from the settings file of the repository before any client is loaded (decision F3):
# a client that cannot be loaded must not leave a chain configured in the file unseen.
chain_settings.read_once()

# The error of a client of the chain that could not be loaded, kept so that a configured chain names it.
LOAD_ERRORS = {}

try:
    from blockchain import contract as chain
except Exception as _error:  # web3 not installed -> demo mode only, unless a chain is configured (configuration_problem)
    chain = None
    LOAD_ERRORS["contract"] = f"{type(_error).__name__}: {_error}"

try:
    from blockchain import contract_v4 as chain_v4
except Exception as _error:  # web3 not installed -> demo mode only, unless a chain is configured (configuration_problem)
    chain_v4 = None
    LOAD_ERRORS["contract_v4"] = f"{type(_error).__name__}: {_error}"

# The settings that name a consent contract, as identity_service.CHAIN_SETTINGS reads them: ConsentSBTv4 first.
V4_SETTING, V3_SETTING, KEY_SETTING = "CONTRACT_V4_ADDRESS", "CONTRACT_ADDRESS", "PRIVATE_KEY"


def mint_sbt(consent):
    # Demo-mode token id used by the Streamlit prototype (no chain call).
    return "SBT-" + consent.consent_id[:8]


def v4_enabled():
    '''On-chain mode of the thesis design: ConsentSBTv4 is configured (CONTRACT_V4_ADDRESS and PRIVATE_KEY).'''
    return chain_v4 is not None and bool(os.environ.get("CONTRACT_V4_ADDRESS")) and bool(os.environ.get("PRIVATE_KEY"))


def configuration_problem():
    '''Why the on-chain mode that the settings name cannot be used, or None (fail closed). None in demo mode, where no
    consent contract is named, and when the contract that is named can be used. A consent contract named without the
    key that signs its transactions, or whose client could not be loaded, is not demo mode: identity_service and
    state_service already treat the setting as on-chain mode (the derived keys are refused, a token is confirmed only
    on chain), so the request path, the time of a decision, the mint and the revoke must not fall back to the server
    clock, the local proof or the local ledger. Every caller that would act on chain refuses with this reason.
    ConsentSBTv4 (CONTRACT_V4_ADDRESS) is the mode of the thesis design; CONTRACT_ADDRESS alone names ConsentSBTv3.
    A settings file that is there and could not be read (services/chain_settings) comes first: the settings it holds
    are unknown, so whatever the environment names, it is not taken for demo mode.'''
    unread = chain_settings.problem()
    if unread:
        why = safe_text.redact(unread)
        return f"the settings file {chain_settings.NAME} is there and could not be read ({why[:200]})"
    if os.environ.get(V4_SETTING):
        name, setting, client, loaded = "ConsentSBTv4", V4_SETTING, chain_v4, "contract_v4"
    elif os.environ.get(V3_SETTING):
        name, setting, client, loaded = "ConsentSBTv3", V3_SETTING, chain, "contract"
    else:
        return None
    if client is None:
        why = safe_text.redact(LOAD_ERRORS.get(loaded) or "the module was not imported")
        return f"{name} is configured ({setting}) and its client could not be loaded ({why[:200]})"
    if not os.environ.get(KEY_SETTING):
        return f"{name} is configured ({setting}) without the key that signs its transactions ({KEY_SETTING})"
    return None


def proof_enabled():
    '''The decision verifier is configured as well (VERIFIER_ADDRESS), so a decision proof can be verified on chain.'''
    return v4_enabled() and bool(os.environ.get("VERIFIER_ADDRESS"))


def token_client(read_only=False):
    '''Client of ConsentSBTv4. A read-only client holds no key.'''
    return chain_v4.ConsentContractV4(read_only=read_only)


def verifier_client(read_only=False):
    '''Client of ConsentDecisionVerifier. A read-only client holds no key.'''
    return chain_v4.DecisionVerifierContract(read_only=read_only)


def onchain_enabled():
    return v4_enabled() or (chain is not None and chain.is_configured())


def _is_chain_token(token_id):
    t = str(token_id or "")
    return t.startswith("SBT-") and t[4:].isdigit()


def has_chain_token(consent):
    '''True for a consent whose token is on ConsentSBTv4. Only the ConsentSBTv4 mint records a per-consent
    address, so an older record whose "SBT-<n>" is a ConsentSBTv3 token is not taken for a token of the new
    contract, where the same number belongs to another consent.'''
    return v4_enabled() and _is_chain_token(getattr(consent, "token_id", None)) and bool(getattr(consent, "token_address", None))


def _expiry_ts(consent):
    raw = getattr(consent, "expiry_date", None)
    if raw:
        try:
            return int(datetime.fromisoformat(str(raw)).timestamp())
        except ValueError:
            log.warning("bad expiry_date %r - falling back to +365d", raw)
    return int((datetime.now() + timedelta(days=365)).timestamp())


def _not_before_ts(consent):
    raw = getattr(consent, "start_date", None)
    if raw:
        try:
            return int(datetime.fromisoformat(str(raw)).timestamp())
        except ValueError:
            pass
    return int(datetime.now().timestamp())


def mint_consent_v4(consent):
    '''Algorithm 5.3 on ConsentSBTv4: the token goes to a per-consent address and carries the consent commitment.
    No party, purpose, window or context goes on chain, and the opening of the commitment stays in the record.
    On a confirmed mint the per-consent address is kept in consent.token_address. The salt of the address is not
    kept: the record holds the address itself, and a revocation deletes it. Returns the receipt of the client.'''
    if not getattr(consent, "commitment", None):
        raise RuntimeError("the consent has no commitment, so it cannot be minted on ConsentSBTv4")
    address, _salt = chain_v4.derive_consent_address(consent.patient_did, consent.consent_id)
    r = token_client().mint_consent(address, consent.commitment)
    if r.get("status") == 1 and r.get("token_id") is not None:
        consent.token_address = r["token_address"]
    return r


def revoke_onchain(consent):
    '''Revoke the ConsentSBTv4 token of a consent (the on-chain step of Algorithm 6.4). Returns the receipt.'''
    if not has_chain_token(consent):
        raise RuntimeError("the consent has no token on ConsentSBTv4")
    return token_client().revoke(int(str(consent.token_id)[4:]))


def revocation_on_chain(consent, lookback_blocks=60000):
    '''The chain read before a retry of the on-chain revoke (Algorithm 6.4, decision D13): whether the ConsentSBTv4
    token of the consent is revoked (the flag the token stores), and, for a revoked token, the transaction and block of
    its ConsentRevoked event when the node serves that query (tx_hash and block_number are None when it does not).
    "Already revoked" counts as success, so a revoke whose transaction was mined and whose receipt was lost is not sent a
    second time. A transaction that is still pending is not seen by this read: the token reads as not revoked, and the
    revoke sent again reverts with "already revoked" once the first is mined, at the cost of its gas, and the next read
    then finds the token revoked.
    The token counts as the token of the consent only when it holds the commitment c of the record. The token
    identifier is a field of the record, which the server can rewrite, and c is the term the guardians' approvals bind
    (decisions SEC1 and D10); the record keeps c until the revoke confirms (revocation_service.TOKEN_FIELDS). A token
    that holds another commitment, or a record that holds no c, raises revocation_service.TokenOfAnotherConsent with the
    reason: the attempt fails, is recorded with that reason and stays pending, and the token is never counted as
    revoked. None for a consent without a token on ConsentSBTv4. An error of the chain is raised: the attempt then
    fails and is retried.'''
    from services import revocation_service          # imported here: the reason is the one revocation_service records
    if not has_chain_token(consent):
        return None
    token = int(str(consent.token_id)[4:])
    try:
        expected = chain_v4.to_field(getattr(consent, "commitment", None))
    except (TypeError, ValueError):
        # the reason is kept in E, which names neither the token identifier nor its address
        raise revocation_service.TokenOfAnotherConsent(
            "the record holds no commitment c that the token it names can be compared with, so the token is not counted "
            "as the token of the consent") from None
    client = token_client(read_only=True)
    stored = client.consent_of(token)                 # the whole token, read once: its commitment and its revoked flag
    if stored["commitment"] != expected:
        raise revocation_service.TokenOfAnotherConsent(
            "the token the record names holds another commitment than the commitment c of the consent, so it is not "
            "counted as the token of the consent")
    out = {"revoked": stored["revoked"] is True, "tx_hash": None, "block_number": None}
    if out["revoked"]:
        try:
            first = max(deploy_block(), client.w3.eth.block_number - lookback_blocks, 0)
            for event in client.contract.events.ConsentRevoked().get_logs(from_block=first, argument_filters={"tokenId": token}):
                out["tx_hash"], out["block_number"] = client.w3.to_hex(event["transactionHash"]), int(event["blockNumber"])
        except Exception as e:
            log.warning("could not read the ConsentRevoked event of token %s: %s", token, safe_text.redact(e))
    return out


def chain_time():
    '''The time t of a decision with its evidence (services/time_source.read_time): time, source, unix,
    block_number, reason and clock_skew_seconds. With a chain configured it is the timestamp of the latest block,
    read through time_source.block_provider, and there is no fall-back: when the chain cannot be read,
    time_source.TimeSourceError is raised and the caller refuses the request. In demo mode it is the server clock,
    labelled "system-clock-fallback". A chain that is configured and cannot be used (configuration_problem) raises
    time_source.TimeSourceError with the reason: it is not demo mode (fail closed).'''
    from services import time_source
    problem = configuration_problem()
    if problem:
        # fail closed: a chain is configured and cannot be used, so the server clock is not used in its place
        raise time_source.TimeSourceError(f"the on-chain mode cannot be used: {problem}")
    if not onchain_enabled():
        return time_source.read_time(None)

    def latest_block():
        # the connection is made here, so that a chain that cannot be reached is a failed read and nothing else
        client = token_client(read_only=True) if v4_enabled() else chain.ConsentContract()
        return time_source.block_provider(client.w3)()
    return time_source.read_time(latest_block, allow_fallback=False)


def deploy_block():
    '''The block of the deployment of ConsentSBTv4 (CONTRACT_V4_DEPLOY_BLOCK, written by blockchain/deploy_v4.py), from
    which its events are read; 0 when it is not set or cannot be read as a block number (the events are then read from
    the first block, which gives the same events).'''
    try:
        return max(0, int(os.environ.get("CONTRACT_V4_DEPLOY_BLOCK") or 0))
    except ValueError:
        return 0


def chain_trees(consent_root=None):
    '''The consent tree and the revocation tree, built again from the chain at one block. The ConsentIssued and
    ConsentRevoked events up to the latest block are read in one request, with the consent count and the two roots of
    the contract at that same block (ConsentContractV4.leaves_at), so the number of requests made after the time t of a
    request is fixed does not grow with the number of tokens (before, consents(i) was read once for each token, one
    request each). The trees must give the two roots of the contract at that block: when they do not, RuntimeError is
    raised and no proof is made (fail closed). The prover takes the two Merkle paths of a consent from them
    (Algorithm 7.2).
    consent_root: the consent root of a statement. The consent tree is then the tree as it stood when that root was
    read (consent_tree_at), so that a mint made after the roots were read does not void the proof while the consent
    contract still accepts the root. The revocation tree is always the current one: the verifier contract accepts the
    current revocation root only.'''
    from services import merkle_service
    read = token_client(read_only=True).leaves_at(from_block=deploy_block())
    commitments = read["commitments"]
    consent_tree = merkle_service.ConsentTree(commitments)
    revocation_tree = merkle_service.RevocationTree([token - 1 for token in read["revoked"]])
    if consent_tree.root != read["consent_root"] or revocation_tree.root != read["revocation_root"]:
        raise RuntimeError("the trees built from the events of the consent contract up to block %d do not give its roots "
                           "at that block" % read["block_number"])
    if consent_root is not None and str(consent_root) != str(consent_tree.root):
        consent_tree = consent_tree_at(commitments, consent_root)        # the current tree is kept for the current root
    return consent_tree, revocation_tree


def consent_tree_at(commitments, consent_root):
    '''The consent tree as it stood when `consent_root` was its root: the first commitments of the issued ones, in the
    order of their mint. The consent contract accepts its current root and the RECENT_ROOTS roots before it, so the
    trees after each of the last RECENT_ROOTS mints are looked at. When none of them has the root, the current tree is
    returned: the path of the consent then does not lead to the root of the statement and the proof fails at ISSUED,
    as the verifier contract would refuse the root as not recent.'''
    from services import merkle_service
    try:
        root = int(consent_root)
    except (TypeError, ValueError):
        root = None
    first = max(0, len(commitments) - merkle_service.RECENT_ROOTS)
    tree = merkle_service.ConsentTree(commitments[:first])
    for commitment in commitments[first:]:
        if tree.root == root:
            return tree
        tree.append(commitment)
    return tree


def _elapsed_ms(started):
    '''Milliseconds since `started`, a reading of the monotonic clock (time.perf_counter).'''
    return round((time.perf_counter() - started) * 1000, 3)


def request_statement(consent, requester_did, purpose, context, scope, now_ts):
    '''Algorithm 7.1 for one request, before the requester signs it (decision D5): the statement with the time t of
    the decision (now_ts, the block time in Unix seconds), a fresh nonce for the request tag and the two roots read
    from the consent contract. The requester signs its public inputs, and prove_statement proves this same statement.
    The statement keeps in its field times the time it took, the two roots read included (statement_ms, decision D19).
    The field is not signed and is no part of the proof.'''
    from services import zk_decision_service
    started = time.perf_counter()
    statement = zk_decision_service.build_statement(consent, token_client(read_only=True).read_roots,
                                                    requester_did=requester_did, purpose=purpose, context=context,
                                                    scope=scope, now_ts=now_ts)
    statement["times"] = {"statement_ms": _elapsed_ms(started)}
    return statement


def prove_statement(statement):
    '''Algorithm 7.2 for a statement of request_statement: the two trees built again from the chain, the consent tree
    as it stood at the consent root of the statement, then the Groth16 proof. The verifier contract accepts the roots
    of the statement only while they are recent: any revoke on the consent contract, or more than eight mints, between
    the reading of the roots and the inclusion of the verification makes the request fail, and it is made again.
    Raises zk_decision_service.DecisionProofError when the statement does not hold (ISSUED after more than eight mints,
    NOT_REVOKED after a revoke) and ProofUnavailable when the circuit is not built on this machine.
    The proof keeps in its field times (decision D19) the time of the statement (statement_ms, from the statement, or
    None when it holds none), of the two trees read and built again from the chain (trees_ms), and of the prover
    (proving_ms): the witness with the two Merkle paths and the Groth16 prover in its Node process, as the application
    runs them. The field is for the audit ledger and is no part of the proof that is presented.'''
    from services import zk_decision_service
    started = time.perf_counter()
    consent_tree, revocation_tree = chain_trees(statement["public"]["consentRoot"])
    trees_ms = _elapsed_ms(started)
    started = time.perf_counter()
    proof = zk_decision_service.prove_decision(statement, consent_tree, revocation_tree)
    proving_ms = _elapsed_ms(started)
    measured = statement.get("times") if isinstance(statement.get("times"), dict) else {}
    proof["times"] = {"statement_ms": measured.get("statement_ms"), "trees_ms": trees_ms, "proving_ms": proving_ms}
    return proof


def decision_proof(consent, requester_did, purpose, context, scope, now_ts):
    '''Algorithms 7.1 and 7.2 for one request in one call: prove_statement(request_statement(...)). The request path
    of the application calls the two steps apart, so that the requester signs the statement before it is proved. The
    proof keeps the times of the statement with its roots, of the trees and of the prover in its field times.'''
    return prove_statement(request_statement(consent, requester_did, purpose, context, scope, now_ts))


def verify_decision(proof):
    '''Algorithm 7.3: the proof and its public inputs are submitted to ConsentDecisionVerifier, which reads the
    roots from the consent contract. Returns the answer of the client (accepted, reason_text, tx_hash,
    block_number, gas_used, event, contract) with the chain identifier. A refused proof costs no transaction.'''
    client = verifier_client()
    answer = client.verify_decision(proof)
    answer["chain_id"] = client.w3.eth.chain_id
    return answer


def mint_consent(consent):
    """Real Sepolia mint. With ConsentSBTv4 configured: the commitment-only mint of the thesis design.
    Otherwise mintConsentV3 (validity window and jurisdiction) when the deployed contract supports it, else v2."""
    if v4_enabled():
        return mint_consent_v4(consent)
    c = chain.ConsentContract()
    if getattr(c, "has_v3", lambda: False)():
        return c.mint_consent_v3(consent.patient_did, consent.requester_did, consent.purpose,
                                 _not_before_ts(consent), _expiry_ts(consent),
                                 getattr(consent, "jurisdiction", "AU") or "AU", burn_auth=2)
    return _mint_consent_v2(consent)


def _mint_consent_v2(consent):
    '''On-chain mode: mint the consent SBT on Sepolia and return the receipt dict.'''
    if chain is None:
        raise RuntimeError("web3 is not installed - run: pip install web3 python-dotenv")
    c = chain.ConsentContract()
    return c.mint_consent(consent.patient_did, consent.requester_did, consent.purpose, _expiry_ts(consent))


def chain_status():
    '''What the sidebar shows of the chain. The RPC endpoint is given as its scheme and host only, and the text of an
    error without the endpoint (safe_text): the path or the query of a provider URL can hold its key. A chain that is
    configured and cannot be used is reported with the reason, not as demo mode (fail closed).'''
    problem = configuration_problem()
    if problem:
        return {"mode": "onchain", "error": problem, "unusable": True}
    if not onchain_enabled():
        return {"mode": "demo"}
    try:
        if v4_enabled():
            c = token_client()
            s = c.status()
            s["rpc"] = c.rpc
            s["balance_eth"] = float(c.w3.from_wei(c.w3.eth.get_balance(c.signer), "ether"))
            s["verifier"] = os.environ.get("VERIFIER_ADDRESS") or None
        else:
            s = chain.ConsentContract().status()
        if s.get("rpc"):
            s["rpc"] = safe_text.endpoint(s["rpc"])
        s["mode"] = "onchain"
        return s
    except Exception as e:
        return {"mode": "onchain", "error": safe_text.redact(e)}


def explorer_tx(tx_hash):
    return chain.explorer_tx(tx_hash) if chain else f"https://sepolia.etherscan.io/tx/{tx_hash}"


def revoke(token_id):
    """Revoke an on-chain consent SBT (onlyOwner) on ConsentSBTv3. A token number alone does not say which contract
    it belongs to, so with ConsentSBTv4 configured this call is refused: use revoke_onchain(consent)."""
    if chain is None:
        raise RuntimeError("web3 not available")
    if v4_enabled():
        raise RuntimeError("ConsentSBTv4 is configured: a token is revoked through revoke_onchain(consent)")
    return chain.ConsentContract().revoke(int(token_id))
