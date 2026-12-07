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
import scene_reorder

dir_storage = Directories()


def resource_path(relative_path):
    """Get absolute path to resource, works for dev and for PyInstaller"""
    try:
        # PyInstaller creates a temp folder and stores path in _MEIPASS
        base_path = sys._MEIPASS
    except Exception:
        base_path = os.path.abspath(".")
    return os.path.join(base_path, relative_path)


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

        # Create a Treeview widget
        self.tree = ttk.Treeview(columns=("filename", "path"))

        self.tree.column("#0", width=200, minwidth=50)
        self.tree.column("filename", width=100, minwidth=50)
        self.tree.column("path", width=300, minwidth=100)

        self.tree.heading("#0", text="Name")
        self.tree.heading("filename", text="Filename")
        self.tree.heading("path", text="Path")

        # Add scrollbar to treeview then pack them
        self.tree_scrollbar = ttk.Scrollbar(self, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=self.tree_scrollbar.set)
        self.tree_scrollbar.pack(side="right", fill="y")
        self.tree.pack(fill="both", expand=True)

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

        # Maps tree item ids to the Show / Scene / ... objects they represent
        self.item_objects = {}

        # Populate the tree view
        self.populate_tree()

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
        SceneReorderDialog(self, show, on_done=self.populate_tree)

    def show_in_explorer(self):
        selected_items = self.tree.selection()
        if not selected_items:
            return
        for item in selected_items:
            item_path = self.tree.set(item)["path"]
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
                    self.tree.insert(show_id, "end", text=library.name,
                                     values=(library.filename, library.path, library),
                                     tags=("library",))
            # Insert scenes / libraries that are not part of a show
            # (SCENES and LIBRARY folders, and loose files)
            for scene in directory.scenes:
                scene_id = self.tree.insert(dir_id, "end", text=scene.name,
                                            values=(scene.filename, scene.path, scene), tags=("scene",))
                self.item_objects[scene_id] = scene
            for library in directory.libraries:
                library_id = self.tree.insert(dir_id, "end", text=library.name,
                                              values=(library.filename, library.path, library), tags=("library",))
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

        self.compact_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(self, text="Renumber sequentially (remove gaps between scene numbers)",
                        variable=self.compact_var, command=self.refresh).grid(
            row=2, column=0, columnspan=3, sticky="w", padx=8, pady=4)

        actions = ttk.Frame(self)
        actions.grid(row=3, column=0, columnspan=3, sticky="e", padx=8, pady=8)
        ttk.Button(actions, text="Cancel", command=self.destroy).pack(side="right", padx=(4, 0))
        ttk.Button(actions, text="Apply", command=self.apply).pack(side="right")

        self.columnconfigure(0, weight=1)
        self.rowconfigure(1, weight=1)
        self.refresh()
        self.grab_set()

    def target_numbers(self):
        numbers = sorted(n for n in self.original_numbers if n is not None)
        if self.compact_var.get() and numbers:
            numbers = list(range(numbers[0], numbers[0] + len(numbers)))
        return numbers

    def refresh(self, select=None):
        if select is None:
            current = self.listbox.curselection()
            select = current[0] if current else None
        self.listbox.delete(0, "end")
        for number, scene in zip(self.target_numbers(), self.scenes):
            old = scene_reorder.scene_number(scene.filename)
            moved = "" if old == number else f"  (was {old})"
            self.listbox.insert("end", f"{number:>3}  {scene.name:<16}{moved}")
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
            plan = scene_reorder.plan_reorder(self.scenes, compact=self.compact_var.get())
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
