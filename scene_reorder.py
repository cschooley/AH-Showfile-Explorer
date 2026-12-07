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


def plan_reorder(ordered_scenes, compact=False):
    """Work out which files need to be renamed to put scenes in the given order.

    ordered_scenes: Scene objects (all from the same show) in the desired order.
    compact: if False, the scenes keep using the same set of scene numbers they
             occupy now (gaps between them are preserved). If True, they are
             renumbered sequentially starting from the lowest current number.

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

    numbers = sorted(p[1] for p in parsed)
    if len(set(numbers)) != len(numbers):
        raise ValueError("Duplicate scene numbers found; refusing to reorder.")
    if compact:
        numbers = list(range(numbers[0], numbers[0] + len(numbers)))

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
    overwrites a file. If anything fails, completed renames are rolled back.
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
    try:
        temp_paths = []
        for i, (scene, _new) in enumerate(plan):
            temp_path = os.path.join(folder, f".reorder_{tag}_{i}.tmp")
            os.rename(scene.path, temp_path)
            done.append((scene.path, temp_path))
            temp_paths.append(temp_path)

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
        raise

    for scene, new_filename in plan:
        scene.filename = new_filename
        scene.path = os.path.join(folder, new_filename)
