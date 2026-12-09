# "Fields" tab: decoded values of mapped fields, checksum status, and tools to
# grow the field map from bytes selected in the hex view.
import os
import tkinter as tk
from tkinter import messagebox, ttk

import fieldmap

STATUS_COLOURS = {"ok": "#1b7f2a", "mismatch": "#b00020", "unknown": "#7a7a7a", "none": "#7a7a7a"}


def asset_kind(obj):
    """Map kind for an asset: 'scene', 'library' or 'show'."""
    return type(obj).__name__.lower()


def data_path(obj):
    if asset_kind(obj) == "show":
        return os.path.join(obj.path, "SHOW.DAT")
    return obj.path


def read_data(obj):
    with open(data_path(obj), "rb") as f:
        return f.read()


class FieldsView(ttk.Frame):
    def __init__(self, master, hex_view, all_assets, on_map_changed):
        """hex_view: HexView to read selections from / jump in.
        all_assets: callable returning every loaded asset (for cross-file checks).
        on_map_changed: called after the map is saved (to refresh highlights)."""
        super().__init__(master, padding=4)
        self.hex_view = hex_view
        self.all_assets = all_assets
        self.on_map_changed = on_map_changed
        self.obj = None
        self.fmap = None
        self.rows = []
        self.data = b""

        self.map_label = ttk.Label(self, text="Select a scene, library or show.", anchor="w")
        self.map_label.pack(fill="x")
        self.checksum_label = ttk.Label(self, text="", anchor="w")
        self.checksum_label.pack(fill="x", pady=(2, 4))

        body = ttk.Frame(self)
        body.pack(fill="both", expand=True)
        self.table = ttk.Treeview(body, columns=("offset", "type", "value", "confidence", "notes"),
                                  show="tree headings", selectmode="browse")
        self.table.heading("#0", text="Field")
        self.table.column("#0", width=130)
        for col, label, width in (("offset", "Offset", 70), ("type", "Type", 60), ("value", "Value", 140),
                                  ("confidence", "Confidence", 80), ("notes", "Notes", 200)):
            self.table.heading(col, text=label)
            self.table.column(col, width=width, stretch=(col in ("value", "notes")))
        for conf, colour in (("guess", "#a05a00"), ("likely", "#1f5fa8")):
            self.table.tag_configure(conf, foreground=colour)
        scroll = ttk.Scrollbar(body, orient="vertical", command=self.table.yview)
        self.table.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.table.pack(fill="both", expand=True)
        self.table.bind("<Double-1>", lambda e: self.jump())

        buttons = ttk.Frame(self)
        buttons.pack(fill="x", pady=(4, 0))
        ttk.Button(buttons, text="Add field from selection..", command=self.add_field).pack(side="left")
        ttk.Button(buttons, text="Edit..", command=self.edit_field).pack(side="left", padx=4)
        ttk.Button(buttons, text="Delete", command=self.delete_field).pack(side="left")
        ttk.Button(buttons, text="Compare loaded files", command=self.compare_files).pack(side="right")
        ttk.Button(buttons, text="Find checksum at selection..", command=self.find_checksum).pack(
            side="right", padx=4)

    # --- loading -----------------------------------------------------------

    def load(self, obj):
        self.obj = obj
        self.table.delete(*self.table.get_children())
        if obj is None or obj.mixer is None or asset_kind(obj) not in ("scene", "library", "show"):
            self.fmap, self.data = None, b""
            self.map_label.configure(text="Select a scene, library or show.")
            self.checksum_label.configure(text="")
            return
        self.fmap = fieldmap.load_map(obj.mixer, asset_kind(obj))
        try:
            self.data = read_data(obj)
        except OSError as e:
            self.data = b""
            self.map_label.configure(text=f"Cannot read file: {e}")
            return
        rel = os.path.relpath(fieldmap.map_path(obj.mixer, asset_kind(obj)), os.getcwd())
        self.map_label.configure(text=f"{self.fmap.get('description', '')}    map: {rel}")

        self.rows = fieldmap.expand_fields(self.fmap)
        for row, (i, field) in enumerate(self.rows):
            offset = fieldmap.parse_int(field.get("offset"))
            conf = field.get("confidence", "guess")
            self.table.insert("", "end", iid=str(row), text=field["name"], tags=(conf,), values=(
                "?" if offset is None else f"0x{offset:X}", field.get("type", ""),
                fieldmap.decode(field, self.data), conf, field.get("notes", "")))

        status, detail = fieldmap.verify_checksum(self.fmap, self.data)
        text = {"ok": "Checksum OK", "mismatch": "Checksum MISMATCH - the mixer would reject this file",
                "unknown": "Checksum: unknown", "none": "No checksum"}[status]
        self.checksum_label.configure(text=f"{text}    ({detail})", foreground=STATUS_COLOURS[status])

    def save(self):
        fieldmap.save_map(self.obj.mixer, asset_kind(self.obj), self.fmap)
        self.on_map_changed()

    # --- field editing -----------------------------------------------------

    def selected_row(self):
        selection = self.table.selection()
        return self.rows[int(selection[0])] if selection else None

    def selected_index(self):
        """Index into the map's own field list (a repeated field's source entry)."""
        row = self.selected_row()
        return row[0] if row else None

    def jump(self):
        row = self.selected_row()
        if row is None:
            return
        field = row[1]
        offset = fieldmap.parse_int(field.get("offset"))
        if offset is not None:
            self.master.select(self.hex_view)
            self.hex_view.select(offset, fieldmap.field_size(field))

    def add_field(self):
        if self.fmap is None:
            return
        offset = self.hex_view.selected
        length = self.hex_view.sel_length or 1
        guess_type = {1: "u8", 2: "u16le", 4: "u32le"}.get(length, "bytes")
        field = {"name": "", "offset": f"0x{offset:X}" if offset is not None else "", "type": guess_type,
                 "length": length, "confidence": "guess", "notes": ""}
        FieldDialog(self, field, self.fmap, on_ok=lambda f: (self.fmap["fields"].append(f), self.save()))

    def edit_field(self):
        i = self.selected_index()
        if i is None:
            return

        def done(updated):
            self.fmap["fields"][i] = updated
            self.save()

        FieldDialog(self, dict(self.fmap["fields"][i]), self.fmap, on_ok=done)

    def delete_field(self):
        i = self.selected_index()
        if i is None:
            return
        name = self.fmap["fields"][i]["name"]
        if messagebox.askyesno("Delete field", f"Remove '{name}' from the map?", parent=self):
            del self.fmap["fields"][i]
            self.save()

    # --- cross-file tools --------------------------------------------------

    def same_kind_assets(self):
        kind = asset_kind(self.obj)
        out, seen = [], set()
        for a in self.all_assets():
            if asset_kind(a) == kind and a.mixer == self.obj.mixer and a.path not in seen:
                seen.add(a.path)
                out.append(a)
        return out

    def compare_files(self):
        """Values of every mapped field (and the selected bytes) across all loaded files of this kind."""
        if self.fmap is None:
            return
        CompareDialog(self, self.same_kind_assets(), self.fmap, self.hex_view.selected,
                      self.hex_view.sel_length)

    def find_checksum(self):
        if self.fmap is None or self.hex_view.selected is None:
            messagebox.showinfo("Find checksum", "Select the bytes you think hold the checksum in the Hex tab "
                                                 "first (1, 2 or 4 bytes).", parent=self)
            return
        offset, length = self.hex_view.selected, self.hex_view.sel_length
        if length not in (1, 2, 4):
            length = None
        assets = self.same_kind_assets()
        candidates = None
        for a in assets:
            try:
                found = fieldmap.search_checksums(read_data(a), offset, length)
            except OSError:
                continue
            keys = {self._key(cs): cs for cs in found}
            candidates = keys if candidates is None else {k: v for k, v in candidates.items() if k in keys}
            if not candidates:
                break
        candidates = list((candidates or {}).values())

        if not candidates:
            messagebox.showinfo("Find checksum", f"No known algorithm reproduces the bytes at 0x{offset:X} "
                                                 f"in all {len(assets)} loaded file(s).", parent=self)
            return
        lines = [f"{cs['algorithm']}{' (inverted)' if cs['complement'] else ''}, {cs['length']} byte(s) "
                 f"{cs['endian']}-endian, over {self._range_text(cs)}" for cs in candidates[:12]]
        more = f"\n...and {len(candidates) - 12} more" if len(candidates) > 12 else ""
        warning = ("\n\nOnly one file was checked: matches may be coincidence. Load more files of this kind."
                   if len(assets) < 2 else "")
        if messagebox.askyesno("Find checksum",
                               f"Matches in all {len(assets)} loaded file(s):\n\n" + "\n".join(lines) + more +
                               warning + "\n\nSave the first match to the map as the checksum?", parent=self):
            cs = dict(candidates[0])
            cs["offset"] = f"0x{cs['offset']:X}"
            cs["range"] = [r if r == "end" else f"0x{r:X}" for r in cs["range"]]
            cs["notes"] = f"Found by search across {len(assets)} file(s); verify on the mixer."
            self.fmap["checksum"] = cs
            self.save()

    @staticmethod
    def _key(cs):
        return cs["algorithm"], cs["length"], cs["endian"], tuple(cs["range"]), cs["complement"]

    @staticmethod
    def _range_text(cs):
        start, end = cs["range"]
        return f"0x{start:X}-{'end' if end == 'end' else f'0x{end:X}'}"


class FieldDialog(tk.Toplevel):
    def __init__(self, master, field, fmap, on_ok):
        super().__init__(master)
        self.title("Field")
        self.transient(master)
        self.on_ok = on_ok
        self.vars = {}
        rows = (("name", "Name", "entry", None), ("offset", "Offset (e.g. 0x1F0)", "entry", None),
                ("type", "Type", "combo", list(fieldmap.TYPES)),
                ("length", "Length (str/bytes)", "entry", None),
                ("confidence", "Confidence", "combo", list(fieldmap.CONFIDENCE)),
                ("enum", "Values (e.g. 1=Channel, 2=FX)", "entry", None),
                ("notes", "Notes", "entry", None))
        enum = field.get("enum") or {}
        field = dict(field, enum=", ".join(f"{k}={v}" for k, v in enum.items()))
        for r, (key, label, kind, choices) in enumerate(rows):
            ttk.Label(self, text=label).grid(row=r, column=0, sticky="w", padx=8, pady=2)
            var = tk.StringVar(value="" if field.get(key) is None else str(field.get(key)))
            self.vars[key] = var
            if kind == "combo":
                widget = ttk.Combobox(self, textvariable=var, values=choices, state="readonly", width=40)
            else:
                widget = ttk.Entry(self, textvariable=var, width=42)
            widget.grid(row=r, column=1, sticky="ew", padx=8, pady=2)
        buttons = ttk.Frame(self)
        buttons.grid(row=len(rows), column=0, columnspan=2, sticky="e", padx=8, pady=8)
        ttk.Button(buttons, text="Cancel", command=self.destroy).pack(side="right", padx=(4, 0))
        ttk.Button(buttons, text="Save to map", command=self.ok).pack(side="right")
        self.grab_set()

    def ok(self):
        v = {k: var.get().strip() for k, var in self.vars.items()}
        if not v["name"]:
            messagebox.showerror("Field", "Give the field a name.", parent=self)
            return
        try:
            offset = fieldmap.parse_int(v["offset"])
            length = int(v["length"]) if v["length"] else 1
        except ValueError:
            messagebox.showerror("Field", "Offset and length must be numbers (hex like 0x1F0 is fine).",
                                 parent=self)
            return
        enum = {}
        for part in filter(None, (p.strip() for p in v["enum"].split(","))):
            if "=" not in part:
                messagebox.showerror("Field", f"Value '{part}' should look like 1=Channel.", parent=self)
                return
            k, name = part.split("=", 1)
            enum[k.strip()] = name.strip()
        field = {"name": v["name"], "offset": None if offset is None else f"0x{offset:X}", "type": v["type"],
                 "confidence": v["confidence"] or "guess", "notes": v["notes"]}
        if v["type"] in ("str", "bytes"):
            field["length"] = length
        if enum:
            field["enum"] = enum
        self.destroy()
        self.on_ok(field)


class CompareDialog(tk.Toplevel):
    """One row per loaded file: mapped field values plus the currently selected bytes."""

    def __init__(self, master, assets, fmap, sel_offset, sel_length):
        super().__init__(master)
        self.title(f"Compare {len(assets)} file(s)")
        self.transient(master)
        # Repeated (per-strip) fields would make hundreds of columns; compare the singles
        fields = [f for f in fmap.get("fields", [])
                  if fieldmap.parse_int(f.get("offset")) is not None and not f.get("repeat")]
        columns = [f["name"] for f in fields]
        if sel_offset is not None:
            columns.append(f"bytes @0x{sel_offset:X}")
        columns.append("checksum")
        table = ttk.Treeview(self, columns=columns, show="tree headings", height=20)
        table.heading("#0", text="File")
        table.column("#0", width=200)
        for c in columns:
            table.heading(c, text=c)
            table.column(c, width=120)
        for a in assets:
            try:
                data = read_data(a)
            except OSError:
                continue
            values = [fieldmap.decode(f, data) for f in fields]
            if sel_offset is not None:
                values.append(data[sel_offset:sel_offset + (sel_length or 1)].hex(" ").upper())
            values.append(fieldmap.verify_checksum(fmap, data)[0])
            label = f"{os.path.basename(os.path.dirname(data_path(a)))}/{os.path.basename(data_path(a))}"
            table.insert("", "end", text=label, values=values)
        xscroll = ttk.Scrollbar(self, orient="horizontal", command=table.xview)
        table.configure(xscrollcommand=xscroll.set)
        table.pack(fill="both", expand=True, padx=8, pady=(8, 0))
        xscroll.pack(fill="x", padx=8)
        ttk.Label(self, text="Tip: select bytes in the Hex tab before opening this to compare them across "
                             "files.").pack(anchor="w", padx=8, pady=8)
