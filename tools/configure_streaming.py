"""Preview or apply a reversible CPU allocation experiment to an installed companion.

The installed mod must expose serverCores/serverPriority (BeamNG.Earth 1.8+).
Close the game and companion before applying. This does not change terrain sizes.
"""
import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import tempfile


def configure(user_dir, cores, apply=False):
    if cores not in (1, 2, 3, 4, 6, 8):
        raise ValueError("Use a supported physical core count: 1, 2, 3, 4, 6 or 8")
    user_dir = Path(user_dir)
    settings = user_dir / "settings" / "beamngEarth.json"
    if not settings.is_file():
        settings = settings.with_name("beamngearth.json")
    original = settings.read_bytes()
    data = json.loads(original.decode("utf-8-sig"))
    if not isinstance(data, dict):
        raise ValueError("The settings file must contain a JSON object")
    # Do not silently write ineffective settings into an older installed mod.
    if not {"serverCores", "serverPriority"}.issubset(data):
        raise ValueError("Open Performance settings in BeamNG.Earth 1.8+ first; CPU settings are absent")
    desired = {"serverCores": str(cores), "serverPriority": "normal"}
    changes = {k: {"before": data[k], "after": v} for k, v in desired.items() if data[k] != v}
    result = {"settings": str(settings), "changes": changes, "applied": False,
              "effective": "next companion start", "validated_at_speed": False}
    if not apply or not changes:
        return result
    data.update(desired)
    encoded = (json.dumps(data, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    backup_dir = settings.parent / "streaming-backups"
    backup_dir.mkdir(exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S.%fZ")
    backup = backup_dir / (stamp + "-" + settings.name)
    with backup.open("xb") as stream:
        stream.write(original)
    # Replace only a complete file, and refuse a concurrent settings change.
    fd, temporary = tempfile.mkstemp(prefix=".streaming-", suffix=".tmp", dir=settings.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(encoded)
            stream.flush()
            os.fsync(stream.fileno())
        if settings.read_bytes() != original:
            raise RuntimeError("Settings changed during preparation; nothing applied")
        os.replace(temporary, settings)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)
    result.update(applied=True, backup=str(backup),
                  before_sha256=hashlib.sha256(original).hexdigest(),
                  after_sha256=hashlib.sha256(settings.read_bytes()).hexdigest())
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--user-dir", required=True, type=Path, help="BeamNG user folder, not its game install")
    parser.add_argument("--cores", required=True, type=int, choices=(1, 2, 3, 4, 6, 8),
                        help="Physical cores for the world server (it caps this at half the machine)")
    parser.add_argument("--apply", action="store_true", help="Write settings after closing the game and companion")
    args = parser.parse_args()
    print(json.dumps(configure(args.user_dir, args.cores, args.apply), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
