"""基于 aiosqlite 的 JobStore / AccountStore 实现。

使用 WAL 与原子 UPDATE 抢占任务，适合单机 Phase 0。
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

import aiosqlite

from rmf_core.crypto import SecretBox
from rmf_core.errors import StoreError
from rmf_core.models import Job, JobEvent, JobSpec, JobStatus, JobType, utc_now


def _dt_to_str(value: datetime | None) -> str | None:
    """datetime 转 ISO 字符串。"""
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.isoformat()


def _str_to_dt(value: str | None) -> datetime | None:
    """ISO 字符串转 datetime。"""
    if not value:
        return None
    return datetime.fromisoformat(value)


class SqliteStore:
    """同时实现任务与账号存储的 SQLite 仓库。"""

    def __init__(
        self,
        db_path: str | Path,
        *,
        secrets_key: str | None = None,
    ) -> None:
        """初始化。

        参数:
            db_path: 数据库文件路径。
            secrets_key: 可选 Fernet 密钥/口令，用于加密账号 secrets。
        """
        self.db_path = Path(db_path)
        self._conn: aiosqlite.Connection | None = None
        self._box = SecretBox(secrets_key)

    async def connect(self) -> None:
        """打开连接并建表。"""
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = await aiosqlite.connect(self.db_path)
        self._conn.row_factory = aiosqlite.Row
        await self._conn.execute("PRAGMA journal_mode=WAL;")
        await self._conn.execute("PRAGMA busy_timeout=5000;")
        await self._conn.execute("PRAGMA synchronous=NORMAL;")
        await self._init_schema()
        await self._conn.commit()

    async def close(self) -> None:
        """关闭连接。"""
        if self._conn is not None:
            await self._conn.close()
            self._conn = None

    def _require(self) -> aiosqlite.Connection:
        """获取连接或抛错。"""
        if self._conn is None:
            raise StoreError("数据库未连接，请先调用 connect()")
        return self._conn

    async def _init_schema(self) -> None:
        """创建表结构。"""
        conn = self._require()
        await conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS jobs (
                id TEXT PRIMARY KEY,
                provider_id TEXT NOT NULL,
                type TEXT NOT NULL,
                status TEXT NOT NULL,
                stage TEXT NOT NULL DEFAULT '',
                message TEXT NOT NULL DEFAULT '',
                priority INTEGER NOT NULL DEFAULT 100,
                attempt INTEGER NOT NULL DEFAULT 0,
                max_attempts INTEGER NOT NULL DEFAULT 1,
                input_json TEXT NOT NULL DEFAULT '{}',
                result_json TEXT NOT NULL DEFAULT '{}',
                error_code TEXT,
                idempotency_key TEXT,
                worker_id TEXT,
                cancel_requested INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                started_at TEXT,
                finished_at TEXT
            );
            CREATE UNIQUE INDEX IF NOT EXISTS idx_jobs_idem
                ON jobs(idempotency_key) WHERE idempotency_key IS NOT NULL;
            CREATE INDEX IF NOT EXISTS idx_jobs_claim
                ON jobs(status, priority, created_at);

            CREATE TABLE IF NOT EXISTS job_events (
                id TEXT PRIMARY KEY,
                job_id TEXT NOT NULL,
                ts TEXT NOT NULL,
                stage TEXT NOT NULL,
                level TEXT NOT NULL,
                message TEXT NOT NULL,
                data_json TEXT NOT NULL DEFAULT '{}',
                FOREIGN KEY(job_id) REFERENCES jobs(id)
            );
            CREATE INDEX IF NOT EXISTS idx_events_job ON job_events(job_id, ts);

            CREATE TABLE IF NOT EXISTS accounts (
                id TEXT PRIMARY KEY,
                provider_id TEXT NOT NULL,
                email TEXT NOT NULL,
                status TEXT NOT NULL,
                profile_json TEXT NOT NULL DEFAULT '{}',
                secret_blob TEXT NOT NULL DEFAULT '',
                remote_status_json TEXT NOT NULL DEFAULT '{}',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                UNIQUE(provider_id, email)
            );
            CREATE TABLE IF NOT EXISTS admin_auth (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                password_hash TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS app_settings (
                key TEXT PRIMARY KEY,
                value_json TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            """
        )
        # 兼容旧库：补列
        for col_sql in (
            "ALTER TABLE accounts ADD COLUMN secret_blob TEXT NOT NULL DEFAULT ''",
            "ALTER TABLE accounts ADD COLUMN remote_status_json TEXT NOT NULL DEFAULT '{}'",
        ):
            try:
                await conn.execute(col_sql)
            except Exception:
                pass

    def _row_to_job(self, row: aiosqlite.Row) -> Job:
        """行映射为 Job。"""
        return Job(
            id=row["id"],
            provider_id=row["provider_id"],
            type=JobType(row["type"]),
            status=JobStatus(row["status"]),
            stage=row["stage"] or "",
            message=row["message"] or "",
            priority=int(row["priority"]),
            attempt=int(row["attempt"]),
            max_attempts=int(row["max_attempts"]),
            input=json.loads(row["input_json"] or "{}"),
            result=json.loads(row["result_json"] or "{}"),
            error_code=row["error_code"],
            idempotency_key=row["idempotency_key"],
            worker_id=row["worker_id"],
            cancel_requested=bool(row["cancel_requested"]),
            created_at=_str_to_dt(row["created_at"]) or utc_now(),
            started_at=_str_to_dt(row["started_at"]),
            finished_at=_str_to_dt(row["finished_at"]),
        )

    async def enqueue(self, spec: JobSpec) -> Job:
        """入队；幂等键命中则返回已有任务。"""
        conn = self._require()
        if spec.idempotency_key:
            cur = await conn.execute(
                "SELECT * FROM jobs WHERE idempotency_key = ?",
                (spec.idempotency_key,),
            )
            row = await cur.fetchone()
            if row is not None:
                return self._row_to_job(row)

        job_id = Job.new_id()
        now = _dt_to_str(utc_now())
        try:
            await conn.execute(
                """
                INSERT INTO jobs (
                    id, provider_id, type, status, stage, message, priority,
                    attempt, max_attempts, input_json, result_json, error_code,
                    idempotency_key, worker_id, cancel_requested, created_at
                ) VALUES (?, ?, ?, ?, '', '', ?, 0, 1, ?, '{}', NULL, ?, NULL, 0, ?)
                """,
                (
                    job_id,
                    spec.provider,
                    str(spec.type),
                    JobStatus.QUEUED.value,
                    int(spec.priority),
                    json.dumps(spec.input or {}, ensure_ascii=False),
                    spec.idempotency_key,
                    now,
                ),
            )
            await conn.commit()
        except aiosqlite.IntegrityError:
            # 并发幂等冲突：再查一次
            if spec.idempotency_key:
                cur = await conn.execute(
                    "SELECT * FROM jobs WHERE idempotency_key = ?",
                    (spec.idempotency_key,),
                )
                row = await cur.fetchone()
                if row is not None:
                    return self._row_to_job(row)
            raise StoreError("入队失败：唯一约束冲突") from None

        job = await self.get_job(job_id)
        assert job is not None
        await self.append_event(job_id, stage="queued", message="任务已入队")
        return job

    async def get_job(self, job_id: str) -> Job | None:
        """按 ID 查询。"""
        conn = self._require()
        cur = await conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,))
        row = await cur.fetchone()
        return self._row_to_job(row) if row else None

    async def list_jobs(
        self,
        *,
        status: str | None = None,
        provider_id: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[Job]:
        """按创建时间倒序列出任务。"""
        conn = self._require()
        limit = max(1, min(200, int(limit)))
        offset = max(0, int(offset))
        clauses: list[str] = []
        params: list[Any] = []
        if status:
            clauses.append("status = ?")
            params.append(status)
        if provider_id:
            clauses.append("provider_id = ?")
            params.append(provider_id)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        params.extend([limit, offset])
        cur = await conn.execute(
            f"SELECT * FROM jobs {where} ORDER BY created_at DESC LIMIT ? OFFSET ?",
            params,
        )
        rows = await cur.fetchall()
        return [self._row_to_job(r) for r in rows]

    async def claim_next_job(self, worker_id: str) -> Job | None:
        """原子抢占优先级最高、创建最早的 queued 任务。"""
        conn = self._require()
        # 先选出候选再条件更新，避免长时间锁
        cur = await conn.execute(
            """
            SELECT id FROM jobs
            WHERE status = ?
            ORDER BY priority ASC, created_at ASC
            LIMIT 1
            """,
            (JobStatus.QUEUED.value,),
        )
        row = await cur.fetchone()
        if row is None:
            return None
        job_id = row["id"]
        now = _dt_to_str(utc_now())
        cur = await conn.execute(
            """
            UPDATE jobs
            SET status = ?, worker_id = ?, started_at = ?, attempt = attempt + 1,
                stage = 'claimed', message = '已被 worker 抢占'
            WHERE id = ? AND status = ?
            """,
            (JobStatus.RUNNING.value, worker_id, now, job_id, JobStatus.QUEUED.value),
        )
        await conn.commit()
        if cur.rowcount != 1:
            # 被其它 worker 抢走，下一轮再试
            return None
        await self.append_event(
            job_id,
            stage="claimed",
            message=f"worker={worker_id} 已抢占",
            data={"worker_id": worker_id},
        )
        return await self.get_job(job_id)

    async def update_stage(self, job_id: str, stage: str, message: str = "") -> None:
        """更新阶段字段。"""
        conn = self._require()
        await conn.execute(
            "UPDATE jobs SET stage = ?, message = ? WHERE id = ?",
            (stage, message, job_id),
        )
        await conn.commit()

    async def append_event(
        self,
        job_id: str,
        *,
        stage: str,
        message: str,
        level: str = "info",
        data: dict[str, Any] | None = None,
    ) -> JobEvent:
        """写入事件。"""
        conn = self._require()
        event_id = str(uuid4())
        ts = utc_now()
        await conn.execute(
            """
            INSERT INTO job_events (id, job_id, ts, stage, level, message, data_json)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                event_id,
                job_id,
                _dt_to_str(ts),
                stage,
                level,
                message,
                json.dumps(data or {}, ensure_ascii=False),
            ),
        )
        await conn.commit()
        return JobEvent(
            id=event_id,
            job_id=job_id,
            ts=ts,
            stage=stage,
            level=level,
            message=message,
            data=data or {},
        )

    async def list_events(self, job_id: str) -> list[JobEvent]:
        """按时间列出事件。"""
        conn = self._require()
        cur = await conn.execute(
            "SELECT * FROM job_events WHERE job_id = ? ORDER BY ts ASC",
            (job_id,),
        )
        rows = await cur.fetchall()
        events: list[JobEvent] = []
        for row in rows:
            events.append(
                JobEvent(
                    id=row["id"],
                    job_id=row["job_id"],
                    ts=_str_to_dt(row["ts"]) or utc_now(),
                    stage=row["stage"],
                    level=row["level"],
                    message=row["message"],
                    data=json.loads(row["data_json"] or "{}"),
                )
            )
        return events

    async def complete(self, job_id: str, result: dict[str, Any], message: str = "") -> None:
        """标记成功。"""
        conn = self._require()
        now = _dt_to_str(utc_now())
        await conn.execute(
            """
            UPDATE jobs
            SET status = ?, stage = 'done', message = ?, result_json = ?,
                finished_at = ?, error_code = NULL
            WHERE id = ?
            """,
            (
                JobStatus.SUCCEEDED.value,
                message or "成功",
                json.dumps(result or {}, ensure_ascii=False),
                now,
                job_id,
            ),
        )
        await conn.commit()
        await self.append_event(job_id, stage="done", message=message or "成功", data=result)

    async def fail(
        self,
        job_id: str,
        *,
        error_code: str,
        message: str,
        stage: str | None = None,
    ) -> None:
        """标记失败。"""
        conn = self._require()
        now = _dt_to_str(utc_now())
        await conn.execute(
            """
            UPDATE jobs
            SET status = ?, stage = ?, message = ?, error_code = ?, finished_at = ?
            WHERE id = ?
            """,
            (
                JobStatus.FAILED.value,
                stage or "failed",
                message,
                error_code,
                now,
                job_id,
            ),
        )
        await conn.commit()
        await self.append_event(
            job_id,
            stage=stage or "failed",
            message=message,
            level="error",
            data={"error_code": error_code},
        )

    async def cancel(self, job_id: str, message: str = "已取消") -> None:
        """标记取消。"""
        conn = self._require()
        now = _dt_to_str(utc_now())
        await conn.execute(
            """
            UPDATE jobs
            SET status = ?, stage = 'cancelled', message = ?, error_code = 'cancelled',
                finished_at = ?, cancel_requested = 1
            WHERE id = ?
            """,
            (JobStatus.CANCELLED.value, message, now, job_id),
        )
        await conn.commit()
        await self.append_event(job_id, stage="cancelled", message=message, level="warn")

    async def request_cancel(self, job_id: str) -> None:
        """设置取消标志。"""
        conn = self._require()
        await conn.execute(
            "UPDATE jobs SET cancel_requested = 1 WHERE id = ?",
            (job_id,),
        )
        await conn.commit()
        await self.append_event(job_id, stage="cancel_requested", message="已请求取消", level="warn")

    async def is_cancel_requested(self, job_id: str) -> bool:
        """查询取消标志。"""
        conn = self._require()
        cur = await conn.execute(
            "SELECT cancel_requested FROM jobs WHERE id = ?",
            (job_id,),
        )
        row = await cur.fetchone()
        return bool(row["cancel_requested"]) if row else False

    async def upsert_account(
        self,
        *,
        provider_id: str,
        email: str,
        status: str,
        profile: dict[str, Any] | None = None,
        secrets: dict[str, Any] | None = None,
    ) -> str:
        """创建或更新账号；secrets 加密写入 secret_blob。"""
        conn = self._require()
        now = _dt_to_str(utc_now())
        cur = await conn.execute(
            "SELECT id, secret_blob FROM accounts WHERE provider_id = ? AND email = ?",
            (provider_id, email),
        )
        row = await cur.fetchone()
        profile_json = json.dumps(profile or {}, ensure_ascii=False)
        secret_blob = self._box.encrypt_dict(secrets) if secrets else ""
        if row:
            account_id = row["id"]
            # 未传 secrets 时保留原密文
            if not secrets:
                secret_blob = row["secret_blob"] or ""
            await conn.execute(
                """
                UPDATE accounts
                SET status = ?, profile_json = ?, secret_blob = ?, updated_at = ?
                WHERE id = ?
                """,
                (status, profile_json, secret_blob, now, account_id),
            )
        else:
            account_id = str(uuid4())
            await conn.execute(
                """
                INSERT INTO accounts (
                    id, provider_id, email, status, profile_json, secret_blob,
                    created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    account_id,
                    provider_id,
                    email,
                    status,
                    profile_json,
                    secret_blob,
                    now,
                    now,
                ),
            )
        await conn.commit()
        return account_id

    def _row_to_account(
        self,
        row: aiosqlite.Row,
        *,
        include_secrets: bool,
    ) -> dict[str, Any]:
        """行转账号字典。"""
        remote_raw = "{}"
        try:
            remote_raw = row["remote_status_json"] or "{}"
        except (KeyError, IndexError):
            remote_raw = "{}"
        try:
            remote_status = json.loads(remote_raw)
        except json.JSONDecodeError:
            remote_status = {}
        out: dict[str, Any] = {
            "id": row["id"],
            "provider_id": row["provider_id"],
            "email": row["email"],
            "status": row["status"],
            "profile": json.loads(row["profile_json"] or "{}"),
            "remote_status": remote_status if isinstance(remote_status, dict) else {},
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
            "has_secrets": bool(row["secret_blob"]),
        }
        if include_secrets:
            out["secrets"] = self._box.decrypt_dict(row["secret_blob"] or "")
        return out

    async def get_account(
        self,
        account_id: str,
        *,
        include_secrets: bool = False,
    ) -> dict[str, Any] | None:
        """按 id 查询账号。"""
        conn = self._require()
        cur = await conn.execute("SELECT * FROM accounts WHERE id = ?", (account_id,))
        row = await cur.fetchone()
        if not row:
            return None
        return self._row_to_account(row, include_secrets=include_secrets)

    async def list_accounts(
        self,
        *,
        provider_id: str | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> list[dict[str, Any]]:
        """列表账号（不含 secrets 明文）。"""
        conn = self._require()
        limit = max(1, min(500, int(limit)))
        offset = max(0, int(offset))
        if provider_id:
            cur = await conn.execute(
                """
                SELECT * FROM accounts WHERE provider_id = ?
                ORDER BY updated_at DESC LIMIT ? OFFSET ?
                """,
                (provider_id, limit, offset),
            )
        else:
            cur = await conn.execute(
                "SELECT * FROM accounts ORDER BY updated_at DESC LIMIT ? OFFSET ?",
                (limit, offset),
            )
        rows = await cur.fetchall()
        return [self._row_to_account(r, include_secrets=False) for r in rows]

    async def get_admin_password_hash(self) -> str | None:
        """读取管理员密码哈希。"""
        conn = self._require()
        cur = await conn.execute("SELECT password_hash FROM admin_auth WHERE id = 1")
        row = await cur.fetchone()
        return str(row["password_hash"]) if row else None

    async def set_admin_password_hash(self, password_hash: str) -> None:
        """写入/更新管理员密码哈希。"""
        conn = self._require()
        now = _dt_to_str(utc_now())
        await conn.execute(
            """
            INSERT INTO admin_auth (id, password_hash, created_at, updated_at)
            VALUES (1, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                password_hash = excluded.password_hash,
                updated_at = excluded.updated_at
            """,
            (password_hash, now, now),
        )
        await conn.commit()

    async def get_setting(self, key: str, default: Any = None) -> Any:
        """读取 JSON 设置。"""
        conn = self._require()
        cur = await conn.execute(
            "SELECT value_json FROM app_settings WHERE key = ?",
            (key,),
        )
        row = await cur.fetchone()
        if not row:
            return default
        try:
            return json.loads(row["value_json"])
        except json.JSONDecodeError:
            return default

    async def set_setting(self, key: str, value: Any) -> None:
        """写入 JSON 设置。"""
        conn = self._require()
        now = _dt_to_str(utc_now())
        await conn.execute(
            """
            INSERT INTO app_settings (key, value_json, updated_at)
            VALUES (?, ?, ?)
            ON CONFLICT(key) DO UPDATE SET
                value_json = excluded.value_json,
                updated_at = excluded.updated_at
            """,
            (key, json.dumps(value, ensure_ascii=False), now),
        )
        await conn.commit()

    async def get_accounts_with_secrets(
        self,
        *,
        emails: list[str] | None = None,
        provider_id: str | None = None,
        limit: int = 500,
    ) -> list[dict[str, Any]]:
        """加载含解密 secrets 的账号（供远端上传）。"""
        conn = self._require()
        limit = max(1, min(2000, int(limit)))
        clauses: list[str] = []
        params: list[Any] = []
        if provider_id:
            clauses.append("provider_id = ?")
            params.append(provider_id)
        if emails:
            cleaned = sorted({e.strip().lower() for e in emails if e and str(e).strip()})
            if cleaned:
                placeholders = ",".join("?" for _ in cleaned)
                clauses.append(f"lower(email) IN ({placeholders})")
                params.extend(cleaned)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        params.append(limit)
        cur = await conn.execute(
            f"SELECT * FROM accounts {where} ORDER BY updated_at DESC LIMIT ?",
            params,
        )
        rows = await cur.fetchall()
        return [self._row_to_account(r, include_secrets=True) for r in rows]

    async def apply_remote_status_rows(
        self,
        rows: list[dict[str, Any]],
        *,
        backend: str,
    ) -> int:
        """按 email 写回 remote_status；匹配本地账号数。"""
        conn = self._require()
        now = _dt_to_str(utc_now())
        written = 0
        for row in rows:
            email = str(row.get("email") or "").strip().lower()
            if not email:
                continue
            payload = {
                "backend": backend,
                "classification": row.get("classification"),
                "action": row.get("action"),
                "http_status": row.get("http_status"),
                "raw_status": row.get("raw_status"),
                "message": row.get("message"),
                "synced_at": now,
            }
            cur = await conn.execute(
                """
                UPDATE accounts
                SET remote_status_json = ?, updated_at = ?
                WHERE lower(email) = ?
                """,
                (json.dumps(payload, ensure_ascii=False), now, email),
            )
            if cur.rowcount:
                written += int(cur.rowcount)
        await conn.commit()
        return written
