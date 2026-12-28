#!/usr/bin/env python3
"""Build a single planner request from a public STEP_INPUT using the selected version."""
import argparse
from pathlib import Path
import sys
sys.dont_write_bytecode = True
from ask_gate import ready_action, with_ask_gate
from r16_public import PublicRequestBuilder as FrozenBuilder
from transport import atomic, read, require, wire

MODES = ("bound_header","terminal_count","ask_guard")

class PublicRequestBuilder(FrozenBuilder):
    def build(self, state, *, mode="ask_guard", bind_header=True):
        require(mode in MODES, "Unknown planner mode")
        parent = super().build(state, mode="bound_header" if mode=="ask_guard" else mode, bind_header=bind_header)
        return with_ask_gate(parent, ready_action(state,self.shared)) if mode=="ask_guard" else parent

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project",required=True,type=Path)
    parser.add_argument("--state",required=True,type=Path)
    parser.add_argument("--output",type=Path)
    parser.add_argument("--mode",choices=MODES,default="ask_guard")
    args=parser.parse_args()
    payload=wire(PublicRequestBuilder(args.project).build(read(args.state),mode=args.mode))
    if args.output:atomic(args.output,payload)
    else:sys.stdout.buffer.write(payload)

if __name__=="__main__": main()
