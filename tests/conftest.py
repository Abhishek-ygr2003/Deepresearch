import sys
from pathlib import Path

# src-layout: make `import dr` work without installing the package.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
