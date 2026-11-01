"""Imported by test scripts: nothing the model tries can really start on Jean's PC.

Opening apps and documents needs no approval any more, so a stray tool call in a
test would otherwise open real windows.
"""

import os

from orion import music
from orion.tools import system

os.startfile = lambda path: None
system.launch = lambda app_id: None
music.start = lambda found, wait_seconds: True
