"""The Add Photos and Add Folder actions, the same in every workspace that has them."""

from PySide6.QtWidgets import QFileDialog, QMessageBox

from . import analysis


class PhotoAdder:
    """For a WorkspaceWindow with a reload() method."""

    def add_photo_actions(self):
        self.add_action("Add Photos", self.add_photos_dialog, "List photos here without copying them")
        self.add_action("Add Folder", self.add_folder_dialog, "List a folder of photos here without copying them")

    def add_photos_dialog(self):
        files, _ = QFileDialog.getOpenFileNames(self, "Add photos", "", "Photos (*.jpg *.jpeg *.png *.webp)")
        if files:
            self.add_photos(files)

    def add_folder_dialog(self):
        folder = QFileDialog.getExistingDirectory(self, "Add a folder of photos")
        if not folder:
            return
        ask = QMessageBox(QMessageBox.Icon.Question, "Add a folder",
                          "Look in the folders inside this folder too?", parent=self)
        ask.setInformativeText("The photos stay where they are. Nothing is copied or changed.")
        inner = ask.addButton("Include Inner Folders", QMessageBox.ButtonRole.YesRole)
        only = ask.addButton("Only This Folder", QMessageBox.ButtonRole.NoRole)
        ask.addButton(QMessageBox.StandardButton.Cancel)
        ask.exec()
        if ask.clickedButton() in (inner, only):
            self.add_photos([folder], recursive=ask.clickedButton() is inner)

    def add_photos(self, inputs, recursive=False):
        def index(task):
            return task.catalog.add_references(inputs, recursive, lambda done, _name: task.progress(done), task.check)

        def listed(report):
            if report:
                text = f"Added {report['added']} photos."
                if report["known"]:
                    text += f" {report['known']} were already listed."
                self.note(text)
            self.reload()

        self.run_task("Listing photos", index, listed)
        self.run_task("Looking at new photos", lambda task: analysis.refresh(task.catalog, task.progress, task.check),
                      lambda _r: self.reload())
