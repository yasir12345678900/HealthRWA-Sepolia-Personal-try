# Timings

Table 5.10, the local operations (decision D27). The final run does not measure them: they are measured on the machine of the measurement, from the repository root, on a clean tree at the tagged commit of the run (git status --short --untracked-files=no shows nothing), so that the build line of the file reads 'build <commit>' without 'with N tracked files changed':

    python3 tools/measure_local_timing.py --out evidence/final_run_2026-12-26_sepolia/timings/metrics_local.json

It makes 1,000 trials of each operation and reports the median, the mean, the minimum and the maximum, with the machine (processor, cores, memory, operating system, Python and Node). When the consent of the store has no approval signature or a row of Table 5.10 is missing, it stops with exit code 1 and the line 'The measurement stopped: ...' on its standard error, and writes no file: that is a failed step, to be made again.
State of this folder: not measured yet: run the command of timings/README.md on the machine of the measurement.

The same command times the request path without a chain with the decision-rule proof made on the keys of zk/build and verified locally, with no transaction (request_path_with_decision_proof_s, set beside the request path of the run, ../chain/request_path.csv, in Section 7.6.2; decisions D22 and D27). It is measured with the key of the run in zk/build, whose sha256 is that of ../setup/zkey.sha256, as Table 7.5 below. Without the build of the decision circuit in zk/build it stops in the same way and writes no file.

Table 7.5, the proving and verification times (decision D27). The final run does not measure them either: they are measured on the machine of the measurement, from the repository root, on a clean tree at the tagged commit of the run, with the key of the run in zk/build, whose sha256 is that of ../setup/zkey.sha256:

    python3 tools/measure_proof_timing.py --out evidence/final_run_2026-12-26_sepolia/timings/proof_timing.json

Besides the key of the run at depth 16 it needs the two circuits that keep development keys, the one-predicate baseline and depth 8 (its docstring names their builds). Without one of them it stops with exit code 1 and the line 'The measurement stopped: ...', and writes no file.
State of this folder: not measured yet: run the command above on the machine of the measurement.

The submit-to-confirmation time of every mint, revoke and verification of this run (Chapter 5, point 11): the closing made it, after the export of the chain, into submit_confirmation.json. The same command again:

    python3 tools/submit_confirmation.py evidence/final_run_2026-12-26_sepolia --out evidence/final_run_2026-12-26_sepolia/timings/submit_confirmation.json

The gas of the mints and revokes of this run in their order, at tree depths 16 and 8 on the in-memory chain (decision D28): the closing made it into gas_depth.json from gas_sequence.json; the receipt gas of the same transactions on this chain is gas_of_the_run.json. In gas_depth.json the parts of breakdown have the prices from before the network upgrade of 6 October 2026, and those of at_sepolia_prices the prices of Sepolia since it, with the difference from the receipt. The same command again:

    python3 tools/measure_gas_depth.py --sequence evidence/final_run_2026-12-26_sepolia/timings/gas_sequence.json --out evidence/final_run_2026-12-26_sepolia/timings/gas_depth.json

The gas, the fee and the latency of every transaction of this run are in ../chain/receipts.csv, and the submit and confirm times of every mint in ../chain/mints.json.
