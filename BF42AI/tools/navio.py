"""s8t501: brainlib/navfile.py (walking-map files, packed or not) for the map tools: import navio; navio.opened(path) / navio.create(path)"""
import os, sys
_r = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _r not in sys.path: sys.path.append(_r)
from brainlib.navfile import opened, create, read, size, crc, packed, pack, convert, is_nav, pack_folder   # noqa
