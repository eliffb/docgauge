import os
import subprocess
from dataclasses import dataclass
from typing import Protocol

import structlog

log = structlog.get_logger()

# The page stays empty after this. It must fit well into the job lease, because the lease is
# only renewed between pages.
PAGE_TIMEOUT_SECONDS = 60


@dataclass(frozen=True)
class GrayImage:
    """One byte per pixel, rows from top to bottom without padding."""

    width: int
    height: int
    pixels: bytes

    @property
    def is_blank(self) -> bool:
        """Every pixel has the same colour."""
        return not self.pixels.strip(self.pixels[:1])


class OcrEngine(Protocol):
    def read(self, image: GrayImage, *, dpi: int) -> str: ...


class TesseractOcr:
    """Runs the tesseract program, so a crash in it cannot take the worker down."""

    name = "tesseract"
    version = "1"  # raise it when the installed tesseract or its language data changes
    languages = "tur+eng"

    def read(self, image: GrayImage, *, dpi: int) -> str:
        header = f"P5 {image.width} {image.height} 255\n".encode()  # PGM, the simplest format
        command = ["tesseract", "stdin", "stdout", "-l", self.languages, "--dpi", str(dpi)]
        try:
            result = subprocess.run(  # noqa: S603 - fixed command, the image goes through stdin
                command,
                input=header + image.pixels,
                capture_output=True,
                timeout=PAGE_TIMEOUT_SECONDS,
                check=True,
                # One thread each: several workers would otherwise fight over the same cores.
                env=os.environ | {"OMP_THREAD_LIMIT": "1"},
            )
        except subprocess.TimeoutExpired:
            log.warning("ocr_timeout", width=image.width, height=image.height)
            return ""
        return result.stdout.decode("utf-8", errors="replace")
