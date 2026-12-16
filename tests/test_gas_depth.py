"""tools/measure_gas_depth.py (decision D28): the gas of the mint and the revoke at tree depths 16 and 8 on the in-memory
chain, with its breakdown. The test runs the tool on a short sequence and checks that the file holds the fields the
thesis tables are filled from. No gas value is asserted: the figures are what the tool measures."""
import json
import os
import subprocess
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOL = os.path.join(ROOT, "tools", "measure_gas_depth.py")
ABI_DIR = os.path.join(ROOT, "blockchain", "abi")


def test_gas_depth_tool_writes_the_gas_of_each_step_at_each_depth(tmp_path):
    pytest.importorskip("eth_tester", reason="eth-tester not installed")
    with open(os.path.join(ABI_DIR, "ConsentTreeVectors.json")) as f:
        vectors = json.load(f)["sequence"][:7]                        # 5 mints, then the revokes of tokens 2 and 1
    steps = [{"op": "mint"} if s["op"] == "mint" else {"op": "revoke", "tokenId": s["tokenId"]} for s in vectors]
    sequence, out = tmp_path / "sequence.json", tmp_path / "gas_depth.json"
    sequence.write_text(json.dumps(steps))
    done = subprocess.run([sys.executable, TOOL, "--sequence", str(sequence), "--out", str(out)], cwd=ROOT,
                          capture_output=True, text=True, timeout=600)
    assert done.returncode == 0, done.stderr
    r = json.loads(out.read_text())

    # depth 8 is measured whenever its artefact is built (tools/compile_v4.js); it is committed beside depth 16
    depths = [16, 8] if os.path.exists(os.path.join(ABI_DIR, "ConsentSBTv4_d8.json")) else [16]
    assert r["depths"] == depths and set(r["artefacts"]) == {str(d) for d in depths}
    assert r["not_measured"] == ({} if depths == [16, 8] else {"8": r["not_measured"]["8"]})
    assert r["chain"]["kind"].startswith("in-memory") and r["chain"]["evm"].startswith("py-evm")
    assert r["sequence"]["steps"] == steps and (r["sequence"]["mints"], r["sequence"]["revokes"]) == (5, 2)
    for field in ("receipt_gas", "intrinsic", "execution", "method"):
        assert field in r["poseidon_call"]
    assert r["hash_calls"] == {str(d): {"mint": d, "revoke": d} for d in depths}
    assert set(r["method"]) == {"gas", "hash_calls", "breakdown", "difference", "poseidon_call"}
    assert "sepolia" in r["trace"] and "available_here" in r["trace"]

    assert [(o["step"], o["op"], o["tokenId"]) for o in r["operations"]] == [(n, s["op"], s["tokenId"]) for n, s in enumerate(vectors, 1)]
    for o, expected in zip(r["operations"], vectors):
        for d in depths:
            m = o[str(d)]
            assert isinstance(m["gas"], int) and m["gas"] > 0 and m["hash_calls"] == d and m["roots_match_offchain"] is True
            b = m["breakdown"]
            for field in ("intrinsic", "execution", "refund_or_floor", "poseidon_execution", "poseidon_call_cost",
                          "storage_writes", "storage_writes_by_variable", "storage_reads", "events", "memory", "other",
                          "tree_update", "token_storage_writes"):
                assert field in b
            assert b["receipt_gas"] == m["gas"] and b["reconciled"] is True and "unlabelled_writes" not in b
        # at depth 16 the roots are those that circomlibjs computed for ConsentTreeVectors.json
        assert (o["16"]["consent_root"], o["16"]["revocation_root"]) == (expected["consentRoot"], expected["revocationRoot"])
        if depths == [16, 8]:
            assert o["difference_16_minus_8"] == o["16"]["gas"] - o["8"]["gas"]
            assert o["difference_per_level"] == o["difference_16_minus_8"] / 8
    for d in depths:
        for op, n in (("mint", 5), ("revoke", 2)):
            s = r["summary"][str(d)][op]
            assert s["n"] == n and s["minimum"] <= s["median"] <= s["maximum"] and s["first"] == s["all_in_order"][0]
    if depths == [16, 8]:
        assert set(r["summary"]["difference_16_minus_8"]) == {"mint", "revoke"}
