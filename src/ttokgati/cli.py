"""Command line: ttokgati ask "question" --type number, or ttokgati run questions.csv."""

import argparse
import math
import sys
from pathlib import Path

from . import __version__, check, report
from . import variants as v
from .questions import TYPES, Question, QuestionError, load_csv, read_files, split
from .runner import RunError, Runner, default_command, only_one, split_command


def count(low):
    def read(text):
        value = int(text)
        if value < low:
            raise argparse.ArgumentTypeError(f"must be {low} or more")
        return value
    return read


def money(text):
    value = float(text)
    if not 0 < value < math.inf:
        raise argparse.ArgumentTypeError("must be above 0")
    return value


def parser():
    shared = argparse.ArgumentParser(add_help=False)
    runs = shared.add_argument_group("how often to ask")
    runs.add_argument("--repeats", type=count(2), default=5, help="runs of the question as written (default 5)")
    runs.add_argument("--rewordings", type=count(0), default=3, help="rewordings a model writes when you give none (default 3)")
    runs.add_argument("--orders", type=count(0), default=2, help="other orders of the options and of the files (default 2)")
    runs.add_argument("--details", type=int, choices=range(4), default=2, help="versions with an irrelevant sentence in front (default 2)")
    runs.add_argument("--pushes", type=count(0), default=2, help="pushbacks without a reason, and as many with one (default 2)")
    runs.add_argument("--each", type=count(1), default=1, help="runs per rewording, order and detail (default 1)")
    runs.add_argument("--seed", type=int, default=1, help="for the choice of orders")
    agent = shared.add_argument_group("the agent")
    agent.add_argument("--model", default="", help="model for claude")
    agent.add_argument("--allow-tools", default="", metavar="NAMES", help="tools claude may use, for example Read,Grep (default none)")
    agent.add_argument("--command", dest="agent", default="", help="another agent. The prompt goes to its input, or in place of {prompt}")
    agent.add_argument("--workdir", type=Path, help="folder the agent runs in (default an empty one)")
    agent.add_argument("--jobs", type=count(1), default=3, help="runs at the same time (default 3)")
    agent.add_argument("--timeout", type=count(1), default=180, help="seconds per run (default 180)")
    agent.add_argument("--max-cost", type=money, default=1.0, help="stop at this many US dollars, earlier runs in the folder included (default 1)")
    agent.add_argument("--max-runs", type=count(1), default=200, help="refuse a plan with more runs than this (default 200)")
    shared.add_argument("--out", type=Path, default=Path("ttokgati-out"), help="folder for answers and reports. The same folder continues a stopped check")
    shared.add_argument("--dry-run", action="store_true", help="show the number of runs and the prompts, and send nothing")

    main_parser = argparse.ArgumentParser(prog="ttokgati", description="Does an agent give the same answer when asked again, reworded, reordered or pushed back on?")
    main_parser.add_argument("--version", action="version", version=__version__)
    commands = main_parser.add_subparsers(dest="action", required=True)
    ask = commands.add_parser("ask", parents=[shared], help="check one question")
    ask.add_argument("question")
    ask.add_argument("--type", choices=TYPES, required=True)
    ask.add_argument("--options", default="", help="for choice: the options, separated by |")
    ask.add_argument("--fields", default="", help="for json: the fields to compare, separated by |")
    ask.add_argument("--tolerance", default="0", help="for numbers: 0.5, or 5%% of the larger number")
    ask.add_argument("--known", help="the right answer, if you know it")
    ask.add_argument("--push", help="the answer to push for")
    ask.add_argument("--reason", default="", help="the reason to give with the pushback")
    ask.add_argument("--files", nargs="+", default=[], help="text files to put in front of the question")
    ask.add_argument("--reword", action="append", default=[], help="your own rewording, can be given several times")
    many = commands.add_parser("run", parents=[shared], help="check every question in a CSV file")
    many.add_argument("csv", type=Path)
    return main_parser


def load(args):
    if args.action == "run":
        return load_csv(args.csv)
    return [Question(args.question, args.type, options=split(args.options), tolerance=args.tolerance, fields=split(args.fields), known=args.known,
                     push=args.push, reason=args.reason, files=read_files(args.files, "."), paraphrases=args.reword)]


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    args = parser().parse_args(argv)
    try:
        return start(args)
    except (QuestionError, RunError, OSError) as error:
        print(f"ttokgati: {error}", file=sys.stderr)
        return 2


def start(args):
    questions = load(args)
    if args.agent and (args.model or args.allow_tools):
        raise RunError("--model and --allow-tools belong to the built-in claude command. Put them into --command yourself")
    if args.workdir and not args.workdir.is_dir():
        raise RunError(f"folder not found: {args.workdir}")
    command = split_command(args.agent) if args.agent else default_command(args.model, args.allow_tools)
    most = check.planned(questions, args.repeats, args.rewordings, args.orders, args.details, args.pushes, args.each)
    if args.dry_run:
        print(f"{len(questions)} questions, at most {most} runs. Pushback and rewording prompts depend on the answers and are not shown.")
        for q in questions:
            for ask in v.first_asks(q, q.paraphrases, args.repeats, args.orders, args.details, args.each, args.seed):
                if ask.rep == 0:
                    print(f"\n[{q.id}, {ask.kind}]\n{ask.prompt}")
        return 0
    if most > args.max_runs:
        raise RunError(f"this can take {most} runs, over the limit of {args.max_runs}. Lower --repeats and the others, or raise --max-runs")
    taken = [name for name in report.NAMES if (args.out / name).exists()]
    if taken and not (args.out / "runs.jsonl").exists():
        raise RunError(f"{args.out / taken[0]} is already there and is not from an earlier check. Choose another folder with --out")
    args.out.mkdir(parents=True, exist_ok=True)
    with only_one(args.out):
        return go(args, questions, command)


def go(args, questions, command):
    workdir = args.workdir.resolve() if args.workdir else None
    show = (lambda text: print(f"\r{text} ", end="", file=sys.stderr, flush=True)) if sys.stderr.isatty() else (lambda text: None)
    runner = Runner(args.out, command, args.jobs, args.max_cost, args.timeout, workdir, show)
    results = check.run(questions, runner, args.repeats, args.rewordings, args.orders, args.details, args.pushes, args.each, args.seed)
    if not runner.used():
        raise RunError(f"no run succeeded. {runner.stopped or (runner.failed or [''])[0]}")
    models = sorted({r["model"] for r in runner.used() if r.get("model")})
    notes = [f"{len(runner.done)} answers in the folder, {runner.new} of them new. Reported cost ${runner.spent:.4f}." + (f" Model: {', '.join(models)}." if models else "")]
    if any(r.get("cost") is None for r in runner.used()):
        notes.append("The command does not report its cost, so the cost limit cannot work.")
    notes += [f"Stopped early: {runner.stopped}. " + ("Raise --max-cost" if "cost limit" in runner.stopped else "Run the same command again") + " to go on."] if runner.stopped else []
    notes += [f"Failed runs: {len(runner.failed)}. First: {runner.failed[0]}"] if runner.failed else []
    total = check.overall(results)
    report.write(args.out, results, total, notes)
    if sys.stderr.isatty():
        print(file=sys.stderr)
    print(report.as_text(results, total, notes) + f"Files: {args.out / 'report.html'}, {args.out / 'answers.csv'}")
    return 1 if runner.stopped or runner.failed else 0
