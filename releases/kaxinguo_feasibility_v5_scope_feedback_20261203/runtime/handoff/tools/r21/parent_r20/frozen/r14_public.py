#!/usr/bin/env python3
"""Build the exact candidate /chat/completions request from a public V5 step state."""
import argparse
from pathlib import Path
import sys

sys.dont_write_bytecode = True
from header_schema import with_public_header
from baseline import BATCH, HERE, S00, PARENT_HASH
from observation_recovery import recovery_details, with_recovery_note
from region_schema import bounded_schema, view_vocabulary
from follow_policy import with_follow_rule
from follow_slots import active_slots, with_slots
from transport import atomic, digest, read, require, wire
from prompt import ANCHOR, SLOTS

class PublicRequestBuilder:
    """Only public configuration and the original S00 runtime are needed for this entry point."""
    def __init__(self, project):
        checks = read(HERE / "KIT_SHA256.json")
        for name in ("parent.system.txt", "prompt.py", "public_source.json", "region_schema.py", "observation_recovery.py", "render_request.py", "follow_policy.py", "follow_slots.py", "header_schema.py"):
            require(digest((HERE/name).read_bytes()) == checks[name], "Changed public planner source")
        src=project/S00/"运行代码与说明"
        sys.path.insert(0,str(src))
        from unified_runtime import make_request
        from unified_schema import validate
        self.make_request, self.validate = make_request, validate
        cfgdir = project/BATCH/"configs"
        self.cfg = read(cfgdir/"run_config.json")
        self.shared = read(cfgdir/"shared_context.json")
        self.original = read(cfgdir/"transport_schema.json")
        # Only metadata/provenance; no test instructions, results or private environment are read.
        public_hashes = read(HERE/"public_source.json")
        require(digest((cfgdir/"shared_context.json").read_bytes())==public_hashes["shared_context_sha256"]
                and digest((cfgdir/"transport_schema.json").read_bytes())==public_hashes["schema_sha256"],
                "Public profile differs from the registered version")
        require((self.cfg["model"],self.cfg["temperature"],self.cfg["thinking"],self.cfg["max_tokens"])==
                (public_hashes["model"],0,False,2048),"Planner config differs")
        self.schema = bounded_schema(self.original,view_vocabulary(self.shared))
        text = (HERE/"parent.system.txt").read_bytes()
        require(digest(text)==PARENT_HASH and text.decode().count(ANCHOR)==1,"Frozen base prompt changed")
        self.system = with_follow_rule(text.decode().replace(ANCHOR,ANCHOR+"\n"+SLOTS))

    def build(self, state, *, bind_header=True):
        self.validate("step_input",state,self.shared)
        req=self.make_request(state,self.shared,self.cfg["model"],self.cfg["max_tokens"],"http")
        req["messages"][0]["content"]=self.system
        req["temperature"]=self.cfg["temperature"]
        req["chat_template_kwargs"]={**req.get("chat_template_kwargs",{}),"enable_thinking":self.cfg["thinking"]}
        require(req["structured_outputs"]=={"json":self.original},"Native public schema changed")
        req=with_recovery_note(req,recovery_details(state,self.shared))
        base = {**req,"structured_outputs":{"json":self.schema}}
        parent = with_slots(base, active_slots(state,self.shared))
        return with_public_header(parent,state) if bind_header else parent

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--project",required=True,type=Path)
    p.add_argument("--state",required=True,type=Path,help="Native public STEP_INPUT JSON")
    p.add_argument("--output",type=Path,help="Exact wire JSON; defaults to stdout")
    p.add_argument("--baseline",action="store_true",help="Use the byte-identical R12 public_slots planner")
    a=p.parse_args()
    packet=PublicRequestBuilder(a.project).build(read(a.state),bind_header=not a.baseline)
    data=wire(packet)
    if a.output:
        atomic(a.output,data)
    else:
        sys.stdout.buffer.write(data)

if __name__=="__main__":
    main()
