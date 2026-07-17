"""pytest 配置：把仓库根/packages 加入 sys.path，让单测能 import feishu_sync_engine。"""

import sys
from pathlib import Path

_PACKAGES = Path(__file__).resolve().parents[3] / "packages"
if str(_PACKAGES) not in sys.path:
    sys.path.insert(0, str(_PACKAGES))
