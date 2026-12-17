#!/usr/bin/env python3
# ---------------------------------------------------------------------------
# AI-assisted: Claude (Anthropic) helped modify this file to add office hours.
# Claude added: reading each schedule file's `office_hours:` block, queueing
# job runs that come due outside office hours (see office_hours.py), flushing
# that queue once office hours open again, the per-job `ignore_office_hours`
# option, and moving ticket creation into the shared run_job() helper.
# All AI-assisted changes in this file have been reviewed by a human.
# ---------------------------------------------------------------------------
"""
scheduler.py

Simple cross-platform scheduler that:
- Loads a schedule YAML file (reloads when it changes)
- Checks jobs every minute
- When a job is due, writes a per-job temp config YAML into ./tmp/
- Invokes zammad_create_ticket.main(["--config", <temp_yaml>])
- Optional office hours (per schedule file): jobs that come due outside office
  hours are queued in ./tmp/dispatch_queue.json and dispatched once office
  hours open again
- Logs to stdout (so it shows in `docker logs`)
- Optionally logs to ./tmp/scheduler.log as well
- Supports clean shutdown via SIGTERM / Ctrl+C

Docker stop:
    `docker stop` sends SIGTERM (then SIGKILL after its timeout),
    so this exits cleanly as long as the loop checks SHOULD_EXIT.
"""

from __future__ import annotations

import os
import re
import sys
import time
import signal
import logging
from pathlib import Path
from datetime import datetime, timedelta

import yaml
from croniter import croniter

from zammad_create_ticket import main as create_main
from office_hours import DispatchQueue, OfficeHours, parse_office_hours

# Global shutdown flag set by signal handlers
SHOULD_EXIT = False

def handle_shutdown_signal(signum, frame) -> None:
    """Signal handler for Ctrl+C (SIGINT) and SIGTERM (Docker)."""
    global SHOULD_EXIT
    SHOULD_EXIT = True


def safe_filename(name: str) -> str:
    """Convert a string into a filesystem-safe filename fragment."""
    name = (name or "").strip()
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", name)
    return cleaned or "unnamed"

# Edit this list to any config files you want to exclude
EXCLUDED_CONFIG_FILES = {"schedule.example.yaml"}

def discover_schedule_files(config_dir: Path) -> list[Path]:
    return sorted(
        p for p in config_dir.glob("*.yaml")
        if p.is_file() and p.name not in EXCLUDED_CONFIG_FILES
    )

def get_project_tmp_dir() -> Path:
    """Ensure ./tmp exists next to this script and return it."""
    tmp_dir = Path(__file__).resolve().parent / "tmp"
    tmp_dir.mkdir(parents=True, exist_ok=True)
    return tmp_dir


def setup_logging(log_file: Path) -> logging.Logger:
    """
    Configure logging to stdout (Docker-friendly).
    Optionally also logs to a file if SCHEDULER_LOG_TO_FILE=1.
    """
    logger = logging.getLogger("scheduler")
    logger.setLevel(logging.INFO)

    # Prevent duplicate handlers if code is re-imported
    if logger.handlers:
        return logger

    formatter = logging.Formatter(
        fmt="%(asctime)s [%(levelname)s] %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    # Always log to stdout so `docker logs` shows everything
    sh = logging.StreamHandler(sys.stdout)
    sh.setFormatter(formatter)
    logger.addHandler(sh)

    # Optional file logging (handy if you also want persistence)
    if os.getenv("SCHEDULER_LOG_TO_FILE", "").strip() == "1":
        fh = logging.FileHandler(log_file, encoding="utf-8")
        fh.setFormatter(formatter)
        logger.addHandler(fh)

    return logger


def load_schedule(path: Path) -> dict:
    """
    Load schedule YAML.
    Kept intentionally simple: assumes YAML returns a dict with "jobs".
    """
    with path.open("r", encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


def schedule_mtime(path: Path) -> int:
    """Simple change detection: mtime in nanoseconds."""
    return path.stat().st_mtime_ns


def is_due(cron_expr: str, last_check: datetime, now: datetime) -> bool:
    """
    Return True if cron schedule triggers between last_check and now.
    This avoids missing executions if the loop drifts slightly.
    """
    itr = croniter(cron_expr, last_check)
    next_time = itr.get_next(datetime)
    return last_check < next_time <= now

def expected_tmp_files(configs: dict[Path, dict], tmp_dir: Path) -> set[Path]:
    out: set[Path] = set()

    for schedule_path, cfg in configs.items():
        jobs = cfg.get("jobs", []) or []

        for job in jobs:
            if not isinstance(job, dict):
                continue

            name = job.get("name", "unnamed")
            safe_name = safe_filename(f"{schedule_path.stem}_{name}")
            out.add(tmp_dir / f"sched_{safe_name}.yaml")

    return out


def prune_stale_tmp_files(configs: dict[Path, dict], tmp_dir: Path, logger: logging.Logger) -> None:
    keep = expected_tmp_files(configs, tmp_dir)
    existing = sorted(tmp_dir.glob("sched_*.yaml"))

    logger.info(f"PRUNE: tmp_dir={tmp_dir} keep={len(keep)} existing={len(existing)}")

    for p in existing:
        if p not in keep:
            try:
                p.unlink()
                logger.info(f"DELETE: {p.name}")
            except Exception as e:
                logger.warning(f"DELETE FAILED: {p.name} | {e}")

def load_all_schedules(config_dir: Path) -> dict[Path, dict]:
    configs: dict[Path, dict] = {}

    for schedule_path in discover_schedule_files(config_dir):
        configs[schedule_path] = load_schedule(schedule_path)

    return configs

def load_office_hours(configs: dict[Path, dict], logger: logging.Logger) -> dict[str, OfficeHours]:
    """
    Parse the `office_hours:` block of every schedule file.
    Keyed by file name. Files without (or with invalid) office hours are left out,
    which means their jobs dispatch immediately as they always have.
    """
    out: dict[str, OfficeHours] = {}

    for schedule_path, cfg in configs.items():
        try:
            oh = parse_office_hours(cfg.get("office_hours"))
        except ValueError as e:
            logger.error(f"{schedule_path.name}: invalid office_hours ({e}); office hours NOT enforced for this file.")
            continue

        if oh:
            out[schedule_path.name] = oh
            logger.info(f"{schedule_path.name}: office hours {oh.describe()}")

    return out


def run_job(tmp_file: Path, run_cfg: dict, label: str, logger: logging.Logger) -> None:
    """Write the per-job temp config and create the tickets in Zammad."""
    try:
        with tmp_file.open("w", encoding="utf-8") as fh:
            yaml.safe_dump(run_cfg, fh, sort_keys=False)

        logger.info(f"Job started: {label}")
        rc = int(create_main(["--config", str(tmp_file)]))

        if rc == 0:
            logger.info(f"Job completed: {label}")
        else:
            logger.error(f"Job completed with errors: {label} (exit code {rc})")

    except Exception as e:
        logger.error(f"Job FAILED: {label} | Error: {e}", exc_info=True)


def flush_queue(
    queue: DispatchQueue,
    office_hours: dict[str, OfficeHours],
    tmp_dir: Path,
    logger: logging.Logger,
) -> None:
    """
    Dispatch queued job runs whose schedule file is now inside office hours.
    If a file no longer has office hours (disabled or file removed), its queued
    runs are dispatched right away so nothing is stranded.
    """
    for entry in queue.entries():
        if SHOULD_EXIT:
            return

        schedule_file = entry.get("schedule_file", "")
        oh = office_hours.get(schedule_file)
        if oh and not oh.is_open():
            continue

        job_name = entry.get("job", "unnamed")
        safe_name = safe_filename(f"{Path(schedule_file).stem}_{job_name}")
        tmp_file = tmp_dir / f"sched_{safe_name}.yaml"
        label = f"{schedule_file} / {job_name} (queued at {entry.get('queued_at')})"

        run_job(tmp_file, entry.get("run_cfg") or {}, label, logger)
        queue.remove(entry["id"])


def run_scheduler(config_dir_str: str) -> None:
    global SHOULD_EXIT

    config_dir = Path(config_dir_str).resolve()
    tmp_dir = get_project_tmp_dir()
    log_file = tmp_dir / "scheduler.log"
    logger = setup_logging(log_file)

    logger.info("Scheduler started. Checking every minute.")
    logger.info(f"Config directory: {config_dir}")

    if not config_dir.exists():
        raise FileNotFoundError(f"Config directory not found: {config_dir}")

    configs = load_all_schedules(config_dir)
    last_mtimes = {
        path: schedule_mtime(path)
        for path in discover_schedule_files(config_dir)
    }

    prune_stale_tmp_files(configs, tmp_dir, logger)
    office_hours = load_office_hours(configs, logger)

    queue = DispatchQueue(tmp_dir / "dispatch_queue.json")
    if len(queue):
        logger.info(f"Loaded {len(queue)} queued job run(s) waiting for office hours.")

    last_run = datetime.now()

    while not SHOULD_EXIT:
        now = datetime.now()

        try:
            current_files = discover_schedule_files(config_dir)
            current_mtimes = {
                path: schedule_mtime(path)
                for path in current_files
            }

            if current_mtimes != last_mtimes:
                configs = load_all_schedules(config_dir)
                last_mtimes = current_mtimes
                logger.info("Schedule config files changed; reloaded.")
                prune_stale_tmp_files(configs, tmp_dir, logger)
                office_hours = load_office_hours(configs, logger)

        except Exception as e:
            logger.error(f"Failed to reload schedule files: {e}", exc_info=True)

        # Dispatch anything that was queued outside office hours first (oldest first).
        try:
            flush_queue(queue, office_hours, tmp_dir, logger)
        except Exception as e:
            logger.error(f"Failed to process office-hours queue: {e}", exc_info=True)

        for schedule_path, cfg in configs.items():
            jobs = cfg.get("jobs", []) or []
            defaults = cfg.get("defaults", {}) or {}
            zammad = cfg.get("zammad", {}) or {}

            for job in jobs:
                if SHOULD_EXIT:
                    break

                if not isinstance(job, dict):
                    continue

                name = job.get("name", "unnamed")
                cron = job.get("cron")

                if not cron:
                    logger.warning(f"{schedule_path.name}: Job '{name}' missing cron; skipping.")
                    continue

                try:
                    if not is_due(str(cron), last_run, now):
                        continue
                except Exception as e:
                    logger.error(f"{schedule_path.name}: Job '{name}' invalid cron '{cron}': {e}")
                    continue

                safe_name = safe_filename(f"{schedule_path.stem}_{name}")
                tmp_file = tmp_dir / f"sched_{safe_name}.yaml"

                run_cfg = {
                    "zammad": zammad,
                    "defaults": defaults,
                    "tickets": job.get("tickets", []) or [],
                }

                # Outside office hours: queue it instead of creating tickets now.
                oh = office_hours.get(schedule_path.name)
                if oh and not job.get("ignore_office_hours") and not oh.is_open():
                    try:
                        queue.add(schedule_path.name, name, run_cfg)
                        logger.info(
                            f"Job queued (outside office hours): {schedule_path.name} / {name} | "
                            f"will dispatch at {oh.next_open():%Y-%m-%d %H:%M} | "
                            f"{queue.count_for(schedule_path.name)} queued for this file"
                        )
                    except Exception as e:
                        logger.error(f"Job could not be queued: {schedule_path.name} / {name} | Error: {e}", exc_info=True)
                    continue

                run_job(tmp_file, run_cfg, f"{schedule_path.name} / {name}", logger)

        last_run = now

        next_minute = datetime.now().replace(second=0, microsecond=0) + timedelta(minutes=1)
        sleep_for = max(0, (next_minute - datetime.now()).total_seconds())
        end = time.time() + sleep_for

        while not SHOULD_EXIT and time.time() < end:
            time.sleep(min(1.0, end - time.time()))

    logger.info("Scheduler stopped.")


if __name__ == "__main__":
    signal.signal(signal.SIGINT, handle_shutdown_signal)
    if hasattr(signal, "SIGTERM"):
        signal.signal(signal.SIGTERM, handle_shutdown_signal)

    import argparse

    p = argparse.ArgumentParser()
    p.add_argument("--config-dir", default="/config", help="Directory containing schedule YAML files")
    args = p.parse_args()

    try:
        run_scheduler(args.config_dir)
    except Exception as e:
        print(f"Scheduler crashed: {e}", file=sys.stderr)
        raise
