"""Build a single R20 or R23 request using only the validated public STEP state."""
import argparse
from pathlib import Path
import sys

from anchor_policy import VARIANTS, with_anchor_note


class Planner:
    def __init__(self, project, *, builder=None, models=None):
        project = Path(project)
        tools_dir = project.parent / "tools" / "r21"
        if tools_dir.is_dir():
            sys.path.insert(0, str(tools_dir))
        else:
            packaged_tools = Path(__file__).resolve().parent.parent / "handoff" / "tools" / "r21"
            if packaged_tools.is_dir():
                sys.path.append(str(packaged_tools))
        from planner_r21 import Planner as FrozenPlanner

        self._base = FrozenPlanner(project, builder=builder, models=models)
        locations = self._base.builder.shared["Semantic_Map"]["locations"]
        self.valid_locations = frozenset(location["location_id"] for location in locations)

    def build(self, state, *, model="qwen36", variant="base"):
        if variant not in VARIANTS:
            raise ValueError(f"Unknown R23 variant {variant!r}")
        base = self._base.build(state, model=model, variant="base")
        if variant == "base":
            return base
        return with_anchor_note(base, state, self.valid_locations)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", type=Path, required=True)
    parser.add_argument("--state", type=Path, required=True)
    parser.add_argument("--model", choices=("qwen36", "qwen35"), required=True)
    parser.add_argument("--variant", choices=VARIANTS, required=True)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    planner = Planner(args.project)
    from transport import atomic, read, wire

    request = planner.build(read(args.state), model=args.model, variant=args.variant)
    data = wire(request)
    if args.output:
        atomic(args.output, data)
    else:
        sys.stdout.buffer.write(data)


if __name__ == "__main__":
    main()
