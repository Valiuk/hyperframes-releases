"""Hyperframes Manager — вікно програми (pywebview)."""
import json, os, queue, sys, threading, traceback, webbrowser

import hfm_core as core

try:
    import webview
except ImportError:  # для тестів без інтерфейсу
    webview = None


def resource(name):
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, name)


class Api:
    def __init__(self):
        self.window = None
        self.state = core.State()
        self.catalog = {"tools": []}
        self.jobs = queue.Queue()
        self.busy = set()
        threading.Thread(target=self._worker, daemon=True).start()

    # ------------------------------------------------ службове
    def _js(self, fn, *args):
        if self.window:
            self.window.evaluate_js("hfm.%s(%s)" % (fn, ",".join(json.dumps(a, ensure_ascii=False) for a in args)))

    def _tool(self, tid):
        return next((t for t in self.catalog.get("tools", []) if t["id"] == tid), None)

    def _worker(self):
        while True:
            fn, tid = self.jobs.get()
            try:
                notes = fn() or []
                self._js("done", tid, True, notes)
            except Exception as e:
                traceback.print_exc()
                self._js("done", tid, False, [str(e) or e.__class__.__name__])
            finally:
                self.busy.discard(tid)
                self._js("refresh")

    def _queue(self, tid, fn):
        if tid in self.busy:
            return False
        self.busy.add(tid)
        self._js("queued", tid)
        self.jobs.put((fn, tid))
        return True

    # ------------------------------------------------ для інтерфейсу
    def load(self, refetch=True):
        offline = False
        if refetch or not self.catalog.get("tools"):
            try:
                self.catalog, offline = core.fetch_catalog()
            except Exception:
                return {"error": "Немає інтернету, і каталог ще жодного разу не завантажувався."}
        upd = core.manager_update(self.catalog)
        return {
            "version": core.VERSION, "offline": offline, "updated": self.catalog.get("updated"),
            "tools": core.status(self.catalog, self.state), "busy": sorted(self.busy),
            "manager_update": upd, "adobe": core.adobe_running(),
            "prefs": self.state.data.get("prefs", {}),
        }

    def set_pref(self, key, value):
        if key in ("view",) and value in ("list", "grid"):
            self.state.data.setdefault("prefs", {})[key] = value
            self.state.save()
        return True

    def install(self, tid, optional=False):
        t = self._tool(tid)
        if not t:
            return False
        prog = lambda x, text: self._js("progress", tid, x, text)
        return self._queue(tid, lambda: core.install_tool(t, self.state, prog, include_optional=optional))

    def update_all(self):
        old = []  # старі копії з Program Files збираємо з усіх панелей і прибираємо одним запитом
        n = 0
        for s in core.status(self.catalog, self.state):
            if s["status"] in ("update", "partial"):
                t = self._tool(s["id"])
                prog = (lambda tid: (lambda x, text: self._js("progress", tid, x, text)))(t["id"])
                n += bool(self._queue(t["id"], (lambda t, prog: lambda: core.install_tool(t, self.state, prog, old_copies=old))(t, prog)))
        if n:
            self._queue("__cleanup", lambda: core.remove_system_copies(old))
        return n

    def uninstall(self, tid):
        t = self._tool(tid)
        return bool(t) and self._queue(tid, lambda: core.uninstall_tool(t, self.state))

    def remove_system_copy(self, tid):
        s = next((x for x in core.status(self.catalog, self.state) if x["id"] == tid), None)
        if not s or not s.get("system_copy"):
            return False
        return self._queue(tid, lambda: core.remove_system_copy(s["system_copy"]))

    def open_item(self, path):
        if path and os.path.exists(path):
            core.open_path(path)
            return True
        return False

    def open_site(self):
        webbrowser.open(core.SITE_URL)

    def self_update(self):
        info = core.manager_update(self.catalog)
        if not info:
            return False

        def run():
            core.apply_self_update(info, lambda x, text: self._js("progress", "__manager", x, text))
            self._js("restarting")
            threading.Timer(1.0, lambda: os._exit(0)).start()
        return self._queue("__manager", run)


def main():
    api = Api()
    win = webview.create_window("Hyperframes Manager", resource("ui.html"), js_api=api,
                                width=1060, height=760, min_size=(760, 520), background_color="#131418")
    api.window = win
    webview.start(debug=bool(os.environ.get("HFM_DEBUG")))


if __name__ == "__main__":
    main()
