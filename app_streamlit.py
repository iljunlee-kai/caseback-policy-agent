"""Local demo UI. Run: streamlit run app_streamlit.py (with the API running)."""
from __future__ import annotations

import json
import os
from pathlib import Path

import httpx
import streamlit as st

API = os.getenv("API_URL", "http://localhost:8000")
ROOT = Path(__file__).parent
SAMPLES = sorted((ROOT / "data/cases").glob("*.json")) + sorted((ROOT / "eval/cases").glob("*.json"))

st.set_page_config(page_title="Caseback policy agent", layout="wide")
st.title("Caseback policy agent")
st.caption("Local demo: hand-saved policy pages, local search, local model. Cases are fictional.")

with st.sidebar:
    try:
        health = httpx.get(f"{API}/health", timeout=10).json()
        st.json(health)
    except Exception as exc:
        st.error(f"API not reachable at {API}: {exc}")
    mode = st.radio("Mode", ["auto", "agent", "fixed"], help="auto = agent loop, then fixed pipeline if it stalls")

names = [p.stem for p in SAMPLES]
pick = st.selectbox("Sample case", names)
raw = (ROOT / "data/cases" / f"{pick}.json")
raw = raw if raw.exists() else ROOT / "eval/cases" / f"{pick}.json"
case_text = st.text_area("Case JSON", raw.read_text(encoding="utf-8"), height=320)

if st.button("Analyze", type="primary"):
    case = json.loads(case_text)
    case.pop("expect", None)
    with st.spinner("Searching policy and drafting..."):
        r = httpx.post(f"{API}/analyze", params={"mode": mode}, json=case, timeout=900)
    if r.status_code != 200:
        st.error(r.text)
        st.stop()
    res = r.json()
    ok = res["checks"]["passed"]
    (st.success if ok else st.warning)(f"Checks {'passed' if ok else 'not passed'} | {res['mode']} | {res['model']} | {res['seconds']}s")
    for issue in res["checks"]["issues"]:
        st.write(f"- `{issue['code']}` {issue['message']}")
    d = res.get("draft")
    if d:
        chunks = {c["chunk_id"]: c for c in res["cited_chunks"]}
        st.subheader("7. Policy match")
        for m in d["policy_matches"]:
            ch = chunks.get(m["chunk_id"], {})
            st.markdown(f"> {m['quote']}")
            st.caption(f"{m['chunk_id']} · {ch.get('title', '')} · checked {ch.get('checked_on', '')}")
            st.write(m["why"])
            if ch:
                with st.expander("Show source chunk"):
                    st.text(ch["text"])
        st.subheader("8. Ready-to-submit response")
        st.text_area("Response", d["rebuttal"], height=220)
        st.subheader("9. What's missing")
        for x in d["missing"] or ["Nothing flagged."]:
            st.write(f"- {x}")
    with st.expander("Agent trace"):
        st.table(res["trace"])
