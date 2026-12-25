"""How long a recording says it is, read from its headers without decoding it."""

import io
import re
import wave

_OGG_NONE = 2**64 - 1  # A page on which no packet ends has no time.


def _wav(audio: bytes) -> float:
    try:
        with wave.open(io.BytesIO(audio)) as clip:
            frames, rate = clip.getnframes(), clip.getframerate()
            whole = frames * clip.getnchannels() * clip.getsampwidth()
            if not rate or len(clip.readframes(frames)) != whole:
                raise ValueError("incomplete WAV")
    except (wave.Error, EOFError, RuntimeError) as error:
        raise ValueError("not a WAV") from error
    return frames / rate


def _ogg(audio: bytes) -> float:
    ends = [
        int.from_bytes(audio[m.start() + 6 : m.start() + 14], "little")
        for m in re.finditer(b"OggS", audio)
    ]
    return max((e for e in ends if e != _OGG_NONE), default=0) / 48_000


def _webm(audio: bytes) -> float:
    def number(match: re.Match) -> int:
        start = match.end()
        return int.from_bytes(audio[start : start + (match[1][0] & 0x0F)], "big")

    scale = re.search(rb"\x2a\xd7\xb1([\x81-\x88])", audio[:4096])
    # Start time of each cluster. One cluster can hold at most 33 seconds more.
    clusters = re.finditer(rb"(?s)\x1f\x43\xb6\x75.{1,8}?\xe7([\x81-\x88])", audio)
    last = max(map(number, clusters), default=0)
    return last * (number(scale) if scale else 1_000_000) / 1e9


def _mp4(audio: bytes) -> float:
    def box(name: bytes, short: int, long: int) -> list[int]:
        """The number at an offset that depends on the box's version byte."""
        found = []
        for match in re.finditer(name, audio):
            wide = audio[match.end() : match.end() + 1] == b"\x01"
            start = match.end() + (long if wide else short)
            found.append(int.from_bytes(audio[start : start + 4 * (1 + wide)], "big"))
        return found

    at = audio.find(b"mdhd") + 4
    if at < 4:
        raise ValueError("no media header")
    start = at + (20 if audio[at : at + 1] == b"\x01" else 12)
    rate = int.from_bytes(audio[start : start + 4], "big")
    if not rate:
        raise ValueError("no time scale")
    # A browser writes fragments, and only they know the time.
    return max(box(b"mdhd", 16, 24) + box(b"tfdt", 4, 4)) / rate


_TYPES = {
    "audio/wav": (0, b"RIFF", _wav),
    "audio/ogg": (0, b"OggS", _ogg),
    "audio/webm": (0, b"\x1a\x45\xdf\xa3", _webm),
    "audio/mp4": (4, b"ftyp", _mp4),
}


def seconds(audio: bytes, mime: str) -> float:
    """Raises ``ValueError`` if the bytes are not the type they claim to be."""
    start, magic, read = _TYPES[mime]
    if not audio.startswith(magic, start):
        raise ValueError(f"not {mime}")
    return read(audio)
