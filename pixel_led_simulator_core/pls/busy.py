"""Run slow work on a background thread so the window never shows 'Not Responding'."""
import threading
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QProgressDialog

class Cancelled(Exception):
    pass

def busy(parent, title, work):
    """work(tick) runs in a thread; call tick(done, total) inside it. Returns None if cancelled."""
    state = {"now": 0, "total": 0, "stop": False}
    def tick(now, total):
        state["now"], state["total"] = now, total
        if state["stop"]:
            raise Cancelled
    def run():
        try:
            state["result"] = work(tick)
        except Exception as e:
            state["error"] = e
    dialog = QProgressDialog(title, "Cancel", 0, 0, parent)
    dialog.setWindowModality(Qt.ApplicationModal); dialog.setMinimumDuration(400)
    thread = threading.Thread(target=run, daemon=True); thread.start()
    while thread.is_alive():
        if state["total"]:
            dialog.setMaximum(state["total"]); dialog.setValue(state["now"])
        QApplication.processEvents()
        state["stop"] = state["stop"] or dialog.wasCanceled()
        thread.join(0.03)
    dialog.close(); dialog.deleteLater()
    if "error" in state and not isinstance(state["error"], Cancelled):
        raise state["error"]
    return state.get("result")
