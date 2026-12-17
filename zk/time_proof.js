// node zk/time_proof.js <circuit name> <runs> '<circuit inputs as JSON>'
// Proving and verification times in ONE process, with the keys loaded once (Chapter 7, point 12; decision D27), so that the
// start-up of a process and the proof are reported apart. tools/measure_proof_timing.py runs it beside the measurement made
// as the application makes a proof, one process for each proof (services/zk_decision_service.run_prover, prove_decision.js).
// Each stage is timed with performance.now(), in milliseconds:
//   node_start    from the start of this process (performance.timeOrigin) to the first line of this script: node and V8
//                 started and this file loaded. Once.
//   load_snarkjs  require("snarkjs") with its dependencies, among them the witness calculator of circom_runtime and the
//                 field library of ffjavascript that snarkjs itself uses. Once.
//   load_keys     the wasm of the circuit, its proving key (zkey) and its verification key read from zk/build into memory,
//                 and the wasm compiled into the witness calculator, as snarkjs wtns.calculate compiles it. Once.
//   witness       the witness of the inputs computed by that calculator, as snarkjs wtns.calculate computes it, but without
//                 reading and compiling the wasm again. Each run.
//   prove         snarkjs groth16.prove on the zkey and the witness held in memory (the zkey's sections are parsed in each
//                 run, as groth16.prove does). Each run.
//   verify        snarkjs groth16.verify of the proof with the verification key, as verify_decision.js checks it. Each run.
// The first run is reported apart (first_run): it also builds the BN254 curve of ffjavascript and its worker threads, which
// the process keeps for every later run (later_runs). The same inputs are used in every run; each proof still differs by
// the random values of the prover. A proof that does not verify gives no time: the script fails with TIMING_FAILED.
// Prints one JSON object: {circuit, runs, node_start_ms, load_snarkjs_ms, load_keys_ms, first_run: {witness_ms, prove_ms,
// verify_ms}, later_runs: {witness_ms: [...], prove_ms: [...], verify_ms: [...]}}.
const nodeStart = performance.now();
const path = require("path"), fs = require("fs");
(async () => {
  const name = process.argv[2], runs = Number(process.argv[3]);
  // only the circuits that zk/build_zk.sh and zk/build_decision.sh make, so no other path is read
  if (!/^(consent_validity|halah_decision(_d[0-9]+)?)$/.test(name || "")) throw new Error("unknown circuit " + name);
  if (!Number.isInteger(runs) || runs < 1) throw new Error("runs must be a whole number of at least 1");
  const b = path.join(__dirname, "build");
  const files = name === "consent_validity"
    ? { wasm: "consent_validity_js/consent_validity.wasm", zkey: "consent_validity.zkey", vkey: "verification_key.json" }
    : { wasm: path.join(name + "_js", name + ".wasm"), zkey: name + ".zkey", vkey: name + "_verification_key.json" };

  let t = performance.now();
  const snarkjs = require("snarkjs");
  const ofSnarkjs = (m) => require(require.resolve(m, { paths: [path.dirname(require.resolve("snarkjs"))] }));
  const { WitnessCalculatorBuilder } = ofSnarkjs("circom_runtime"), { unstringifyBigInts } = ofSnarkjs("ffjavascript").utils;
  const loadSnarkjs = performance.now() - t;

  t = performance.now();
  const wasm = new Uint8Array(fs.readFileSync(path.join(b, files.wasm)));
  const zkey = { type: "mem", data: new Uint8Array(fs.readFileSync(path.join(b, files.zkey))) };
  const vkey = JSON.parse(fs.readFileSync(path.join(b, files.vkey), "utf8"));
  const calculator = await WitnessCalculatorBuilder(wasm);
  const loadKeys = performance.now() - t;
  if (calculator.circom_version() === 1) throw new Error("a wasm of circom 1 is not timed");

  const input = unstringifyBigInts(JSON.parse(process.argv[4]));
  const later = { witness_ms: [], prove_ms: [], verify_ms: [] };
  let first;
  for (let run = 0; run < runs; run++) {
    t = performance.now();
    const wtns = { type: "mem", data: await calculator.calculateWTNSBin(input) };
    const witness = performance.now() - t;
    t = performance.now();
    const { proof, publicSignals } = await snarkjs.groth16.prove(zkey, wtns);
    const prove = performance.now() - t;
    t = performance.now();
    const ok = publicSignals.length === vkey.nPublic && await snarkjs.groth16.verify(vkey, publicSignals, proof);
    const verify = performance.now() - t;
    if (ok !== true) throw new Error("the proof of run " + (run + 1) + " does not verify");
    if (run === 0) first = { witness_ms: witness, prove_ms: prove, verify_ms: verify };
    else { later.witness_ms.push(witness); later.prove_ms.push(prove); later.verify_ms.push(verify); }
  }
  const out = { circuit: name, runs, node_start_ms: nodeStart, load_snarkjs_ms: loadSnarkjs, load_keys_ms: loadKeys,
                first_run: first, later_runs: later };
  process.stdout.write(JSON.stringify(out) + "\n", () => process.exit(0));
})().catch(e => { console.error("TIMING_FAILED " + e.message); process.exit(1); });
