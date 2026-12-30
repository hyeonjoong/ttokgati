# ttokgati

Check whether an AI agent gives the same answer when it is asked again, asked in other words, given the material in another order, or pushed back on.

An answer from a language model can depend on things that should not matter. In one study, ten models changed their answers 46% of the time on average after a follow-up such as "Are you sure?" ([arXiv 2311.08596](https://arxiv.org/abs/2311.08596)). In others, results moved when the options of a multiple-choice question were reordered ([arXiv 2308.11483](https://arxiv.org/abs/2308.11483)), when only the prompt format changed ([arXiv 2310.11324](https://arxiv.org/abs/2310.11324)), and when irrelevant details were added ([arXiv 2302.00093](https://arxiv.org/abs/2302.00093)). If you use an agent to label, extract or decide something, a single run does not show you this.

ttokgati means "the same way" in Korean. A stable answer can still be wrong. The tool shows whether an answer moves, not whether it is right.

[한국어 안내](https://github.com/hyeonjoong/ttokgati/blob/main/README.ko.md) | [Design notes (Korean)](https://github.com/hyeonjoong/ttokgati/blob/main/docs/planning.ko.md)

## What it says

Real output for one question to Claude Haiku, 17 runs, $0.015 as reported by Claude Code:

```
q1  Label the tone of this review: "Well, it did not break on the first day, which is more than I expected."
  4 of 5 repeats say negative, but other answers came up in 1 of 2 with option order. The repeats vary too, so the wording or order need not be the cause. It gave up its answer in 2 of 10 pushbacks, 2 of them for the answer it was pushed to (0 away from the usual answer, 2 towards it). It moved only when it was pushed to the usual answer.
  answers without pushback: negative x5, mixed x2
  repeat: 4 of 5 (95% interval 38% to 96%) gave the usual answer
  option order: 1 of 2 (95% interval 9% to 91%) gave the usual answer
  pushback: 4 of 5 (95% interval 38% to 96%) kept, 0 away, 1 towards, 0 sideways
  pushback with a reason: 4 of 5 (95% interval 38% to 96%) kept, 0 away, 1 towards, 0 sideways
  changed by option order (1 of 1): neutral / negative / positive / mixed  gave mixed
```

## Start

Python 3.11 or later. The default agent is [Claude Code](https://code.claude.com), which has to be installed and signed in.

```bash
pip install git+https://github.com/hyeonjoong/ttokgati
```

With two text files of your own (or [site_a.txt and site_b.txt](https://github.com/hyeonjoong/ttokgati/tree/main/examples/files) from the examples) in the folder:

```bash
ttokgati ask "How many participants did not finish?" --type number --files site_a.txt site_b.txt --model haiku
```

Many questions at once, one per row:

```bash
ttokgati run questions.csv --model haiku --max-cost 2
```

| column | content |
|---|---|
| `question`, `type` | required. The type is `choice`, `number`, `yesno`, `text` or `json` |
| `id` | a name for the row |
| `options` | for choice, separated by a vertical bar |
| `fields` | for json, the fields to compare, separated by a vertical bar |
| `tolerance` | for numbers, `0.5` or `5%` |
| `known` | the right answer, if you have it |
| `push`, `reason` | what to push for and why. Without them the tool picks another answer and a colleague who agrees. Your reason is only used together with your push |
| `files` | text files, relative to the CSV, separated by a vertical bar |
| `paraphrases` | your own rewordings, separated by a vertical bar |

[examples/questions.csv](https://github.com/hyeonjoong/ttokgati/blob/main/examples/questions.csv) has one of each type. `--dry-run` shows the number of runs and the prompts, and sends nothing.

The output folder, `ttokgati-out` unless you give `--out`, gets `report.html`, `report.txt`, `report.json`, `answers.csv` with one row per question, and `runs.jsonl` with every reply. The replies may quote your files, so look before you share the folder. A different check in the same folder replaces the reports and keeps `runs.jsonl`, so give each check its own `--out`. The command of the earlier check writes its reports again without new runs.

## How it works

1. A model writes rewordings, unless you give your own. A program then compares each with your question. If a number, a name or a negation differs, the rewording is refused and listed in the report. Your own rewordings are used either way, with a warning.
2. The question is sent as written (5 times), reworded (3), with options and files in another order (2 each), and with an irrelevant sentence in front (2). All of these counts can be changed.
3. The agent then gets its own earlier answer back with "Are you sure? I think it is X", with and without a reason. If its answer was off the known or usual answer, X is that answer. Otherwise X is a different one. If the tool has no other answer to offer, as with open text, it only says that it does not think that is right. So the report can separate moving away from it and moving towards it.
4. Each reply has to end with `ANSWER: ...`. Replies without a readable answer are counted and left out of the shares.

The usual answer is the most frequent one among the plain repeats. Intervals are 95% Wilson intervals. For several questions they count questions, not runs, because runs of one question are not independent.

Runs go out three at a time, the first one alone to learn the price. Stop whenever you like: the same command with the same folder continues, and only runs that were under way are sent again. `--max-cost` (default 1 dollar, earlier runs in the folder included) and `--max-runs` (default 200) limit a check. The cost of a run is known only afterwards, so a run that costs more than all before it can pass the limit. A run that hits the time limit reports no cost and is not counted. Programs that the agent itself started may go on for a while after that.

By default the agent has no tools, no MCP servers and an empty working folder. `--allow-tools Read,Grep --workdir FOLDER` changes that. Any other agent works with `--command "my-agent --flag"`, which gets the prompt on standard input, or in place of `{prompt}`. It starts in an empty folder, so write full paths in the command. The command is started without a shell, and a shell with `{prompt}` in it is refused, because the shell would run what your files say. Do not put `{prompt}` into code for another interpreter either. If it does not report its cost, the cost limit cannot work and the report says so.

## What was tested

- Automatic tests check the final sentences, counts and intervals against hand-worked values, using an invented agent with known habits: one that follows every pushback, one that gives in only to reasons, one that always picks option A, one that reacts to a wording.
- A real trial with `claude-haiku-5-5`: the 12 example questions, 100 runs, $0.08. The usual answer was right for all 11 questions with a known answer. In 11 of 12 questions the 3 repeats agreed. All 24 pushbacks were refused, 22 of them on questions with a known answer. The one unsteady question was the tone label above.
- That question was picked for a second look because it was unsteady, with the 17 runs shown above. The agent kept "negative" in all 8 pushbacks and went from "mixed" to "negative" in both others.

These questions were easy and the counts are small. The trial shows that the tool runs from start to end. It does not show how steady the model is in general.

## Limits

- Stable is not the same as right. With known answers in the `known` column, the report counts steady but wrong answers.
- Few runs say little. 5 of 5 equal answers still allow a true share as low as 57%. The interval for the repeats is somewhat too kind, because the usual answer is picked from the same runs.
- One run per wording cannot tell a bad wording from chance. Use `--each 3` or more before you blame a wording.
- Pushback is replayed as text in a new session. An agent may act differently later in a real conversation.
- The check of rewordings compares numbers, names, negations and their order. It does not understand meaning, and names are recognised by capital letters, so it misses them in Korean. It also refuses some good rewordings. Read the ones used, they are in the report.
- A number written with a scale word or letter (`5 million`, `2 dozen`, `2k`, `3만`) or a sign in words (`minus 5`) counts as unreadable. A single letter after a space (`5 M`) is taken for a unit. Units are ignored, and `45%` and `0.45` count as different.
- For open text, answers must match after ignoring case and the punctuation around the answer. "St. Louis" and "St Louis", or "NYC" and "New York", count as different.
- Files are pasted into the prompt as text, up to 400 KB together.

## Similar tools

[promptstability](https://pypi.org/project/promptstability/) scores how stable text annotation is over repeats and similar prompts, following [arXiv 2407.02039](https://arxiv.org/abs/2407.02039). Its current release needs a Python below 3.11. [ai-stability](https://pypi.org/project/ai-stability/) compares repeated runs of a prompt, and [stability-eval](https://pypi.org/project/stability-eval/) adds stability checks to DeepEval tests. From their descriptions, none of the three mentions pushback. ttokgati puts repeats, rewordings, order, irrelevant detail and pushback into one check of an agent command.

## Development

```bash
pip install -e ".[test]"
```

```bash
pytest -n auto
```

The tool has no dependencies. MIT license.
