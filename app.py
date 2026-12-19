"""Field engineer tracking and service monitoring starter app."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from pathlib import Path

import pandas as pd
import pydeck as pdk
import streamlit as st

from field_engineer import EngineerStore, FACTORY


st.set_page_config(page_title="Field Operations", page_icon="🧭", layout="wide")
DB_PATH = Path(__file__).with_name("field_ops.db")
COLORS = ["#2563eb", "#16a34a", "#f97316", "#9333ea", "#dc2626", "#0891b2"]


@st.cache_resource
def store() -> EngineerStore:
    return EngineerStore(DB_PATH)


db = store()
st.title("🧭 Field Operations")
st.caption("Live engineer status, customer service activity, and journey history")

with st.sidebar:
    st.header("Field team")
    mode = st.radio("View", ["Manager dashboard", "Engineer workflow", "Journey history"])
    engineer_names = db.engineer_names()

if mode == "Engineer workflow":
    st.subheader("Engineer check-in")
    name = st.selectbox("Engineer", engineer_names)
    current = db.engineer(name)
    c1, c2, c3 = st.columns(3)
    c1.metric("Current status", current["status"])
    c2.metric("Last known location", f'{current["lat"]:.4f}, {current["lon"]:.4f}')
    c3.metric("Connectivity", current["connectivity"])

    st.info("This starter accepts coordinates manually. A mobile GPS client is needed for automatic/background location updates.")
    with st.form("activity_form"):
        event = st.selectbox("Update", ["Start travel", "Reached customer", "Stop service", "Connectivity lost", "Connectivity restored", "Record GPS point"])
        customer = st.text_input("Customer / destination", placeholder="Customer A")
        left, right = st.columns(2)
        lat = left.number_input("Latitude", min_value=-90.0, max_value=90.0, value=float(current["lat"]), format="%.6f")
        lon = right.number_input("Longitude", min_value=-180.0, max_value=180.0, value=float(current["lon"]), format="%.6f")
        submitted = st.form_submit_button("Save update", type="primary", use_container_width=True)
    if submitted:
        db.record_event(name, event, lat, lon, customer.strip())
        st.success(f"{event} recorded for {name}.")
        st.rerun()
    st.subheader("Recent activity")
    st.dataframe(db.events(engineer=name, limit=30), use_container_width=True, hide_index=True)

elif mode == "Journey history":
    st.subheader("Historical journeys")
    a, b = st.columns(2)
    name = a.selectbox("Engineer", engineer_names)
    selected_date = b.date_input("Journey date", value=date.today())
    history = db.events(engineer=name, day=selected_date)
    if history.empty:
        st.info("No activity recorded for this engineer and date yet.")
    else:
        st.dataframe(history, use_container_width=True, hide_index=True)
        points = history.dropna(subset=["latitude", "longitude"])
        if not points.empty:
            st.map(points.rename(columns={"latitude": "lat", "longitude": "lon"})[["lat", "lon"]], size=80, color="#2563eb")
            st.caption(f'{len(points)} recorded GPS points. Connect a routing/map provider for road-following route lines and distance calculations.')
        st.download_button("Download journey CSV", history.to_csv(index=False), file_name=f"{name.replace(' ', '_')}_{selected_date}.csv", mime="text/csv")

else:
    st.subheader("Live team overview")
    engineers = db.engineers()
    online = sum(row["connectivity"] == "Online" for row in engineers)
    servicing = sum(row["status"] == "Service in progress" for row in engineers)
    travelling = sum(row["status"] == "Travelling" for row in engineers)
    k1, k2, k3, k4 = st.columns(4)
    k1.metric("Engineers", len(engineers))
    k2.metric("Online", f"{online} / {len(engineers)}")
    k3.metric("Travelling", travelling)
    k4.metric("In service", servicing)

    left, right = st.columns([1.55, 1])
    with left:
        st.markdown("#### Team map")
        map_data = pd.DataFrame([{"name": e["name"], "lat": e["lat"], "lon": e["lon"], "status": e["status"], "color": COLORS[i]} for i, e in enumerate(engineers)])
        layer = pdk.Layer("ScatterplotLayer", data=map_data, get_position="[lon, lat]", get_fill_color="color", get_radius=1500, pickable=True, auto_highlight=True)
        view = pdk.ViewState(latitude=map_data.lat.mean(), longitude=map_data.lon.mean(), zoom=9, pitch=0)
        st.pydeck_chart(pdk.Deck(layers=[layer], initial_view_state=view, tooltip={"text": "{name}\n{status}"}), use_container_width=True)
        st.caption("Map markers use the last saved coordinates. A map tile/API provider is needed for a Google Maps style basemap.")
    with right:
        st.markdown("#### Engineer status")
        for i, e in enumerate(engineers):
            icon = "🔴" if e["connectivity"] == "Offline" else ("🟢" if e["status"] == "Service in progress" else "🔵")
            with st.container(border=True):
                st.markdown(f"**{icon} {e['name']}** · {e['status']}")
                st.caption(f"Customer: {e['customer'] or '—'}  ·  Connection: {e['connectivity']}")
                if e["last_seen"]:
                    st.caption(f"Last update: {e['last_seen']}")
    st.markdown("#### Latest notifications")
    notifications = db.events(limit=10)
    if notifications.empty:
        st.caption("No notifications yet. Updates recorded by engineers will appear here.")
    else:
        for _, row in notifications.iterrows():
            st.write(f"{row['timestamp']}  ·  **{row['engineer']}** — {row['event']}{(' · ' + row['customer']) if row['customer'] else ''}")

st.divider()
st.caption("Prototype data is stored in a local SQLite file. Streamlit Cloud requires a shared production database and a mobile GPS client for multi-user live tracking.")
