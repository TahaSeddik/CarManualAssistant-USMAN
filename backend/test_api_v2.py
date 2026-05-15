import httpx
import asyncio
import os
from dotenv import load_dotenv

# 1. Load Environment Variables
load_dotenv()

# 2. Hardcoded Configuration (To ensure no logic errors)
# Based on your logs, the API structure is: https://domain/api + /api/auth/login
BASE_URL = "https://quantum.ali-sons.com/api"
LOGIN_URL = f"{BASE_URL}/api/auth/login" 
VEHICLE_URL = f"{BASE_URL}/api/Quantum/customervehicles"

# 3. Clean Credentials (Strip spaces/quotes)
DOMAIN = os.getenv("AUTH_DOMAIN", "").strip().replace('"', '')
USERNAME = os.getenv("AUTH_USER", "").strip().replace('"', '')
PASSWORD = os.getenv("AUTH_PASS", "").strip().replace('"', '')

# Test Customer ID (Use one you know works)
TEST_ID = "0000011983" 

async def run_diagnostic():
    print("="*60)
    print("🔍 DIAGNOSTIC API TEST")
    print("="*60)
    print(f"1. Target URL: {LOGIN_URL}")
    print(f"2. Creds: Domain='{DOMAIN}', User='{USERNAME}'")
    
    payload = {
        "strDomain": DOMAIN,
        "strUsername": USERNAME,
        "strPassword": PASSWORD
    }

    async with httpx.AsyncClient(verify=False, timeout=15) as client:
        # STEP A: LOGIN
        print("\n--- Attempting Login ---")
        try:
            resp = await client.post(LOGIN_URL, json=payload)
            print(f"Status Code: {resp.status_code}")
            
            if resp.status_code != 200:
                print(f"❌ FAIL: {resp.text}")
                return
            
            data = resp.json()
            token = data.get("accessToken")
            print(f"✅ SUCCESS! Token received: {token[:15]}...")
            
        except Exception as e:
            print(f"❌ CRASH: {e}")
            return

        # STEP B: FETCH VEHICLES
        print(f"\n--- Fetching Vehicles for {TEST_ID} ---")
        try:
            headers = {"Authorization": f"Bearer {token}"}
            params = {"customerId": TEST_ID}
            
            resp = await client.get(VEHICLE_URL, headers=headers, params=params)
            print(f"Status Code: {resp.status_code}")
            
            if resp.status_code != 200:
                print(f"❌ FAIL: {resp.text}")
            else:
                v_data = resp.json()
                print(f"✅ SUCCESS!")
                print(f"Customer Name: {v_data.get('customerName')}")
                print(f"Vehicles Found: {len(v_data.get('vehicles', []))}")
                
        except Exception as e:
            print(f"❌ CRASH: {e}")

if __name__ == "__main__":
    asyncio.run(run_diagnostic())