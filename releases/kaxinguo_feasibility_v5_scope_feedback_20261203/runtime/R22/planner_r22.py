"""Build a single public STEP request for an R22 lane."""
import argparse
from pathlib import Path
import sys

from ask_policy import VARIANTS, rewrite_request, rewrite_system

FROZEN_TOOLS = Path(__file__).resolve().parent.parent / "handoff" / "tools" / "r21"
if FROZEN_TOOLS.is_dir():
    sys.path.append(str(FROZEN_TOOLS))

from planner_r21 import Planner as FrozenPlanner


class Planner:
    def __init__(self, project, *, builder=None, models=None):
        self._base = FrozenPlanner(project, builder=builder, models=models)

    def build(self, state, *, model="qwen36", variant="base"):
        request = self._base.build(state, model=model, variant="base")
        return rewrite_request(request, variant)


def main():
    from transport import atomic, read, wire

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", type=Path, required=True)
    parser.add_argument("--state", type=Path, required=True)
    parser.add_argument("--model", choices=("qwen36", "qwen35"), required=True)
    parser.add_argument("--variant", choices=VARIANTS, required=True)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    request = Planner(args.project).build(read(args.state), model=args.model, variant=args.variant)
    payload = wire(request)
    if args.output:
        atomic(args.output, payload)
    else:
        sys.stdout.buffer.write(payload)


if __name__ == "__main__":
    main()
