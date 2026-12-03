"""Production request entry point using the same candidate as the experiment."""
import argparse
from pathlib import Path
import sys

sys.dont_write_bytecode = True
from prompt_r25 import apply
from planner_r21 import Planner as FrozenPlanner
from transport import atomic, read, wire


class Planner:
    def __init__(self, project, **options):
        self.base = FrozenPlanner(project, **options)

    def build(self, state, *, model="qwen36", variant="delivery_r25"):
        if variant not in ("base", "delivery_r25"):
            raise ValueError(f"Unknown R25 variant {variant!r}")
        from unified_schema import FEEDBACK_VERSION, SCOPE_VERSION
        if state["protocol_version"] in {SCOPE_VERSION, FEEDBACK_VERSION}:
            from scope_prompt import build
            return build(self.base, state, model, variant)
        request = self.base.build(state, model=model, variant="base")
        return request if variant == "base" else apply(request, state)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", type=Path, default=Path(__file__).resolve().parents[1] / "handoff" / "project")
    parser.add_argument("--state", type=Path, required=True)
    parser.add_argument("--model", choices=("qwen36", "qwen35"), required=True)
    parser.add_argument("--variant", choices=("base", "delivery_r25"), default="delivery_r25")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    request = Planner(args.project).build(read(args.state), model=args.model, variant=args.variant)
    if args.output:
        atomic(args.output, wire(request))
    else:
        sys.stdout.buffer.write(wire(request))


if __name__ == "__main__":
    main()
