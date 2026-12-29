"""SQLite schema, seed data and CRUD/search helpers for the Sterling -80 freezer."""
from werkzeug.security import check_password_hash, generate_password_hash
import re
import sqlite3
from datetime import datetime

SHELVES = 5
RACKS = 5
RACK_SHELVES = "ABCDE"
DEPTHS = 5
ROW_LETTERS = "ABCDEFGHIJ"
VALID_SIZES = (9, 10)

SCHEMA = """
CREATE TABLE IF NOT EXISTS boxes (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    shelf      INTEGER NOT NULL CHECK (shelf BETWEEN 1 AND 5),
    rack       INTEGER NOT NULL CHECK (rack BETWEEN 1 AND 5),
    rack_shelf TEXT    NOT NULL CHECK (rack_shelf IN ('A','B','C','D','E')),
    depth      INTEGER NOT NULL CHECK (depth BETWEEN 1 AND 5),
    title      TEXT    NOT NULL DEFAULT '',
    style      TEXT    NOT NULL DEFAULT 'Plastic Box',
    size       INTEGER NOT NULL CHECK (size IN (9, 10)),
    UNIQUE (shelf, rack, rack_shelf, depth)
);
CREATE TABLE IF NOT EXISTS vials (
    box_id      INTEGER NOT NULL REFERENCES boxes(id) ON DELETE CASCADE,
    well        TEXT    NOT NULL,
    name        TEXT    NOT NULL,
    freeze_date TEXT    NOT NULL DEFAULT '',
    media       TEXT    NOT NULL DEFAULT '',
    person      TEXT    NOT NULL DEFAULT '',
    PRIMARY KEY (box_id, well)
);
CREATE INDEX IF NOT EXISTS idx_vials_name ON vials(name);
CREATE TABLE IF NOT EXISTS users (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    username      TEXT    NOT NULL UNIQUE COLLATE NOCASE,
    password_hash TEXT    NOT NULL,
    role          TEXT    NOT NULL CHECK (role IN ('admin', 'editor', 'viewer')) DEFAULT 'viewer',
    created_at    TEXT    NOT NULL DEFAULT CURRENT_TIMESTAMP
);
"""


class ValidationError(ValueError):
    """Raised when user supplied inventory data is invalid."""


# --------------------------------------------------------------------------- #
# Connection / init
# --------------------------------------------------------------------------- #
def get_conn(path):
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db(path, seed=True):
    """Create tables; seed demo data only when the boxes table is empty."""
    conn = get_conn(path)
    try:
        conn.executescript(SCHEMA)
        empty = conn.execute("SELECT COUNT(*) FROM boxes").fetchone()[0] == 0
        if seed and empty:
            seed_demo_data(conn)
        conn.commit()
    finally:
        conn.close()


# --------------------------------------------------------------------------- #
# Validation helpers
# --------------------------------------------------------------------------- #
def box_code(shelf, rack, rack_shelf, depth):
    return f"{shelf}-{rack}-{rack_shelf}{depth}"


_CODE_RE = re.compile(r"^([1-5])-([1-5])-([A-E])([1-5])$")


def parse_code(code):
    m = _CODE_RE.match(str(code).strip().upper())
    if not m:
        raise ValidationError(f"Invalid box coordinate: {code!r}")
    return int(m.group(1)), int(m.group(2)), m.group(3), int(m.group(4))


def all_wells(size):
    return [f"{ROW_LETTERS[r]}{c}" for r in range(size) for c in range(1, size + 1)]


def validate_well(well, size):
    m = re.match(r"^([A-J])(\d{1,2})$", str(well).strip().upper())
    if not m:
        raise ValidationError(f"Invalid well: {well!r}")
    r, c = ROW_LETTERS.index(m.group(1)), int(m.group(2))
    if r >= size or not 1 <= c <= size:
        raise ValidationError(f"Well {well!r} is outside a {size}x{size} box")
    return f"{m.group(1)}{c}"


def normalize_date(value):
    """Accept '', YYYY-MM-DD or DD/MM/YYYY; return ISO string (or '')."""
    value = (value or "").strip()
    if not value:
        return ""
    for fmt in ("%Y-%m-%d", "%d/%m/%Y"):
        try:
            return datetime.strptime(value, fmt).strftime("%Y-%m-%d")
        except ValueError:
            continue
    raise ValidationError(
        f"Invalid date {value!r}: use YYYY-MM-DD or DD/MM/YYYY")


def clean_vial(data):
    name = (data.get("name") or "").strip()
    if not name:
        raise ValidationError("Sample / cell line name is required")
    return {
        "name": name,
        "freeze_date": normalize_date(data.get("freeze_date")),
        "media": (data.get("media") or "").strip(),
        "person": (data.get("person") or "").strip(),
    }


# --------------------------------------------------------------------------- #
# Row -> dict
# --------------------------------------------------------------------------- #
def _box_dict(row, vial_count=None):
    d = {
        "code": box_code(row["shelf"], row["rack"], row["rack_shelf"], row["depth"]),
        "shelf": row["shelf"], "rack": row["rack"],
        "rack_shelf": row["rack_shelf"], "depth": row["depth"],
        "title": row["title"], "style": row["style"], "size": row["size"],
        "capacity": row["size"] ** 2,
    }
    if vial_count is not None:
        d["vial_count"] = vial_count
    return d


def _find_box_row(conn, code):
    s, r, rs, d = parse_code(code)
    return conn.execute(
        "SELECT * FROM boxes WHERE shelf=? AND rack=? AND rack_shelf=? AND depth=?",
        (s, r, rs, d)).fetchone()


# --------------------------------------------------------------------------- #
# Boxes
# --------------------------------------------------------------------------- #
def freezer_summary(conn):
    """Per-rack occupancy for the freezer overview (all 25 racks)."""
    rows = conn.execute(
        """SELECT b.shelf, b.rack, COUNT(DISTINCT b.id) AS boxes, COUNT(v.well) AS vials
           FROM boxes b LEFT JOIN vials v ON v.box_id = b.id
           GROUP BY b.shelf, b.rack""").fetchall()
    stats = {(r["shelf"], r["rack"]): (r["boxes"], r["vials"]) for r in rows}
    racks = []
    for s in range(1, SHELVES + 1):
        for r in range(1, RACKS + 1):
            boxes, vials = stats.get((s, r), (0, 0))
            racks.append({"shelf": s, "rack": r, "code": f"{s}-{r}",
                          "boxes": boxes, "vials": vials,
                          "capacity": len(RACK_SHELVES) * DEPTHS})
    return racks


def get_rack(conn, shelf, rack):
    if not (1 <= shelf <= SHELVES and 1 <= rack <= RACKS):
        raise ValidationError("Rack out of range")
    rows = conn.execute(
        """SELECT b.*, (SELECT COUNT(*) FROM vials v WHERE v.box_id=b.id) AS vc
           FROM boxes b WHERE shelf=? AND rack=?""", (shelf, rack)).fetchall()
    return {"shelf": shelf, "rack": rack, "code": f"{shelf}-{rack}",
            "boxes": [_box_dict(r, r["vc"]) for r in rows]}


def get_box(conn, code):
    row = _find_box_row(conn, code)
    if row is None:
        return None
    vials = conn.execute(
        "SELECT well, name, freeze_date, media, person FROM vials WHERE box_id=?",
        (row["id"],)).fetchall()
    box = _box_dict(row, len(vials))
    box["vials"] = {v["well"]: {k: v[k] for k in
                                ("name", "freeze_date", "media", "person")}
                    for v in vials}
    return box


def create_box(conn, code, title="", style="Plastic Box", size=9):
    s, r, rs, d = parse_code(code)
    size = int(size)
    if size not in VALID_SIZES:
        raise ValidationError("Box size must be 9 (9x9) or 10 (10x10)")
    if _find_box_row(conn, code):
        raise ValidationError(f"Box {code} already exists")
    conn.execute(
        "INSERT INTO boxes (shelf, rack, rack_shelf, depth, title, style, size) "
        "VALUES (?,?,?,?,?,?,?)",
        (s, r, rs, d, (title or "").strip(), (style or "Plastic Box").strip(), size))
    conn.commit()
    return get_box(conn, code)


def update_box(conn, code, title=None, style=None):
    row = _find_box_row(conn, code)
    if row is None:
        return None
    conn.execute("UPDATE boxes SET title=?, style=? WHERE id=?",
                 (row["title"] if title is None else title.strip(),
                  row["style"] if style is None else style.strip(), row["id"]))
    conn.commit()
    return get_box(conn, code)


def delete_box(conn, code):
    row = _find_box_row(conn, code)
    if row is None:
        return False
    conn.execute("DELETE FROM boxes WHERE id=?", (row["id"],))
    conn.commit()
    return True
def move_box(conn, code, new_code):
    """Move an existing box (and all its vials) to an empty coordinate."""
    row = _find_box_row(conn, code)
    if row is None:
        return None
    s, r, rs, d = parse_code(new_code)
    target_code = box_code(s, r, rs, d)
    if target_code == box_code(row["shelf"], row["rack"], row["rack_shelf"], row["depth"]):
        return get_box(conn, target_code)
    if _find_box_row(conn, target_code):
        raise ValidationError(f"Target slot {target_code} is already occupied")
    conn.execute(
        "UPDATE boxes SET shelf=?, rack=?, rack_shelf=?, depth=? WHERE id=?",
        (s, r, rs, d, row["id"]),
    )
    conn.commit()
    return get_box(conn, target_code)

# --------------------------------------------------------------------------- #
# Vials
# --------------------------------------------------------------------------- #
def upsert_vial(conn, code, well, data):
    row = _find_box_row(conn, code)
    if row is None:
        return None
    well = validate_well(well, row["size"])
    v = clean_vial(data)
    conn.execute(
        """INSERT INTO vials (box_id, well, name, freeze_date, media, person)
           VALUES (?,?,?,?,?,?)
           ON CONFLICT(box_id, well) DO UPDATE SET
             name=excluded.name, freeze_date=excluded.freeze_date,
             media=excluded.media, person=excluded.person""",
        (row["id"], well, v["name"], v["freeze_date"], v["media"], v["person"]))
    conn.commit()
    return {"well": well, **v}


def delete_vial(conn, code, well):
    row = _find_box_row(conn, code)
    if row is None:
        return None
    well = validate_well(well, row["size"])
    cur = conn.execute("DELETE FROM vials WHERE box_id=? AND well=?",
                       (row["id"], well))
    conn.commit()
    return cur.rowcount > 0


def batch_fill(conn, code, wells, data):
    """Write identical vial data to many wells atomically."""
    row = _find_box_row(conn, code)
    if row is None:
        return None
    if not wells:
        raise ValidationError("No wells selected")
    clean_wells = []
    for w in wells:
        w = validate_well(w, row["size"])
        if w not in clean_wells:
            clean_wells.append(w)
    v = clean_vial(data)  # validate before touching the db
    with conn:
        conn.executemany(
            """INSERT INTO vials (box_id, well, name, freeze_date, media, person)
               VALUES (?,?,?,?,?,?)
               ON CONFLICT(box_id, well) DO UPDATE SET
                 name=excluded.name, freeze_date=excluded.freeze_date,
                 media=excluded.media, person=excluded.person""",
            [(row["id"], w, v["name"], v["freeze_date"], v["media"], v["person"])
             for w in clean_wells])
    return {"wells": clean_wells, **v}


def batch_clear(conn, code, wells):
    row = _find_box_row(conn, code)
    if row is None:
        return None
    clean = [validate_well(w, row["size"]) for w in wells]
    with conn:
        conn.executemany("DELETE FROM vials WHERE box_id=? AND well=?",
                         [(row["id"], w) for w in clean])
    return {"cleared": clean}


# --------------------------------------------------------------------------- #
# Search
# --------------------------------------------------------------------------- #
def search(conn, query):
    """Case-insensitive match over vial name/media/person and box title/style.

    Returns the matching vials plus aggregated box and rack hit lists so the
    UI can highlight racks, boxes and wells.
    """
    q = (query or "").strip()
    if not q:
        return {"query": q, "vials": [], "boxes": [], "racks": []}
    like = f"%{q.lower()}%"
    vrows = conn.execute(
        """SELECT b.shelf, b.rack, b.rack_shelf, b.depth, v.well, v.name,
                  v.freeze_date, v.media, v.person
           FROM vials v JOIN boxes b ON b.id = v.box_id
           WHERE lower(v.name) LIKE ? OR lower(v.person) LIKE ?
                 OR lower(v.media) LIKE ?
           ORDER BY b.shelf, b.rack, b.rack_shelf, b.depth, v.well""",
        (like, like, like)).fetchall()
    vials = [{"box": box_code(r["shelf"], r["rack"], r["rack_shelf"], r["depth"]),
              "rack": f"{r['shelf']}-{r['rack']}", "well": r["well"],
              "name": r["name"], "freeze_date": r["freeze_date"],
              "media": r["media"], "person": r["person"]} for r in vrows]
    brows = conn.execute(
        """SELECT * FROM boxes WHERE lower(title) LIKE ? OR lower(style) LIKE ?""",
        (like, like)).fetchall()
    box_codes = {v["box"] for v in vials}
    box_codes |= {box_code(b["shelf"], b["rack"], b["rack_shelf"], b["depth"])
                  for b in brows}
    boxes = sorted(box_codes)
    racks = sorted({"-".join(c.split("-")[:2]) for c in box_codes})
    return {"query": q, "vials": vials, "boxes": boxes, "racks": racks}


# --------------------------------------------------------------------------- #
# Seed data
# --------------------------------------------------------------------------- #
def _fill(conn, code, entries):
    """entries: list of (name, count, date, media, person) filled row-major."""
    box = _find_box_row(conn, code)
    wells = all_wells(box["size"])
    i = 0
    for name, count, date, media, person in entries:
        for _ in range(count):
            if i >= len(wells):
                return
            conn.execute(
                "INSERT INTO vials (box_id, well, name, freeze_date, media, person) "
                "VALUES (?,?,?,?,?,?)",
                (box["id"], wells[i], name, date, media, person))
            i += 1


def seed_demo_data(conn):
    def mk(code, title, style, size):
        s, r, rs, d = parse_code(code)
        conn.execute(
            "INSERT INTO boxes (shelf, rack, rack_shelf, depth, title, style, size) "
            "VALUES (?,?,?,?,?,?,?)", (s, r, rs, d, title, style, size))

    mk("4-1-A1", "Orly cell lines 10/23 - Plastic Box", "Plastic Box", 9)
    _fill(conn, "4-1-A1", [
        ("mCherry", 4, "2023-10-05", "DMEM + 10% FBS + 10% DMSO", "Orly"),
        ("HEK293 Trex PEX19 KO p.33", 9, "2023-10-09", "DMEM + 10% FBS + 10% DMSO", "Orly"),
        ("HT29", 8, "2023-10-10", "McCoy's 5A + 10% FBS + 10% DMSO", "Orly"),
        ("Vero", 8, "2023-10-12", "DMEM + 10% FBS + 10% DMSO", "Orly"),
        ("U2OS", 9, "2023-10-12", "McCoy's 5A + 10% FBS + 10% DMSO", "Orly"),
        ("A549", 8, "2023-10-15", "F-12K + 10% FBS + 10% DMSO", "Keren"),
        ("HCT 116", 8, "2023-10-16", "McCoy's 5A + 10% FBS + 10% DMSO", "Keren"),
        ("MCF7 p.11", 7, "2023-10-18", "DMEM + 10% FBS + 10% DMSO", "Orly"),
        ("MDA MB 231 P8", 7, "2023-10-19", "DMEM + 10% FBS + 10% DMSO", "Orly"),
        ("293T 17", 6, "2023-10-20", "DMEM + 10% FBS + 10% DMSO", "Keren"),
    ])

    mk("4-1-A2", "mammalian Pink box", "Pink box", 10)
    _fill(conn, "4-1-A2", [
        ("HeLa", 10, "2023-08-02", "DMEM + 10% FBS + 10% DMSO", "Keren"),
        ("CHO-K1", 10, "2023-08-03", "F-12K + 10% FBS + 10% DMSO", "Keren"),
        ("NIH 3T3", 10, "2023-08-07", "DMEM + 10% CS + 10% DMSO", "Orly"),
        ("Jurkat", 8, "2023-08-09", "RPMI + 10% FBS + 10% DMSO", "Orly"),
        ("HepG2", 8, "2023-08-11", "EMEM + 10% FBS + 10% DMSO", "Keren"),
    ])

    for i in range(1, 6):
        code = f"4-2-A{i}"
        mk(code, "siRNA aliquotes", "Plastic Box", 9)
        _fill(conn, code, [
            ("siRNA aliquots", 27 + i * 2, f"2023-09-{10 + i:02d}",
             "RNase-free water", "Keren" if i % 2 else "Orly"),
        ])
    conn.commit()
# --------------------------------------------------------------------------- #
# Users & Auth (Authentication / Authorization)
# --------------------------------------------------------------------------- #
VALID_ROLES = ("admin", "editor", "viewer")


def _clean_username(username):
    u = (username or "").strip()
    if len(u) < 3:
        raise ValidationError("Username must be at least 3 characters")
    if not re.match(r"^[A-Za-z0-9._-]+$", u):
        raise ValidationError("Username may contain only letters, numbers, '.', '_' or '-'")
    return u


def _clean_password(password):
    p = password or ""
    if len(p) < 6:
        raise ValidationError("Password must be at least 6 characters")
    return p


def _user_dict(row):
    return {
        "id": row["id"],
        "username": row["username"],
        "role": row["role"],
        "created_at": row["created_at"],
    }


def ensure_default_admin(conn, username="admin", password="admin123"):
    """Create an initial admin account only if the users table is empty."""
    count = conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]
    if count == 0:
        conn.execute(
            "INSERT INTO users (username, password_hash, role) VALUES (?,?,?)",
            (username, generate_password_hash(password), "admin"),
        )
        conn.commit()


def create_user(conn, username, password, role="viewer"):
    u = _clean_username(username)
    p = _clean_password(password)
    if role not in VALID_ROLES:
        raise ValidationError(f"Role must be one of: {', '.join(VALID_ROLES)}")
    exists = conn.execute("SELECT 1 FROM users WHERE username=?", (u,)).fetchone()
    if exists:
        raise ValidationError(f"Username '{u}' is already taken")
    cur = conn.execute(
        "INSERT INTO users (username, password_hash, role) VALUES (?,?,?)",
        (u, generate_password_hash(p), role),
    )
    conn.commit()
    row = conn.execute("SELECT * FROM users WHERE id=?", (cur.lastrowid,)).fetchone()
    return _user_dict(row)


def authenticate_user(conn, username, password):
    u = (username or "").strip()
    if not u or not password:
        return None
    row = conn.execute("SELECT * FROM users WHERE username=?", (u,)).fetchone()
    if row and check_password_hash(row["password_hash"], password):
        return _user_dict(row)
    return None


def get_user_by_id(conn, user_id):
    if not user_id:
        return None
    row = conn.execute("SELECT * FROM users WHERE id=?", (user_id,)).fetchone()
    return _user_dict(row) if row else None


def list_users(conn):
    rows = conn.execute(
        "SELECT id, username, role, created_at FROM users ORDER BY created_at ASC"
    ).fetchall()
    return [_user_dict(r) for r in rows]


def update_user_role(conn, user_id, role):
    if role not in VALID_ROLES:
        raise ValidationError(f"Role must be one of: {', '.join(VALID_ROLES)}")
    cur = conn.execute("UPDATE users SET role=? WHERE id=?", (role, user_id))
    conn.commit()
    if cur.rowcount == 0:
        return None
    return get_user_by_id(conn, user_id)


def reset_user_password(conn, user_id, new_password):
    p = _clean_password(new_password)
    cur = conn.execute(
        "UPDATE users SET password_hash=? WHERE id=?",
        (generate_password_hash(p), user_id),
    )
    conn.commit()
    return cur.rowcount > 0


def delete_user(conn, user_id):
    cur = conn.execute("DELETE FROM users WHERE id=?", (user_id,))
    conn.commit()
    return cur.rowcount > 0