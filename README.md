# Field engineer GPS tracking

This project now has three parts: a native Android GPS tracker, a Python API that receives locations and events, and a Streamlit manager dashboard. The old manual-coordinate form is no longer the tracking path.

## How location capture works

The Android app uses Android's location provider from a location foreground service. Engineers start the service while the app is open; Android displays an ongoing tracking notification while the service runs. It requests a GPS update every 15 seconds, stores unsent samples and events on the phone, and retries them when a network is available. The manager dashboard refreshes from the API every 15 seconds and marks a phone offline when it has not sent GPS for 2 minutes.

Android and phone manufacturer battery policies still affect background services. Set the app's location permission to **Allow all the time** where the phone offers it, allow notifications, and exempt the app from battery optimization on managed work phones. Do not force stop the app during a shift. This is a screen-locked foreground service, not a guarantee against phone shutdown, revoked permission, or manufacturer process termination.

## 1. Configure the backend

The API must be reachable by the phones and dashboard over HTTPS. `render.yaml` is a deployment starting point; use a host with persistent storage for its SQLite database, or replace SQLite with PostgreSQL before scaling. Set these server environment variables:

- `ENGINEER_TOKENS`: JSON object mapping `engineer_1` through `engineer_6` to six unique, random secrets.
- `MANAGER_API_TOKEN`: a separate random secret for the dashboard.
- `FIELD_DB`: database path on persistent storage.

Generate each secret independently with Python's `secrets.token_urlsafe(32)`. Never commit the real values into source control. Run locally with `uvicorn backend:app --host 0.0.0.0 --port 8000`; local HTTP is intentionally rejected by the Android app, so use HTTPS when testing from a phone.

## 2. Configure Streamlit

Deploy `app.py` to Streamlit Community Cloud and add the following to the app's Secrets settings:

```toml
FIELD_API_URL = "https://YOUR-API-HOST"
MANAGER_API_TOKEN = "your-manager-token"
```

The API and Streamlit dashboard are separate deployments. The dashboard reads engineer positions, events, and history through the authenticated API.

## 3. Build and install the Android app

Open the `android` folder in Android Studio, allow Gradle sync, then build and install the app on each work phone. For each engineer, enter the HTTPS API URL, their assigned ID (`engineer_1` … `engineer_6`), and their individual token. Grant precise location and notifications, then tap **Start journey and GPS** before leaving the factory. Tap **Reached customer** and **Stop service** at each visit; tracking continues between customers. Use **End shift** at the end of the day.

## API and data

- `backend.py` validates per-engineer tokens and records de-duplicated GPS samples, workflow events, latest locations, and connectivity events.
- `android/app/src/main/java/com/example/fieldtracker/TrackingService.kt` records GPS in the Android service and queues unsent data locally.
- `app.py` displays the live manager view and engineer/date history.

This is a starter implementation and should be piloted on the actual work-phone models before a field rollout. It does not yet provide push notifications, turn-by-turn road matching, automatic arrival detection, or production-grade account administration. Location data is sensitive; issue one token per engineer, keep the API private, inform employees, and set a retention policy.
