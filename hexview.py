# Debugger-style hex and strings views for inspecting showfile .DAT files.
import struct
import tkinter as tk
from tkinter import ttk

BYTES_PER_LINE = 16
OFFSET_COLS = 10            # "0000ABCD  "
HEX_COLS = BYTES_PER_LINE * 3 + 1   # "XX " per byte + extra gap after 8 bytes
ASCII_COL = OFFSET_COLS + HEX_COLS  # hex part is padded to HEX_COLS - 1, then one space
MAX_BYTES = 4 * 1024 * 1024  # don't try to render anything huge

FIELD_COLOURS = ("#fff3a0", "#c8f0c8", "#cde4ff", "#ffd6e0", "#e6d4ff", "#ffe0b8", "#d0f4f4", "#f0d0d0")


def hex_col(i):
    """Text column of the first hex digit of byte i within a line."""
    return OFFSET_COLS + i * 3 + (1 if i >= 8 else 0)


def printable(b):
    return chr(b) if 0x20 <= b < 0x7f else "."


def find_strings(data, min_len=3):
    """Return [(offset, text)] for runs of printable ASCII of at least min_len."""
    found, start = [], None
    for i, b in enumerate(data):
        if 0x20 <= b < 0x7f:
            if start is None:
                start = i
        else:
            if start is not None and i - start >= min_len:
                found.append((start, data[start:i].decode("ascii")))
            start = None
    if start is not None and len(data) - start >= min_len:
        found.append((start, data[start:].decode("ascii")))
    return found


def describe_value(data, offset):
    """Integer interpretations of the bytes at offset, for the inspector line."""
    parts = [f"offset 0x{offset:X} ({offset})"]
    b = data[offset]
    parts.append(f"u8 {b}  i8 {struct.unpack('b', bytes([b]))[0]}  0b{b:08b}")
    for size, fmt, label in ((2, "H", "u16"), (4, "I", "u32")):
        chunk = data[offset:offset + size]
        if len(chunk) == size:
            le = struct.unpack("<" + fmt, chunk)[0]
            be = struct.unpack(">" + fmt, chunk)[0]
            parts.append(f"{label} LE {le}  BE {be}")
    return "    ".join(parts)


class HexView(ttk.Frame):
    """Read-only hex dump with byte selection, field highlighting and an inspector."""

    def __init__(self, master):
        super().__init__(master)
        self.data = b""
        self.truncated = False

        self.header = ttk.Label(self, text="Select a file to view its bytes.", anchor="w")
        self.header.pack(fill="x")

        body = ttk.Frame(self)
        body.pack(fill="both", expand=True)
        self.text = tk.Text(body, font="TkFixedFont", wrap="none", width=ASCII_COL + BYTES_PER_LINE + 1,
                            cursor="arrow", undo=False)
        yscroll = ttk.Scrollbar(body, orient="vertical", command=self.text.yview)
        xscroll = ttk.Scrollbar(body, orient="horizontal", command=self.text.xview)
        self.text.configure(yscrollcommand=yscroll.set, xscrollcommand=xscroll.set)
        yscroll.pack(side="right", fill="y")
        xscroll.pack(side="bottom", fill="x")
        self.text.pack(fill="both", expand=True)

        self.text.tag_configure("offset", foreground="#7a7a7a")
        self.text.tag_configure("zero", foreground="#b8b8b8")
        self.text.tag_configure("cursor", background="#3874d8", foreground="white")
        self.text.tag_raise("cursor")
        self.text.bind("<Button-1>", self.on_click)
        self.text.bind("<Shift-Button-1>", lambda e: self.on_click(e, extend=True))
        self.text.bind("<Shift-Left>", lambda e: self.extend(-1))
        self.text.bind("<Shift-Right>", lambda e: self.extend(1))
        self.text.bind("<Key>", lambda e: "break" if e.keysym not in ("Up", "Down", "Prior", "Next",
                                                                       "Home", "End") else None)
        self.text.bind("<Left>", lambda e: self.step(-1))
        self.text.bind("<Right>", lambda e: self.step(1))

        inspector = ttk.Frame(self)
        inspector.pack(fill="x", pady=(4, 0))
        self.legend = ttk.Frame(inspector)
        self.legend.pack(fill="x")
        self.inspector = ttk.Label(inspector, text="", font="TkFixedFont", anchor="w", justify="left")
        self.inspector.pack(fill="x")
        self.selected = None      # first byte of the selection
        self.sel_length = 0
        self.anchor = None
        self.on_selection_change = None  # callback(offset, length)

    def load(self, path, fields=None, title=None):
        fields = fields or {}
        try:
            with open(path, "rb") as f:
                self.data = f.read(MAX_BYTES + 1)
        except OSError as e:
            self.clear(f"Cannot read file: {e}")
            return
        self.truncated = len(self.data) > MAX_BYTES
        self.data = self.data[:MAX_BYTES]
        self.selected = None

        header = f"{title or path}    {len(self.data):,} bytes"
        if self.truncated:
            header += f" (showing first {MAX_BYTES:,})"
        self.header.configure(text=header)

        t = self.text
        t.configure(state="normal")
        t.delete("1.0", "end")
        lines = []
        data = self.data
        for line_start in range(0, len(data), BYTES_PER_LINE):
            chunk = data[line_start:line_start + BYTES_PER_LINE]
            hex_part = " ".join(f"{b:02X}" for b in chunk[:8])
            if len(chunk) > 8:
                hex_part += "  " + " ".join(f"{b:02X}" for b in chunk[8:])
            lines.append(f"{line_start:08X}  {hex_part:<{HEX_COLS - 1}} {''.join(printable(b) for b in chunk)}")
        t.insert("1.0", "\n".join(lines))

        # Dim offsets and zero bytes so the interesting data stands out
        for n in range(1, len(lines) + 1):
            t.tag_add("offset", f"{n}.0", f"{n}.8")
        for i, b in enumerate(data):
            if b == 0:
                self.tag_byte("zero", i)

        for widget in self.legend.winfo_children():
            widget.destroy()
        for k, (label, ranges) in enumerate(fields.items()):
            if isinstance(ranges, tuple):
                ranges = [ranges]
            colour = FIELD_COLOURS[k % len(FIELD_COLOURS)]
            tag = f"field{k}"
            t.tag_configure(tag, background=colour)
            t.tag_lower(tag, "cursor")
            for offset, length in ranges:
                for i in range(offset, min(offset + length, len(data))):
                    self.tag_byte(tag, i)
            offset, length = ranges[0]
            where = f"0x{offset:X}, {length} bytes" + (f", x{len(ranges)}" if len(ranges) > 1 else "")
            tk.Label(self.legend, text=f" {label}: {where} ", background=colour).grid(
                row=k // 3, column=k % 3, sticky="w", padx=(0, 4), pady=1)
        t.configure(state="disabled")
        self.inspector.configure(text="Click a byte to inspect it. Shift+click or Shift+arrows select a range.")

    def clear(self, message="Select a file to view its bytes."):
        self.data = b""
        self.selected = None
        self.header.configure(text=message)
        self.text.configure(state="normal")
        self.text.delete("1.0", "end")
        self.text.configure(state="disabled")
        self.inspector.configure(text="")
        for widget in self.legend.winfo_children():
            widget.destroy()

    def byte_ranges(self, i):
        """Text index ranges (hex digits, ascii char) for byte i."""
        line = i // BYTES_PER_LINE + 1
        col = i % BYTES_PER_LINE
        h = hex_col(col)
        return (f"{line}.{h}", f"{line}.{h + 2}"), (f"{line}.{ASCII_COL + col}", f"{line}.{ASCII_COL + col + 1}")

    def tag_byte(self, tag, i):
        for start, end in self.byte_ranges(i):
            self.text.tag_add(tag, start, end)

    def on_click(self, event, extend=False):
        index = self.text.index(f"@{event.x},{event.y}")
        line, col = (int(x) for x in index.split("."))
        byte = None
        if ASCII_COL <= col < ASCII_COL + BYTES_PER_LINE:
            byte = col - ASCII_COL
        else:
            for i in range(BYTES_PER_LINE):
                if hex_col(i) <= col <= hex_col(i) + 2:
                    byte = i
                    break
        if byte is not None:
            offset = (line - 1) * BYTES_PER_LINE + byte
            if offset < len(self.data):
                if extend and self.anchor is not None:
                    self.extend_to(offset)
                else:
                    self.select(offset)
        self.text.focus_set()
        return "break"

    def step(self, delta):
        if self.selected is not None:
            self.select(max(0, min(len(self.data) - 1, self.selected + delta)))
        return "break"

    def extend(self, delta):
        if self.selected is None:
            return "break"
        self.extend_to(max(0, min(len(self.data) - 1, self.moving + delta)))
        return "break"

    def extend_to(self, offset):
        """Select from the anchor byte to offset (either direction)."""
        self.select(min(self.anchor, offset), abs(offset - self.anchor) + 1, keep_anchor=True)
        self.moving = offset

    def select(self, offset, length=1, keep_anchor=False):
        if not self.data:
            return
        length = max(1, min(length, len(self.data) - offset))
        self.text.tag_remove("cursor", "1.0", "end")
        for i in range(offset, offset + length):
            self.tag_byte("cursor", i)
        self.selected = offset
        self.sel_length = length
        if not keep_anchor:
            self.anchor = offset
            self.moving = offset + length - 1
        self.text.see(self.byte_ranges(offset)[0][0])
        text = describe_value(self.data, offset)
        if length > 1:
            raw = self.data[offset:offset + length]
            text = (f"selection 0x{offset:X}-0x{offset + length - 1:X} ({length} bytes)    "
                    f"text {raw.split(bytes(1), 1)[0].decode('latin-1')!r}\n" + text)
        self.inspector.configure(text=text)
        if self.on_selection_change:
            self.on_selection_change(offset, length)


class StringsView(ttk.Frame):
    """List of printable strings in the file; clicking one jumps to it in the hex view."""

    def __init__(self, master, on_jump):
        super().__init__(master)
        self.on_jump = on_jump

        controls = ttk.Frame(self)
        controls.pack(fill="x")
        ttk.Label(controls, text="Minimum length").pack(side="left")
        self.min_len = tk.IntVar(value=3)
        ttk.Spinbox(controls, from_=1, to=32, width=4, textvariable=self.min_len,
                    command=self.refresh).pack(side="left", padx=4)
        self.count = ttk.Label(controls, text="")
        self.count.pack(side="left", padx=8)

        body = ttk.Frame(self)
        body.pack(fill="both", expand=True, pady=(4, 0))
        self.table = ttk.Treeview(body, columns=("offset", "length", "text"), show="headings",
                                  selectmode="browse")
        for col, label, width, stretch in (("offset", "Offset", 90, False), ("length", "Len", 45, False),
                                           ("text", "String", 300, True)):
            self.table.heading(col, text=label)
            self.table.column(col, width=width, stretch=stretch)
        scroll = ttk.Scrollbar(body, orient="vertical", command=self.table.yview)
        self.table.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.table.pack(fill="both", expand=True)
        self.table.bind("<<TreeviewSelect>>", self.on_select)
        self.data = b""

    def load(self, data):
        self.data = data
        self.refresh()

    def refresh(self):
        self.table.delete(*self.table.get_children())
        try:
            min_len = max(1, int(self.min_len.get()))
        except (tk.TclError, ValueError):
            min_len = 3
        strings = find_strings(self.data, min_len)
        for offset, text in strings:
            self.table.insert("", "end", iid=str(offset), values=(f"0x{offset:X}", len(text), text))
        self.count.configure(text=f"{len(strings)} found" if self.data else "")

    def on_select(self, _event):
        selection = self.table.selection()
        if selection:
            offset = int(selection[0])
            length = int(self.table.set(selection[0], "length"))
            self.on_jump(offset, length)
