import os, sys
print("before httpx:", os.path)
import httpx
print("after httpx :", os.path)
print("has dirname:", hasattr(os.path, "dirname"))
