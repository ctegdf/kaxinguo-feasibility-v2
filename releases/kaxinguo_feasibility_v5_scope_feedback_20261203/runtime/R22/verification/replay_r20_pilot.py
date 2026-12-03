"""Replay archived responses into the R22 baseline and check R20's public evidence hash."""
import csv
import json
from pathlib import Path, PurePosixPath
import sys
import tarfile
from collections import Counter

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))
from experiment_r22 import Experiment, HANDOFF, runtime
from baseline import evidence_view
from review import packet, packet_id
from transport import require


def main():
    ids = set(json.loads((HERE / 'registration.json').read_bytes())['pilot_ids'])
    archive = HANDOFF / 'evidence/R20_RETURN.tar.xz'
    items = {}
    with tarfile.open(archive, 'r|xz') as tar:
        for member in tar:
            parts = PurePosixPath(member.name).parts
            if len(parts) != 6 or parts[0] != 'arms' or parts[2] != 'wire' or parts[3] not in ids:
                continue
            if parts[5] in {'request.json', 'response.raw'}:
                key = (parts[1], parts[3], int(parts[4]), parts[5])
                require(key not in items, 'Duplicate historical receipt')
                items[key] = tar.extractfile(member).read()

    with (HANDOFF / 'evidence/R20_AUDIT/R20_case_verdicts.csv').open(encoding='utf-8-sig', newline='') as f:
        adjudications = {(r['model'], r['test_id']): r['evidence_sha256'] for r in csv.DictReader(f)}
    cells, calls = Counter(), Counter()
    with runtime(HANDOFF / 'project') as rt:
        exp = Experiment(rt)
        for cid, lane in exp.pilot_schedule:
            model = exp.lanes[lane]['model_key']
            if exp.lanes[lane]['variant'] != 'base':
                continue

            def archived(key, turn, payload):
                require(items[model, key, turn, 'request.json'] == payload, 'Request differs from R20')
                calls[model] += 1
                return items[model, key, turn, 'response.raw']

            trace = exp.episode(cid, lane, archived)
            require(packet_id(packet(evidence_view(trace))) == adjudications[model, cid],
                    f'Historical public trajectory differs: {model}/{cid}')
            cells[model] += 1

    require(sum(cells.values()) == 2 * len(ids) and sum(calls.values()) * 2 == len(items),
            'Incomplete historical replay')
    print(json.dumps(dict(source='R20 base only', historical_episodes=cells, archived_responses=calls,
                          all_public_packet_hashes_match=True, new_model_calls=0), indent=2))


if __name__ == '__main__':
    main()
