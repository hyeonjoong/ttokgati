"""Send prompts to an agent command, a few at a time, and keep every answer in a file so that a stopped check can go on."""

import hashlib
import json
import os
import re
import shlex
import shutil
import subprocess
import tempfile
import threading
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from pathlib import Path

SHELLS = {"sh", "bash", "zsh", "dash", "ksh", "fish", "cmd", "powershell", "pwsh"}


class RunError(RuntimeError):
    """The check cannot go on. The message says why. A failed run can still have cost something."""

    def __init__(self, message, cost=0.0):
        super().__init__(message)
        self.cost = cost


def default_command(model="", tools=""):
    command = ["claude", "-p", "--strict-mcp-config", "--setting-sources", "", "--no-session-persistence", "--output-format", "json", "--tools", tools]
    return command + (["--allowedTools", tools] if tools else []) + (["--model", model] if model else [])


def split_command(text):
    try:
        parts = shlex.split(text, posix=os.name != "nt")
    except ValueError as error:
        raise RunError(f"cannot read --command: {error}") from None
    if os.name == "nt":
        parts = [p[1:-1] if len(p) > 1 and p[0] == p[-1] == '"' else p for p in parts]
    if not parts:
        raise RunError("--command is empty")
    if any("{prompt}" in p for p in parts) and any(re.split(r"[\\/]", p)[-1].lower().removesuffix(".exe") in SHELLS for p in parts):
        raise RunError("{prompt} must not go into a shell, which would run what the question and files say. Leave it out, the prompt then goes to standard input")
    return parts


def read_output(stdout):
    """Text, cost and model from claude's JSON, or plain text from any other command."""
    try:
        data = json.loads(stdout)
    except ValueError:
        data = None
    if isinstance(data, dict) and data.get("type") == "result" and "result" not in data:  # claude stopped without an answer
        raise RunError(f"the agent gave no answer: {data.get('subtype', '')}", data.get("total_cost_usd") or 0)
    if not isinstance(data, dict) or "result" not in data:
        return {"output": stdout, "cost": None, "model": ""}
    if data.get("is_error"):
        raise RunError(f"the agent reported an error: {str(data['result'])[:200]}", data.get("total_cost_usd") or 0)
    used = data.get("modelUsage")
    text = str(data["result"]).encode("utf-8", "replace").decode("utf-8")  # half a character would make the answer impossible to save
    return {"output": text, "cost": data.get("total_cost_usd"), "model": ", ".join(used) if isinstance(used, dict) else ""}


def only_one(folder):
    """Hold the folder, so that a second check cannot pay for the same runs. The system lets go when the process ends."""
    handle = (Path(folder) / ".lock").open("a")
    try:
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        handle.close()
        raise RunError(f"another check is using {folder}. Wait for it, or choose another folder with --out") from None
    return handle


class Runner:
    def __init__(self, folder, command, jobs=3, max_cost=1.0, timeout=180, workdir=None, tell=lambda text: None):
        self.folder, self.command, self.jobs, self.max_cost = Path(folder), command, jobs, max_cost
        self.timeout, self.workdir, self.tell = timeout, workdir, tell
        self.file = self.folder / "runs.jsonl"
        self.lock = threading.Lock()
        self.done, self.spent, self.new, self.failed, self.largest, self.stopped = {}, 0.0, 0, [], 0.0, ""
        self.asked, self.in_a_row = set(), 0
        old = self.file.read_text(encoding="utf-8", errors="replace") if self.file.exists() else ""
        self.cut = bool(old) and not old.endswith("\n")
        if old:
            for line in old.split("\n"):
                try:
                    record = json.loads(line)
                    if "failed" in record:
                        self.pay(record["cost"])
                        continue
                    self.done[record["key"]] = record
                except (ValueError, KeyError, TypeError):
                    continue  # a line cut off when the last check was stopped
                self.count(record)

    def count(self, record):
        self.pay(record.get("cost") or 0)

    def pay(self, cost):
        self.spent += cost
        self.largest = max(self.largest, cost)

    def key(self, ask):
        parts = json.dumps([self.command, str(self.workdir or ""), ask.question.id, ask.kind, ask.rep, ask.prompt], ensure_ascii=False)
        return hashlib.sha256(parts.encode("utf-8")).hexdigest()[:20]

    def get(self, ask):
        return self.done.get(self.key(ask))

    def used(self):
        """The answers of this check. The folder can also hold those of another model or question."""
        return [self.done[k] for k in self.asked if k in self.done]

    def call(self, prompt):
        program = shutil.which(self.command[0])
        if not program:
            raise RunError(f"command not found: {self.command[0]}")
        inline = any("{prompt}" in part for part in self.command)
        if inline and program.lower().endswith((".bat", ".cmd")):
            raise RunError("{prompt} cannot be passed safely to a batch file. Leave it out, the prompt then goes to standard input")
        args = [os.path.abspath(program), *(part.replace("{prompt}", prompt) for part in self.command[1:])]
        with tempfile.TemporaryDirectory(prefix="ttokgati-", ignore_cleanup_errors=True) as empty:
            try:
                done = subprocess.run(args, input="" if inline else prompt, capture_output=True, encoding="utf-8", errors="replace", timeout=self.timeout, cwd=self.workdir or empty)
            except subprocess.TimeoutExpired:
                raise RunError(f"no answer within {self.timeout} seconds") from None
            except (OSError, ValueError) as error:  # ValueError: a zero byte in an argument
                raise RunError(f"the command could not start: {error}") from None
        if done.returncode:
            if done.stdout.lstrip().startswith("{"):
                read_output(done.stdout)  # claude reports its errors, and what they cost, this way
            raise RunError(f"the command ended with code {done.returncode}: {(done.stderr or done.stdout).strip()[:200]}")
        return read_output(done.stdout)

    def one(self, ask):
        record = {"key": self.key(ask), "question": ask.question.id, "kind": ask.kind, "rep": ask.rep, "label": ask.label} | self.call(ask.prompt)
        with self.lock:
            self.save(record)
            self.done[record["key"]] = record
            self.count(record)
            self.new += 1

    def save(self, record):
        self.folder.mkdir(parents=True, exist_ok=True)
        with self.file.open("a", encoding="utf-8", newline="\n") as handle:
            handle.write(("\n" if self.cut else "") + json.dumps(record, ensure_ascii=False) + "\n")
        self.cut = False

    def over(self, waiting):
        """True when one more run could pass the limit, counting what is still under way. The first run goes alone, to learn the price."""
        return (bool(waiting) and not self.done) or self.spent >= self.max_cost or self.spent + self.largest * (waiting + 1) > self.max_cost + 1e-9

    def run(self, asks):
        self.asked |= {self.key(a) for a in asks}
        todo = [a for a in asks if self.key(a) not in self.done]
        waiting = {}
        with ThreadPoolExecutor(max_workers=self.jobs) as pool:
            try:
                while (todo and not self.stopped) or waiting:
                    while todo and not self.stopped and len(waiting) < self.jobs:
                        if self.over(len(waiting)):
                            if not waiting:
                                self.stopped = f"one more run could pass the cost limit of ${self.max_cost:.2f} (${self.spent:.4f} spent)"
                            break
                        ask = todo.pop(0)
                        waiting[pool.submit(self.one, ask)] = ask
                    if not waiting:
                        break
                    for future in wait(waiting, return_when=FIRST_COMPLETED)[0]:
                        ask = waiting.pop(future)
                        try:
                            future.result()
                            self.in_a_row = 0
                        except RunError as error:
                            self.in_a_row += 1
                            if error.cost:
                                with self.lock:
                                    self.save({"failed": str(error), "cost": error.cost})
                                    self.pay(error.cost)
                            self.failed.append(f"{ask.question.id}, {ask.kind}: {error}")
                            if self.in_a_row >= 3:
                                self.stopped = f"three runs in a row failed, the last with: {error}"
                    self.tell(f"{self.new} new runs, ${self.spent:.4f}")
            except KeyboardInterrupt:
                self.stopped = "stopped by you"
                pool.shutdown(cancel_futures=True)
