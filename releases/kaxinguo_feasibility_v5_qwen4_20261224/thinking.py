"""Repeat the frozen comparison with just the thinking switch enabled."""
import argparse
import fcntl
from pathlib import Path
import run
import scope_prompt


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("model", choices=run.models)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--score-only", action="store_true")
    args = parser.parse_args()
    out = args.out or run.HERE / "repeat" / (args.model + "_thinking")
    out.mkdir(parents=True, exist_ok=True)
    with (out / "run.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        scope_prompt.SAMPLING = dict(scope_prompt.SAMPLING, chat_template_kwargs={"enable_thinking": True})
        config = {"sampling": scope_prompt.SAMPLING, "adapter_sha256": run.digest(Path(__file__))}
        settings = out / "thinking.json"
        if settings.exists():
            assert run.harness.load(settings) == config, "Changed thinking settings"
        else:
            assert not (out / "manifest.json").exists(), "Refusing to mix groups"
            run.harness.save(settings, config)
        run.run(args.model, out, 12, args.score_only)


if __name__ == "__main__":
    main()
