# Field Operations starter

Streamlit prototype for monitoring six field engineers, recording customer visits and connectivity events, and reviewing journey history.

## Run locally

```powershell
py -m pip install -r requirements.txt
py -m streamlit run app.py
```

The app creates `field_ops.db` beside `app.py` on first launch. It seeds six demo engineers with sample map positions. The seed positions are illustrative; update `FACTORY` in `field_engineer.py` before using the app with real locations.

## Included

- Manager dashboard with team status, last reported points, and recent events.
- Engineer workflow controls for travel, arrival, service completion, GPS point, and connectivity changes.
- SQLite event history with engineer/date filters and CSV export.
- Offline/reconnect notification with a calculated offline duration.

## Production work still needed

Streamlit is the manager interface, but a phone browser cannot reliably collect GPS with the screen locked. Add a mobile app/background location service that queues timestamped GPS points locally and syncs them to a shared backend. Replace local SQLite with a hosted database suitable for multiple users and Streamlit Cloud, add authentication and role permissions, and connect a map tile/routing provider for road routes and distance. Location tracking should be enabled with clear employee notice and retention controls.
