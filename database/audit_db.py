"""HALAH local audit ledger. tx_hash/block_number are filled ONLY for real Sepolia transactions (ONCHAIN_MINT,
ONCHAIN_REVOKE and ONCHAIN_ANCHOR, for example); otherwise None, onchain=False. The rows are chained
(services/ledger_chain.py): each holds its number (sequence), the digest of the row before it (previous_digest) and its
own (event_digest), over every field and the digest before it."""
from datetime import datetime
import uuid
from database import db
from services.ledger_chain import event_digest, start_digest
AUDIT = []
try:
    AUDIT.extend(db.all_rows("audit", "ts"))
except Exception:
    pass
def _seal(e, last, rows):
    # under the write lock of the ledger, so the times of the rows follow their numbers while the clock runs forward
    e["timestamp"]=datetime.now().isoformat()
    if last is not None and not isinstance(last.get("sequence"), int):
        # A row from before the chain, or one that was written past this function. In the second case the chain goes on
        # from its own last row, so that the check names the row without a number and no row after it.
        last = max((r for r in rows() if isinstance(r.get("sequence"), int)), key=lambda r: r["sequence"], default=None)
    if last is None:                                   # the first row of the chain covers the rows from before it
        e["sequence"], e["previous_digest"] = 0, start_digest([r for r in rows() if "sequence" not in r])
    else:
        e["sequence"], e["previous_digest"] = last["sequence"]+1, last.get("event_digest")
    e["event_digest"]=event_digest(e)
    if not e["event_digest"]:                         # none can be made over a digest that is missing or damaged
        raise RuntimeError("the last row of the audit ledger has lost its digest, so no row can follow it: "
                           "check the ledger with python3 -m tools.verify_poc")
def log(actor_did, actor_role, action, patient_did, consent_id, scope=None, purpose=None,
        result="SUCCESS", metadata=None, tx_hash=None, block_number=None):
    e={"event_id":str(uuid.uuid4()),"timestamp":datetime.now().isoformat(),"actor_did":actor_did,
       "actor_role":actor_role,"action":action,"patient_did":patient_did,"consent_id":consent_id,
       "scope":scope,"purpose":purpose,"result":result,"metadata":metadata}
    e["onchain"]=bool(tx_hash); e["tx_hash"]=tx_hash; e["block_number"]=block_number
    db.append_audit(e, _seal)
    AUDIT.append(e)
    return e
def get(): return AUDIT
