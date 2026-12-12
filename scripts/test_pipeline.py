import unittest
import pandas as pd
from pipeline import aggregate
class TestAggregation(unittest.TestCase):
    def test_split(self):
        f=pd.DataFrame([dict(facility_id='1',reporting_year=2023,direct_emissions_co2e=100,raw_id='a')])
        p=pd.DataFrame([dict(facility_id='1',reporting_year=2023,company_key=k,company_name=k,ownership_pct=s,parent_raw_id=k) for k,s in [('a',60),('b',40)]])
        _,_,c,_=aggregate(f,p)
        self.assertAlmostEqual(c.total_emissions_co2e.sum(),100)
        self.assertEqual(list(c.total_emissions_co2e),[60,40])
    def test_incomplete_ownership(self):
        f=pd.DataFrame([dict(facility_id='1',reporting_year=2023,direct_emissions_co2e=100,raw_id='a')])
        p=pd.DataFrame([dict(facility_id='1',reporting_year=2023,company_key='a',company_name='a',ownership_pct=60,parent_raw_id='a')])
        _,_,c,stats=aggregate(f,p)
        self.assertTrue(c.empty)
        self.assertEqual(stats['unmatched_facility_years'],1)
if __name__=='__main__': unittest.main()
