'''
# Consent State Machine for HALAH
History Access Link for Authorised Healthcare Version 1
Authors: Charles, Yasir, Daniel, Kejia, Yasmin, Farookh
Date: 2026-06-22, 2026-08-01, 2026-10-11, 2026-11-11, 2026-12-12, 2026-12-16, 2026-12-17, 2026-12-18
'''
import os
from datetime import datetime
from services import chain_settings
# guardian_approvals and threshold_met are not used below any more. They stay in this import because the interface
# and the tools have been able to import them from this module.
from services.access_service import (guardian_approvals, threshold_met, threshold_check, deny_codes, table_conditions,
                                     APPROVAL_THRESHOLD_MET, UNREADABLE, VL_SUSPENDED_TRIGGER, VL_SUSPENDED_TRANSITION,
                                     VT_BEFORE, VT_AFTER, DENY_PRE_VALIDITY, DENY_POST_VALIDITY, DENY_AWAITING_TRIGGER,
                                     DENY_TRANSITION_PENDING, DENY_EXPIRED, DENY_REVOKED, DENY_APPROVAL_PENDING,
                                     DENY_TOKEN_PENDING, DENY_RECORD_INVALID, DENY_TRANSITION_NOT_PERMITTED)

# The lifecycle states of the prototype (thesis Section 6.2.4): the six states of the report and SUSPENDED,
# the state of a consent that is waiting on a conditional trigger or on a capacity transition.
LIFECYCLE_STATES = ("PENDING_SIGNATURE", "PENDING_TOKEN", "NOT_STARTED", "ACTIVE", "SUSPENDED", "EXPIRED", "REVOKED")
TERMINAL_STATES = ("EXPIRED", "REVOKED")

# Transition policy: the states that each state may move to in one step. CREATED is the label of a consent object
# before its first evaluation. A state that stays as it is makes no transition and is not listed. Revocation is
# accepted from every state that is not REVOKED already, because it only narrows access.
# A pending consent (PENDING_SIGNATURE or PENDING_TOKEN) becomes EXPIRED at the end te of its window (decision D12).
# A consent in PENDING_TOKEN, NOT_STARTED, ACTIVE or SUSPENDED goes back to PENDING_SIGNATURE when a recorded approval
# no longer verifies over the current c: lifecycle_state derives that state from the count of Algorithm 5.2 (decision
# D11). The step has no guard, nobody requests it, and nothing is written on chain.
# Central invariant: no path of this table leads from REVOKED or EXPIRED back to ACTIVE.
TRANSITION_POLICY = {
    "CREATED": ("PENDING_SIGNATURE", "REVOKED"),
    "PENDING_SIGNATURE": ("PENDING_TOKEN", "EXPIRED", "REVOKED"),                  # the threshold N is reached, or t > te
    # the token is confirmed, or t > te
    "PENDING_TOKEN": ("PENDING_SIGNATURE", "NOT_STARTED", "ACTIVE", "SUSPENDED", "EXPIRED", "REVOKED"),
    "NOT_STARTED": ("PENDING_SIGNATURE", "ACTIVE", "SUSPENDED", "REVOKED"),        # the window opens
    "ACTIVE": ("PENDING_SIGNATURE", "SUSPENDED", "EXPIRED", "REVOKED"),
    "SUSPENDED": ("PENDING_SIGNATURE", "ACTIVE", "EXPIRED", "REVOKED"),            # the trigger or the transition is met
    "EXPIRED": ("REVOKED",),                                                       # an expired consent can still be revoked
    "REVOKED": (),                                                                 # revocation is irreversible
}


def transition_allowed(old, new):
    """Transition policy check (Algorithm 6.2, lines 16 to 20): may a consent move from `old` to `new` in one step?"""
    return new in TRANSITION_POLICY.get(old, ())


def state_reachable(old, new):
    """`new` is `old` itself or can be reached from it through permitted transitions. Used to compare the recorded
    state of a consent with the state derived now, because several steps may lie between two evaluations."""
    seen, todo = {old}, [old]
    while todo:
        for s in TRANSITION_POLICY.get(todo.pop(), ()):
            if s not in seen:
                seen.add(s)
                todo.append(s)
    return new in seen


def reentry_refused(recorded, derived):
    """True when the consent was recorded as EXPIRED or REVOKED and the state derived now is one that the policy
    does not let it reach. This is the check that no REVOKED or EXPIRED consent re-enters ACTIVE."""
    return recorded in TERMINAL_STATES and not state_reachable(recorded, derived)


# The setting that names ConsentSBTv4. With it a chain holds the tokens of the consents (on-chain mode).
ONCHAIN_SETTING = "CONTRACT_V4_ADDRESS"


def onchain_mode():
    """ConsentSBTv4 is configured. The setting is read, not the key of the signer, so that the application, the
    run tool and the read-only tools, which hold no key, derive the same state from the same record. A settings file
    that is there and could not be read (services/chain_settings) counts as configured: a token of the local ledger is
    then not taken for the token on chain (fail closed, decision F3)."""
    return chain_settings.problem() is not None or bool(os.environ.get(ONCHAIN_SETTING))


def chain_token_recorded(consent):
    """The record holds a token of ConsentSBTv4: an on-chain token number SBT-<n> with its per-consent address.
    Only a confirmed mint writes the two (the anchoring job on a receipt of status 1, or the lookup that finds the
    mint by the commitment of the record)."""
    token = str(getattr(consent, "token_id", None) or "")
    return token.startswith("SBT-") and token[4:].isdigit() and bool(getattr(consent, "token_address", None))


def token_confirmed(consent):
    """The token condition of the lifecycle (Algorithm 5.3, thesis Section 5.2.3). In on-chain mode the consent
    becomes ACTIVE when the receipt of its mint is confirmed: the local identifier that the Guardian screen records
    at the N-th approval is the record that the mint was submitted, and it does not issue the consent. Until the
    receipt is confirmed the consent stays PENDING_TOKEN, and a request is refused by VL. A raised, reverted or
    missing receipt leaves it there.
    Demo mode (no chain configured) keeps the rule of the build: no receipt can come, so the local identifier
    issues the consent. The older ConsentSBTv3 mode follows the same rule."""
    if not getattr(consent, "token_id", None):
        return False
    return chain_token_recorded(consent) or not onchain_mode()


def _local(moment):
    # the prototype compares local times without a zone, so a time that carries a zone is converted first
    return moment.astimezone().replace(tzinfo=None) if moment.tzinfo is not None else moment


# The reason recorded with an approval that is refused because the window of the consent has ended (decision D12).
APPROVAL_AFTER_WINDOW = "APPROVAL-AFTER-WINDOW"


def window_ended(consent, now=None):
    """The end te of the validity window has passed at `now` (t > te). From then a pending consent is EXPIRED
    (lifecycle_state), an approval is refused and recorded, and a mint that is not confirmed is not submitted again
    (decision D12, Chapter 6 point 9). At te itself the window is still open, as in VT. Raises ValueError when the end
    of the window cannot be read."""
    return _local(now or datetime.now()) > datetime.fromisoformat(consent.expiry_date)


def waiting_triggers(consent):
    """Conditional triggers of the consent that are not satisfied yet (Algorithm 6.3 sets `satisfied`).
    An entry that cannot be read counts as not satisfied."""
    return [t for t in (getattr(consent, "triggers", None) or [])
            if not (isinstance(t, dict) and t.get("satisfied") is True)]


def pending_transitions(consent, now=None):
    """Capacity transitions that are due at `now` and not executed yet. An entry whose due time cannot be read
    counts as pending."""
    now = _local(now or datetime.now())
    pending = []
    for t in (getattr(consent, "transitions", None) or []):
        if isinstance(t, dict) and t.get("done") is True:
            continue
        try:
            due = _local(datetime.fromisoformat(str(t["due"]))) <= now
        except Exception:
            due = True
        if due:
            pending.append(t)
    return pending


def suspension_codes(consent, now=None):
    """The deny codes of a SUSPENDED consent: AWAITING-TRIGGER, TRANSITION-PENDING, or both."""
    codes = []
    if waiting_triggers(consent):
        codes.append(DENY_AWAITING_TRIGGER)
    if pending_transitions(consent, now):
        codes.append(DENY_TRANSITION_PENDING)
    return codes


def state_conditions(consent, state, now=None):
    """The conditions of VL in the code table (access_service.DENY_TABLE) that a lifecycle state fails: none for
    ACTIVE, the state itself for PENDING_SIGNATURE, PENDING_TOKEN, NOT_STARTED, EXPIRED and REVOKED, the trigger and
    the transition rows for SUSPENDED (one or both, in that order), and UNREADABLE for a state that cannot be derived
    (None) or that the table does not know (fail closed)."""
    if state == "ACTIVE":
        return []
    if state == "SUSPENDED":
        conditions = (([VL_SUSPENDED_TRIGGER] if waiting_triggers(consent) else [])
                      + ([VL_SUSPENDED_TRANSITION] if pending_transitions(consent, now) else []))
        return conditions or [UNREADABLE]
    return [state] if state in table_conditions("VL") else [UNREADABLE]


def lifecycle_state(consent, now=None, count=None):
    """The consent's lifecycle state at `now`, without changing the consent (used by VL).
    The state is derived from the approvals of members of G that verify over the current commitment c, the token
    identifier, the revocation flag, the triggers, the transitions and the time (thesis Section 6.4.1). In on-chain
    mode the token counts once the receipt of its mint is confirmed (token_confirmed). SUSPENDED is the state of a
    consent that would be ACTIVE and has a trigger that is not satisfied or a transition that is due and not done.
    A pending consent, PENDING_SIGNATURE or PENDING_TOKEN, is EXPIRED once the end te of its window has passed
    (decision D12): a consent that was not issued inside its window is never issued.
    The approvals are counted by Algorithm 5.2 (access_service.threshold_check, decisions D10 and D11): a consent whose
    recorded approvals no longer verify over the current c reads PENDING_SIGNATURE, whatever its record says, as a
    consent that never reached its threshold. `count` is that count when the caller has made it already (the decision
    function makes it for VA), so that VA and VL read the same approvals.
    The state recorded in the consent (written by evaluate_state) is read as well: a consent recorded as REVOKED
    or EXPIRED keeps that state, whatever its other fields say now. A consent without triggers and transitions
    and without such a record gets the same state as before, except a pending consent after te."""
    if getattr(consent, "revoked", False):
        return "REVOKED"
    recorded = getattr(consent, "state", None)
    # A consent recorded as REVOKED stays REVOKED even if its flag has been cleared, and a consent that was
    # replaced after a capacity transition (it has a successor) is retired in the same way.
    if recorded == "REVOKED" or getattr(consent, "successor_id", None):
        return "REVOKED"

    now = now or datetime.now()
    start = datetime.fromisoformat(consent.start_date)
    expiry = datetime.fromisoformat(consent.expiry_date)

    # The count of Algorithm 5.2: the distinct approvals of members of G that verify over the current c, against the
    # threshold N (k-of-n). Decision D12: the end of the window is tested for a pending consent as well. After te a
    # consent with fewer than N approvals, or with no confirmed token, is EXPIRED and is no longer waiting to be issued.
    if (count or threshold_check(consent))["result"] != APPROVAL_THRESHOLD_MET:
        state = "EXPIRED" if now > expiry else "PENDING_SIGNATURE"
    elif not token_confirmed(consent):
        # the threshold is met and no confirmed token is recorded: in on-chain mode this is the interval between
        # the N-th approval and the receipt of the mint, and the time after a failed mint
        state = "EXPIRED" if now > expiry else "PENDING_TOKEN"
    elif now < start:
        state = "NOT_STARTED"
    elif now > expiry:
        state = "EXPIRED"
    elif waiting_triggers(consent) or pending_transitions(consent, now):
        # the consent would be ACTIVE, but it waits on a trigger or on a capacity transition
        state = "SUSPENDED"
    else:
        state = "ACTIVE"

    # Invariant: no REVOKED or EXPIRED consent re-enters ACTIVE. A changed window or approval list does not
    # bring an expired consent back.
    if reentry_refused(recorded, state):
        return recorded
    return state


def evaluate_state(consent, now=None):
    consent.state = lifecycle_state(consent, now)
    return consent.state


def validate_lifecycle(consent, now=None, target=None, record=None):
    """Algorithm 6.2, temporal and lifecycle validation, with the transition check of lines 16 to 20.
    target=None validates a data access, which needs the window and the ACTIVE state. target=<state> validates a
    requested transition to that state against the transition policy. The check says whether the policy has the
    step from the current state to the target. It does not make the step: the state itself is always derived by
    lifecycle_state from the approvals, the token, the triggers, the transitions and the time.
    Returns the evidence of the check as a dict with VALID, result, state, deny_code and reason, and passes it to
    `record` when one is given (a callable that writes it to the audit ledger). The deny code is the first code that
    the table of Section 6.3.1 gives for the state and the window of this evaluation (decision D11): the code of the
    state stands before the code of the window, so a request before the start reports NOT-STARTED and one after the
    end EXPIRED; the window code follows in the list of the decision."""
    now = now or datetime.now()
    ev = {"consent_id": getattr(consent, "consent_id", None), "time": now.isoformat(),
          "operation": "ACCESS" if target is None else "TRANSITION", "target": target,
          "recorded_state": getattr(consent, "state", None), "state": None,
          "window": [getattr(consent, "start_date", None), getattr(consent, "expiry_date", None)],
          "revoked": bool(getattr(consent, "revoked", False)), "VALID": False, "result": "INVALID",
          "deny_code": None, "reason": None}

    def done(valid, code=None, reason=None):
        ev.update(VALID=valid, result="VALID" if valid else "INVALID", deny_code=code, reason=reason)
        if record is not None:
            record(ev)
        return ev

    # lines 1 to 5: the window. A transition is bound to the window only when it leads into ACTIVE or SUSPENDED.
    try:
        start, expiry = datetime.fromisoformat(consent.start_date), datetime.fromisoformat(consent.expiry_date)
        window = VT_BEFORE if now < start else VT_AFTER if now > expiry else None
        state = lifecycle_state(consent, now)
    except Exception:
        start = expiry = window = None
        state = "REVOKED" if getattr(consent, "revoked", False) or getattr(consent, "state", None) == "REVOKED" else None
    ev["state"] = state
    if target is not None and target not in LIFECYCLE_STATES:
        return done(False, DENY_TRANSITION_NOT_PERMITTED, f"unknown state {target}")
    if state is None and target != "REVOKED":
        return done(False, DENY_RECORD_INVALID, "the window cannot be read")
    # the codes of the table for this state and this window, in its order (VL before VT): the first one is reported
    codes = deny_codes({"VL": state_conditions(consent, state, now), "VT": [window] if window else []})
    code = codes[0] if codes else DENY_RECORD_INVALID
    if window and (target is None or target in ("ACTIVE", "SUSPENDED")):
        return done(False, code, "the time is outside the validity window")
    # lines 6 to 15: the state must permit the operation, and a revoked consent permits none
    if state == "REVOKED":
        return done(False, DENY_REVOKED, "the consent is revoked")
    if target is None:
        if state == "ACTIVE":
            return done(True)
        return done(False, code, f"the state {state} does not permit data access")
    # lines 16 to 20: the requested transition against the policy. Revocation is accepted from every state that
    # is not REVOKED, also for a consent whose window cannot be read, because it only narrows access.
    if not (transition_allowed(state, target) or (state is None and target == "REVOKED")):
        return done(False, DENY_TRANSITION_NOT_PERMITTED, f"the policy does not permit {state} -> {target}")
    return done(True)
