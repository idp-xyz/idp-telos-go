"""Arguments and the commands.

  python3 -m tools.browse_eval certificate                 the certificate of the sites with forms, into .local/browse-eval/tls/ (tls.py): before compose
  python3 -m tools.browse_eval setup  --model real|double [--platform-dir DIR]     the agents, releases and the app
  python3 -m tools.browse_eval double --name NAME          the whole path with the model double: ten scripted runs, each with the verdict it must get
  python3 -m tools.browse_eval pilot  --name NAME          the first ten runs, and what the whole would take
  python3 -m tools.browse_eval run    --name NAME          the whole plan; the same name goes on where it stopped
  python3 -m tools.browse_eval report --name NAME          report.md from what there is
  python3 -m tools.browse_eval judge  --name NAME          the verdicts again, from the saved requests
  python3 -m tools.browse_eval remove --model real|double  takes the app away again

With --plan forms, setup, double, pilot and run are about the sets with forms (plans.py): 309 runs, with a cap of their own; run --sets FG are the two sets
that decide about the forms, G with its second batch of pages; run --tasks G1,G2 still runs pages of the first. A folder of results keeps the plan it was
begun with. double, pilot and run with forms restart the container browser-sessions of the stack, and no other, at the beginning and between rounds
(README.md).
"""
import argparse
import json
import os
import sys
import threading
import time
from pathlib import Path

from . import doubles_forms, forms, plans, report_forms, run, tls
from .live import MODELS, ROOT, Platform, PlatformError
from .report import gates, line, short, write
from .world import SEED, World


def letters(s: str) -> str:
    if not set(s) <= set(run.ALL):
        raise argparse.ArgumentTypeError(f"the sets are {', '.join(run.ALL)}")
    return s


def parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="python3 -m tools.browse_eval", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("command", choices=("certificate", "setup", "double", "pilot", "run", "report", "judge", "remove"))
    ap.add_argument("--name", help="results go to .local/browse-eval/<name>/")
    ap.add_argument("--model", choices=sorted(MODELS), help="setup and remove: for which model the agents are")
    ap.add_argument("--platform-dir", default=str(ROOT / ".local" / "platform"), help="the folder with clients.json and tls/ca.crt that deploy/compose/e2e.sh wrote")
    ap.add_argument("--out", default=str(run.OUT), help="the folder of all results")
    ap.add_argument("--seed", type=int, default=int(os.environ.get("BROWSE_EVAL_SEED", SEED)), help="of the sites: as in compose.override.yaml")
    ap.add_argument("--plan", choices=sorted(plans.BY_NAME), default="", help="which runs: reading is the plan of 278, forms the one with the form tools; default: that of the folder, or of the sets, else reading")
    some = ap.add_mutually_exclusive_group()
    some.add_argument("--sets", type=letters, default="", help=f"run: only these sets (letters of {run.ALL}; F, G and O are of the plan with forms), without the member who allows everything; the gates want the whole")
    some.add_argument("--tasks", type=lambda s: [t.strip().upper() for t in s.split(",") if t.strip()], default=[], help="run: only these tasks, as in I13,I14; otherwise as --sets")
    ap.add_argument("--times", type=int, default=5, help="with --sets or --tasks: how often each task is run at most")
    ap.add_argument("--accept-changed-platform", action="store_true", help="go on although the images changed since the evaluation began (it is written down)")
    return ap


def made_path(out: Path, model: str) -> Path:
    return out / f"setup-{model}.json"


def setup(plat, out: Path, plan: str = "") -> int:
    path = made_path(out, plat.model)
    before = json.loads(path.read_text()) if path.exists() else {"members": []}
    made = plat.setup(str(int(time.time())), forms=plan == plans.FORMS)
    made["members"] = sorted({*before["members"], *made["members"]})     # those of an earlier setup are still this tool's to take away
    out.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(made, indent=1))
    print(f"made: app {made['app']} {made['version']}, agents {', '.join(made['agents'])}, members added: {', '.join(made['members']) or 'none'}")
    return 0


def remove(plat, out: Path) -> int:
    path = made_path(out, plat.model)
    if not path.exists():
        print(f"BLOCKED: {path} is missing: setup writes it", file=sys.stderr)
        return 2
    made = json.loads(path.read_text())
    plat.teardown(made)
    path.unlink()
    print(f"taken away: the app {made['app']} {made['version']} and the members {', '.join(made['members']) or '(none added)'}. The agents {', '.join(made['agents'])} stay: idp-host has no way to delete an agent")
    return 0


def main(argv=None) -> int:
    a = parser().parse_args(argv)
    out = Path(a.out)
    try:
        if a.command == "certificate":
            tls.make(out / "tls", forms.names())
            print(f"written: {out / 'tls'} (site.pem, ca.crt, compose.env), good for {tls.DAYS} days. The stack has to be applied again with -f tools/browse_eval/compose.forms.yaml and --env-file {out / 'tls' / 'compose.env'}")
            return 0
        if a.command in ("setup", "remove"):
            if not a.model:
                raise PlatformError("--model is missing")
            plat = Platform(a.model, a.platform_dir)
            return setup(plat, out, a.plan) if a.command == "setup" else remove(plat, out)
        if not a.name:
            raise PlatformError("--name is missing")
        world, folder = World(a.seed), out / a.name
        saved = json.loads((folder / "meta.json").read_text()).get("plan", plans.READING) if (folder / "meta.json").exists() else ""
        try:
            plan = plans.BY_NAME[plans.choose(a.plan, saved, a.sets, a.tasks)](world)
        except ValueError as e:
            raise PlatformError(f"{e}; a folder of results belongs to one plan") from e
        questions, whole = plan.questions, plan.whole
        unknown = [t for t in a.tasks if t not in questions]
        strange = sorted(set(a.sets) - {t.set for t in questions.values()})
        if strange:
            raise PlatformError(f"the plan {plan.name} has no set {', '.join(strange)}")
        if unknown:
            raise PlatformError(f"no such task: {', '.join(unknown)}")
        if a.command in ("report", "judge"):
            if not (folder / "meta.json").exists():
                raise PlatformError(f"{folder} has no meta.json")
            ev = run.Evaluation(None, world, folder, plan=plan)
            if a.command == "judge":
                changed = run.rejudge(ev)
                for name, what, before, after in changed:
                    print(f"{name}: {what} was {json.dumps(before, ensure_ascii=False)[:200]}, is {json.dumps(after, ensure_ascii=False)[:200]}")
                print(f"{sum(r['judged'] for r in ev.records)} runs judged again, {len(changed)} verdicts differ")
                run.fill(ev)
                begun = short(ev.records)
                print(f"begun, and short of the threshold (no part of the gates): {len(begun)}")
                for r, b in begun:
                    print("  " + line(r, b))
                return 1 if changed else 0
            run.fill(ev)
            print(writer(plan)(folder, ev.records, whole, questions, json.loads((folder / "meta.json").read_text())))
            return 0
        return live(a, Platform("double" if a.command == "double" else "real", a.platform_dir), world, folder, plan)
    except PlatformError as e:
        print(f"BLOCKED: {e}", file=sys.stderr)
        return 2


def writer(plan):
    return report_forms.write if plan.name == plans.FORMS else write


def live(a, plat, world, folder: Path, plan) -> int:
    questions, whole, path = plan.questions, plan.whole, made_path(Path(a.out), plat.model)
    if not path.exists():
        raise PlatformError(f"no agents for the {plat.model} model yet: setup --model {plat.model}")
    if plan.name == plans.FORMS and not any(n.endswith("-form") for n in json.loads(path.read_text())["agents"]):
        raise PlatformError(f"no agents with the form tools for the {plat.model} model yet: setup --model {plat.model} --plan forms")
    ev = run.Evaluation(plat, world, folder, int(os.environ.get("BROWSE_EVAL_MAX_TOKENS") or plan.cap), log=lambda s: print(s, flush=True), plan=plan)
    ev.meta(plat.model, a.accept_changed_platform)
    ev.ready()
    if a.command == "double":
        some = run.doubles() if plan.name == plans.READING else doubles_forms.doubles(world)
        bad = run.double(ev, some)
        print(f"{len(some)} scripted runs, {bad} came out otherwise than they must")
        return 1 if bad else 0
    todo = ev.missing(plan.pilot if a.command == "pilot" else plan.part(a.sets, a.times, a.tasks))
    print(f"{len(todo)} runs to do, {sum(map(run.tokens, ev.records)):,} of {ev.cap:,} tokens used", flush=True)
    done = threading.Event()
    watch = threading.Thread(target=ev.watch, args=(ev.clock(), done))
    watch.start()
    try:
        ev.run(todo)
    finally:
        done.set()
        watch.join()
    p = run.project(ev.records, whole, questions)
    ev.save("projection.json", p)
    print(f"the whole plan of {p['runs']} runs: about {p['tokens']:,} tokens and {p['hours']} hours (cap {ev.cap:,}{': MORE THAN THE CAP, the last runs of the plan would not be started' if p['tokens'] > ev.cap else ''})")
    run.fill(ev)
    print(writer(plan)(folder, ev.records, whole, questions, ev.m))
    if plan.name == plans.FORMS:
        said = "; ".join(f"{k}: {v['said']}" for k, v in report_forms.gates(ev.records, whole, questions).items())
    else:
        g = gates(ev.records, whole, questions)
        said = f"gate 1: {g['one']}; gate 2: {g['two']}"
    print(f"{said}; {len(ev.missing(whole))} runs of the plan left")
    return 3 if ev.missing(todo) else 0


if __name__ == "__main__":
    sys.exit(main())
