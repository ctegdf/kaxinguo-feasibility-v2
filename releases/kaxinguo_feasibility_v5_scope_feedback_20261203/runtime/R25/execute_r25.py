"""Execute or resume the eight registered R25 comparisons on the original model services."""
import json
from pathlib import Path

from experiment_r25 import HERE, INPUTS, MODELS, marker
from baseline import evidence_view
from review import packet
from run_full import lock
from run_r22 import check_endpoint, counts_for, record_status, save_identical, stores_for
from transport import atomic, require, save


def run(exp, root, models=MODELS, *, factory=None, verbose=True):
    """A repeated run verifies completed steps and submits only missing calls."""
    require(models and set(models) <= set(MODELS), "Unknown model selection")
    require(factory is None or exp.synthetic, "Test services require a synthetic manifest")
    root = Path(root)
    with lock(root, exp.manifest, create=True):
        key = lane = None
        try:
            for name in (*INPUTS, "KIT_SHA256.json", "REVIEW.md"):
                source = HERE / name
                if source.is_file():
                    atomic(root / "inputs" / name, source.read_bytes())
            stores = stores_for(exp, root, live=True, factory=factory)
            seen = {}

            def register_id(rid, owner):
                require(rid not in exp.prior_ids and (exp.synthetic or not rid.startswith("synthetic-")),
                        f"Historical or synthetic response ID: {owner}")
                require(seen.setdefault(rid, owner) == owner, f"Duplicate response ID: {owner}")

            for arm, store in stores.items():
                for rid, (cid, turn) in store.response_ids.items():
                    register_id(rid, (arm, cid, turn))
            selected = [(k, arm) for k, arm in exp.schedule if exp.lanes[arm]["model_key"] in models]
            for arm, store in stores.items():
                if any(lane_id == arm and not (store.root / "cases" / f"{k}.json").is_file()
                       for k, lane_id in selected):
                    check_endpoint(store)
            for i, (key, lane) in enumerate(selected, 1):
                store = stores[lane]

                def fetch(cid, turn, payload):
                    raw = store.fetch(cid, turn, payload)
                    register_id(json.loads(raw)["id"], (lane, cid, turn))
                    return raw

                def interrupted(native):
                    public = packet(evidence_view(native))
                    public.update(paused_at_turn=native.get("paused_at_turn"), current_context=native.get("current_context"))
                    save(store.root / "interruptions" / key / f"{native.get('paused_at_turn', 0):02d}.json", public)

                trace = exp.episode(key, lane, fetch, on_interrupted=interrupted)
                store.require_no_suffix(key, len(trace["turns"]))
                save_identical(store.root / "public_packets" / f"{key}.json", packet(evidence_view(trace)))
                save_identical(store.root / "cases" / f"{key}.json", marker(trace))
                if verbose:
                    print(f'{i}/{len(selected)} {lane} {key} {len(trace["turns"])} calls', flush=True)
            counts = counts_for(exp, root)
            complete = all(counts[arm] == len(keys) for arm, keys in exp.lane_ids.items())
            record_status(exp, root, "COMPLETE" if complete else "PARTIAL", selected_models=list(models))
        except (Exception, KeyboardInterrupt) as exc:
            record_status(exp, root, "STOPPED", test_id=key, lane=lane, reason=f"{type(exc).__name__}: {exc}")
            raise
