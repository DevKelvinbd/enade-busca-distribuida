import sys
from pathlib import Path

# permite "import enade" sem instalar o pacote
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
