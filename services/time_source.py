'''
Trusted Time Source for HALAH
History Access Link for Authorised Healthcare Version 1
Authors: Charles, Yasir, Daniel, Kejia, Yasmin, Farookh
Date: 2026-11-11, 2026-12-17, 2026-12-22
'''
# The time t of the decision rule is read from a source the server does not control (thesis Section 6.2.5):
# the timestamp of the latest block, obtained through a provider that the caller injects. The system clock is
# only a fallback, and the label that is returned with the time says which of the two was used, so that the
# audit ledger shows every decision that relied on the server clock. The block number is returned with the
# time, so that an auditor can compare the time of a recorded decision with the chain.
#
# The times of a transaction (decisions D22 and D27): the client of the chain takes them where it sends the transaction
# (blockchain/contract_v4.py, _sign_and_send), submitted_at just before the signed transaction is sent and confirmed_at
# just after its receipt is returned, in Unix seconds on the server clock. The ledger keeps them in one form for every
# transaction of the application (transaction_times): in the proof reference of a verification, and in the ONCHAIN_MINT
# and ONCHAIN_REVOKE rows of a confirmed mint or revoke. confirmed_at - submitted_at is the submit-to-confirmation time
# of the transaction.
import math
from collections.abc import Mapping
from datetime import datetime

from services import safe_text

SOURCE_BLOCK = "block-timestamp"
SOURCE_SYSTEM = "system-clock-fallback"


def measured(value, places):
    """A time that was measured, rounded to `places`, or None for anything that is not a finite number of zero or more:
    a field that a caller filled with something else is not recorded. An int too large for a float is not a time either."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        value = float(value)
    except OverflowError:
        return None
    if not math.isfinite(value) or value < 0:
        return None
    return round(value, places)


def transaction_times(answer):
    """The times of a transaction as the client of the chain took them (blockchain/contract_v4.py, _sign_and_send), in
    the form the ledger keeps them: submitted_at, just before the signed transaction was sent, and confirmed_at, just
    after its receipt was returned, in Unix seconds rounded to the microsecond. A time that the answer of the client does
    not hold is None: nothing was sent, or the client of the chain does not take it."""
    answer = answer if isinstance(answer, Mapping) else {}
    return {"submitted_at": measured(answer.get("submitted_at"), 6), "confirmed_at": measured(answer.get("confirmed_at"), 6)}


class TimeSourceError(RuntimeError):
    """The trusted source gave no usable time and the fallback to the system clock was not allowed."""


def block_provider(w3):
    """Provider for a web3 connection: returns the latest block, which carries `timestamp` and `number`."""
    def latest_block():
        return w3.eth.get_block("latest")
    return latest_block


def _field(value, name):
    if isinstance(value, dict):
        return value.get(name)
    try:
        return value[name]                     # a web3 block answers to block["timestamp"]
    except Exception:
        return getattr(value, name, None)


def _from_provider(provider):
    """Read the provider once. Returns (time, unix seconds, block number) or raises ValueError."""
    value = provider()
    if isinstance(value, datetime):
        moment = value.astimezone().replace(tzinfo=None) if value.tzinfo is not None else value
        return moment, int(moment.timestamp()), None
    number = None
    if not isinstance(value, (int, float)):
        value, number = _field(value, "timestamp"), _field(value, "number")
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not value > 0:
        raise ValueError("the provider returned no timestamp")
    # Unix seconds become a local time without a zone, the form in which the consent window is stored
    return datetime.fromtimestamp(int(value)), int(value), number


def read_time(provider=None, allow_fallback=True, system_clock=None, max_lag_seconds=None):
    """The time for a decision with its evidence: time, source, unix, block_number, reason (why the fallback was
    used) and clock_skew_seconds (trusted time minus the system clock, None on the fallback).
    provider: a callable without arguments that returns the latest block (a mapping or object with `timestamp`),
    Unix seconds, or a datetime. A provider for another source, such as a stated beacon, names it in an attribute
    `source`. system_clock: a callable that returns the local time, datetime.now by default.
    allow_fallback=False raises TimeSourceError instead of using the system clock.
    max_lag_seconds: when given, a trusted time that is more than this many seconds behind the system clock is
    treated as a failed read (a node that has stopped following the chain would keep an expired consent in its
    window). None applies no limit. The latest block is normally up to one block interval behind."""
    clock = system_clock or datetime.now
    reason = "no provider configured"
    if provider is not None:
        try:
            moment, unix, number = _from_provider(provider)
            skew = (moment - clock()).total_seconds()
            if max_lag_seconds is not None and -skew > max_lag_seconds:
                raise ValueError(f"the trusted time is {int(-skew)} seconds behind the system clock")
            return {"time": moment, "source": getattr(provider, "source", SOURCE_BLOCK), "unix": unix,
                    "block_number": number, "reason": None, "clock_skew_seconds": skew}
        except Exception as error:
            # the error of a connection can name the RPC endpoint with its key: it is redacted before it is cut
            reason = f"provider failed: {safe_text.redact(error)}"[:200]
    if not allow_fallback:
        raise TimeSourceError(reason)
    moment = clock()
    return {"time": moment, "source": SOURCE_SYSTEM, "unix": int(moment.timestamp()), "block_number": None,
            "reason": reason, "clock_skew_seconds": None}


def trusted_now(provider=None, allow_fallback=True, system_clock=None, max_lag_seconds=None):
    """The time and the label of its source, as a pair: the block time with the label "block-timestamp" when the
    provider answered, and the system clock with the label "system-clock-fallback" when there is no provider or it
    failed. The time can be passed as `now` to evaluate_allow, lifecycle_state and validate_lifecycle."""
    t = read_time(provider, allow_fallback=allow_fallback, system_clock=system_clock, max_lag_seconds=max_lag_seconds)
    return t["time"], t["source"]
