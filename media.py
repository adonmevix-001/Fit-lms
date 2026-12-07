"""Photos and videos attached to class teaching entries."""
import os
import uuid

from flask import current_app

from database import get_db, query

PHOTO_EXT = {"jpg", "jpeg", "png", "webp", "gif"}
VIDEO_EXT = {"mp4", "webm", "mov", "m4v"}
ACCEPT = ",".join(f".{e}" for e in sorted(PHOTO_EXT | VIDEO_EXT))


def media_folder():
    path = os.path.join(current_app.config["UPLOAD_FOLDER"], "topics")
    os.makedirs(path, exist_ok=True)
    return path


def _sniff(head):
    """Identify the real file type from its first bytes, so renamed files are rejected."""
    if head[:3] == b"\xff\xd8\xff":
        return "photo", "jpg"
    if head[:8] == b"\x89PNG\r\n\x1a\n":
        return "photo", "png"
    if head[:6] in (b"GIF87a", b"GIF89a"):
        return "photo", "gif"
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "photo", "webp"
    if head[4:8] == b"ftyp":
        brand = head[8:12]
        return "video", ("mov" if brand == b"qt  " else "mp4")
    if head[:4] == b"\x1a\x45\xdf\xa3":
        return "video", "webm"
    return None, None


def _size(storage):
    stream = storage.stream
    stream.seek(0, os.SEEK_END)
    size = stream.tell()
    stream.seek(0)
    return size


def save_topic_media(topic_id, files):
    """Validate and store uploaded files. Returns (number saved, list of problems)."""
    cfg = current_app.config
    files = [f for f in files if f and f.filename]
    problems = []
    if len(files) > cfg["MEDIA_PER_UPLOAD"]:
        problems.append(f"Only the first {cfg['MEDIA_PER_UPLOAD']} files were uploaded.")
        files = files[: cfg["MEDIA_PER_UPLOAD"]]

    folder = media_folder()
    db = get_db()
    saved = 0
    for f in files:
        name = os.path.basename(f.filename)[:120]
        ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
        if ext not in PHOTO_EXT | VIDEO_EXT:
            problems.append(f"{name}: only photos (JPG, PNG, WEBP, GIF) and videos (MP4, WEBM, MOV) are allowed.")
            continue
        kind, real_ext = _sniff(f.stream.read(16))
        f.stream.seek(0)
        if kind is None:
            problems.append(f"{name}: the file isn't a valid photo or video.")
            continue
        size = _size(f)
        limit = cfg["PHOTO_MAX_MB"] if kind == "photo" else cfg["VIDEO_MAX_MB"]
        if size > limit * 1024 * 1024:
            problems.append(f"{name}: {kind}s must be {limit} MB or smaller.")
            continue
        stored = f"t{topic_id}_{uuid.uuid4().hex[:16]}.{real_ext}"
        f.save(os.path.join(folder, stored))
        db.execute("INSERT INTO topic_media (topic_id, kind, file_name, original_name, size) VALUES (?,?,?,?,?)",
                   (topic_id, kind, stored, name, size))
        saved += 1
    db.commit()
    return saved, problems


def media_for(topic_ids):
    """{topic_id: [media rows]} for the given topics, photos first."""
    ids = [int(i) for i in topic_ids]
    if not ids:
        return {}
    rows = query(f"""SELECT * FROM topic_media WHERE topic_id IN ({",".join("?" * len(ids))})
                     ORDER BY kind, id""", ids)
    out = {}
    for r in rows:
        out.setdefault(r["topic_id"], []).append(r)
    return out


def delete_media_files(rows):
    folder = media_folder()
    for r in rows:
        try:
            os.remove(os.path.join(folder, r["file_name"]))
        except FileNotFoundError:
            pass
