"""The two small pictures in the Windows installer, drawn from the same mark as everywhere else."""

import sys
from pathlib import Path

from PIL import Image

build = Path(sys.argv[1])
mark = Image.open(build / "app/nexora.png").convert("RGB")
ground = mark.getpixel((4, 4))
mark.resize((138, 138), Image.Resampling.LANCZOS).save(build / "wizard-small.bmp")
tall = Image.new("RGB", (410, 797), ground)
tall.paste(mark.resize((230, 230), Image.Resampling.LANCZOS), (90, 250))
tall.save(build / "wizard.bmp")
