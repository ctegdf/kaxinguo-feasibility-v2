"""Verify bundled public replay data byte-for-byte at field level against R24_RETURN.zip."""
import argparse
import csv
import gzip
import io
import json
from pathlib import Path
from zipfile import ZipFile

def check(archive,embedded):
    with ZipFile(archive) as z:
        rows=csv.DictReader(io.StringIO(z.read('report/full/analysis/cases.csv').decode('utf-8-sig')))
        splits={r['test_id']:r['split'] for r in rows}
        observations=[];focus={}
        for name in sorted(z.namelist()):
            if not name.startswith('arms/') or '/public_packets/' not in name or not name.endswith('.json'): continue
            packet=json.loads(z.read(name));arm=name.split('/')[1];cid=packet['test_id']
            for t in packet['turns']:
                proposal=t['proposal'] or {};state=t['public_state']
                if proposal.get('skill')=='OBSERVE':
                    observations.append([arm,cid,splits[cid],t['turn'],proposal['args'],state['robot_state']['current_location_id'],state['events']])
            if cid=='S05-02':focus[arm]=packet
    rebuilt=dict(cases_by_split={k:sorted(x for x in splits if splits[x]==k) for k in sorted(set(splits.values()))},records=observations,focus_packets=focus)
    if rebuilt!=json.loads(gzip.decompress(embedded.read_bytes())): raise ValueError('public archive and bundled inputs differ')
    print('Matching public archive, {} recorded OBSERVE turns.'.format(len(observations)))
if __name__=='__main__':
    ap=argparse.ArgumentParser(description=__doc__);ap.add_argument('--return-zip',required=True,type=Path)
    check(ap.parse_args().return_zip,Path(__file__).with_name('replay_inputs.json.gz'))
