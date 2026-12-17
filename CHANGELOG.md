<!--
  AI-assisted: Claude (Anthropic) added the 2.2 entry to this changelog
  (office hours and the office-hours dispatch queue).
  All AI-assisted changes in this file have been reviewed by a human.
-->
# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/)

## 2.2

### Added

- Optional `office_hours:` block per schedule file (days, start/end time, timezone)
- New `office_hours.py` module with the office-hours check and a queue saved to `./tmp/dispatch_queue.json`
- Jobs that come due outside office hours are queued and created once office hours begin
- Per-job `ignore_office_hours` option to always create tickets immediately
- Office Hours section and per-job "Ignore office hours" checkbox in the UI
- `tzdata` dependency so timezones work in the slim Docker image

### Changed

- `scheduler.py` now checks the queue each minute before running due jobs
- `ui.py` now validates the `office_hours:` block and `ignore_office_hours`
- README and `schedule.example.yaml` document office hours

## 2.1

### Added

- Line on the UI to reference the README for more details

### Changed

- The user interface files to accept multiple config files
- Updated the python `scheduler.py` file to accept multiple configs at once
- Scheduler python file also now purges old jobs it does not need

## 2.0

### Added

- Components (`styles/ui.css`, `ui.html`, and `ui.py`) for a web based user interface
- Automatic creation of a `schedule.yaml` file if one does not exist

### Changed

- Docker components to host the new UI
- The `requirements.txt` list to account for the additional UI requirements
- The path of the config files so they are listed in their own directory

## 1.1

### Changed

- Python `zammad_create_ticket.py` now supports an optional `checklist_template_id` field
- README now outlines how to use this field

## 1.0

### Added

- Python `zammad_create_ticket.py` and `schedule.py` files to create and schedule tickets
- Required `Dockerfile` and `docker-compose.yml` files to spin up the docker container
- Generic `schdule.example.yaml` and `.env.example` file examples
