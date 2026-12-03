"""Use the project's frozen native S00 harness for one R3b arm, with injectable wire storage."""
from contextlib import contextmanager
from copy import deepcopy
import csv
import importlib.util
import json
from pathlib import Path
import shutil
import sys
from tempfile import TemporaryDirectory

from transport import digest, read, require, wire

HERE=Path(__file__).resolve().parent
BATCH=Path("02_全量测评结果/20261111_V5_r4_P05_fixed294")
S00=Path("01_数据集与评测环境/S00范围适配源")
ARM="r3b"
RUN_ID="R6-R3b-fixed294-v1"
PARENT_HASH="eb41b429591e11c3fcfad8ecd6249207c82f7d627a9dd629dcfda4fec8478022"


def csv_rows(path):
    with path.open(encoding="utf-8-sig",newline="") as f:
        return list(csv.DictReader(f))


def canonical(value):
    return json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(",",":")).encode()


def compact_error(error):
    return {k:error.get(k) for k in ("phase","type","message")} if error else None


def evidence_view(trace):
    """Equality ignores wall clock and provider IDs; includes every task decision and receipt."""
    turns=[]
    for t in trace["turns"]:
        fields=("turn","input","finish_reason","output","decision","feedback","next_input","timing")
        item={k:t.get(k) for k in fields}
        if item["output"] is None:
            envelope=t.get("raw_model_response") or {}
            choices=envelope.get("choices") or [{}]
            item["unparsed_content"]=choices[0].get("message",{}).get("content")
        item["error"]=compact_error(t.get("error"))
        turns.append(item)
    fields=("test_id","fixture_sha256","initial_context","instruction","outcome","classification",
            "final_state","trace","score","unexecuted_suffix_scored")
    data={k:trace.get(k) for k in fields}
    data["turns"]=turns
    if trace.get("outcome")=="SCORING_ERROR":
        data["scoring_error"]=compact_error(trace.get("error"))
    return data


def first_action(evidence, number):
    if number is None:
        return "UNLOCATED"
    item=evidence["turns"][number-1]
    decision=item["decision"] or item["output"] or {}
    if not isinstance(decision,dict):
        return "INVALID_OUTPUT"
    return str(decision.get("skill") or decision.get("decision") or "INVALID_OUTPUT")


class RawReply:
    status=200
    headers={"Content-Type":"application/json"}
    def __init__(self,raw):
        self.raw=raw
    def __enter__(self):
        return self
    def __exit__(self,*args):
        return False
    def read(self):
        return self.raw


class NativeBridge:
    def __init__(self,cid,exchange):
        self.cid,self.exchange=cid,exchange
        self.turn=0
        self.failure=None
    def open(self,request,timeout=None):
        self.turn+=1
        try:
            raw=self.exchange(self.cid,self.turn,request.data)
        except Exception as exc:
            self.failure=exc
            raise
        return RawReply(raw)


class Runtime:
    def __init__(self,project,harness,registration,endpoint):
        self.project,self.batch,self.h,self.reg=project,project/BATCH,harness,registration
        configs=self.batch/"configs"
        self.base_cfg=read(configs/"run_config.json")
        self.cfg={**self.base_cfg,"run_id":RUN_ID,"endpoint":(endpoint or self.base_cfg["endpoint"]).rstrip("/")}
        self.shared=read(configs/"shared_context.json")
        self.fixtures=read(configs/"private_fixtures.json")
        self.system=(HERE/"parent.system.txt").read_bytes().decode()
        self.p05=(configs/"P05.actual_system.txt").read_bytes().decode()
        require(digest(self.system.encode())==PARENT_HASH==registration["parent_system_sha256"],"R3b system changed")
        require(self.cfg["temperature"]==0 and self.cfg["thinking"] is False and self.cfg["max_tokens"]==2048
                and self.cfg["max_decisions"]==40,"Archive config differs")
        schedule=registration["schedule"];pilot=registration["pilot"]
        require(len(set(schedule))==len(schedule)==294 and len(pilot)==48 and schedule[:48]==pilot
                and set(schedule)==set(self.base_cfg["ids"])==set(self.fixtures),"Scope mismatch")
        require(all("legacy_source" in case for case in self.fixtures.values()),"Unregistered environment type")
        self.first={cid:read(configs/f"first_requests/P05/{cid}.json") for cid in schedule}
        self.metadata={x["test_id"]:x for x in csv_rows(self.batch/"preregister/observation_obligations.csv") if x["scope_status"]=="IN_SCOPE"}
        require(self.metadata.keys()==self.fixtures.keys(),"Official scope differs")
        require(all(self.metadata[c]["split"]=="development" for c in pilot)
                and len({(self.metadata[c]["main_category"],self.metadata[c]["family"]) for c in pilot})==48,
                "Diagnostic scope changed")
        self.manifest={"experiment":RUN_ID,"model":self.cfg["model"],"checkpoint":self.cfg["model_checkpoint"],
                       "endpoint":self.cfg["endpoint"],"temperature":0,"thinking":False,"max_tokens":2048,"max_decisions":40,
                       "parent_system_sha256":PARENT_HASH,"arm":ARM,"pilot":pilot,"schedule":schedule,
                       "registration_sha256":digest((HERE/"registration.json").read_bytes()),
                       "kit_sha256":digest((HERE/"KIT_SHA256.json").read_bytes())}
        self.h.expected_first_request=lambda cfg,arm,cid:self.first_request(cid,self.system if arm==ARM else self.p05)

    def first_request(self,cid,system):
        req=deepcopy(self.first[cid]);req["messages"][0]["content"]=system
        return req

    def verify_first_requests(self):
        from unified_schema import definitions,document
        require(self.h.F.profile_context(self.h.F.PROFILE)==self.shared and
                document(definitions(self.shared),"step_output")==read(self.batch/"configs/strict_schema.json"),
                "Native profile or output schema differs")
        transport=read(self.batch/"configs/transport_schema.json")
        for cid in self.reg["schedule"]:
            context,env_shared,_=self.h.context_for(self.fixtures[cid])
            parent=self.h.make_request(context,env_shared,self.cfg,self.system)
            require(parent["structured_outputs"]["json"]==transport and parent==self.first_request(cid,self.system)
                    and self.h.make_request(context,env_shared,self.cfg,self.p05)==self.first[cid],f"{cid}: native input differs")

    def episode(self,cid,exchange,archived_parent=False):
        h=self.h
        arm="P05" if archived_parent else ARM
        system=self.p05 if archived_parent else self.system
        cfg=self.base_cfg if archived_parent else self.cfg
        bridge=NativeBridge(cid,exchange)
        # The native harness sees one fresh episode. The outer wire store owns all resumption and receipts.
        with TemporaryDirectory(prefix="r6-native-episode-") as tmp:
            h.RUN=Path(tmp);h.STOP_REQUESTS.clear()
            try:
                trace=h.run_arm(arm,cid,self.fixtures[cid],cfg,self.shared,system,bridge)
            except h.SystemicPause:
                if bridge.failure is not None:
                    raise bridge.failure
                raise
            finally:
                h.STOP_REQUESTS.clear()
        require(bridge.turn==trace["model_calls"]==len(trace["turns"]) and not trace["is_mock"]
                and trace["unexecuted_suffix_scored"] is False,"Invalid closed-loop accounting")
        return trace


@contextmanager
def runtime(project,endpoint=None):
    project=project.resolve()
    hashes=read(HERE/"KIT_SHA256.json")
    for n,h in hashes.items():
        require(digest((HERE/n).read_bytes())==h,f"Changed kit file: {n}")
    reg=read(HERE/"registration.json")
    for n,h in reg["project_files"].items():
        require(digest((project/n).read_bytes())==h,f"Changed archived source: {n}")
    batch=project/BATCH
    frozen=read(project/reg["provenance"]["freeze"])["frozen_files"]
    needed=["scripts/harness.py","configs/run_config.json","configs/private_fixtures.json","configs/shared_context.json",
            "configs/strict_schema.json","configs/transport_schema.json","configs/P05.actual_system.txt",
            "preregister/observation_obligations.csv","preregister/review_protocol.md"]
    needed += [f"configs/first_requests/P05/{cid}.json" for cid in reg["schedule"]]
    for n in needed:
        require(digest((batch/n).read_bytes())==frozen[n],f"Frozen project input changed: {n}")
    sys.path.insert(0,str(project/S00/"运行代码与说明"))
    with TemporaryDirectory(prefix="r6-native-runtime-") as tmp:
        script=Path(tmp)/"batch/scripts/harness.py"
        adapter=Path(tmp)/"P05_conditional_example_r1/scripts/p05.py"
        script.parent.mkdir(parents=True);adapter.parent.mkdir(parents=True)
        shutil.copyfile(batch/"scripts/harness.py",script);shutil.copyfile(HERE/"runtime_adapter.py",adapter)
        spec=importlib.util.spec_from_file_location("r6_original_harness",script)
        h=importlib.util.module_from_spec(spec);spec.loader.exec_module(h)
        yield Runtime(project,h,reg,endpoint)
