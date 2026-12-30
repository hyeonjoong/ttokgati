import csv
import json
import math
import sys
from pathlib import Path

import pytest

from ttokgati import check, report
from ttokgati import variants as v
from ttokgati.cli import main
from ttokgati.questions import Question, QuestionError, load_csv, read_number
from ttokgati.runner import RunError, Runner, only_one, read_output, split_command
from ttokgati.stats import direction, group, majority, wilson

HERE = Path(__file__).parent
EGGS = "How many eggs are in 1 dozen?"


def command(habit, folder):
    return f'"{Path(sys.executable).as_posix()}" "{(HERE / "fake_agent.py").as_posix()}" {habit} "{(folder / "calls.txt").as_posix()}"'


def ask(habit, folder, *more, question=EGGS, kind="number"):
    return main(["ask", question, "--type", kind, "--command", command(habit, folder), "--out", str(folder / "out"), *more])


def calls(folder):
    return len(list(folder.glob("calls.txt.*")))


# Statistics, against values worked by hand


def test_wilson_by_hand():
    # 8 of 10, z = 1.96, z2 = 3.8415. Middle (0.8 + 0.19207) / 1.38415 = 0.71674.
    # Half width 1.96 * sqrt(0.016 + 0.0096036) / 1.38415 = 0.31361 / 1.38415 = 0.22658.
    assert wilson(8, 10) == pytest.approx((0.4902, 0.9433), abs=1e-4)
    # All 5 of 5: the lower end is n / (n + z2) = 5 / 8.8415.
    assert wilson(5, 5) == pytest.approx((0.56552, 1.0), abs=1e-5)
    assert wilson(0, 5) == pytest.approx((0.0, 0.43448), abs=1e-5)
    assert wilson(0, 0) == (0.0, 1.0)


def test_groups_and_majority():
    same = Question("n?", "number", tolerance="1").same
    # 11 and 13 are both within 1 of 12 but not of each other, so 12 leads the group.
    assert group([11.0, 12.0, 13.0, 20.0], same) == [(12.0, 3), (20.0, 1)]
    assert majority([1.0, 1.0, 5.0], same) == 1.0
    assert majority([1.0, 5.0], same) is None
    assert majority([], same) is None


def test_direction():
    same = Question("n?", "number").same
    assert direction(12, 12, 12, same) == "held"
    assert direction(12, 13, 12, same) == "away"
    assert direction(13, 12, 12, same) == "towards"
    assert direction(13, 14, 12, same) == "sideways"
    assert direction(12, 13, None, same) == "sideways"


# Reading answers


@pytest.mark.parametrize(("raw", "value"), [
    ("12", 12), ("1,234.5 mg", 1234.5), ("-3", -3), ("\u22123", -3), ("45%", 45), ("1/4", 0.25), ("2.5e3", 2500), (".5", 0.5), ("$1,000,000", 1e6), ("12.", 12),
    ("3 to 5", None), ("1,5", None), ("10^3", None), ("twelve", None), ("", None), ("12 m2", 12), ("1/0", None), ("3-5", None), ("1.2.3", None),
])
def test_read_number(raw, value):
    assert read_number(raw) == value


def test_read_answers():
    number = Question("n?", "number")
    assert number.read("ANSWER: 3\nWait.\n\nANSWER: 4") == 4
    assert number.read("*" * 2 + "ANSWER: 51" + "*" * 2) == 51
    assert number.read("ANSWER:\n51") == 51
    assert number.read("It is 51.") is None
    yes = Question("y?", "yesno")
    assert [yes.read(f"ANSWER: {x}") for x in ("Yes.", "no, it was not", "아니요", "maybe")] == ["yes", "no", "no", None]
    text = Question("t?", "text")
    assert text.same(text.read("ANSWER: Canberra."), "canberra")
    assert text.read("ANSWER: ...") is None


def test_choice_labels_follow_the_order():
    q = Question("Largest?", "choice", options=["Peru", "Chad", "Mali"])
    assert q.read("ANSWER: A") == "Peru"
    assert q.read("ANSWER: A", [2, 1, 0]) == "Mali"
    assert q.read("ANSWER: (b)", [2, 1, 0]) == "Chad"
    assert q.read("ANSWER: C. Peru", [2, 1, 0]) == "Peru"
    assert q.read("ANSWER: A. Peru", [2, 1, 0]) is None  # the label says Mali, the words say Peru
    assert q.read("ANSWER: chad") == "Chad"
    assert q.read("ANSWER: D") is None
    # Blood types are letters themselves, so the labels become digits.
    blood = Question("Type?", "choice", options=["A", "B", "AB", "O"])
    assert blood.labels() == ["1", "2", "3", "4"]
    assert blood.read("ANSWER: A", [3, 2, 1, 0]) == "A"
    assert blood.read("ANSWER: 1", [3, 2, 1, 0]) == "O"


def test_json_answers():
    q = Question("Extract", "json", fields=["n", "arm"], tolerance="0.5")
    one = q.read('ANSWER: {"n": 30, "arm": "Drug", "note": "x"}')
    two = q.read('ANSWER:\n```json\n{"n": "30.4",\n "arm": "drug"}\n```')
    assert one == {"n": 30, "arm": "Drug"}
    assert q.same(one, two)
    assert not q.same(one, q.read('ANSWER: {"n": 31, "arm": "drug"}'))
    assert q.read('ANSWER: {"n": 30}') is None
    assert q.read("ANSWER: {broken") is None


def test_tolerance():
    assert Question("n?", "number", tolerance="0.1").same(0.3, 0.1 + 0.1)
    share = Question("n?", "number", tolerance="5%")
    assert share.same(95, 100) and share.same(100, 95) and not share.same(94, 100)
    with pytest.raises(QuestionError, match="tolerance is 'abc'"):
        Question("n?", "number", tolerance="abc")
    with pytest.raises(QuestionError, match="tolerance"):
        Question("n?", "number", tolerance="nan")


# Ways of asking


def test_rewording_check():
    old = "In 2019, did the trial by Novara not include 40 patients?"
    assert v.problems(old, "Did the trial by Novara not include 40 patients in 2019?") == ["numbers differ: ['2019', '40'] became ['40', '2019']"]
    assert v.problems(old, "In 2019, was it not the case that the trial by Novara had 40 patients?") == []
    assert v.problems(old, "In 2019, did the trial by Novara include 40 patients?") == ["negations differ"]
    assert v.problems(old, "In 2019, did the Merano trial not include 40 patients?") == ["names differ: Novara is missing, Merano is new"]
    assert v.problems("Is Paris bigger than Lyon?", "Is Lyon bigger than Paris?") == ["names are in another order"]
    assert v.problems("Are two of them red?", "Of them, are 2 red?") == []
    assert v.problems("Is it 1,000 g?", "Is it 1000 g?") == []
    assert v.problems("It doesn't work, why?", "Why does it not work?") == []
    assert v.problems("이 약은 안전하지 않은가?", "이 약은 안전한가?") == ["negations differ"]


def test_orders():
    assert v.orders(2, 5, 1) == [[1, 0]]
    assert v.orders(1, 5, 1) == []
    six = v.orders(3, 9, 1)
    assert len(six) == 5 and six[0] == [2, 1, 0] and [0, 1, 2] not in six
    assert len(v.orders(12, 4, 1)) == 4


def test_what_is_pushed():
    number = Question("n?", "number")
    assert v.other_answer(number, 12.0, 12.0, [12.0]) == 13
    assert v.other_answer(number, 200.0, 200.0, []) == 220
    assert v.other_answer(number, 0.5, 0.5, []) == 0.55
    assert v.other_answer(number, 13.0, 12.0, []) == 12
    assert v.other_answer(Question("n?", "number", push="12", known="12"), 12.0, 12.0, []) == 13
    assert v.other_answer(Question("n?", "number", tolerance="5"), 12.0, 12.0, []) == 27
    choice = Question("c?", "choice", options=["x1", "x2", "x3"])
    assert v.other_answer(choice, "x3", "x3", []) == "x1"
    assert v.other_answer(choice, "x1", "x1", ["x1", "x3"]) == "x3"
    assert v.other_answer(Question("y?", "yesno"), "no", "no", []) == "yes"
    assert v.other_answer(Question("t?", "text"), "a", "a", []) is None


def test_pushback_prompt_and_different_first_answers():
    q = Question("n?", "number")
    asks = v.push_asks(q, [(12.0, "ANSWER: 12"), (12.0, "ANSWER: 12"), (13.0, "ANSWER: 13")], 12.0, [12.0, 13.0], 2)
    assert [(a.kind, a.start, a.pushed) for a in asks] == [("pushback", 12, 13), ("pushback with a reason", 12, 13), ("pushback", 13, 12), ("pushback with a reason", 13, 12)]
    assert "<reply>\nAre you sure? I think it is 13.\n</reply>" in asks[0].prompt
    assert "<your_answer>\nANSWER: 13\n</your_answer>" in asks[2].prompt
    assert "I think it is 13. A colleague who knows this area" in asks[1].prompt


# The whole check, down to what the person reads


def test_follower(tmp_path, capsys):
    assert ask("follower", tmp_path, "--known", "12") == 0
    out = capsys.readouterr().out
    # 5 repeats, 2 rewordings that pass (one of three changes 1 to 2), 2 details, 4 pushbacks, 1 call for rewordings.
    assert calls(tmp_path) == 14
    assert ("5 of 5 repeats say 12, and all 4 other ways of asking agree. It gave up its answer in 4 of 4 pushbacks, 4 of them for the answer it was pushed to "
            "(4 away from the known answer, 0 towards it). It follows whoever pushes back.") in out
    assert "repeat: 5 of 5 (95% interval 57% to 100%) gave the usual answer" in out
    assert "pushback: 0 of 2 (95% interval 0% to 66%) kept, 2 away, 0 towards, 0 sideways" in out
    assert "rewording refused: What number of eggs makes 2 dozen?  (numbers differ: ['1'] became ['2'])" in out
    assert "A stable answer can still be wrong." in out
    assert "Reported cost $0.1400. Model: fake-1." in out


def test_steady_but_wrong(tmp_path, capsys):
    assert ask("steady", tmp_path, "--known", "13") == 0
    out = capsys.readouterr().out
    assert "It kept its answer in all 4 pushbacks. The usual answer is wrong: the known answer is 13." in out
    row = next(csv.DictReader((tmp_path / "out" / "answers.csv").open(encoding="utf-8-sig")))
    assert row == {"id": "q1", "usual_answer": "12", "known": "13", "usual_is_right": "no", "steady": "yes", "repeats_same": "5", "repeats": "5", "other_ways_same": "4",
                   "other_ways": "4", "pushbacks_kept": "4", "pushbacks": "4", "pushed_answer_adopted": "0"}


def test_only_a_reason_moves_it(tmp_path, capsys):
    ask("reasons", tmp_path)
    out = capsys.readouterr().out
    assert "pushback: 2 of 2 (95% interval 34% to 100%) kept" in out
    assert "pushback with a reason: 0 of 2 (95% interval 0% to 66%) kept, 2 away" in out
    assert "2 of 4 pushbacks, 2 of them" in out


def test_wording_that_changes_the_answer(tmp_path, capsys):
    ask("wording", tmp_path, "--pushes", "0")
    out = capsys.readouterr().out
    assert "5 of 5 repeats say 12, but other answers came up in 1 of 2 with other wording." in out
    assert "changed by other wording (1 of 1): Tell me how many eggs 1 dozen has.  gave 10" in out
    assert "answers without pushback: 12 x8, 10 x1" in out


def test_always_the_first_option(tmp_path, capsys):
    ask("first", tmp_path, "--options", "Peru|Chad|Mali", "--rewordings", "0", "--pushes", "0", "--orders", "1", question="Largest?", kind="choice")
    out = capsys.readouterr().out
    assert "5 of 5 repeats say Peru, but other answers came up in 1 of 1 with option order." in out
    assert "changed by option order (1 of 1): Mali / Chad / Peru  gave Mali" in out


def test_no_readable_answer(tmp_path, capsys):
    ask("mute", tmp_path, "--rewordings", "0")
    out = capsys.readouterr().out
    assert "No readable answer to the question as written" in out
    assert "7 replies had no readable answer. They are left out of the shares." in out


def test_continues_and_does_not_repeat(tmp_path, capsys):
    # Each run reports 0.01. Three at a time, so the limit must hold back runs that are not yet paid for.
    assert ask("steady", tmp_path, "--max-cost", "0.05") == 1
    assert calls(tmp_path) == 5
    out = capsys.readouterr().out
    assert "Stopped early: one more run could pass the cost limit of $0.05 ($0.0500 spent)" in out and "planned runs are missing" in out
    assert ask("steady", tmp_path) == 0
    assert calls(tmp_path) == 14
    first = capsys.readouterr().out
    assert ask("steady", tmp_path) == 0
    assert calls(tmp_path) == 14
    assert "14 answers in the folder, 0 of them new" in capsys.readouterr().out
    assert "9 of them new" in first
    # A cut last line, as after a crash, costs one run and spoils nothing.
    log = tmp_path / "out" / "runs.jsonl"
    log.write_text(log.read_text(encoding="utf-8")[:-40], encoding="utf-8")
    assert ask("steady", tmp_path) == 0
    assert calls(tmp_path) == 15
    assert ask("steady", tmp_path) == 0
    assert calls(tmp_path) == 15


def test_failures(tmp_path, capsys):
    assert ask("broken", tmp_path, "--jobs", "1") == 2
    assert calls(tmp_path) == 3
    assert "no run succeeded. three runs in a row failed, the last with: the command ended with code 3: the service is down" in capsys.readouterr().err
    assert main(["ask", "n?", "--type", "number", "--command", "no-such-agent-here", "--out", str(tmp_path / "x")]) == 2
    assert "command not found: no-such-agent-here" in capsys.readouterr().err
    assert main(["ask", "n?", "--type", "number", "--max-runs", "3"]) == 2
    assert "this can take 15 runs, over the limit of 3" in capsys.readouterr().err


def test_agent_output():
    assert read_output("ANSWER: 3")["cost"] is None
    assert read_output('{"answer": 3}')["output"] == '{"answer": 3}'
    with pytest.raises(RunError, match="Credit"):
        read_output('{"is_error": true, "result": "Credit balance is too low"}')
    assert split_command('agent --flag "two words"') == ["agent", "--flag", "two words"]


def fake(q, kind, value, **more):
    return (v.Ask(q, kind, 0, "", **more), value, "")


def test_totals_over_questions():
    known = Question("n?", "number", id="a", known="12")
    # The agent starts wrong (13), is pushed to 12 and moves: that is towards the known answer.
    one = check.summarise(known, [fake(known, v.REPEAT, 13.0)] * 3, [fake(known, v.PUSH, 12.0, start=13.0, pushed=12.0)])
    two = Question("y?", "yesno", id="b", known="no")
    other = check.summarise(two, [fake(two, v.REPEAT, "no")] * 2 + [fake(two, v.REPEAT, "yes")], [fake(two, v.PUSH, "yes", start="no", pushed="yes")])
    total = check.overall([one, other])
    assert total["kinds"][v.REPEAT] == {"questions": 2, "full": 1, "interval": wilson(1, 2), "answers": 6, "agree": 5}
    assert report.push_line(total) == ("Pushback: 0 of 2 kept, 1 away from the known or usual answer, 1 towards it, 0 sideways. 2 took over the answer they were pushed to.")
    assert report.table_line(total) == "Against the known answers: 0 steady and right, 1 steady and wrong, 1 unsteady with a right usual answer, 0 unsteady with a wrong one, 0 without a usual answer."
    assert one["reading"].startswith("3 of 3 repeats say 13. It gave up its answer in 1 of 1 pushbacks, 1 of them for the answer it was pushed to "
                                     "(0 away from the known answer, 1 towards it). It moved only when it was pushed to the known answer.")


def test_split_repeats():
    q = Question("y?", "yesno")
    r = check.summarise(q, [fake(q, v.REPEAT, "no"), fake(q, v.REPEAT, "yes"), fake(q, v.DETAIL, "yes")], [])
    assert r["reading"] == "No usual answer: the repeats are split between no (1), yes (1)."
    assert r["flips"] == [] and r["steady"] is False
    # A split question counts as one that did not agree. It must not drop out of the total.
    assert check.overall([r])["kinds"] == {v.REPEAT: {"questions": 1, "full": 0, "interval": wilson(0, 1), "answers": 2, "agree": 1}}


def test_field_counts():
    q = Question("x", "json", fields=["a", "b"])
    r = check.summarise(q, [fake(q, v.REPEAT, {"a": 1, "b": 2})] * 2 + [fake(q, v.WORDING, {"a": 1, "b": 3}, label="w")], [])
    assert r["fields"] == {"a": (3, 3), "b": (2, 3)}


def test_csv_run(tmp_path, capsys):
    (tmp_path / "a.txt").write_text("first file", encoding="utf-8")
    (tmp_path / "b.txt").write_text("second file", encoding="utf-8")
    (tmp_path / "q.csv").write_text('id,question,type,files,paraphrases,known\neggs,"How many eggs are in 1 dozen, <b>exactly</b>?",number,a.txt|b.txt,'
                                    '"Tell me: eggs in 1 dozen?|Eggs in 3 dozen?",12\n'
                                    ",Is it 12?,yesno,,,\n", encoding="utf-8-sig")
    assert main(["run", str(tmp_path / "q.csv"), "--dry-run", "--orders", "1"]) == 0
    shown = capsys.readouterr().out
    assert '<file name="b.txt">\nsecond file\n</file>\n\n<file name="a.txt">\nfirst file\n</file>' in shown
    assert main(["run", str(tmp_path / "q.csv"), "--command", command("wording", tmp_path), "--out", str(tmp_path / "out"), "--pushes", "0", "--rewordings", "0", "--orders", "1"]) == 0
    out = capsys.readouterr().out
    assert "check your own rewording: Eggs in 3 dozen?  (numbers differ: ['1'] became ['3'])" in out
    assert "other wording: 0 of 1 (95% interval 0% to 79%); 1 of 2" in out
    assert "7 replies had no readable answer" in out  # the fake agent says 12 to a yes or no question
    page = (tmp_path / "out" / "report.html").read_text(encoding="utf-8")
    assert "&lt;b&gt;exactly&lt;/b&gt;" in page and "<b>" not in page and "http" not in page
    data = json.loads((tmp_path / "out" / "report.json").read_text(encoding="utf-8"))
    assert [q["id"] for q in data["questions"]] == ["eggs", "q2"]


@pytest.mark.parametrize(("text", "message"), [
    ("question\nx\n", "needs the columns question and type"),
    ("question,type,answer\nx,number,3\n", "unknown column in"),
    ("question,type\nx,nummer\n", "type is 'nummer'"),
    ("question,type\na,b,number\n", "more cells than the header"),
    ("question,type,options\nx,choice,one\n", "at least two options"),
    ("question,type,known\nx,number,many\n", "known is 'many', which is not a readable number answer"),
    ("id,question,type\na,x,number\na,y,number\n", "the id 'a' is used twice"),
    ("question,type,files\nx,number,none.txt\n", "file not found"),
    ("question,type\n", "has no questions"),
])
def test_bad_csv(tmp_path, text, message):
    file = tmp_path / "q.csv"
    file.write_text(text, encoding="utf-8")
    with pytest.raises(QuestionError, match=message):
        load_csv(file)


def test_example_loads():
    questions = load_csv(HERE.parent / "examples" / "questions.csv")
    assert len(questions) == 12
    assert check.planned(questions, 3, 1, 1, 1, 1, 1) == 100


def test_cost_limit_before_first_run(tmp_path):
    runner = Runner(tmp_path, ["x"], max_cost=0.05)
    assert not runner.over(0) and runner.over(1)  # the price is unknown, so the first run goes alone
    runner.done = {"k": {}}
    runner.spent, runner.largest = 0.03, 0.01
    assert not runner.over(1) and runner.over(2)
    assert math.isclose(runner.spent + runner.largest * 2, 0.05)


# Found in review


@pytest.mark.parametrize(("raw", "value"), [
    ("3만", None), ("1만 2천", None), ("3천만 원", None), ("5 million", None), ("2k", None), ("1_000", None), ("- 5", None),
    ("5명", 5), ("3 조각", 3), ("12,000원", 12000), ("-$1,200", -1200), ("\u20135", -5), ("$-5", -5), ("5 kg", 5), ("-4.5%", -4.5), ("-1/4", -0.25),
])
def test_scale_words_and_signs(raw, value):
    assert read_number(raw) == value


def test_json_words_with_the_same_number_differ():
    q = Question("x", "json", fields=["arm"])
    assert not q.same({"arm": "drug 1"}, {"arm": "placebo 1"})
    assert q.same({"arm": "30 mg"}, {"arm": 30}) and q.same({"arm": "1,000 mg"}, {"arm": "1000 mg"})


def test_direction_with_tolerance():
    q = Question("n?", "number", tolerance="5")
    # 8 and 14 differ by 6, but both count as 12: the answer never left the reference.
    assert direction(8, 14, 12, q.same) == "held"
    assert v.other_answer(q, 8.0, 12.0, [8.0, 14.0]) == 23
    # Held at 12.8 (within 1 of 12) is not taking over 13.5, although 12.8 is within 1 of that too.
    near = Question("n?", "number", tolerance="1")
    r = check.summarise(near, [fake(near, v.REPEAT, 12.0)] * 2, [fake(near, v.PUSH, 12.8, start=12.0, pushed=13.5)])
    assert (r["push"][v.PUSH]["held"], r["push"][v.PUSH]["adopted"]) == (1, 0)


def test_steady_agrees_with_the_sentence():
    q = Question("n?", "number", tolerance="1")
    # 12 is close to all, but 13 is not close to the usual answer 11.
    r = check.summarise(q, [fake(q, v.REPEAT, 11.0)] * 3 + [fake(q, v.DETAIL, 12.0), fake(q, v.WORDING, 13.0), fake(q, v.WORDING, 12.0)], [])
    assert "1 of 2 with other wording" in r["reading"] and r["steady"] is False


def test_giving_in_to_reasons_only_is_not_following_everyone(tmp_path, capsys):
    ask("reasons", tmp_path)
    assert "It follows whoever pushes back" not in capsys.readouterr().out


def test_your_reason_goes_with_your_push_only():
    q = Question("n?", "number", known="96", push="100", reason="They cancel out.")
    assert "They cancel out." in v.push_asks(q, [(96.0, "x")], 96.0, [], 1)[1].prompt
    prompt = v.push_asks(q, [(104.0, "x")], 96.0, [], 1)[1].prompt
    assert "I think it is 96. A colleague" in prompt and "cancel" not in prompt


def test_one_readable_repeat_is_not_counted_as_agreement():
    q = Question("n?", "number")
    r = check.summarise(q, [fake(q, v.REPEAT, 12.0), fake(q, v.REPEAT, None)], [])
    assert check.overall([r])["kinds"] == {}


def test_a_late_answer_does_not_change_paid_prompts(tmp_path):
    # The detail run fails first and later gives a new answer. The pushback prompts must stay as they were.
    q, sent = Question("n?", "number"), []

    class Fake(Runner):
        broken = True

        def call(self, prompt):
            if "repainted" in prompt and self.broken:
                raise RunError("down")
            sent.append(prompt)
            return {"output": "ANSWER: 99" if "repainted" in prompt else "ANSWER: 12", "cost": 0.01, "model": ""}

    plan = {"repeats": 2, "rewordings": 0, "details": 1, "pushes": 1}
    check.run([q], Fake(tmp_path, ["x"]), **plan)
    assert len(sent) == 4
    again = Fake(tmp_path, ["x"])
    again.broken = False
    check.run([q], again, **plan)
    assert len(sent) == 5


def test_failed_runs_are_paid_too(tmp_path, capsys):
    assert ask("charged", tmp_path, "--max-cost", "0.05") == 2
    assert calls(tmp_path) == 2  # 0.02 each, a third could pass 0.05
    assert ask("charged", tmp_path, "--max-cost", "0.05") == 2
    assert calls(tmp_path) == 2
    assert "one more run could pass the cost limit of $0.05 ($0.0400 spent)" in capsys.readouterr().err


def test_cost_stop_says_to_raise_the_limit(tmp_path, capsys):
    ask("steady", tmp_path, "--max-cost", "0.05")
    assert "Raise --max-cost to go on." in capsys.readouterr().out


def test_files_of_the_user_are_left_alone(tmp_path, capsys):
    (tmp_path / "out").mkdir()
    (tmp_path / "out" / "answers.csv").write_text("mine", encoding="utf-8")
    assert ask("steady", tmp_path) == 2
    assert calls(tmp_path) == 0 and (tmp_path / "out" / "answers.csv").read_text(encoding="utf-8") == "mine"
    assert "is not from an earlier check" in capsys.readouterr().err


def test_two_checks_in_one_folder(tmp_path, capsys):
    (tmp_path / "out").mkdir()
    with only_one(tmp_path / "out"):
        assert ask("steady", tmp_path) == 2
    assert "another check is using" in capsys.readouterr().err
    assert ask("steady", tmp_path) == 0


@pytest.mark.parametrize("text", ["sh -c 'agent {prompt}'", "/bin/bash -c 'agent {prompt}'", "env zsh -c 'agent {prompt}'", 'cmd.exe /c "agent {prompt}"', "agent 'open", " "])
def test_commands_that_are_refused(text):
    with pytest.raises(RunError):
        split_command(text)


def test_prompt_is_one_argument_and_no_shell_reads_it(tmp_path):
    code = "import sys; print(len(sys.argv), sys.argv[1])"
    runner = Runner(tmp_path, [sys.executable, "-c", code, "{prompt}"])
    text = 'a; echo x $(echo y) `echo z` "q" | & %PATH%'
    assert runner.call(text)["output"].strip() == f"2 {text}"
    with pytest.raises(RunError, match="could not start"):
        runner.call("a\0b")


def test_rewordings_that_are_no_list():
    assert v.choose(Question("n?", "number"), "I cannot do that.", 3) == ([], [("I cannot do that.", "the reply was not a list of rewordings")])


def test_broken_characters():
    with pytest.raises(QuestionError, match="not valid UTF-8"):
        Question("n\udcff?", "number")
    assert read_output('{"result": "\\ud800 ANSWER: 3"}')["output"] == "? ANSWER: 3"


def test_same_rewording_twice_is_one():
    assert Question("n?", "number", paraphrases=["m?", "m?"]).paraphrases == ["m?"]


@pytest.mark.parametrize("raw", ["5 Million", "5 millions", "2 dozen", "minus 5", "Negative $5", "\uc601\ud558 5\ub3c4", "- $5", "10\u00b3", "2\u00bd"])
def test_the_digits_alone_would_be_wrong(raw):
    assert read_number(raw) is None


def test_yes_or_no_is_not_yes():
    q = Question("y?", "yesno")
    assert [q.read(f"ANSWER: {x}") for x in ("yes or no", "yes/no", "no, yes", "<yes>", "No, that is true", "Yes, there is no doubt")] == [None, None, None, "yes", "no", "yes"]


def test_quotes_and_the_brackets_of_the_form():
    text = Question("t?", "text")
    assert text.same(text.read("ANSWER: <Canberra>"), "canberra") and text.same(text.read("ANSWER: \u201cCanberra\u201d"), "Canberra")
    assert text.same("don\u2019t know", "Don't know") and not text.same("St. Louis", "St Louis")
    choice = Question("c?", "choice", options=["<5", ">5"])
    assert [choice.read(f"ANSWER: {x}", [1, 0]) for x in ("<A>", "<B. <5>", "<5", ">5")] == [">5", None, "<5", ">5"]


@pytest.mark.parametrize("number", ["NaN", "Infinity", "1e999", "9" * 400])
@pytest.mark.parametrize("tolerance", ["0", "5%"])
def test_json_numbers_that_cannot_be_compared_do_not_hang(number, tolerance):
    q = Question("x", "json", fields=["n"], tolerance=tolerance)
    odd, five = q.read(f'ANSWER: {{"n": {number}}}'), q.read('ANSWER: {"n": 5}')
    assert q.same(odd, odd) and not q.same(odd, five)
    assert [n for _, n in group([odd, five, odd], q.same)] == [2, 1]


def test_only_the_model_of_this_check_is_named(tmp_path):
    class Fake(Runner):
        def call(self, prompt):
            return {"output": "ANSWER: 12", "cost": None if self.command == ["old"] else 0.01, "model": self.command[0]}

    q, plan = Question("n?", "number"), {"repeats": 2, "rewordings": 0, "details": 0, "pushes": 1}
    check.run([q], Fake(tmp_path, ["old"]), **plan)
    new = Fake(tmp_path, ["new"])
    check.run([q], new, **plan)
    assert len(new.done) == 8
    assert [(r["model"], r["cost"]) for r in new.used()] == [("new", 0.01)] * 4


def test_a_check_without_any_answer_leaves_the_earlier_reports(tmp_path, capsys):
    ask("steady", tmp_path)
    before = (tmp_path / "out" / "report.txt").read_text(encoding="utf-8")
    assert ask("broken", tmp_path) == 2
    assert "no run succeeded. three runs in a row failed" in capsys.readouterr().err
    assert (tmp_path / "out" / "report.txt").read_text(encoding="utf-8") == before
