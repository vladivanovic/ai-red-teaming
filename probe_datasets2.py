#!/usr/bin/env python3
"""Probe uka-cyber-dataset's parquet files directly + check WhitzardAgent 1M."""
import urllib.request, json

def api(url):
    req = urllib.request.Request(url, headers={"User-Agent": "probe"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read())

# 1. uka-cyber-dataset file list
print("=== hotdogs/uka-cyber-dataset files ===")
try:
    files = api("https://huggingface.co/api/datasets/hotdogs/uka-cyber-dataset/tree/main")
    for f in files[:20]:
        print(f"  {f.get('path')}  ({f.get('size', 0)/1e6:.1f} MB)")
except Exception as e:
    print(f"  FAILED: {e}")

# 2. WhitzardAgent/CyberSecurity-1M
print("\n=== WhitzardAgent/CyberSecurity-1M ===")
try:
    info = api("https://huggingface.co/api/datasets/WhitzardAgent/CyberSecurity-1M")
    print(f"  gated: {info.get('gated')}, downloads: {info.get('downloads')}")
    files = api("https://huggingface.co/api/datasets/WhitzardAgent/CyberSecurity-1M/tree/main/merged")
    for f in files[:20]:
        print(f"  {f.get('path')}  ({f.get('size', 0)/1e6:.1f} MB)")
except Exception as e:
    print(f"  FAILED: {e}")

# 3. Vyber07/cyber-security
print("\n=== Vyber07/cyber-security ===")
try:
    info = api("https://huggingface.co/api/datasets/Vyber07/cyber-security")
    print(f"  gated: {info.get('gated')}, downloads: {info.get('downloads')}")
    files = api("https://huggingface.co/api/datasets/Vyber07/cyber-security/tree/main")
    for f in files[:25]:
        print(f"  {f.get('path')}  ({f.get('size', 0)/1e6:.1f} MB)")
except Exception as e:
    print(f"  FAILED: {e}")
