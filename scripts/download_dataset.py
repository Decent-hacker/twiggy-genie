from hashlib import sha256
from pathlib import Path
from urllib.request import urlopen
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data" / "twiggy_genie_v1"
URL = "https://d2ufls9ug2ki79.cloudfront.net/uploaded/1797832421911-twiggy_genie_v1.zip"
DIGEST = "c05d33d4d9099778d618b759b38c6c995690047e83b50cb12ba56ad35ce5c68f"


def download():
    archive = DATA.parent / "source.zip"
    if not archive.exists():
        with urlopen(URL, timeout=30) as response:
            payload = response.read(2_000_000)
        if sha256(payload).hexdigest() != DIGEST:
            raise ValueError("Unexpected dataset download")
        archive.write_bytes(payload)
    if sha256(archive.read_bytes()).hexdigest() != DIGEST:
        raise ValueError("Unexpected data/source.zip checksum")
    DATA.mkdir(exist_ok=True)
    with ZipFile(archive) as source:
        for name in (
            "README.md",
            "restaurants.json",
            "restaurants.csv",
            "dishes.json",
            "dishes.csv",
            "intents.json",
        ):
            (DATA / name).write_bytes(source.read(f"{DATA.name}/{name}"))


if __name__ == "__main__":
    download()
