#!/usr/bin/env python3
"""
Test script for game download endpoint
Testet: Login → Version Check → Download
"""

import requests
import json
from pathlib import Path

BASE_URL = "http://localhost:8000"

# Test Credentials
TEST_USERNAME = "123"
TEST_EMAIL = "123"
TEST_PASSWORD = "123"

def print_response(title: str, response: requests.Response):
    """Pretty print response"""
    print(f"\n{'='*60}")
    print(f"  {title}")
    print(f"{'='*60}")
    print(f"Status: {response.status_code}")
    try:
        print(f"Response: {json.dumps(response.json(), indent=2)}")
    except:
        print(f"Response: {response.text[:500]}")

def test_login():
    """Step 1: Login to get JWT token"""
    print("\n[1] LOGIN")
    
    url = f"{BASE_URL}/api/loginUser"
    payload = {
        "username": TEST_USERNAME,
        "email": TEST_EMAIL,
        "password": TEST_PASSWORD
    }
    
    response = requests.post(url, json=payload)
    print_response("POST /api/loginUser", response)
    
    if response.status_code == 200:
        data = response.json()
        token = data.get("token")
        print(f"\n✅ Login successful!")
        print(f"Token: {token[:50]}...")
        return token
    elif response.status_code == 401:
        print("\n⚠️  Invalid credentials - trying to register first...")
        return None
    else:
        print(f"\n❌ Login failed: {response.status_code}")
        return None

def test_register():
    """Step 0: Register user (if needed)"""
    print("\n[0] REGISTER")
    
    url = f"{BASE_URL}/api/registerUser"
    payload = {
        "username": TEST_USERNAME,
        "email": TEST_EMAIL,
        "password": TEST_PASSWORD
    }
    
    response = requests.post(url, json=payload)
    print_response("POST /api/registerUser", response)
    
    if response.status_code in [200, 409]:  # 409 = email exists (okay)
        print("\n✅ Register successful (or user already exists)")
        return True
    else:
        print(f"\n❌ Register failed: {response.status_code}")
        return False

def test_version(token: str):
    """Step 2: Check available game version"""
    print("\n[2] GET GAME VERSION")
    
    url = f"{BASE_URL}/api/game/version"
    
    response = requests.get(url)
    print_response("GET /api/game/version", response)
    
    if response.status_code == 200:
        data = response.json()
        version = data.get("version")
        available = data.get("available")
        file_size = data.get("fileSize")
        
        print(f"\n✅ Version check successful!")
        print(f"   Version: {version}")
        print(f"   Available: {available}")
        print(f"   File Size: {file_size / (1024*1024):.2f} MB" if file_size else "   File Size: Unknown")
        
        return version if available else None
    else:
        print(f"\n❌ Version check failed: {response.status_code}")
        return None

def test_download(token: str, version: str):
    """Step 3: Download game file"""
    print(f"\n[3] DOWNLOAD GAME ({version})")
    
    url = f"{BASE_URL}/api/game/download/{version}"
    headers = {
        "Authorization": f"Bearer {token}"
    }
    
    output_file = Path("RemakeSoF-test.zip")
    
    try:
        response = requests.get(url, headers=headers, stream=True)
        
        print(f"Status: {response.status_code}")
        print(f"Content-Type: {response.headers.get('Content-Type')}")
        print(f"Content-Length: {response.headers.get('Content-Length')}")
        
        if response.status_code == 200:
            # Stream download
            total_size = int(response.headers.get('content-length', 0))
            downloaded = 0
            
            with open(output_file, 'wb') as f:
                for chunk in response.iter_content(chunk_size=1024*1024):  # 1MB chunks
                    if chunk:
                        f.write(chunk)
                        downloaded += len(chunk)
                        if total_size:
                            percent = (downloaded / total_size) * 100
                            print(f"   Downloaded: {downloaded / (1024*1024):.2f} MB / {total_size / (1024*1024):.2f} MB ({percent:.1f}%)", end='\r')
            
            print(f"\n\n✅ Download successful!")
            print(f"   File saved: {output_file}")
            print(f"   File size: {output_file.stat().st_size / (1024*1024):.2f} MB")
            return True
        
        elif response.status_code == 401:
            print("\n❌ Download failed: Unauthorized (invalid token)")
            return False
        elif response.status_code == 404:
            print("\n❌ Download failed: File not found (version doesn't exist)")
            return False
        else:
            print(f"\n❌ Download failed: {response.status_code}")
            print(f"Response: {response.text[:500]}")
            return False
            
    except Exception as e:
        print(f"\n❌ Download error: {str(e)}")
        return False

def main():
    print("\n" + "="*60)
    print("  GAME DOWNLOAD TEST SUITE")
    print("="*60)
    
    # Step 1: Login
    token = test_login()
    if not token:
        print("\n❌ Cannot proceed without token!")
        return
    
    # Step 2: Check version
    version = test_version(token)
    if not version:
        print("\n❌ Game file not available on server!")
        print("   Please add RemakeSoF-1.0.0.zip to game_files/ folder")
        return
    
    # Step 3: Download
    test_download(token, version)
    
    print("\n" + "="*60)
    print("  TEST COMPLETE")
    print("="*60 + "\n")

if __name__ == "__main__":
    main()
