"""File persistence: pristine data/ is never touched; mutable copies live in state/.

Safety: every request runs under one lock (see main.py); writes are atomic
(temp file + os.replace); a commit that fails halfway is rolled back.
"""
import json
import os
import shutil
from pathlib import Path

LOG_NAME = "actions_log.jsonl"
SEED_FILES = ["students.json", "parents.json", "coaches.json", "roadmaps.json",
              "sessions.json", "progress_logs.json", "faqs.json", "meta.json"]
EMPTY_LISTS = ["tasks.json", "feedback.json"]


def _atomic_write(path: Path, text: str) -> None:
    tmp = path.with_name(path.name + ".tmp")
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


class Store:
    def __init__(self, data_dir: Path, state_dir: Path):
        self.data_dir = Path(data_dir)
        self.state_dir = Path(state_dir)
        self.state_dir.mkdir(parents=True, exist_ok=True)
        if not all((self.state_dir / n).exists() for n in SEED_FILES + EMPTY_LISTS):
            self.reset()

    @property
    def log_path(self) -> Path:
        return self.state_dir / LOG_NAME

    def read(self, name: str):
        with open(self.state_dir / name, encoding="utf-8") as f:
            return json.load(f)

    def reset(self) -> None:
        """Restore the original dataset byte for byte and clear the log."""
        for name in SEED_FILES:
            tmp = self.state_dir / (name + ".tmp")
            shutil.copyfile(self.data_dir / name, tmp)
            os.replace(tmp, self.state_dir / name)
        for name in EMPTY_LISTS:
            _atomic_write(self.state_dir / name, "[]\n")
        _atomic_write(self.log_path, "")

    def commit(self, files: dict, log_entry: dict) -> None:
        """Write changed files, then append the log line. All or nothing."""
        old = {n: (self.state_dir / n).read_bytes() for n in files}
        log_size = self.log_path.stat().st_size if self.log_path.exists() else 0
        try:
            for name, data in files.items():
                _atomic_write(self.state_dir / name, json.dumps(data, indent=2, ensure_ascii=False) + "\n")
            with open(self.log_path, "a", encoding="utf-8", newline="\n") as f:
                f.write(json.dumps(log_entry, ensure_ascii=False) + "\n")
                f.flush()
                os.fsync(f.fileno())
        except BaseException:
            for name, raw in old.items():
                tmp = self.state_dir / (name + ".tmp")
                tmp.write_bytes(raw)
                os.replace(tmp, self.state_dir / name)
            with open(self.log_path, "r+b") as f:
                f.truncate(log_size)
            raise

    def read_log(self) -> list[dict]:
        if not self.log_path.exists():
            return []
        with open(self.log_path, encoding="utf-8") as f:
            return [json.loads(line) for line in f if line.strip()]
