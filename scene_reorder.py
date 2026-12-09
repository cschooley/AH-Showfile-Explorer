# Scene re-ordering for Qu / SQ shows.
#
# The mixer orders scenes by the number in the scene's filename
# (e.g. SCENE001.DAT, SCENE002.DAT). Re-ordering is therefore done by
# renaming the scene files inside the show folder.
import os
import re
import time
import uuid
import zipfile

# Qu scene files start with A1 00 FE, then the scene number in byte 3 (0-99).
# The checksum covers 0x0C onwards, so rewriting byte 3 needs no checksum update.
# See https://github.com/cschooley/qu-librarian docs/FORMAT.md
QU_HEADER = b"\xA1\x00\xFE"
QU_INDEX_OFFSET = 3

SCENE_FILENAME_RE = re.compile(r"^(scene\D*)(\d+)(\.dat)$", re.IGNORECASE)


def parse_scene_filename(filename):
    """Split a scene filename into (prefix, number, digit_width, extension).

    Returns None if the filename does not look like a numbered scene file.
    """
    match = SCENE_FILENAME_RE.match(filename)
    if not match:
        return None
    prefix, digits, ext = match.groups()
    return prefix, int(digits), len(digits), ext


def scene_number(filename):
    parsed = parse_scene_filename(filename)
    return parsed[1] if parsed else None


def sort_scenes(scenes):
    """Sort scenes in place by scene number (unnumbered ones go last)."""
    scenes.sort(key=lambda s: (scene_number(s.filename) is None, scene_number(s.filename) or 0, s.filename))


KEEP = "keep"          # reuse the scene numbers the scenes occupy now (gaps preserved)
SEQUENTIAL = "compact"  # renumber with no gaps, from the lowest current number
SPACED = "spaced"       # leave `gap` empty slots between scenes, from the lowest current number


def target_numbers(current_numbers, mode=KEEP, gap=1):
    """The scene numbers the reordered scenes will occupy, in order."""
    numbers = sorted(current_numbers)
    if not numbers:
        return []
    if mode == SEQUENTIAL:
        return list(range(numbers[0], numbers[0] + len(numbers)))
    if mode == SPACED:
        step = max(0, int(gap)) + 1
        return [numbers[0] + i * step for i in range(len(numbers))]
    return numbers


def plan_reorder(ordered_scenes, mode=KEEP, gap=1, max_number=None):
    """Work out which files need to be renamed to put scenes in the given order.

    ordered_scenes: Scene objects (all from the same show) in the desired order.
    mode: KEEP, SEQUENTIAL or SPACED (see target_numbers).
    gap: number of empty scene slots between scenes in SPACED mode.
    max_number: highest scene number the mixer allows, or None for no check.

    Returns a list of (scene, new_filename) for scenes whose filename changes.
    """
    parsed = []
    for scene in ordered_scenes:
        p = parse_scene_filename(scene.filename)
        if p is None:
            raise ValueError(f"Cannot determine scene number from filename: {scene.filename}")
        parsed.append(p)

    folders = {os.path.dirname(scene.path) for scene in ordered_scenes}
    if len(folders) > 1:
        raise ValueError("All scenes must be in the same show folder.")

    current = [p[1] for p in parsed]
    if len(set(current)) != len(current):
        raise ValueError("Duplicate scene numbers found; refusing to reorder.")
    numbers = target_numbers(current, mode, gap)
    if max_number is not None and numbers and numbers[-1] > max_number:
        raise ValueError(f"The last scene would be number {numbers[-1]}, but this mixer's "
                         f"highest scene number is {max_number}. Use fewer empty slots.")

    # Keep the existing naming style (prefix case, zero padding, extension case)
    prefix, _, width, ext = parsed[0]

    plan = []
    for scene, number in zip(ordered_scenes, numbers):
        new_filename = f"{prefix}{number:0{width}d}{ext}"
        if new_filename != scene.filename:
            plan.append((scene, new_filename))
    return plan


def backup_show(show_path, backup_root=None):
    """Zip the whole show folder before modifying it. Returns the zip path.

    The backup is written outside the show/USB tree (by default to
    ~/AH Showfile Explorer Backups) so the mixer never sees it.
    """
    if backup_root is None:
        backup_root = os.path.join(os.path.expanduser("~"), "AH Showfile Explorer Backups")
    os.makedirs(backup_root, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    zip_path = os.path.join(backup_root, f"{os.path.basename(show_path)}_{stamp}.zip")
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for root, _dirs, files in os.walk(show_path):
            for name in files:
                full = os.path.join(root, name)
                zf.write(full, os.path.relpath(full, os.path.dirname(show_path)))
    return zip_path


def apply_plan(plan):
    """Rename scene files according to plan, updating the Scene objects.

    Renames go through temporary names first so that swapping two scenes never
    overwrites a file. Qu scene files also carry their scene number in byte 3,
    which is rewritten to match the new filename. If anything fails, completed
    renames and index rewrites are rolled back.
    """
    if not plan:
        return

    folder = os.path.dirname(plan[0][0].path)
    planned_targets = {new for _, new in plan}
    planned_sources = {scene.filename for scene, _ in plan}

    # Refuse to clobber a file that isn't itself being moved out of the way
    for target in planned_targets:
        if os.path.exists(os.path.join(folder, target)) and target not in planned_sources:
            raise FileExistsError(f"{target} already exists in {folder}")

    tag = uuid.uuid4().hex[:8]
    done = []  # (from_path, to_path) of completed renames, for rollback
    index_writes = []  # (path_at_time_of_write, original_byte)
    try:
        temp_paths = []
        for i, (scene, _new) in enumerate(plan):
            temp_path = os.path.join(folder, f".reorder_{tag}_{i}.tmp")
            os.rename(scene.path, temp_path)
            done.append((scene.path, temp_path))
            temp_paths.append(temp_path)

        # Update the scene number stored inside Qu scene files
        for (scene, new_filename), temp_path in zip(plan, temp_paths):
            original = write_qu_index(temp_path, parse_scene_filename(new_filename)[1])
            if original is not None:
                index_writes.append((temp_path, original))

        for (scene, new_filename), temp_path in zip(plan, temp_paths):
            new_path = os.path.join(folder, new_filename)
            os.rename(temp_path, new_path)
            done.append((temp_path, new_path))
    except Exception:
        for src, dst in reversed(done):
            try:
                os.rename(dst, src)
            except OSError:
                pass
        # Temp paths were renamed back to the originals above
        temp_to_original = {dst: src for src, dst in done if dst in dict(index_writes)}
        for temp_path, original in index_writes:
            try:
                write_qu_index(temp_to_original.get(temp_path, temp_path), original)
            except OSError:
                pass
        raise

    for scene, new_filename in plan:
        scene.filename = new_filename
        scene.path = os.path.join(folder, new_filename)


def write_qu_index(path, number):
    """If path is a Qu scene file, set its stored scene number. Returns the old value, or None."""
    with open(path, "r+b") as f:
        header = f.read(QU_INDEX_OFFSET + 1)
        if len(header) <= QU_INDEX_OFFSET or header[:3] != QU_HEADER:
            return None
        if not 0 <= number <= 0xFF:
            raise ValueError(f"Scene number {number} does not fit in one byte")
        old = header[QU_INDEX_OFFSET]
        if old != number:
            f.seek(QU_INDEX_OFFSET)
            f.write(bytes([number]))
        return old
