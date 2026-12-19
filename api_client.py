"""HTTP client shared by the Streamlit manager dashboard."""

from __future__ import annotations

import os

import requests


def config() -> tuple[str, str]:
    base = os.environ.get("FIELD_API_URL", "").rstrip("/")
    token = os.environ.get("MANAGER_API_TOKEN", "")
    try:
        import streamlit as st

        base = base or str(st.secrets.get("FIELD_API_URL", "")).rstrip("/")
        token = token or str(st.secrets.get("MANAGER_API_TOKEN", ""))
    except Exception:
        pass
    return base, token


def request(path: str, params: dict | None = None):
    base, token = config()
    if not base or not token:
        raise RuntimeError("Set FIELD_API_URL and MANAGER_API_TOKEN in the environment or Streamlit secrets.")
    response = requests.get(f"{base}{path}", params=params, headers={"X-Manager-Token": token}, timeout=15)
    response.raise_for_status()
    return response.json()
