import requests
import time
from .edgar_client import _headers, PAUSE_SECONDS ,RETRY_STATUS ,EdgarError

def download_filing(url, retries=3):
    last_problem = None
    for attempt in range(1, retries + 1):
        try:
            response = requests.get(url, headers=_headers(), timeout=30)
        except (requests.exceptions.Timeout, requests.exceptions.ConnectionError) as exc:
            last_problem = f"NETWORK ERROR: {exc}"
        else:
            if response.status_code == 200:
                time.sleep(PAUSE_SECONDS)
                return response.text
            
            if response.status_code == 404:
                time.sleep(PAUSE_SECONDS)
                return None
            
            if response.status_code == 403:
                raise Exception("403 FORBIDDEN - check SEC_USER_AGENT in .env.")
            
            if response.status_code not in RETRY_STATUS:
                raise EdgarError(f"HTTP {response.status_code} for {url}")
            
            last_problem = f"HTTP {response.status_code}"
        
        wait = 2 ** attempt                      # 2 s, 4 s, 8 s
        
        print(f"  ! {last_problem} - retry {attempt}/{retries} in {wait}s")
        
        time.sleep(wait)
    raise EdgarError(f"FAILED DOWNLOADING {url} after {retries} attempts {last_problem}")
"""
    #sending request to sec
    response = requests.get(url, headers=_headers(), timeout=30)

    #checking whether sec returned the filing successfully
    if response.status_code == 200:
        time.sleep(PAUSE_SECONDS)
        return response.content
    #else:
     #   raise Exception("could not download filing. Status code: " + str(response.status_code))



    else:
        print("SEC URL:", url)
        print("Status code:", response.status_code)
        print("SEC response:", response.text[:500])

        raise Exception("Could not download filing.")
 """