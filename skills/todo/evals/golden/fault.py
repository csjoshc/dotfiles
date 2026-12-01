import argparse
import json
import os
import sys

import golden


def operation(argv):
    for name in ("cherry-pick", "merge", "worktree", "branch"):
        if name in argv:
            return name, argv[argv.index(name) + 1:]
    return "", []


def main(argv=None):
    parser = argparse.ArgumentParser(description="Observe real land calls; inject only the two named interruption points.")
    parser.add_argument("run", type=golden.Path)
    parser.add_argument("phase", choices=("pick", "ff", "observe"))
    parser.add_argument("--case", choices=golden.CASES, default="recovery")
    parser.add_argument("--ticket", default="A")
    parser.add_argument("--log")
    args = parser.parse_args(argv)
    root, _ = golden.load(args.run)
    if args.ticket not in {item["id"] for item in golden.scenarios.definitions(args.case)}:
        raise ValueError("Ticket is not part of this fixture")
    if args.phase != "observe" and (args.case, args.ticket) != ("recovery", "A"):
        raise ValueError("Interruption controls only apply to recovery/A")
    trace = root / "events.jsonl"
    previous = [json.loads(line) for line in trace.read_text().splitlines()] if trace.exists() else []
    if args.phase != "observe" and any(event.get("injected") == args.phase for event in previous):
        raise ValueError("This interruption was already injected; resume with observe")
    todo = golden.helper()
    real_run = todo.drive_ops.process_run
    _, feature, plan = golden.paths(root, args.case)

    def append(event):
        event.update(case=args.case, ticket=args.ticket)
        with trace.open("a") as stream:
            stream.write(json.dumps(event) + "\n")
            stream.flush()
            os.fsync(stream.fileno())

    def observed(cwd, command, input=None):
        result = real_run(cwd, command, input)
        name, tail = operation(command)
        hit = result.returncode == 0 and (
            args.phase == "pick" and name == "cherry-pick" and tail[:1] != ["--abort"]
            or args.phase == "ff" and name == "merge" and tail[:1] == ["--ff-only"])
        if name:
            event = {"operation": name, "args": tail, "cwd": str(cwd), "exit": result.returncode}
            if hit:
                event["injected"] = args.phase
            append(event)
        if hit:
            os._exit(91 if args.phase == "pick" else 92)
        return result

    todo.drive_ops.process_run = observed
    command = ["land", str(plan / "task-sequence.md"), args.ticket]
    if args.log:
        command.extend(["--log", args.log])
    code = todo.main(command)
    append({"return": code, "feature": golden.git(feature, "rev-parse", "HEAD")})
    if args.phase != "observe":
        raise ValueError("Requested interruption did not trigger")
    return code


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (ValueError, OSError) as exc:
        print(str(exc), file=sys.stderr)
        raise SystemExit(2) from exc
