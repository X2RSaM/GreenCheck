from ingest_companies import get_collection

def test_integrated_not_empty():
    col = get_collection("greencheck_integrated")
    assert col.count_documents({}) > 0
    

def test_year():
    col = get_collection("greencheck_integrated")
    years = col.distinct("year")
    for year in years:
        assert 2019 <= year <= 2023

def test_no_duplicate_company_year():
    col = get_collection("greencheck_integrated")
    pairs = {(d["cik"], d["year"]) for d in col.find({}, {"cik": 1, "year": 1})}
    assert len(pairs) == col.count_documents({})


# Companies with no SEC revenue must have revenue stored as None
def test_missing_revenue_is_none():
    integrated_col = get_collection("greencheck_integrated")
    fin_col = get_collection("financials")
    integrated_ciks = set(integrated_col.distinct("cik"))
    financial_ciks = set(fin_col.distinct("cik"))
    missing = integrated_ciks - financial_ciks
    for doc in integrated_col.find({"cik": {"$in": list(missing)}}):
        assert doc["revenue_usd"] is None