"""Streamlit manager dashboard for the Android GPS tracking backend."""

from datetime import date

import pandas as pd
import pydeck as pdk
import streamlit as st

from api_client import request

st.set_page_config(page_title="Field Operations", page_icon="🧭", layout="wide")
st.title("🧭 Field Operations")
st.caption("Live locations from the Android tracking service")

with st.sidebar:
    page = st.radio("View", ["Live dashboard", "Journey history", "Engineer setup"])


def live_dashboard() -> None:
    try:
        engineers = request("/v1/manager/engineers")
    except Exception as exc:
        st.error(f"Could not load the GPS backend: {exc}")
        st.info("Configure FIELD_API_URL and MANAGER_API_TOKEN in Streamlit Cloud secrets. See README.md.")
        return
    online = sum(e["connectivity"] == "Online" for e in engineers)
    travelling = sum(e["status"] == "Travelling" for e in engineers)
    servicing = sum(e["status"] == "Service in progress" for e in engineers)
    a, b, c, d = st.columns(4)
    a.metric("Engineers", len(engineers))
    b.metric("Online", f"{online} / {len(engineers)}")
    c.metric("Travelling", travelling)
    d.metric("In service", servicing)
    left, right = st.columns([1.5, 1])
    with left:
        st.subheader("Latest GPS position")
        located = [e for e in engineers if e["latitude"] is not None and e["longitude"] is not None]
        if located:
            points = pd.DataFrame([{"engineer": e["engineer"], "lat": e["latitude"], "lon": e["longitude"], "status": e["status"], "color": [37,99,235] if e["connectivity"] == "Online" else [220,38,38]} for e in located])
            layer = pdk.Layer("ScatterplotLayer", data=points, get_position="[lon, lat]", get_fill_color="color", get_radius=70, radius_min_pixels=7, pickable=True)
            view = pdk.ViewState(latitude=points.lat.mean(), longitude=points.lon.mean(), zoom=10)
            st.pydeck_chart(pdk.Deck(layers=[layer], initial_view_state=view, tooltip={"text": "{engineer}\n{status}"}), use_container_width=True)
        else:
            st.info("No GPS points received yet. Install the Android app, configure its API URL and engineer token, and start a journey.")
    with right:
        st.subheader("Engineer status")
        for e in engineers:
            icon = "🟢" if e["connectivity"] == "Online" else "🔴"
            with st.container(border=True):
                st.markdown(f"**{icon} {e['engineer'].replace('_', ' ').title()}** · {e['status']}")
                st.caption(f"Customer: {e['customer'] or '—'} · {e['connectivity']}")
                if e["connectivity"] == "Offline" and e.get("offline_minutes") is not None:
                    st.caption(f"Offline for about {e['offline_minutes']} min")
                if e["last_seen"]:
                    heading = f" · heading {round(e['heading'])}°" if e["heading"] is not None else ""
                    speed = f" · {round(e['speed'] * 3.6, 1)} km/h" if e["speed"] is not None else ""
                    st.caption(f"Last GPS update: {e['last_seen']} UTC · accuracy {e['accuracy'] or '—'} m{heading}{speed}")
                elif e["connectivity"] == "Offline":
                    st.caption("No GPS updates received yet")
    st.subheader("Latest activity")
    try:
        activity = request("/v1/manager/events", {"limit": 20})
        ids = {row["id"] for row in activity}
        seen = st.session_state.get("seen_event_ids")
        if seen is not None:
            for row in activity:
                if row["id"] not in seen:
                    st.toast(f"{row['engineer'].replace('_', ' ').title()}: {row['event']}", icon="🔔")
        st.session_state["seen_event_ids"] = ids
        st.dataframe(pd.DataFrame(activity), use_container_width=True, hide_index=True)
    except Exception as exc:
        st.warning(f"Could not load activity: {exc}")


if page == "Live dashboard":
    @st.fragment(run_every="15s")
    def refreshable_dashboard():
        live_dashboard()
    refreshable_dashboard()
elif page == "Journey history":
    one, two = st.columns(2)
    name = one.selectbox("Engineer", [f"engineer_{i}" for i in range(1, 7)])
    selected_day = two.date_input("Date", value=date.today())
    try:
        journey = request(f"/v1/manager/history/{name}", {"day": selected_day.isoformat()})
        points = pd.DataFrame(journey["locations"])
        events = pd.DataFrame(journey["events"])
        m1, m2, m3 = st.columns(3)
        m1.metric("Recorded distance", f"{journey['distance_km']:.2f} km")
        m2.metric("Travel time", f"{journey['travel_minutes']:.1f} min")
        m3.metric("Service time", f"{journey['service_minutes']:.1f} min")
        if not events.empty:
            st.subheader("Events")
            st.dataframe(events, use_container_width=True, hide_index=True)
        if not points.empty:
            st.subheader("GPS route")
            route = points.rename(columns={"latitude": "lat", "longitude": "lon"})
            layers = []
            if len(route) > 1:
                path = [[float(row.longitude), float(row.latitude)] for row in points.itertuples()]
                layers.append(pdk.Layer("PathLayer", data=[{"path": path}], get_path="path", get_color=[37, 99, 235], width_scale=10, width_min_pixels=3))
            layers.append(pdk.Layer("ScatterplotLayer", data=route, get_position="[lon, lat]", get_fill_color=[220, 38, 38], get_radius=35, radius_min_pixels=3, pickable=True))
            view = pdk.ViewState(latitude=route.lat.mean(), longitude=route.lon.mean(), zoom=12)
            st.pydeck_chart(pdk.Deck(layers=layers, initial_view_state=view, tooltip={"text": "GPS point"}), use_container_width=True)
            st.dataframe(points, use_container_width=True, hide_index=True)
            st.download_button("Download GPS points CSV", points.to_csv(index=False), file_name=f"{name}_{selected_day}_gps.csv", mime="text/csv")
        if events.empty and points.empty:
            st.info("No data recorded for this engineer on this date.")
    except Exception as exc:
        st.error(f"Could not load journey history: {exc}")
elif page == "Engineer setup":
    st.subheader("Install the Android tracker")
    st.markdown("Each engineer needs the Android app installed, their individual engineer ID and token configured, and location permission granted. Start the journey from inside the app so Android can run the location foreground service while the screen is locked.")
    st.code("engineer_1 … engineer_6")
    st.warning("Keep this dashboard private. Never put an engineer token in the manager app or commit tokens into source control.")
