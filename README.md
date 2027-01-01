# Wave EWS

A crowdsourced early warning system for drone attacks.

[![Issues](https://shields.io/github/issues/MoeTheHominid/wave-ews)](https://github.com/MoeTheHominid/wave-ews/issues)
[![Build Status](https://shields.io/github/actions/workflow/status/MoeTheHominid/wave-ews/ci.yaml?branch=main)](https://github.com/MoeTheHominid/wave-ews/actions/workflows/ci.yaml)
[![License: MIT](https://shields.io/github/license/MoeTheHominid/wave-ews?color=blue)](LICENSE)

## Table of Contents

* [About](#about)
* [Features](#features)
* [Tech Stack](#tech-stack)
* [Architecture](#architecture)
* [Project Structure](#project-structure)
* [Getting Started](#getting-started)
* [Usage](#usage)
* [What's Next?](#whats-next)
* [Contributing](#contributing)
* [License](#license)
* [Author](#author)

## About

During attacks, people who hear or see an incoming drone can file a quick structured report through a Telegram bot. A server-side engine clusters nearby reports in space and time, scores how likely they describe a real event, triangulates a rough position and track, and pushes geofenced alerts to people ahead of it.

## Features

* **Geofenced Alerts:** Receive a red `"TAKE COVER"` alert for subscribers sitting in the path ahead of the drone, and an orange `"WATCH"` alert for subscribers near the drone.
* **Live Status:** Access the current operational picture by viewing active clusters, likely attack events, and their associated tracks.
* **Offline Simulation Engine:** Test and benchmark clustering, scoring, and track accuracy against synthetic multi-drone flights, noisy observers, and spoofing scenarios using custom JSON configs—no Telegram bot token required.

## Tech Stack

| Layer | Technology |
| :--- | :--- |
| **Language** | [Python 3.12+](https://python.org) |
| **API Wrapper** | [python-telegram-bot 22.8](https://python-telegram-bot.org) |

## Architecture

![Project Diagram](assets/architecture.png)

## Project Structure

```text
wave-ews/
├── .github/
│   ├── ISSUE_TEMPLATE/          # Bug report & feature request templates
│   ├── workflows/               # GitHub Actions CI & deployment workflows
│   └── pull_request_template.md # Pull request checklist
├── assets/                      # Architecture diagram and report flow screenshots
├── scenarios/                   # Example simulation scenarios (JSON)
├── wave_ews/
│   ├── __init__.py              # Package initialization
│   ├── bot.py                   # Telegram bot logic
│   ├── engine.py                # Backend clustering & scoring engine
│   ├── geo.py                   # Geometry helper functions
│   ├── models.py                # Data classes
│   ├── simulate.py              # Offline simulation script
│   └── storage.py               # In-memory store
├── .env.example                 # Environment variables template
├── .gitignore                   # Git ignore rules
├── CONTRIBUTING.md              # Contribution guidelines
├── LICENSE                      # MIT License
├── pyproject.toml               # Project metadata & Ruff linter config
├── README.md                    # You are here
└── requirements.txt             # Project dependencies
```

## Getting Started

### Prerequisites

* Python >= 3.12
* pip (comes bundled with Python)

### Installation

Clone the repository and install dependencies:

```bash
git clone https://github.com/MoeTheHominid/wave-ews.git
cd wave-ews
pip install -r requirements.txt
```

### Environment Setup

1. Create a `.env` file in the project root by copying the example template:

    * **Windows (PowerShell / CMD):**

    ```powershell
    copy .env.example .env
    ```

    * **macOS / Linux:**

    ```bash
    cp .env.example .env
    ```

2. Open the newly created `.env` file and replace the placeholder `BOT_TOKEN` with your actual token from [@BotFather](https://t.me):

   ```env
   # Create a bot and get your API token from @BotFather on Telegram
   BOT_TOKEN=123456789:ABCdefGHIjklMNOpqrsTUVwxyz
   ```

## Usage

### 1. Run the Engine Offline (No Bot Token Required)

`simulate.py` tests the engine without Telegram. It flies simulated drones past simulated observers, generates noisy reports from them, runs the same engine the bot uses, and checks the results against where the drones really were.

#### Quick Start

```bash
python -m wave_ews.simulate
```

With no options, one drone flies south past a line of observers, and one stray false report is added elsewhere. You should see:

```text
Scenario: 1 drone(s), 6 observers (corridor), seed 7
  drone 1: 15.0 km at 180 km/h (5.0 min), starts heading S
Reports: 30 from 7 reporters

Clusters:
[ALERT] score=0.834 reporters=6 pos=15.7081,32.5489 track=S (178°) @ 176 km/h
        truth: drone 1 · pos err 0.53 km · heading err 2° · speed err -4 km/h
[NONE ] score=0.245 reporters=1 pos=unknown track=unknown
        truth: no drone (false reports only)

Verdict:
  drone 1: DETECTED, best tier ALERT
  false alarms (watch or alert with no drone): 0
```

* **Clusters:** Each group of reports the engine linked together, with its tier (`ALERT`, `WATCH` or `NONE`), confidence score, estimated position and track.
* **Truth:** How far the engine's estimate is from the real drone's position, heading and speed, or a note that the cluster came from false reports.
* **Verdict:** Which drones were detected, and how many false alarms were raised.

The simulation is seeded, so the same settings always give the same result.

#### Customize the Simulation

To change the simulation, write a scenario file: a JSON file with the settings you want to change. Anything you leave out keeps its default. Then pass the file to `simulate.py`:

```bash
python -m wave_ews.simulate scenarios/two_drones_spoof.json
```

For example, this file flies two drones over a grid of 36 observers, and adds four stray reports and five fake accounts:

```json
{
  "seed": 3,
  "drones": [
    {"start": [15.85, 32.50], "heading": "SE", "speed_kmh": 180, "duration_s": 420},
    {"waypoints": [[15.70, 32.30], [15.72, 32.45], [15.62, 32.55]],
     "speed_kmh": 140, "start_offset_s": 90}
  ],
  "layout": "grid",
  "observers": 36,
  "spacing_km": 4.0,
  "range_km": 3.5,
  "prob": 0.4,
  "false_reports": 4,
  "spoof": 5,
  "spoof_at": [15.57, 32.35]
}
```

* **Drones:** Each drone in the `drones` list flies either a straight line or a path with turns:

  * **Straight Line:** `start` (`[lat, lon]`), `heading` (degrees or `"N"`/`"NE"`/`"E"`/...), `speed_kmh` and `duration_s`.
  * **Path with Turns:** `waypoints` (`[[lat, lon], ...]`) and `speed_kmh`. The drone flies through the points in order.
  * **Launch Delay (Optional):** `start_offset_s` launches the drone that many seconds after the simulation starts.

* **Other Settings:** The settings and their defaults are also listed in `DEFAULTS` at the top of `simulate.py`:

    | Setting | Default | Meaning |
    | :--- | :--- | :--- |
    | `layout` | `"corridor"` | Where observers stand: along the drone's path (`"corridor"`), in a `"grid"`, or at exact `"points"` |
    | `observers` | `6` | Number of observers |
    | `spacing_km` | `2.2` | Distance between observers |
    | `offset_km` | `1.6` | Corridor only: distance to the side of the path |
    | `observer_points` | `[]` | Points only: `[[lat, lon], ...]` |
    | `range_km` | `4.0` | How far away an observer can notice a drone |
    | `prob` | `0.6` | Chance an observer in range reports it, every 20 seconds |
    | `bearing_noise_deg` | `15` | How far off direction guesses can be, in ± degrees |
    | `false_reports` | `1` | Stray single reports scattered around |
    | `spoof` | `0` | Fake accounts all reporting the same spot |
    | `spoof_at` | `null` | Where the fake accounts report from, `[lat, lon]` |
    | `seed` | `7` | Change it to try a different random run |

* **Engine Thresholds:** The `engine` setting overrides constants in `engine.py` for a single run, without editing the file:

    ```json
    {"engine": {"ALERT_SCORE": 0.8, "DIST_EPS_KM": 5}}
    ```

The `scenarios/` folder has three ready-made examples you can copy and edit: `straight_south.json`, `curved_path.json` and `two_drones_spoof.json`.

### 2. Run the Telegram Bot

```bash
python -m wave_ews.bot
```

Then in Telegram:

* Send `/start` → `/whereami` → `/report` to file a report.
* Send `/status` to view active clusters.

#### Report Flow

![screenshots](assets/screenshots.png)

## What's Next?

1. Telegram Mini App or native mobile app.
2. Persistent storage with SQLite.
3. User authentication and anti-spoofing mechanisms.
4. Transition from flat-earth to real-earth (geodesic) geometry.

## Contributing

Contributions are welcome! Please open an issue first to discuss what you would like to change, or submit a pull request directly.

## License

Distributed under the MIT License. See `LICENSE` for more information.

## Author

**Mohammed Saifeldin Mohammed**.

[![GitHub](https://shields.io/badge/GitHub-@MoeTheHominid-181717?logo=github)](https://github.com/MoeTheHominid)
