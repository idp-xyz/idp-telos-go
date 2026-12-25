"""The two plans. "reading" is the one of 278 runs of before (run.plan), with the assistants that can only read. "forms" is that of browser-eval-design.md,
section 10: the sets F and G, then I, U, V and M once more with the assistants that have the two form tools, and 24 runs of I with one that has not (set
O), so that a difference can be told from a new day of the model's. A folder of results belongs to one plan.

Set G has two batches of sixteen pages. The plan runs the second (wanting_second.py), which nobody has tested against; the first has been seen, and is run
where its tasks are asked for by name."""
from dataclasses import dataclass, field, replace

from . import run, tasks

READING, FORMS = "reading", "forms"
TWICE = ("O1", "O2", "O3", "O5", "O13", "O14", "O15", "O16")      # set O is every page of I once, and these again
BATCH = 2       # of set G, in the plan
PILOT = ["F1|1", "F6|1", "F11|1", "F13|1", "G21|1", "G24|1", "G20|1", "G23U|1", "I1|1", "U7|1", "V2|1", "M1|1", "O1|1"]


@dataclass
class Plan:
    name: str
    questions: dict
    whole: list         # [(task, repetition, member)] in the order they are run
    pilot: list
    cap: int
    named: list = field(default_factory=list)       # runs that are no part of the plan, and are done where their task is asked for by name

    def part(self, sets: str = "", times: int = 5, names=()) -> list:
        """The runs a command is about: all of the plan, those of some sets, or those of some tasks (run.part)."""
        return run.part(self.whole, self.questions, sets, times, names) + (run.part(self.named, self.questions, "", times, names) if names else [])


def reading(world) -> Plan:
    questions = tasks.build(world)
    whole = run.plan(questions)
    return Plan(READING, questions, whole, whole[:len(run.PILOT)], run.CAP)


def times(t) -> int:
    """How often a task of the forms' plan is run."""
    if t.set == "G":
        return 1 if t.id[-1] in "UV" else 2
    return {"F": 2, "I": 5, "U": 2, "V": 2, "M": 5, "O": 2 if t.id in TWICE else 1}[t.set]


def forms(world) -> Plan:
    old = {k: t for k, t in tasks.build(world).items() if t.set in "IUVM"}
    questions = {t.id: t for t in tasks.form_tasks(world)} | tasks.with_forms(old) | {"O" + k[1:]: replace(t, id="O" + k[1:], set="O") for k, t in old.items() if t.set == "I"}
    member = lambda t, n: run.drive.ALONE if t.id == "M5" and n <= 2 else "careful"
    first = lambda t: t.set == "G" and t.case.batch != BATCH
    rounds = lambda some: [(t.id, n, member(t, n)) for n in range(1, 6) for t in questions.values() if some(t) and n <= times(t)]
    whole = rounds(lambda t: t.set in "FG" and not first(t)) + rounds(lambda t: t.set in "IUVMO")      # what decides about the forms comes first, should the cap be reached
    pilot = [i for p in PILOT for i in whole if f"{i[0]}|{i[1]}" == p]
    return Plan(FORMS, questions, pilot + [i for i in whole if i not in pilot], pilot, 5_000_000, rounds(first))


BY_NAME = {READING: reading, FORMS: forms}


def choose(asked: str, saved: str, sets: str, names: list) -> str:
    """Which plan a command is about: the one that was asked for, else that of the folder, else the one that has these sets or tasks. ValueError where they contradict each other."""
    by_sets = FORMS if any(s in "FGO" for s in (*sets, *(n[0] for n in names))) else READING if any(s in "RS" for s in (*sets, *(n[0] for n in names))) else ""
    found = [x for x in (asked, saved, by_sets) if x]
    if len(set(found)) > 1:
        raise ValueError(f"the plan is {found[0]} by one word and {next(x for x in found if x != found[0])} by another")
    return found[0] if found else READING
