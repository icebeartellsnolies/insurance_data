"""Download the English OCR data at image build time, retrying on network errors."""
import sys
import time
import urllib.request
from pathlib import Path

URL = "https://github.com/tesseract-ocr/tessdata_fast/raw/main/eng.traineddata"
ATTEMPTS = 8


def main(target: str) -> None:
    Path(target).parent.mkdir(parents=True, exist_ok=True)
    for attempt in range(1, ATTEMPTS + 1):
        try:
            urllib.request.urlretrieve(URL, target)
            return
        except Exception as exc:  # any network error: wait and try again
            print(f"attempt {attempt}/{ATTEMPTS} failed: {exc!r}", file=sys.stderr)
            time.sleep(5)
    raise SystemExit("could not download the OCR data")


if __name__ == "__main__":
    main(sys.argv[1])
