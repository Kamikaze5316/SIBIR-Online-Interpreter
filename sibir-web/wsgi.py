import sys
import os
path = '/home/kamikaze5316/sibir-web'
if path not in sys.path:
    sys.path.append(path)
from app import app as application