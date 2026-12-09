import os
import sys
import tkinter as tk
import shutil
from tkinter import messagebox
from tkinter import filedialog
from tkinter import ttk
from directories import Directories
from qureader import QuReader
from sqreader import SQReader
from PIL import ImageTk, Image
from show import Show
from scene import Scene
from library import Library
from directory import Directory
import datetime
import scene_reorder
from hexview import HexView, StringsView
from fieldsview import FieldsView, asset_kind
import fieldmap

dir_storage = Directories()


def resource_path(relative_path):
    """Get absolute path to resource, works for dev and for PyInstaller"""
    try:
        # PyInstaller creates a temp folder and stores path in _MEIPASS
        base_path = sys._MEIPASS
    except Exception:
        base_path = os.path.abspath(".")
    return os.path.join(base_path, relative_path)


def fill_slot_list(listbox, slots, limit=None, highlight=None, trailing=3):
    """Fill a Listbox with every scene slot from 0 (the mixer's first scene) to the last scene.

    slots: list of (scene_number, label) for occupied slots.
    limit: mixer's highest scene number; scenes beyond it are shown in red.
    highlight: scene number to highlight and scroll to.
    trailing: number of free slots to show after the last scene.

    Returns, for each row, the scene number if the slot is occupied, else None.
    """
    listbox.delete(0, "end")
    rows = []
    if not slots:
        return rows
    by_number = dict(slots)
    last = max(by_number)
    end = last + trailing
    if limit is not None:
        end = max(last, min(end, limit))
    for slot in range(0, end + 1):
        label = by_number.get(slot)
        if label is None:
            rows.append(None)
            listbox.insert("end", f"{slot:>3}  ·")
            listbox.itemconfigure("end", foreground="#9a9a9a")
        else:
            rows.append(slot)
            listbox.insert("end", f"{slot:>3}  {label}")
            if limit is not None and slot > limit:
                listbox.itemconfigure("end", foreground="#b00020")
            if slot == highlight:
                listbox.itemconfigure("end", background="#cfe3ff")
                listbox.see("end")
    return rows


class MainApplication(tk.Tk):
    def __init__(self):
        super().__init__()

        self.title("A&H Showfile Explorer")

        # Create a top menu bar
        self.menu_bar = tk.Menu(self)
        self.config(menu=self.menu_bar)
        self.option_add("*tearOff", False)

        # Create a "File" menu
        self.file_menu = tk.Menu(self.menu_bar)
        self.menu_bar.add_cascade(label="File", menu=self.file_menu)
        self.file_menu.add_command(label="Open: Qu files", command=self.qu_scan_directory)
        self.file_menu.add_command(label="Open: SQ files", command=self.sq_scan_directory)
        self.file_menu.add_command(label="Close All files", command=self.close_all_files)
        self.file_menu.add_separator()
        self.file_menu.add_command(label="Exit", command=self.exit_app)

        # Create an "About" menu
        self.about_menu = tk.Menu(self.menu_bar)
        self.menu_bar.add_cascade(label="About", menu=self.about_menu)
        self.about_menu.add_command(label="Help", command=self.show_help)
        self.about_menu.add_command(label="About", command=self.show_about)

        # Tree on the left, properties on the right
        self.panes = ttk.PanedWindow(self, orient="horizontal")
        self.panes.pack(fill="both", expand=True)
        tree_frame = ttk.Frame(self.panes)
        self.panes.add(tree_frame, weight=3)

        # Create a Treeview widget
        self.tree = ttk.Treeview(tree_frame, columns=("filename", "path"))

        self.tree.column("#0", width=200, minwidth=50)
        self.tree.column("filename", width=100, minwidth=50)
        self.tree.column("path", width=300, minwidth=100)

        self.tree.heading("#0", text="Name")
        self.tree.heading("filename", text="Filename")
        self.tree.heading("path", text="Path")

        # Add scrollbar to treeview then pack them
        self.tree_scrollbar = ttk.Scrollbar(tree_frame, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=self.tree_scrollbar.set)
        self.tree_scrollbar.pack(side="right", fill="y")
        self.tree.pack(fill="both", expand=True)
        self.tree.bind("<<TreeviewSelect>>", lambda e: self.show_properties())

        self.build_properties_pane()

        # Create item context menu
        self.context_menu = tk.Menu(self, tearoff=False)
        self.context_menu.add_command(label="Show in Explorer", command=self.show_in_explorer)
        self.context_menu.add_command(label="Copy to..", command=self.copy)
        self.context_menu.add_command(label="Move to..", command=self.cut)
        self.context_menu.add_separator()
        self.context_menu.add_command(label="Reorder scenes..", command=self.reorder_scenes)
        self.tree.bind("<Button-3>", self.show_context_menu)

        # Add icons to different types of items
        self.folder_icon = ImageTk.PhotoImage(self.image_pad(resource_path("icons/folder.png")))
        self.show_icon = ImageTk.PhotoImage(self.image_pad(resource_path("icons/show.png")))
        self.scene_icon = ImageTk.PhotoImage(self.image_pad(resource_path("icons/scene.png")))
        self.library_icon = ImageTk.PhotoImage(self.image_pad(resource_path("icons/library.png")))

        self.tree.tag_configure("directory", image=self.folder_icon)
        self.tree.tag_configure("show", image=self.show_icon)
        self.tree.tag_configure("scene", image=self.scene_icon)
        self.tree.tag_configure("library", image=self.library_icon)
        self.tree.tag_configure("group", image=self.folder_icon)

        # Maps tree item ids to the Show / Scene / ... objects they represent
        self.item_objects = {}

        # Populate the tree view
        self.populate_tree()

    def build_properties_pane(self):
        self.notebook = ttk.Notebook(self.panes)
        self.panes.add(self.notebook, weight=2)
        pane = ttk.Frame(self.notebook, padding=8)
        self.notebook.add(pane, text="Properties")
        self.hex_view = HexView(self.notebook)
        self.notebook.add(self.hex_view, text="Hex")
        self.strings_view = StringsView(self.notebook, on_jump=self.jump_to_bytes)
        self.notebook.add(self.strings_view, text="Strings")
        self.fields_view = FieldsView(self.notebook, self.hex_view,
                                      all_assets=lambda: list(self.item_objects.values()),
                                      on_map_changed=self.show_properties)
        self.notebook.add(self.fields_view, text="Fields")

        self.prop_title = ttk.Label(pane, text="Properties", font=("TkDefaultFont", 11, "bold"))
        self.prop_title.pack(anchor="w")

        self.prop_table = ttk.Treeview(pane, columns=("value",), show="tree", height=6, selectmode="none")
        self.prop_table.column("#0", width=110, stretch=False)
        self.prop_table.column("value", width=220)
        self.prop_table.pack(fill="x", pady=(4, 8))

        # Scene slots of the selected show (or of the show the selected scene is in)
        self.slots_frame = ttk.Frame(pane)
        ttk.Label(self.slots_frame, text="Scenes in show order (grey = empty slot, skipped on recall)").pack(
            anchor="w")
        slot_inner = ttk.Frame(self.slots_frame)
        slot_inner.pack(fill="both", expand=True)
        self.slot_list = tk.Listbox(slot_inner, font="TkFixedFont", activestyle="none",
                                    exportselection=False, width=28)
        slot_scroll = ttk.Scrollbar(slot_inner, orient="vertical", command=self.slot_list.yview)
        self.slot_list.configure(yscrollcommand=slot_scroll.set)
        slot_scroll.pack(side="right", fill="y")
        self.slot_list.pack(fill="both", expand=True)
        self.slot_list.bind("<<ListboxSelect>>", self.on_slot_select)
        self.slot_rows = []
        self.slot_show = None
        self.hex_path = None
        self.show_properties()

    def show_properties(self):
        selection = self.tree.selection()
        item = selection[0] if selection else None
        obj = self.item_objects.get(item) if item else None
        self.prop_table.delete(*self.prop_table.get_children())
        rows = []
        show = self.show_for_item(item) if item else None
        highlight = None

        if obj is None and item is None:
            title = "Properties"
        elif isinstance(obj, Show):
            numbers = [scene_reorder.scene_number(s.filename) for s in obj.scenes]
            numbered = [n for n in numbers if n is not None]
            title = f"Show: {obj.name}"
            rows = [("Folder", obj.filename), ("Path", obj.path), ("Scenes", len(obj.scenes)),
                    ("Libraries", len(obj.libraries))]
            if numbered:
                span = max(numbered) - min(numbered) + 1
                rows += [("Scene range", f"{min(numbered)} - {max(numbered)}"),
                         ("Empty slots", span - len(numbered))]
        elif isinstance(obj, Scene):
            title = f"Scene: {obj.name}"
            rows = [("Scene number", scene_reorder.scene_number(obj.filename)), ("Filename", obj.filename)]
            if show is not None:
                rows.append(("Show", show.name))
                highlight = scene_reorder.scene_number(obj.filename)
            else:
                rows.append(("Show", "(standalone)"))
            rows += self.file_rows(obj.path)
        elif isinstance(obj, Library):
            title = f"Library: {obj.name}"
            rows = [("Filename", obj.filename)] + self.file_rows(obj.path)
            if self.tree.parent(item) and isinstance(self.item_objects.get(self.tree.parent(item)), Show):
                rows.insert(1, ("Show", self.item_objects[self.tree.parent(item)].name))
        elif isinstance(obj, Directory):
            title = f"Folder: {obj.name}"
            rows = [("Path", obj.path), ("Shows", len(obj.shows)),
                    ("Standalone scenes", len(obj.scenes)), ("Standalone libraries", len(obj.libraries))]
        else:
            title = self.tree.item(item, "text")
            rows = [("Items", len(self.tree.get_children(item)))]

        self.prop_title.configure(text=title)
        for key, value in rows:
            self.prop_table.insert("", "end", text=key, values=(str(value),))
        self.prop_table.configure(height=max(1, len(rows)))

        self.load_hex(obj)

        self.slot_show = show
        if show is not None and show.scenes:
            slots = [(scene_reorder.scene_number(s.filename), s.name) for s in show.scenes
                     if scene_reorder.scene_number(s.filename) is not None]
            self.slot_rows = fill_slot_list(self.slot_list, slots, show.max_scene_number, highlight)
            self.slots_frame.pack(fill="both", expand=True)
        else:
            self.slot_rows = []
            self.slots_frame.pack_forget()

    def load_hex(self, obj):
        """Show the selected item's data file in the Hex and Strings tabs."""
        path = None
        if isinstance(obj, Show):
            path = os.path.join(obj.path, "SHOW.DAT")
        elif isinstance(obj, (Scene, Library)):
            path = obj.path
        if path and os.path.isfile(path):
            # Remember the hex selection so editing the map doesn't lose your place
            keep = (self.hex_view.selected, self.hex_view.sel_length) if path == self.hex_path else None
            fmap = fieldmap.load_map(obj.mixer, asset_kind(obj)) if obj.mixer else {}
            with open(path, "rb") as f:
                head = f.read(0x200)  # enough for "when" conditions in the header
            self.hex_view.load(path, fieldmap.highlight_fields(fmap, head), title=os.path.basename(path))
            self.strings_view.load(self.hex_view.data)
            self.fields_view.load(obj)
            self.hex_path = path
            if keep and keep[0] is not None:
                self.hex_view.select(*keep)
        else:
            self.hex_view.clear()
            self.strings_view.load(b"")
            self.fields_view.load(None)
            self.hex_path = None

    def jump_to_bytes(self, offset, length):
        self.notebook.select(self.hex_view)
        self.hex_view.select(offset, length)

    @staticmethod
    def file_rows(path):
        try:
            stat = os.stat(path)
        except OSError:
            return [("Path", path)]
        modified = datetime.datetime.fromtimestamp(stat.st_mtime).strftime("%Y-%m-%d %H:%M")
        return [("Path", path), ("Size", f"{stat.st_size:,} bytes"), ("Modified", modified)]

    def on_slot_select(self, _event):
        """Clicking a scene in the slot list selects it in the tree."""
        current = self.slot_list.curselection()
        if not current or self.slot_show is None:
            return
        number = self.slot_rows[current[0]]
        if number is None:
            return
        for item, obj in self.item_objects.items():
            if isinstance(obj, Scene) and obj in self.slot_show.scenes \
                    and scene_reorder.scene_number(obj.filename) == number:
                self.tree.see(item)
                self.tree.selection_set(item)
                return

    def select_object(self, obj):
        for item, candidate in self.item_objects.items():
            if candidate is obj:
                self.tree.see(item)
                self.tree.selection_set(item)
                return

    def show_context_menu(self, event):
        item = self.tree.identify_row(event.y)
        if not item:
            return
        elif item not in self.tree.selection():
            self.tree.selection_set(item)
        state = "normal" if self.show_for_item(item) is not None else "disabled"
        self.context_menu.entryconfigure("Reorder scenes..", state=state)
        self.context_menu.post(event.x_root, event.y_root)

    def show_for_item(self, item):
        """Return the Show an item belongs to (the show itself or one of its scenes)."""
        obj = self.item_objects.get(item)
        if isinstance(obj, Show):
            return obj
        if isinstance(obj, Scene):
            parent = self.item_objects.get(self.tree.parent(item))
            if isinstance(parent, Show):
                return parent
        return None

    def reorder_scenes(self):
        selection = self.tree.selection()
        if not selection:
            return
        show = self.show_for_item(selection[0])
        if show is None:
            return
        if len(show.scenes) < 2:
            messagebox.showinfo("Reorder scenes", "This show has fewer than two scenes.")
            return
        SceneReorderDialog(self, show, on_done=lambda: (self.populate_tree(), self.select_object(show)))

    def show_in_explorer(self):
        selected_items = self.tree.selection()
        if not selected_items:
            return
        for item in selected_items:
            item_path = self.tree.set(item)["path"]
            if not item_path:
                continue  # grouping node, not a file or folder
            if os.path.isfile(item_path):
                item_path = os.path.dirname(item_path)
            # Open the file explorer at the location of the selected item or its containing directory
            os.startfile(item_path)

    def copy(self):
        selected_items = self.tree.selection()
        if not selected_items:
            return
        destination_folder = filedialog.askdirectory(title="Select destination folder for copying")
        if not destination_folder:
            return  # User canceled operation
        for item in selected_items:
            # Get the path associated with the selected item
            item_path = self.tree.set(item)["path"]
            if not item_path:
                continue  # grouping node, not a file or folder
            # Determine destination path
            destination_path = os.path.join(destination_folder, os.path.basename(item_path))
            # Check if item is a directory
            if os.path.isdir(item_path):
                try:
                    # Copy directory tree
                    shutil.copytree(item_path, destination_path)
                except Exception as e:
                    messagebox.showerror("Error", str(e))
            else:
                try:
                    # Copy individual file
                    shutil.copy(item_path, destination_path)
                except Exception as e:
                    messagebox.showerror("Error", str(e))

    def cut(self):
        selected_items = self.tree.selection()
        if not selected_items:
            messagebox.showerror("Error", "No items selected for moving")
            return
        destination_folder = filedialog.askdirectory(title="Select destination folder for moving")
        if not destination_folder:
            return  # User canceled operation
        for item in selected_items:
            # Get the path associated with the selected item
            item_path = self.tree.set(item)["path"]
            if not item_path:
                continue  # grouping node, not a file or folder
            # Determine destination path
            destination_path = os.path.join(destination_folder, os.path.basename(item_path))
            # Check if item is a directory
            if os.path.isdir(item_path):
                try:
                    # Move directory tree
                    shutil.move(item_path, destination_path)
                    # Remove the selected item from the tree view
                    self.tree.delete(item)
                except Exception as e:
                    messagebox.showerror("Error", str(e))
            else:
                try:
                    # Move individual file
                    shutil.move(item_path, destination_path)
                    # Remove the selected item from the tree view
                    self.tree.delete(item)
                except Exception as e:
                    messagebox.showerror("Error", str(e))

    @staticmethod
    def image_pad(in_image, pad_x=5):
        load_image = Image.open(in_image)
        out_image = Image.new("RGBA", (load_image.width + pad_x, load_image.height))
        out_image.paste(load_image)
        return out_image

    def qu_scan_directory(self):
        directory_path = filedialog.askdirectory(title="Select a folder containing AHQU data")
        if directory_path:
            temp_directory = QuReader.scan_folder(directory_path)
            temp_directory.set_name(os.path.basename(directory_path))
            dir_storage.add_directory(temp_directory)
            self.populate_tree()

    def sq_scan_directory(self):
        directory_path = filedialog.askdirectory(title="Select a folder containing AHQU data")
        if directory_path:
            temp_directory = SQReader.scan_folder(directory_path)
            temp_directory.set_name(os.path.basename(directory_path))
            dir_storage.add_directory(temp_directory)
            self.populate_tree()

    def close_all_files(self):
        dir_storage.clear_all()
        self.populate_tree()

    def populate_tree(self):
        # Clear existing items
        self.tree.delete(*self.tree.get_children())
        self.item_objects = {}
        if hasattr(self, "prop_table"):
            self.show_properties()
        # Populate the tree view with directory structure
        for directory in dir_storage.directories:
            # Insert directory as root item
            dir_id = self.tree.insert("", "end", values=(os.path.basename(directory.path), directory.path, directory),
                                      text=directory.name, tags=("directory",))
            self.item_objects[dir_id] = directory
            # Insert shows under the directory
            for show in directory.shows:
                show_id = self.tree.insert(dir_id, "end", text=show.name, values=(show.filename, show.path, show),
                                           tags=("show",))
                self.item_objects[show_id] = show
                # Insert scenes under the show
                for scene in show.scenes:
                    scene_id = self.tree.insert(show_id, "end", text=scene.name,
                                                values=(scene.filename, scene.path, scene), tags=("scene",))
                    self.item_objects[scene_id] = scene
                # Insert libraries under the show
                for library in show.libraries:
                    library_id = self.tree.insert(show_id, "end", text=library.name,
                                                  values=(library.filename, library.path, library),
                                                  tags=("library",))
                    self.item_objects[library_id] = library
            # Standalone scenes / libraries (saved outside any show: SCENES and
            # LIBRARY folders, and loose files) are grouped under their own nodes
            if directory.scenes:
                group_id = self.tree.insert(dir_id, "end", text=f"Scenes ({len(directory.scenes)})",
                                            values=("", ""), tags=("group",))
                for scene in directory.scenes:
                    scene_id = self.tree.insert(group_id, "end", text=scene.name,
                                                values=(scene.filename, scene.path, scene), tags=("scene",))
                    self.item_objects[scene_id] = scene
            if directory.libraries:
                group_id = self.tree.insert(dir_id, "end", text=f"Library ({len(directory.libraries)})",
                                            values=("", ""), tags=("group",))
                for library in directory.libraries:
                    library_id = self.tree.insert(group_id, "end", text=library.name,
                                                  values=(library.filename, library.path, library),
                                                  tags=("library",))
                    self.item_objects[library_id] = library

    def exit_app(self):
        self.destroy()

    @staticmethod
    def show_help():
        messagebox.showinfo("Help",
                            "Select a directory containing either:\n- AHQU/AHSQ folder\n- SHOWS\n- Scenes\n- Libraries")

    @staticmethod
    def show_about():
        messagebox.showinfo("About", "Made by:\nBotond Csatári-Szűcs\nU2VC5A")


class SceneReorderDialog(tk.Toplevel):
    """Lets the user drag / move scenes into a new order, then renames the files."""

    def __init__(self, master, show, on_done=None):
        super().__init__(master)
        self.title(f"Reorder scenes - {show.name}")
        self.transient(master)
        self.show = show
        self.on_done = on_done
        self.scenes = list(show.scenes)
        self.original_numbers = [scene_reorder.scene_number(s.filename) for s in self.scenes]
        self.drag_index = None

        ttk.Label(self, text="Drag scenes, or use the buttons, to set the new order.\n"
                             "The left number is the scene number each position will get.").grid(
            row=0, column=0, columnspan=2, sticky="w", padx=8, pady=(8, 4))

        self.listbox = tk.Listbox(self, width=50, height=20, selectmode="browse", font="TkFixedFont",
                                  activestyle="none", exportselection=False)
        self.listbox.grid(row=1, column=0, sticky="nsew", padx=(8, 0))
        scrollbar = ttk.Scrollbar(self, orient="vertical", command=self.listbox.yview)
        scrollbar.grid(row=1, column=1, sticky="ns")
        self.listbox.configure(yscrollcommand=scrollbar.set)
        self.listbox.bind("<Button-1>", self.drag_start)
        self.listbox.bind("<B1-Motion>", self.drag_motion)

        buttons = ttk.Frame(self)
        buttons.grid(row=1, column=2, sticky="n", padx=8)
        for label, delta in (("Top", "top"), ("Up", -1), ("Down", 1), ("Bottom", "bottom")):
            ttk.Button(buttons, text=label, command=lambda d=delta: self.move(d)).pack(fill="x", pady=2)

        # Preview of every scene slot as the mixer will see it, empty ones included
        ttk.Label(self, text="On the mixer (preview)\nGrey slots are empty and skipped on recall.").grid(
            row=0, column=3, columnspan=2, sticky="w", padx=8, pady=(8, 4))
        self.preview = tk.Listbox(self, width=30, height=20, font="TkFixedFont", activestyle="none",
                                  exportselection=False, takefocus=False)
        self.preview.grid(row=1, column=3, sticky="nsew", padx=(8, 0))
        preview_scroll = ttk.Scrollbar(self, orient="vertical", command=self.preview.yview)
        preview_scroll.grid(row=1, column=4, sticky="ns", padx=(0, 8))
        self.preview.configure(yscrollcommand=preview_scroll.set)
        # Read-only: selecting in the preview selects that scene in the order list
        self.preview.bind("<<ListboxSelect>>", self.on_preview_select)
        self.listbox.bind("<<ListboxSelect>>", lambda e: self.refresh_preview())
        self.preview_rows = []  # index in self.scenes for each preview row, or None if empty

        numbering = ttk.LabelFrame(self, text="Scene numbering")
        numbering.grid(row=2, column=0, columnspan=5, sticky="ew", padx=8, pady=4)
        self.mode_var = tk.StringVar(value=scene_reorder.KEEP)
        self.gap_var = tk.IntVar(value=1)
        ttk.Radiobutton(numbering, text="Keep current scene numbers (existing gaps stay where they are)",
                        value=scene_reorder.KEEP, variable=self.mode_var, command=self.refresh).grid(
            row=0, column=0, columnspan=3, sticky="w", padx=4)
        ttk.Radiobutton(numbering, text="Sequential (remove gaps)",
                        value=scene_reorder.SEQUENTIAL, variable=self.mode_var, command=self.refresh).grid(
            row=1, column=0, columnspan=3, sticky="w", padx=4)
        ttk.Radiobutton(numbering, text="Spaced: leave", value=scene_reorder.SPACED,
                        variable=self.mode_var, command=self.refresh).grid(row=2, column=0, sticky="w", padx=4)
        ttk.Spinbox(numbering, from_=1, to=50, width=4, textvariable=self.gap_var,
                    command=self.on_gap_change).grid(row=2, column=1, sticky="w")
        ttk.Label(numbering, text="empty scene slot(s) between scenes").grid(row=2, column=2, sticky="w", padx=4)
        self.gap_var.trace_add("write", lambda *_: self.on_gap_change())

        self.status = ttk.Label(self, foreground="#b00020")
        self.status.grid(row=3, column=0, columnspan=5, sticky="w", padx=8)

        actions = ttk.Frame(self)
        actions.grid(row=4, column=0, columnspan=5, sticky="e", padx=8, pady=8)
        ttk.Button(actions, text="Cancel", command=self.destroy).pack(side="right", padx=(4, 0))
        ttk.Button(actions, text="Apply", command=self.apply).pack(side="right")

        self.columnconfigure(0, weight=1)
        self.columnconfigure(3, weight=1)
        self.rowconfigure(1, weight=1)
        self.refresh()
        self.grab_set()

    def gap(self):
        try:
            return max(1, int(self.gap_var.get()))
        except (tk.TclError, ValueError):
            return 1

    def on_gap_change(self):
        # Touching the spinbox implies spaced numbering
        self.mode_var.set(scene_reorder.SPACED)
        self.refresh()

    def target_numbers(self):
        numbers = [n for n in self.original_numbers if n is not None]
        return scene_reorder.target_numbers(numbers, self.mode_var.get(), self.gap())

    def refresh(self, select=None):
        if select is None:
            current = self.listbox.curselection()
            select = current[0] if current else None
        self.listbox.delete(0, "end")
        for number, scene in zip(self.target_numbers(), self.scenes):
            old = scene_reorder.scene_number(scene.filename)
            moved = "" if old == number else f"  (was {old})"
            self.listbox.insert("end", f"{number:>3}  {scene.name:<16}{moved}")
        numbers = self.target_numbers()
        limit = self.show.max_scene_number
        if limit is not None and numbers and numbers[-1] > limit:
            self.status.configure(text=f"Last scene would be {numbers[-1]}; this mixer stops at {limit}.")
        else:
            self.status.configure(text="")
        self.refresh_preview()

    def refresh_preview(self):
        numbers = self.target_numbers()
        current = self.listbox.curselection()
        highlight = numbers[current[0]] if current and current[0] < len(numbers) else None
        slots = [(number, scene.name) for number, scene in zip(numbers, self.scenes)]
        self.preview_numbers = fill_slot_list(self.preview, slots, self.show.max_scene_number, highlight)
        self.preview_rows = [None if n is None else numbers.index(n) for n in self.preview_numbers]

    def on_preview_select(self, _event):
        current = self.preview.curselection()
        if not current:
            return
        self.preview.selection_clear(0, "end")
        index = self.preview_rows[current[0]]
        if index is not None:
            self.listbox.selection_clear(0, "end")
            self.listbox.selection_set(index)
            self.listbox.see(index)
            self.refresh_preview()
        if select is not None:
            self.listbox.selection_set(select)
            self.listbox.see(select)

    def move(self, delta):
        current = self.listbox.curselection()
        if not current:
            return
        i = current[0]
        if delta == "top":
            j = 0
        elif delta == "bottom":
            j = len(self.scenes) - 1
        else:
            j = max(0, min(len(self.scenes) - 1, i + delta))
        if i == j:
            return
        self.scenes.insert(j, self.scenes.pop(i))
        self.refresh(select=j)

    def drag_start(self, event):
        self.drag_index = self.listbox.nearest(event.y)

    def drag_motion(self, event):
        if self.drag_index is None:
            return
        j = self.listbox.nearest(event.y)
        if j != self.drag_index:
            self.scenes.insert(j, self.scenes.pop(self.drag_index))
            self.drag_index = j
            self.refresh(select=j)

    def apply(self):
        try:
            plan = scene_reorder.plan_reorder(self.scenes, mode=self.mode_var.get(), gap=self.gap(),
                                              max_number=self.show.max_scene_number)
        except ValueError as e:
            messagebox.showerror("Reorder scenes", str(e), parent=self)
            return
        if not plan:
            self.destroy()
            return
        if not messagebox.askokcancel(
                "Reorder scenes",
                f"{len(plan)} scene file(s) in\n{self.show.path}\nwill be renamed.\n\n"
                "A zip backup of the show folder is made first. Continue?", parent=self):
            return
        try:
            backup = scene_reorder.backup_show(self.show.path)
        except Exception as e:
            messagebox.showerror("Reorder scenes", f"Backup failed, nothing was changed:\n{e}", parent=self)
            return
        try:
            scene_reorder.apply_plan(plan)
        except Exception as e:
            messagebox.showerror("Reorder scenes", f"Renaming failed and was rolled back:\n{e}\n\n"
                                                   f"Backup: {backup}", parent=self)
            return
        self.show.scenes[:] = self.scenes
        scene_reorder.sort_scenes(self.show.scenes)
        messagebox.showinfo("Reorder scenes", f"Done.\n\nBackup saved to:\n{backup}", parent=self)
        self.destroy()
        if self.on_done:
            self.on_done()


if __name__ == "__main__":
    app = MainApplication()
    app.mainloop()
