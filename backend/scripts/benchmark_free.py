"""A representative 2 MP sequential render check, not a concurrency guarantee.

Run inside the API image with --memory=512m --memory-swap=512m --cpus=0.1.
No live database, external API or private photograph is used.
"""

import json
from pathlib import Path
import tempfile
from time import perf_counter

from PIL import Image

from app.config import Settings
from app.schemas.images import Adjustments, NaturalEnhancement
from app.services.images import render
from scripts.benchmark_images import peak_rss_bytes


def main():
    settings = Settings(_env_file=None, database_url="postgresql://test:test@db.invalid/test?sslmode=require",
                        max_image_pixels=2_000_000, max_image_side=2048, preview_max_edge=1024)
    values = Adjustments(brightness=115, contrast=120, saturation=130, warmth=27, sharpness=50,
                         vignette=70, structure=40, exposure=0.3, shadows=20, highlights=-20)
    recipe = NaturalEnhancement(version="natural-v3", exposure_ev=0.4, shadows=0.2,
        highlights=0.15, tone_contrast=0.1, black_point=0.025, clarity=0.15,
        local_exposure=[0.1] * 64, base_luminance=[0.5] * 1024,
        vibrance=0.04, texture=0.4, microcontrast=0.2, detail_noise=0.006,
        detail_reference_edge=1600)
    with tempfile.TemporaryDirectory(prefix="lumalab-free-") as directory:
        path = Path(directory) / "source.png"
        with Image.effect_noise((1600, 1250), 50).convert("RGB") as source:
            source.save(path)
        reports = []
        for name, enhancement in (("manual", None), ("natural-v3", recipe)):
            started = perf_counter()
            output = render(path, values, settings, preview=False, enhancement=enhancement)
            reports.append({"workload": name, "seconds": round(perf_counter() - started, 2),
                            "jpeg_bytes": len(output)})
        print(json.dumps({"megapixels": 2, "renders": reports,
                          "peak_rss_mib": round(peak_rss_bytes() / 1024**2, 1)}))


if __name__ == "__main__":
    main()
