import streamlit as st
from ingest_companies import get_collection
import pandas as pd
st.set_page_config(layout="wide")
from query_greencheck import enrich_record

st.title("GreenCheck")
integrated_col = get_collection("greencheck_integrated")
companies = list(integrated_col.find({}, {"_id": 0, "cik": 1, "sec_name": 1}))
name_to_cik = {c["sec_name"]: c["cik"] for c in companies}
names = sorted(name_to_cik)

chosen_name = st.selectbox("Choose a company", names)
cik = name_to_cik[chosen_name]

rows = list(integrated_col.find({"cik": cik},
                                {"_id": 0, "year": 1, "revenue_usd": 1,
                                 "emissions_co2e": 1, "environmental_claims": 1,
                                 "claim_rate": 1}))
if rows:
    df = pd.DataFrame(rows).set_index("year")
    df.index = df.index.astype(str)
    df = df.sort_index()
    col1, col2, col3 = st.columns(3)

    with col1:
        st.subheader("Revenue (USD)")
        st.bar_chart(df["revenue_usd"])

    with col2:
        st.subheader("Emissions (t CO2e)")
        st.bar_chart(df["emissions_co2e"])

    with col3:
        st.subheader("Claims")
        st.bar_chart(df["environmental_claims"])

    st.dataframe(df)
    st.dataframe(df.round(1))

    full_rows = list(integrated_col.find({"cik": cik}, {"_id": 0}).sort("year", 1))
    by_year = {r["year"]: r for r in full_rows}
    results = [enrich_record(r, by_year.get(r["year"] - 1)) for r in full_rows]

    st.subheader("Say vs Do check")

    flagged = [r["year"] for r in results if r["screening"] == "both_methods"]
    if flagged:
        st.error(f"Flagged years: {flagged}")
    else:
        st.success("No year flagged by both methods.")

    check_df = pd.DataFrame(results)[["year", "screening", "emissions_change_pct", "screening_reason"]]
    st.dataframe(check_df.round(1), hide_index=True)
    st.caption("Exploratory screening only, not a greenwashing diagnosis. US EPA direct facility emissions only.")
else:
    st.warning("No data for this company.")
