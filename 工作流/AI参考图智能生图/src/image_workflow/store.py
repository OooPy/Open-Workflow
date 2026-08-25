"""SQLite state store with payload-drift and output-conflict detection."""

from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3
from typing import Any, Iterable

from .errors import ConflictError, GateError
from .prompt_compiler import PromptSpec


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class WorkflowStore:
    def __init__(self, path: Path, *, create: bool = True):
        self.path = path
        if create:
            self.path.parent.mkdir(parents=True, exist_ok=True)
        elif not self.path.is_file():
            raise GateError("任务状态库不存在；请先运行 prepare")
        self.connection = sqlite3.connect(path)
        self.connection.row_factory = sqlite3.Row
        self.connection.execute("PRAGMA foreign_keys = ON")
        if create:
            self._create_schema()

    def __enter__(self) -> "WorkflowStore":
        return self

    def __exit__(self, exc_type: object, exc: object, traceback: object) -> None:
        self.close()

    def close(self) -> None:
        self.connection.close()

    def _create_schema(self) -> None:
        self.connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS tasks (
                task_id TEXT PRIMARY KEY,
                payload_hash TEXT NOT NULL,
                config_json TEXT NOT NULL,
                run_dir TEXT NOT NULL,
                status TEXT NOT NULL,
                confirmed_by TEXT,
                review_evidence TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS prompts (
                task_id TEXT NOT NULL,
                prompt_id TEXT NOT NULL,
                sequence INTEGER NOT NULL,
                shot_id TEXT NOT NULL,
                prompt_hash TEXT NOT NULL,
                prompt_text TEXT NOT NULL,
                expected_filename TEXT NOT NULL,
                aspect_ratio TEXT NOT NULL,
                PRIMARY KEY (task_id, prompt_id),
                UNIQUE (task_id, sequence),
                FOREIGN KEY (task_id) REFERENCES tasks(task_id)
            );
            CREATE TABLE IF NOT EXISTS outputs (
                task_id TEXT NOT NULL,
                prompt_id TEXT NOT NULL,
                file_path TEXT NOT NULL,
                file_hash TEXT NOT NULL,
                width INTEGER NOT NULL,
                height INTEGER NOT NULL,
                image_format TEXT NOT NULL,
                source TEXT NOT NULL,
                created_at TEXT NOT NULL,
                PRIMARY KEY (task_id, prompt_id),
                UNIQUE (task_id, file_hash),
                FOREIGN KEY (task_id, prompt_id) REFERENCES prompts(task_id, prompt_id)
            );
            """
        )
        self.connection.commit()

    def register_task(
        self,
        *,
        task_id: str,
        config_hash: str,
        config_snapshot: dict[str, Any],
        run_dir: Path,
        prompts: Iterable[PromptSpec],
    ) -> bool:
        prompt_list = list(prompts)
        existing = self.connection.execute(
            "SELECT payload_hash FROM tasks WHERE task_id = ?", (task_id,)
        ).fetchone()
        if existing:
            if existing["payload_hash"] != config_hash:
                raise ConflictError(
                    f"task.id={task_id} 已存在，但配置内容发生漂移；请使用新的 task.id"
                )
            stored = self.connection.execute(
                "SELECT prompt_id, prompt_hash, expected_filename FROM prompts "
                "WHERE task_id = ? ORDER BY sequence",
                (task_id,),
            ).fetchall()
            requested = [
                (prompt.prompt_id, prompt.prompt_hash, prompt.expected_filename)
                for prompt in prompt_list
            ]
            observed = [
                (row["prompt_id"], row["prompt_hash"], row["expected_filename"])
                for row in stored
            ]
            if observed != requested:
                raise ConflictError(f"task.id={task_id} 的 Prompt 快照与数据库冲突")
            return False

        timestamp = _now()
        with self.connection:
            self.connection.execute(
                "INSERT INTO tasks "
                "(task_id, payload_hash, config_json, run_dir, status, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, 'PREPARED', ?, ?)",
                (
                    task_id,
                    config_hash,
                    json.dumps(config_snapshot, ensure_ascii=False, sort_keys=True),
                    str(run_dir),
                    timestamp,
                    timestamp,
                ),
            )
            self.connection.executemany(
                "INSERT INTO prompts "
                "(task_id, prompt_id, sequence, shot_id, prompt_hash, prompt_text, "
                "expected_filename, aspect_ratio) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                [
                    (
                        task_id,
                        prompt.prompt_id,
                        prompt.sequence,
                        prompt.shot_id,
                        prompt.prompt_hash,
                        prompt.text,
                        prompt.expected_filename,
                        prompt.aspect_ratio,
                    )
                    for prompt in prompt_list
                ],
            )
        return True

    def assert_task(self, task_id: str, config_hash: str) -> sqlite3.Row:
        row = self.connection.execute(
            "SELECT * FROM tasks WHERE task_id = ?", (task_id,)
        ).fetchone()
        if row is None:
            raise GateError("任务尚未 prepare；请先生成 Prompt 包")
        if row["payload_hash"] != config_hash:
            raise ConflictError(
                f"task.id={task_id} 的当前配置与已登记快照不一致；请更换 task.id"
            )
        return row

    def has_task(self, task_id: str) -> bool:
        row = self.connection.execute(
            "SELECT 1 FROM tasks WHERE task_id = ?", (task_id,)
        ).fetchone()
        return row is not None

    def get_output(self, task_id: str, prompt_id: str) -> sqlite3.Row | None:
        return self.connection.execute(
            "SELECT * FROM outputs WHERE task_id = ? AND prompt_id = ?",
            (task_id, prompt_id),
        ).fetchone()

    def output_hash_owner(self, task_id: str, file_hash: str) -> str | None:
        row = self.connection.execute(
            "SELECT prompt_id FROM outputs WHERE task_id = ? AND file_hash = ?",
            (task_id, file_hash),
        ).fetchone()
        return str(row["prompt_id"]) if row else None

    def record_output(
        self,
        *,
        task_id: str,
        prompt_id: str,
        file_path: Path,
        file_hash: str,
        width: int,
        height: int,
        image_format: str,
        source: str,
    ) -> bool:
        existing = self.get_output(task_id, prompt_id)
        if existing:
            if (
                existing["file_hash"] == file_hash
                and Path(existing["file_path"]).resolve() == file_path.resolve()
            ):
                return False
            raise ConflictError(f"{prompt_id} 已绑定不同输出，拒绝覆盖")
        owner = self.output_hash_owner(task_id, file_hash)
        if owner is not None and owner != prompt_id:
            raise ConflictError(f"{prompt_id} 与 {owner} 使用了完全相同的图片")
        with self.connection:
            self.connection.execute(
                "INSERT INTO outputs "
                "(task_id, prompt_id, file_path, file_hash, width, height, image_format, source, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    task_id,
                    prompt_id,
                    str(file_path.resolve()),
                    file_hash,
                    width,
                    height,
                    image_format,
                    source,
                    _now(),
                ),
            )
        self.mark_generated_if_complete(task_id)
        return True

    def mark_generated_if_complete(self, task_id: str) -> bool:
        counts = self.connection.execute(
            "SELECT "
            "(SELECT COUNT(*) FROM prompts WHERE task_id = ?) AS prompt_count, "
            "(SELECT COUNT(*) FROM outputs WHERE task_id = ?) AS output_count",
            (task_id, task_id),
        ).fetchone()
        complete = counts["prompt_count"] > 0 and counts["prompt_count"] == counts["output_count"]
        if complete:
            with self.connection:
                self.connection.execute(
                    "UPDATE tasks SET status = CASE WHEN status = 'COMPLETED' THEN status ELSE 'GENERATED' END, "
                    "updated_at = ? WHERE task_id = ?",
                    (_now(), task_id),
                )
        return bool(complete)

    def complete(self, task_id: str, *, confirmed_by: str, evidence: str) -> None:
        task = self.connection.execute(
            "SELECT status FROM tasks WHERE task_id = ?", (task_id,)
        ).fetchone()
        if task is None:
            raise GateError("任务不存在")
        if task["status"] not in {"GENERATED", "COMPLETED"}:
            raise GateError("所有图片完成导入和校验后才能标记 COMPLETED")
        with self.connection:
            self.connection.execute(
                "UPDATE tasks SET status = 'COMPLETED', confirmed_by = ?, "
                "review_evidence = ?, updated_at = ? WHERE task_id = ?",
                (confirmed_by, evidence, _now(), task_id),
            )

    def report(self, task_id: str) -> dict[str, Any]:
        task = self.connection.execute(
            "SELECT * FROM tasks WHERE task_id = ?", (task_id,)
        ).fetchone()
        if task is None:
            raise GateError(f"任务不存在：{task_id}")
        prompts = self.connection.execute(
            "SELECT p.prompt_id, p.sequence, p.expected_filename, p.aspect_ratio, "
            "o.file_path, o.file_hash, o.width, o.height, o.image_format, o.source "
            "FROM prompts p LEFT JOIN outputs o "
            "ON p.task_id = o.task_id AND p.prompt_id = o.prompt_id "
            "WHERE p.task_id = ? ORDER BY p.sequence",
            (task_id,),
        ).fetchall()
        return {
            "task_id": task_id,
            "status": task["status"],
            "prompt_count": len(prompts),
            "output_count": sum(1 for row in prompts if row["file_path"]),
            "confirmed_by": task["confirmed_by"],
            "review_evidence": task["review_evidence"],
            "items": [dict(row) for row in prompts],
        }
