"""Render every template family once, to prove the browser and fonts work in this image.

python -m athena.renderers.smoke
"""

from __future__ import annotations

import io
import sys

from PIL import Image

from athena.renderers.compose import families, render
from athena.schemas.production import BrandTokens, TextLayers


def main() -> int:
    buf = io.BytesIO()
    Image.new("RGB", (1200, 1200), "#d8c8a8").save(buf, "JPEG")
    text = TextLayers(headline="Handmade since 1987", subline="Smoke test", cta="Order now", badge="$58")
    for fam in families().values():
        r = render(fam, "1:1", text, BrandTokens(), (buf.getvalue(), "image/jpeg"))
        print(f"{fam.name}@{fam.version}: {r.width}x{r.height}, {len(r.png)} bytes, overflow {r.overflow}")
        if r.overflow:
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
