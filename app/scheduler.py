"""APScheduler setup to run batch fetches 3 times a day, every day."""

from __future__ import annotations

import logging

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger

from app.config import Settings
from app.models import ScheduleStatus
from app.service import FetcherService

logger = logging.getLogger(__name__)


class BatchScheduler:
    def __init__(self, service: FetcherService, settings: Settings) -> None:
        self.service = service
        self.settings = settings
        self.scheduler = AsyncIOScheduler(timezone=settings.schedule_timezone)
        self._started = False

    def start(self) -> None:
        if not self.settings.scheduler_enabled or self._started:
            return

        times = self.settings.parsed_schedule_times()
        for hour, minute in times:
            job_id = f"daily_batch_{hour:02d}_{minute:02d}"
            trigger = CronTrigger(
                hour=hour,
                minute=minute,
                timezone=self.settings.schedule_timezone,
            )
            self.scheduler.add_job(
                self._run_scheduled_batch,
                trigger=trigger,
                id=job_id,
                replace_existing=True,
                coalesce=True,
                max_instances=1,
            )
            logger.info(
                "Scheduled daily batch job %s at %02d:%02d %s (batch_size=%d)",
                job_id,
                hour,
                minute,
                self.settings.schedule_timezone,
                self.settings.batch_size,
            )

        self.scheduler.start()
        self._started = True

    def stop(self) -> None:
        if self._started:
            self.scheduler.shutdown(wait=False)
            self._started = False

    async def _run_scheduled_batch(self) -> None:
        logger.info("Starting scheduled batch fetch (target=%d roles)", self.settings.batch_size)
        await self.service.run_batch(
            trigger="scheduled",
            batch_size=self.settings.batch_size,
        )

    def status(self) -> ScheduleStatus:
        next_runs: list[str] = []
        if self._started:
            jobs = sorted(
                self.scheduler.get_jobs(),
                key=lambda j: j.next_run_time.isoformat() if j.next_run_time else "",
            )
            next_runs = [
                job.next_run_time.isoformat()
                for job in jobs
                if job.next_run_time is not None
            ]

        return ScheduleStatus(
            enabled=self.settings.scheduler_enabled,
            timezone=self.settings.schedule_timezone,
            daily_times=[
                f"{hour:02d}:{minute:02d}"
                for hour, minute in self.settings.parsed_schedule_times()
            ],
            batch_size=self.settings.batch_size,
            next_run_times=next_runs,
        )
