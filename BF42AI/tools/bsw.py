"""s8t454: a map build switch from switches.txt (one reader for the build tools): switch(name, default) -> bool"""
import os
def switch(name, default):
    try:
        for l in open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'switches.txt'), encoding='latin1'):
            p = l.split('#')[0].split('=')
            if len(p) == 2 and p[0].strip().lower() == name: return p[1].strip() not in ('0', 'off', 'no')
    except OSError: pass
    return default
