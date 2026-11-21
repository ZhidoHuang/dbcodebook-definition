"""Run bounded state fixtures against the actual embedded confirmation helpers."""
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[1]
subprocess.run(["node", str(ROOT / "tests/fixtures/saved_lazy_capture.cjs"),
                str(ROOT / "scripts/playwright_session_action.py")], check=True)
