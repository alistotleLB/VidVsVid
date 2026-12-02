"""Write VidVsVid.ico (used by the portable build). Usage: python tools/make_icon.py <out.ico>"""
import os
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PySide6.QtGui import QGuiApplication  # noqa: E402

app = QGuiApplication(sys.argv[:1])
from vidvsvid.widgets import ICON_SIZES, save_app_ico  # noqa: E402

out = sys.argv[1] if len(sys.argv) > 1 else "VidVsVid.ico"
save_app_ico(out)               # every size from 16 to 256 px, each drawn for that size
print("icon written:", out, "sizes", ICON_SIZES)
