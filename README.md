<!--
  AI-assisted: Claude (Anthropic) helped update this README for office hours.
  Claude added: the Office Hours feature bullet, the "Office Hours" section and
  table of contents entry, the `office_hours:` / `ignore_office_hours` YAML
  options, and the queue notes in the Logging section.
  All AI-assisted changes in this file have been reviewed by a human.
-->
# Zammad Ticket Scheduler

A lightweight Python scheduler that creates Zammad tickets automatically on a cron-style schedule.

This project is designed for Docker use (logs to stdout, supports clean shutdown via `docker stop`, reloads config automatically). Starting with version 2.0, there is a UI built into the docker container that runs so you do not need to edit the yaml file to make changes.

---

## Table of Contents

- [Background](#background)
- [Features](#features)
- [Install](#install)
- [Scheduler UI](#scheduler-ui)
- [Configuration](#configuration)
- [Environment Variables](#environment-variables)
- [YAML Options](#yaml-options)
- [Office Hours](#office-hours)
- [Usage](#usage)
- [Manual Config Example](#manual-config-example)
- [Logging](#logging)
- [Exit Codes](#exit-codes)
- [Contributing](#contributing)
- [License](#license)

## Background

Zammad does not natively create tickets on a recurring schedule. This project reads a schedule config (YAML) and uses the Zammad API to create tickets automatically on a cron-style schedule, for example recurring maintenance or checklist tasks. It was built in-house at Eau Claire Energy Cooperative and is shared as open source.

---

## Features

- Cron-based scheduling (via `croniter`)
- HTML based UI served locally via python
- Reloads schedule YAML when changed (no need to restart the whole container)
- Supports multiple scheduled jobs
- Supports multiple tickets per job run
- Optional office hours: tickets due outside office hours are queued and created when office hours begin
- Ticket defaults with per-ticket overrides
- Optional owner assignment (`owner` lookup or `owner_id`)
- Logs to stdout (Docker friendly)
- Optional file logging (`./tmp/scheduler.log`)
- Cleans up stale job temp files automatically
- Supports clean shutdown via `docker stop`

---

## Install

### Requirements

- Python 3.9+
- Zammad API token
- Zammad instance URL

### Install Dependencies

```bash
pip install -r requirements.txt
```

### Copy Sample Config Files

This repo includes example config files:

- `.env.example` (environment variables)
- `./config/schedule.example.yaml` (scheduler config)

Copy these into place:

- Copy `.env.example` to `.env`
- (Optional) Copy `./config/schedule.example.yaml` to `./config/schedule.yaml`
**Note:** If `schedule.yaml` does not exist in the config directory, it will be created for you on first run.

Then edit them to match your environment.

---
## Scheduler UI
In the newest update there is a UI that is hosted that allows the user to update the schedules and jobs without having to edit the physical yaml file. The default `docker-compose.yml` file maps the UI to port 18743, but if you would like to change that feel free to do so at your own comfort level. You are still welcome to use the yaml file to edit the ticket schedules if you would prefer.

### Screenshots
<img width="1530" height="717" alt="Defaults Section" src="https://github.com/user-attachments/assets/cae0cdda-9c9e-4f99-a7c9-d3e0574a40cb" />
<p>Defaults of anything (besides timeout) can be set at the top of the screen. On initial startup, the only defaults that are created are the group (Users), article type (note), and internal article (false). </p>
<br>
<img width="1512" height="340" alt="No Jobs Yet" src="https://github.com/user-attachments/assets/5dd938dc-2f88-4da7-b367-96d52fb75e8c" />
<p>By default, the `schedule.yaml` file will be created empty, but you can change that by adding a new job at the bottom of the screen after the defaults section. </p>
<br>
<img width="1512" height="901" alt="Jobs Creation Section" src="https://github.com/user-attachments/assets/a25811c4-050d-4d56-a6d1-127614f4c50c" />
<p>After a job is added at the bottom you can create a name and cron schedule as well as entering ticket details. More than one ticket can be added to a single cron job.</p>

---

## Configuration

This project uses:

- **Environment variables** for Zammad authentication
- **A schedule YAML file** for job definitions

---

## Environment Variables

| Variable | Required | Description |
|---------|----------|-------------|
| `ZAMMAD_URL` | ✅ | Base URL of your Zammad instance (ex: `https://support.example.com`) |
| `ZAMMAD_TOKEN` | ✅ | Zammad API token |
| `SCHEDULER_LOG_TO_FILE` | ❌ | Set to `1` to enable `./tmp/scheduler.log` |

---

## YAML Options

### Root Keys

| Key | Type | Required |
|-----|------|----------|
| `zammad` | mapping | ❌ |
| `defaults` | mapping | ❌ |
| `office_hours` | mapping | ❌ |
| `jobs` | list | ✅ |

### `zammad:` Options

| Key | Type | Required | Description |
|-----|------|----------|-------------|
| `timeout` | int | ❌ | API timeout in seconds (default: `30`) |

### `jobs:` Options

Each job entry supports:

| Key | Type | Required | Description |
|-----|------|----------|-------------|
| `name` | string | ❌ | Friendly job name |
| `cron` | string | ✅ | Cron expression |
| `tickets` | list | ❌ | List of tickets to create |
| `ignore_office_hours` | bool | ❌ | Set to `true` to always create this job's tickets immediately, even outside office hours (default: `false`) |

---

### `tickets:` Options

Each ticket supports:

| Key | Type | Required |
|-----|------|----------|
| `title` | string | ✅ |
| `customer` | string | ✅ |
| `group` | string/int | ✅ |
| `owner` | string | ❌ |
| `owner_id` | int | ❌ |
| `article` | mapping | ✅ |
| `checklist_template_id` | int | ❌ |

> Do not set both `owner` and `owner_id`.

### `article:` Options

| Key | Type | Required |
|-----|------|----------|
| `subject` | string | ✅ |
| `body` | string | ✅ |
| `type` | string | ❌ |
| `internal` | bool | ❌ |

### `office_hours:` Options

| Key | Type | Required | Description |
|-----|------|----------|-------------|
| `enabled` | bool | ❌ | Turn office hours on or off (default: `true` when the block is present) |
| `start` | string | ❌ | Start time, 24-hour `HH:MM` (default: `08:00`) |
| `end` | string | ❌ | End time, 24-hour `HH:MM` (default: `17:00`). Use `24:00` for end of day |
| `timezone` | string | ❌ | IANA timezone such as `America/Chicago`. Defaults to the server/container clock (the same clock cron uses, usually UTC in Docker) |
| `days` | list | ❌ | Days office hours apply: `mon`, `tue`, `wed`, `thu`, `fri`, `sat`, `sun` (default: `mon`–`fri`) |

---

## Office Hours

Each schedule file can optionally define office hours. When office hours are enabled:

- A job that comes due **during** office hours creates its tickets right away, as normal.
- A job that comes due **outside** office hours is added to a queue instead. Each time it comes due it is queued again, so an hourly job that fires overnight will queue one run per hour.
- Once office hours begin, the queue is dispatched oldest first within about a minute, before any jobs due at that time.
- Jobs with `ignore_office_hours: true` skip the queue and always run immediately.

```yaml
office_hours:
  enabled: true
  start: "08:00"
  end: "17:00"
  timezone: "America/Chicago"
  days: [mon, tue, wed, thu, fri]
```

Office hours can also be set from the **Office Hours** section of the UI, and each job has an **Ignore office hours** checkbox.

<img width="1516" height="301" alt="image" src="https://github.com/user-attachments/assets/a030a4e2-cef5-4080-81a3-44d1a4513905" />

**Notes:**

- Office hours apply per schedule file, so different files can use different hours.
- Overnight windows work too (for example `start: "22:00"`, `end: "06:00"`). The hours after midnight count as part of the day the window started on.
- The queue is saved to `./tmp/dispatch_queue.json`, so queued tickets survive a container restart.
- Queued tickets are a snapshot of the job at the time it came due. Editing the job afterwards does not change tickets already in the queue.
- If you disable office hours or delete the schedule file, anything already queued for that file is dispatched right away.
- To discard queued tickets, stop the scheduler and delete (or edit) `./tmp/dispatch_queue.json`.
- A queued run is attempted once when office hours begin. If it fails, it is logged and removed, the same as a normal job run.
- Set `timezone` if your container runs in UTC (the Docker default) and your office does not. Without it, `08:00` means 08:00 on the server clock.

---

## Usage

### Run with Docker Compose

Note: this repo contains a generic `docker-compose.yml` file automatically. Feel free to adjust the file as needed for your own use, but using this docker file will start this process.

1. Copy `.env.example` to `.env` and update the values.
2. Copy `schedule.example.yaml` to `schedule.yaml` and update the schedule/jobs.
3. Start the container:

```bash
docker compose up -d
```

To view logs:

```bash
docker compose logs -f
```

---

### Run the Script(s) Manually

To run the scheduler or ticket creation script manually, you must provide the following environment variables:

- `ZAMMAD_URL`
- `ZAMMAD_TOKEN`

Note: `schedule.yaml` is the scheduler config (jobs + cron) used by `scheduler.py`
`config.yaml` is the direct ticket config format used by `zammad_create_ticket.py`

### Run the Scheduler

```bash
python scheduler.py --schedule schedule.yaml
```

The scheduler checks once per minute and runs any job that is due.

### Run Ticket Creation Manually

Run:

```bash
python zammad_create_ticket.py --config config.yaml
```

---

## Manual Config Example

Here is a minimal example config you can run manually:

```yaml
zammad:
  timeout: 30

tickets:
  - title: "Automated Test Ticket"
    customer: "customer@example.com"
    group: "Support"
    article:
      subject: "Test Ticket"
      body: "This ticket was created manually via the API script."
```

Run it by setting `ZAMMAD_URL` and `ZAMMAD_TOKEN` in your environment, then running:

```bash
python zammad_create_ticket.py --config config.yaml
```

---

## Logging

Logs always print to stdout.

To also log into a file, set the environment variable:

- `SCHEDULER_LOG_TO_FILE=1`

Logs will be written to:
```
./tmp/scheduler.log
```

When office hours are enabled, the log also shows when a job is queued, when office hours will begin, and when each queued run is dispatched:

```
Job queued (outside office hours): schedule.yaml / Daily ticket | will dispatch at 2026-12-18 08:00 | 1 queued for this file
Job started: schedule.yaml / Daily ticket (queued at 2026-12-17T22:00:00)
```

---

## Exit Codes

### `zammad_create_ticket.py`

| Code | Meaning |
|------|---------|
| `0` | Success |
| `2` | Bad config / bad usage |
| `4` | Ticket creation failure |
| `5` | Network error |

---

## Contributing

Issues and pull requests are welcome. For larger changes, please open an issue first to discuss what you would like to change. Please update `CHANGELOG.md` (following [Keep a Changelog](https://keepachangelog.com/en/1.1.0/)) and the `VERSION` file when a change warrants a new version.

---

## License

GPLv3
