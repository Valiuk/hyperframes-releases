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
        self._window = None
        self._state = core.State()
        self._catalog = {"tools": []}
        self._jobs = queue.Queue()
        self._busy = set()
        self._events = []          # події для вікна: вікно саме забирає їх через poll()
        self._ev_lock = threading.Lock()
        self._bg_started = False
        threading.Thread(target=self._worker, daemon=True).start()

    # ------------------------------------------------ службове
    def _js(self, fn, *args):
        """Не викликаємо evaluate_js з робочих потоків (це блокує вікно) — складаємо подію в чергу."""
        with self._ev_lock:
            if fn == "progress":  # прогрес: лишаємо лише останній для кожного інструмента
                self._events = [e for e in self._events if not (e[0] == "progress" and e[1][0] == args[0])]
            self._events.append((fn, list(args)))

    def poll(self):
        with self._ev_lock:
            ev, self._events = self._events, []
        return ev

    def _tool(self, tid):
        return next((t for t in self._catalog.get("tools", []) if t["id"] == tid), None)

    def _worker(self):
        while True:
            fn, tid = self._jobs.get()
            try:
                notes = fn() or []
                self._js("done", tid, True, notes)
            except Exception as e:
                traceback.print_exc()
                self._js("done", tid, False, [str(e) or e.__class__.__name__])
            finally:
                self._busy.discard(tid)
                self._js("refresh")

    def _queue(self, tid, fn):
        if tid in self._busy:
            return False
        self._busy.add(tid)
        self._js("queued", tid)
        self._jobs.put((fn, tid))
        return True

    # ------------------------------------------------ для інтерфейсу
    def load(self, refetch=True):
        if not self._bg_started:  # реєстрацію сповіщень робимо після першого показу вікна
            self._bg_started = True
            threading.Timer(2.0, setup_background, args=(self,)).start()
        offline = False
        if refetch or not self._catalog.get("tools"):
            try:
                self._catalog, offline = core.fetch_catalog()
            except Exception:
                return {"error": "Немає інтернету, і каталог ще жодного разу не завантажувався."}
        upd = core.manager_update(self._catalog)
        return {
            "version": core.VERSION, "offline": offline, "updated": self._catalog.get("updated"),
            "tools": core.status(self._catalog, self._state), "busy": sorted(self._busy),
            "manager_update": upd, "adobe": core.adobe_running(),
            "prefs": dict({"notify": True, "notify_hours": 3}, **self._state.data.get("prefs", {})),
            "can_notify": (core.IS_WIN or core.IS_MAC) and bool(core.exe_path()),
            "platform": core.PLATFORM, "sys_place": core.SYS_PLACE,
        }

    def set_pref(self, key, value):
        prefs = self._state.data.setdefault("prefs", {})
        if key == "view" and value in ("list", "grid"):
            prefs[key] = value
        elif key == "notify":
            prefs[key] = bool(value)
            core.set_schedule(bool(value), prefs.get("notify_hours", 3))
        elif key == "notify_hours" and int(value) in (1, 3, 6, 12, 24):
            prefs[key] = int(value)
            if prefs.get("notify", True):
                core.set_schedule(True, int(value))
        else:
            return False
        self._state.save()
        return True

    def test_notify(self):
        core.toast("Hyperframes Manager", "Так виглядатимуть сповіщення про нові версії плагінів.")
        return True

    def install(self, tid, optional=False):
        t = self._tool(tid)
        if not t:
            return False
        prog = lambda x, text: self._js("progress", tid, x, text)
        return self._queue(tid, lambda: core.install_tool(t, self._state, prog, include_optional=optional))

    def update_all(self):
        old = []  # старі копії з Program Files збираємо з усіх панелей і прибираємо одним запитом
        n = 0
        for s in core.status(self._catalog, self._state):
            if s["status"] in ("update", "partial"):
                t = self._tool(s["id"])
                prog = (lambda tid: (lambda x, text: self._js("progress", tid, x, text)))(t["id"])
                n += bool(self._queue(t["id"], (lambda t, prog: lambda: core.install_tool(t, self._state, prog, old_copies=old))(t, prog)))
        if n:
            self._queue("__cleanup", lambda: core.remove_system_copies(old))
        return n

    def uninstall(self, tid):
        t = self._tool(tid)
        return bool(t) and self._queue(tid, lambda: core.uninstall_tool(t, self._state))

    def remove_system_copy(self, tid):
        s = next((x for x in core.status(self._catalog, self._state) if x["id"] == tid), None)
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
        info = core.manager_update(self._catalog)
        if not info:
            return False

        def run():
            core.apply_self_update(info, lambda x, text: self._js("progress", "__manager", x, text))
            self._js("restarting")
            threading.Timer(1.0, lambda: os._exit(0)).start()
        return self._queue("__manager", run)


def setup_background(api):
    """Перший запуск і кожен наступний: зареєструвати сповіщення й (пере)створити завдання з актуальним шляхом exe."""
    com = None
    try:
        if core.IS_WIN:
            import pythoncom
            pythoncom.CoInitialize()
            com = pythoncom
    except Exception:
        pass
    try:
        prefs = api._state.data.setdefault("prefs", {})
        icon = os.path.join(core.paths()["data"], "icon.png")
        if not os.path.exists(icon) and os.path.exists(resource("icon.png")):
            os.makedirs(os.path.dirname(icon), exist_ok=True)
            import shutil
            shutil.copy2(resource("icon.png"), icon)
        core.register_app(icon if os.path.exists(icon) else None)
        if prefs.get("notify", True):
            if prefs.get("task_exe") != core.exe_path() or not core.schedule_exists():
                if core.set_schedule(True, prefs.get("notify_hours", 3)):
                    prefs["task_exe"] = core.exe_path()
                    api._state.save()
    except Exception:
        traceback.print_exc()
    finally:
        if com:
            com.CoUninitialize()


def main():
    if "--check" in sys.argv:  # запуск з Планувальника: лише перевірка й сповіщення, без вікна
        core.check_and_notify()
        return
    api = Api()
    win = webview.create_window("Hyperframes Manager", resource("ui.html"), js_api=api,
                                width=1060, height=760, min_size=(760, 520), background_color="#131418")
    api._window = win
    webview.start(debug=bool(os.environ.get("HFM_DEBUG")))


if __name__ == "__main__":
    main()
