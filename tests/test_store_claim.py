"""存储层抢占与入队单测。"""

from __future__ import annotations

from pathlib import Path

import pytest

from rmf_core.models import JobSpec, JobStatus, JobType
from rmf_store.sqlite_store import SqliteStore


@pytest.mark.asyncio
async def test_claim_next_job(tmp_path: Path) -> None:
    """入队后可被 worker 原子抢占。"""
    store = SqliteStore(tmp_path / "t.db")
    await store.connect()
    try:
        job = await store.enqueue(
            JobSpec(provider="demo", type=JobType.REGISTER, input={}, priority=10)
        )
        assert job.status == JobStatus.QUEUED

        claimed = await store.claim_next_job("w1")
        assert claimed is not None
        assert claimed.id == job.id
        assert claimed.status == JobStatus.RUNNING
        assert claimed.worker_id == "w1"

        # 队列已空
        again = await store.claim_next_job("w2")
        assert again is None
    finally:
        await store.close()
