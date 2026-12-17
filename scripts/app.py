import streamlit as st
from ingest_companies import get_collection
import pandas as pd

st.title("GreenCheck")
companies_col = get_collection("edgar_companies_raw")
TARGET_SIC = ["4911", "4931", "4991", "1311", "2911"]
companies = list(companies_col.find({"sic": {"$in": TARGET_SIC}}, {"cik": 1, "name": 1}))
name_to_cik = {c["name"]: c["cik"] for c in companies}
names = sorted(c["name"] for c in companies)
chosen_name = st.selectbox("Choose a company", names)
cik = name_to_cik[chosen_name]
fin_col = get_collection("financials")
rows = list(fin_col.find({"cik": cik, "year": {"$gte": 2019, "$lte": 2023}},
                         {"_id": 0, "year": 1, "revenue_usd": 1}))
if rows:
    df = pd.DataFrame(rows).set_index("year")
    df.index = df.index.astype(str)
    df = df.sort_index()
    st.subheader("Revenue (USD)")
    st.bar_chart(df)
else:
    st.warning("No revenue data for this company.")
