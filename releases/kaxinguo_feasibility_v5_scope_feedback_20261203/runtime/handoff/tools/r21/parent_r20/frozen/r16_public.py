#!/usr/bin/env python3
"""Render R16 restricted delivery, frozen R15 broad delivery or the R14 parent from one public state."""
import argparse
from pathlib import Path
import sys
sys.dont_write_bytecode = True
from baseline import HERE
from delivery import answered_event, with_delivery_note
from r14_public import PublicRequestBuilder as FrozenPlanner
from terminal_count import terminal_count_event
from transport import atomic, digest, read, require, wire

ARMS = ("bound_header", "delivery_note", "terminal_count")


class PublicRequestBuilder(FrozenPlanner):
    def __init__(self, project):
        super().__init__(project)
        checks = read(HERE / "KIT_SHA256.json")
        for name in ("r14_public.py", "delivery.py", "terminal_count.py"):
            require(digest((HERE / name).read_bytes()) == checks[name], "Changed public planner source")

    def build(self, state, *, mode="terminal_count", bind_header=True):
        require(mode in ARMS, "Unknown planner mode")
        parent = super().build(state, bind_header=bind_header)
        if mode == "bound_header":
            return parent
        event = answered_event(state) if mode == "delivery_note" else terminal_count_event(state, self.shared)
        return with_delivery_note(parent, event)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", required=True, type=Path)
    parser.add_argument("--state", required=True, type=Path)
    parser.add_argument("--output", type=Path)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--baseline", action="store_const", const="bound_header", dest="mode")
    group.add_argument("--broad", action="store_const", const="delivery_note", dest="mode")
    parser.set_defaults(mode="terminal_count")
    args = parser.parse_args()
    data = wire(PublicRequestBuilder(args.project).build(read(args.state), mode=args.mode))
    if args.output:
        atomic(args.output, data)
    else:
        sys.stdout.buffer.write(data)

if __name__ == "__main__":
    main()
