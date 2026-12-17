"""Hyperframes Manager — логіка без інтерфейсу.

Читає публічний catalog.json, знаходить уже встановлені плагіни й програми,
встановлює, оновлює та видаляє їх. Для тестів на іншій ОС задайте змінну
середовища HFM_FAKE_ROOT — тоді всі «системні» папки будуть всередині неї.
"""
import json, os, re, shutil, subprocess, sys, tempfile, threading, time, urllib.request, zipfile

VERSION = "1.0.3"


def _clean_pyinstaller_env():
    """Програми, які запускає менеджер (його нова версія після самооновлення, YT Fragment тощо),
    не повинні успадковувати службові змінні PyInstaller. Інакше новий exe вважає себе
    дочірнім процесом старого і шукає python3xx.dll у вже видаленій папці _MEI…
    («Failed to load Python DLL»)."""
    for k in list(os.environ):
        if k.startswith("_PYI_") or k in ("_MEIPASS2", "_PYIBoot_SPLASH"):
            os.environ.pop(k, None)
    os.environ["PYINSTALLER_RESET_ENVIRONMENT"] = "1"


if getattr(sys, "frozen", False):
    _clean_pyinstaller_env()
CATALOG_URL = "https://raw.githubusercontent.com/Valiuk/hyperframes-releases/main/catalog.json"
SITE_URL = "https://claude.ai/artifact/LkP7XP5o5kyAjJY2CzoPMj"
UA = "HyperframesManager/" + VERSION
IS_WIN = sys.platform == "win32"
IS_MAC = sys.platform == "darwin"
PLATFORM = "mac" if IS_MAC else "win"  # Linux лише для тестів — поводиться як Windows
SYS_PLACE = "/Library" if IS_MAC else "Program Files"


# ---------------------------------------------------------------- шляхи
def _env(name, fallback):
    fake = os.environ.get("HFM_FAKE_ROOT")
    if fake:
        return os.path.join(fake, name)
    return os.environ.get(name) or fallback


def _documents_dir(home):
    """Справжня папка «Документи» (може бути перенесена в OneDrive)."""
    if IS_WIN:
        try:
            import ctypes
            from ctypes import wintypes
            buf = ctypes.create_unicode_buffer(wintypes.MAX_PATH)
            if ctypes.windll.shell32.SHGetFolderPathW(None, 5, None, 0, buf) == 0:
                return buf.value
        except Exception:
            pass
    return os.path.join(home, "Documents")


def paths():
    home = os.path.expanduser("~")
    if IS_MAC and not os.environ.get("HFM_FAKE_ROOT"):
        sup = os.path.join(home, "Library", "Application Support")
        return {
            "cep_user": os.path.join(sup, "Adobe", "CEP", "extensions"),
            "cep_system": ["/Library/Application Support/Adobe/CEP/extensions"],
            "data": os.path.join(sup, "Hyperframes", "Manager"),
            "apps": os.path.join(home, "Applications", "Hyperframes"),
            "web": os.path.join(sup, "Hyperframes", "Tools"),
            "chrome": os.path.join(sup, "Hyperframes", "Chrome"),
            "files": os.path.join(home, "Documents", "Hyperframes"),
            "startmenu": None,
            "local": sup,
            "appdata": sup,
        }
    appdata = _env("APPDATA", os.path.join(home, "AppData", "Roaming"))
    local = _env("LOCALAPPDATA", os.path.join(home, "AppData", "Local"))
    pf86 = _env("ProgramFiles(x86)", r"C:\Program Files (x86)")
    pf = _env("ProgramFiles", r"C:\Program Files")
    docs = _env("Documents", _documents_dir(home))
    return {
        "cep_user": os.path.join(appdata, "Adobe", "CEP", "extensions"),
        "cep_system": [os.path.join(pf86, "Common Files", "Adobe", "CEP", "extensions"),
                       os.path.join(pf, "Common Files", "Adobe", "CEP", "extensions")],
        "data": os.path.join(local, "Hyperframes", "Manager"),
        "apps": os.path.join(local, "Programs", "Hyperframes"),
        "web": os.path.join(local, "Hyperframes", "Tools"),
        "chrome": os.path.join(local, "Hyperframes", "Chrome"),
        "files": os.path.join(docs, "Hyperframes"),
        "startmenu": os.path.join(appdata, "Microsoft", "Windows", "Start Menu", "Programs", "Hyperframes"),
        "local": local,
        "appdata": appdata,
    }


def expand(p):
    """%LOCALAPPDATA%\\... → справжній шлях (з урахуванням HFM_FAKE_ROOT)."""
    P = paths()
    p = p.replace("%LOCALAPPDATA%", P["local"]).replace("%APPDATA%", P["appdata"])
    p = os.path.expandvars(p)
    return p.replace("\\", os.sep)


def ver_tuple(v):
    out = []
    for part in re.split(r"[.\-+]", str(v or "")):
        out.append(int(part) if part.isdigit() else -1)
    return tuple(out)


def newer(a, b):
    """True, якщо версія a новіша за b."""
    return ver_tuple(a) > ver_tuple(b)


# ---------------------------------------------------------------- стан
class State:
    def __init__(self):
        self.file = os.path.join(paths()["data"], "state.json")
        self.lock = threading.Lock()
        try:
            with open(self.file, encoding="utf-8") as f:
                self.data = json.load(f)
        except Exception:
            self.data = {"tools": {}}
        self.data.setdefault("tools", {})

    def save(self):
        with self.lock:
            os.makedirs(os.path.dirname(self.file), exist_ok=True)
            tmp = self.file + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(self.data, f, ensure_ascii=False, indent=1)
            os.replace(tmp, self.file)

    def tool(self, tid):
        return self.data["tools"].get(tid)


# ---------------------------------------------------------------- каталог
def fetch_catalog():
    """Свіжий каталог з GitHub; без інтернету — остання збережена копія."""
    cache = os.path.join(paths()["data"], "catalog.json")
    try:
        req = urllib.request.Request(CATALOG_URL + "?t=%d" % time.time(), headers={"User-Agent": UA})
        with urllib.request.urlopen(req, timeout=20) as r:
            data = json.loads(r.read().decode("utf-8"))
        os.makedirs(os.path.dirname(cache), exist_ok=True)
        with open(cache, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False)
        return data, False
    except Exception:
        with open(cache, encoding="utf-8") as f:
            return json.load(f), True


def for_this_os(d):
    return PLATFORM in ((d.get("install") or {}).get("platforms") or ["win", "mac"])


def comp_key(d):
    i = d.get("install") or {}
    return "%s:%s" % (i.get("kind", "files"), i.get("folder") or i.get("src") or d.get("label") or d["url"].rsplit("/", 1)[-1])


# ---------------------------------------------------------------- пошук встановленого
def read_manifest(folder):
    try:
        with open(os.path.join(folder, "CSXS", "manifest.xml"), encoding="utf-8", errors="replace") as f:
            x = f.read()
    except OSError:
        return None
    bid = re.search(r'ExtensionBundleId="([^"]+)"', x)
    ver = re.search(r'ExtensionBundleVersion="([^"]+)"', x)
    return (bid.group(1) if bid else None, ver.group(1) if ver else None)


def scan_cep():
    """bundle_id → [{path, version, system}] для всіх папок extensions."""
    P = paths()
    found = {}
    for root, system in [(P["cep_user"], False)] + [(r, True) for r in P["cep_system"]]:
        try:
            names = os.listdir(root)
        except OSError:
            continue
        for n in names:
            full = os.path.join(root, n)
            m = read_manifest(full)
            if m and m[0]:
                found.setdefault(m[0], []).append({"path": full, "version": m[1], "system": system})
    return found


def status(catalog, state):
    """Список інструментів з полями для інтерфейсу."""
    cep = scan_cep()
    out = []
    for t in catalog.get("tools", []):
        st = state.tool(t["id"]) or {}
        comps = []
        mine = [d for d in t.get("downloads", []) if for_this_os(d)]
        for d in mine:
            i = d.get("install") or {"kind": "files"}
            k = comp_key(d)
            rec = (st.get("comps") or {}).get(k)
            c = {"key": k, "label": d.get("label"), "kind": i["kind"], "size": d.get("size"),
                 "optional": bool(i.get("optional")), "installed": False, "system_copy": None, "disk_version": None}
            if i["kind"] == "cep":
                hits = cep.get(i.get("bundle_id"), [])
                user = [h for h in hits if not h["system"]]
                sysc = [h for h in hits if h["system"]]
                if user:
                    c["installed"] = True
                    c["disk_version"] = user[0]["version"]
                if sysc:
                    c["system_copy"] = sysc[0]["path"]
                    if not user:
                        c["installed"] = True
                        c["disk_version"] = sysc[0]["version"]
                        c["only_system"] = True
            elif i["kind"] == "setup":
                c["installed"] = bool(i.get("detect") and os.path.exists(expand(i["detect"])))
            else:
                c["installed"] = bool(rec and os.path.exists(rec.get("path", "")))
            if rec:
                c["path"] = rec.get("path")
                c["open"] = rec.get("open")
            comps.append(c)
        req = [c for c in comps if not c["optional"]]
        have = [c for c in req if c["installed"]]
        cur = st.get("version")
        if not mine:
            s = "unsupported"
        elif not have:
            s = "none"
        elif len(have) < len(req):
            s = "partial"
        elif cur:
            s = "ok" if cur == t["version"] else "update"
        else:
            # встановлено раніше без менеджера: порівнюємо версію з manifest
            ceps = [c for c in comps if c["kind"] == "cep" and c["installed"]]
            bv = {comp_key(d): (d.get("install") or {}).get("bundle_version") for d in t.get("downloads", [])}
            if ceps and all(c["disk_version"] and bv.get(c["key"]) and not newer(bv[c["key"]], c["disk_version"]) for c in ceps) \
                    and all(c["installed"] for c in comps if c["kind"] != "cep" and not c["optional"]):
                s = "ok"
            else:
                s = "update"
        out.append({
            "id": t["id"], "name": t["name"], "type": t.get("type"), "type_label": t.get("type_label"),
            "description": t.get("description", ""), "warning": t.get("warning"), "hosts": t.get("hosts", []),
            "version": t["version"], "installed_version": cur, "date": t.get("date"), "notes": t.get("notes", ""),
            "status": s, "comps": comps, "guide": t.get("guide") or [], "models": t.get("models") or [],
            "system_copy": next((c["system_copy"] for c in comps if c.get("system_copy")), None),
        })
    return out


# ---------------------------------------------------------------- завантаження
def download(url, dest, size=None, progress=None, cancel=None):
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    tmp = dest + ".part"
    got = 0
    with urllib.request.urlopen(req, timeout=60) as r, open(tmp, "wb") as f:
        total = int(r.headers.get("Content-Length") or size or 0)
        while True:
            if cancel and cancel.is_set():
                raise RuntimeError("Скасовано")
            chunk = r.read(1 << 18)
            if not chunk:
                break
            f.write(chunk)
            got += len(chunk)
            if progress and total:
                progress(got / total)
    if size and got != size:
        os.remove(tmp)
        raise RuntimeError("Файл завантажився не повністю (%d з %d байт). Спробуй ще раз." % (got, size))
    os.replace(tmp, dest)
    return dest


def _rmtree(p):
    if os.path.isdir(p):
        shutil.rmtree(p)


def _extract(zpath, dest, sub=None):
    """Розпакувати архів (або лише його підпапку sub) у dest."""
    with zipfile.ZipFile(zpath) as z:
        for info in z.infolist():
            name = info.filename
            if sub:
                if not name.startswith(sub.rstrip("/") + "/"):
                    continue
                name = name[len(sub.rstrip("/")) + 1:]
            if not name or name.endswith("/"):
                continue
            target = os.path.normpath(os.path.join(dest, name))
            if not target.startswith(os.path.normpath(dest) + os.sep):
                continue  # захист від ../ у архіві
            os.makedirs(os.path.dirname(target), exist_ok=True)
            with z.open(info) as src, open(target, "wb") as out:
                shutil.copyfileobj(src, out)


def enable_unsigned_cep():
    if IS_MAC:
        for v in range(9, 15):
            subprocess.run(["defaults", "write", "com.adobe.CSXS.%d" % v, "PlayerDebugMode", "1"], capture_output=True)
        return
    if not IS_WIN:
        return
    import winreg
    for v in range(9, 15):
        k = winreg.CreateKey(winreg.HKEY_CURRENT_USER, r"Software\Adobe\CSXS.%d" % v)
        winreg.SetValueEx(k, "PlayerDebugMode", 0, winreg.REG_SZ, "1")
        winreg.CloseKey(k)


def adobe_running():
    if IS_MAC:
        names = []
        for proc, nice in (("After Effects", "After Effects"), ("Adobe Premiere Pro", "Premiere Pro")):
            if subprocess.run(["pgrep", "-f", proc], capture_output=True).returncode == 0:
                names.append(nice)
        return names
    if not IS_WIN:
        return []
    try:
        out = subprocess.run(["tasklist", "/fo", "csv", "/nh"], capture_output=True, text=True,
                             creationflags=0x08000000).stdout.lower()
    except Exception:
        return []
    names = []
    if "afterfx.exe" in out:
        names.append("After Effects")
    if "adobe premiere pro.exe" in out:
        names.append("Premiere Pro")
    return names


def make_shortcut(target, name):
    if not IS_WIN or not paths().get("startmenu"):
        return None
    folder = paths()["startmenu"]
    os.makedirs(folder, exist_ok=True)
    lnk = os.path.join(folder, name + ".lnk")
    ps = ("$s=(New-Object -ComObject WScript.Shell).CreateShortcut('%s');$s.TargetPath='%s';"
          "$s.WorkingDirectory='%s';$s.Save()") % (lnk.replace("'", "''"), target.replace("'", "''"),
                                                   os.path.dirname(target).replace("'", "''"))
    subprocess.run(["powershell", "-NoProfile", "-Command", ps], creationflags=0x08000000)
    return lnk


def open_path(p):
    if IS_WIN:
        os.startfile(p)
    elif sys.platform == "darwin":
        subprocess.Popen(["open", p])
    else:
        subprocess.Popen(["xdg-open", p])


# ---------------------------------------------------------------- встановлення
def safe_name(s):
    return re.sub(r'[<>:"/\\|?*]+', "_", s).strip() or "item"


def install_tool(tool, state, progress=None, include_optional=False, cancel=None, run_setup=True, old_copies=None):
    """Встановити або оновити всі файли інструмента. Повертає список повідомлень."""
    P = paths()
    tmpdir = tempfile.mkdtemp(prefix="hfm_")
    st = state.tool(tool["id"]) or {"comps": {}}
    st.setdefault("comps", {})
    notes = []
    todo = [d for d in tool.get("downloads", []) if for_this_os(d)
            and (include_optional or not (d.get("install") or {}).get("optional"))]
    if not todo:
        raise RuntimeError("Цей інструмент не працює на цій системі.")
    cep_hits = scan_cep()
    found_old = []
    try:
        for n, d in enumerate(todo):
            i = d.get("install") or {"kind": "files"}
            k = comp_key(d)
            name = d["url"].rsplit("/", 1)[-1]
            local = os.path.join(tmpdir, safe_name(name))

            def prog(x, n=n):
                if progress:
                    progress((n + x * 0.9) / len(todo), "Завантажую «%s»" % (d.get("label") or name))
            download(d["url"], local, d.get("size"), prog, cancel)
            if progress:
                progress((n + 0.92) / len(todo), "Встановлюю «%s»" % (d.get("label") or name))
            kind = i["kind"]
            rec = {"kind": kind}
            if kind == "cep":
                dest = os.path.join(P["cep_user"], i["folder"])
                for h in cep_hits.get(i.get("bundle_id"), []):
                    if h["system"]:
                        found_old.append(h["path"])  # стара копія в Program Files — приберемо в кінці
                    elif os.path.normcase(h["path"]) != os.path.normcase(dest):
                        _rmtree(h["path"])  # та сама панель, але в папці з іншою назвою
                _rmtree(dest)
                _extract(local, dest, i["src"])
                enable_unsigned_cep()
                rec["path"] = dest
            elif kind == "app":
                dest = os.path.join(P["apps"], tool["id"])
                try:
                    _rmtree(dest)
                except OSError:
                    raise RuntimeError("Закрий «%s» і спробуй ще раз — програма зараз відкрита." % tool["name"])
                _extract(local, dest)
                exe = os.path.join(dest, i["run"])
                rec.update(path=dest, open=exe)
                rec["shortcut"] = make_shortcut(exe, tool["name"])
            elif kind == "web":
                dest = os.path.join(P["web"], tool["id"], safe_name(d.get("label") or name))
                _rmtree(dest)
                _extract(local, dest)
                rec.update(path=dest, open=os.path.join(dest, i["open"]) if i.get("open") else dest)
            elif kind == "chrome":
                dest = os.path.join(P["chrome"], tool["id"])
                _rmtree(dest)
                _extract(local, dest)
                rec.update(path=dest, open=os.path.join(dest, i["src"]))
                notes.append("Розширення Chrome лежить у папці «%s». Відкрий chrome://extensions, увімкни "
                             "«Режим розробника» → «Завантажити розпаковане» і вибери цю папку." % rec["open"])
            elif kind == "setup":
                if not run_setup:
                    rec["path"] = local
                else:
                    if progress:
                        progress((n + 0.95) / len(todo), "Відкрив встановлювач «%s» — пройди його до кінця" % tool["name"])
                    keep = os.path.join(P["data"], "setups", safe_name(name))
                    os.makedirs(os.path.dirname(keep), exist_ok=True)
                    shutil.copy2(local, keep)
                    subprocess.run([keep])
                    det = i.get("detect")
                    if det and not os.path.exists(expand(det)):
                        raise RuntimeError("Встановлювач «%s» закрито до завершення." % tool["name"])
                    rec["path"] = expand(det) if det else keep
                    rec["open"] = rec["path"] if det else None
            else:  # files: скрипти, шаблони, слоти
                dest = os.path.join(P["files"], safe_name(tool["name"]))
                os.makedirs(dest, exist_ok=True)
                if name.lower().endswith(".zip"):
                    _extract(local, dest)
                else:
                    shutil.copy2(local, os.path.join(dest, name))
                rec.update(path=dest, open=dest)
            st["comps"][k] = rec
            if progress:
                progress((n + 1) / len(todo), "Готово: %s" % (d.get("label") or name))
        st["version"] = tool["version"]
        st["installed_at"] = time.strftime("%Y-%m-%d %H:%M")
        state.data["tools"][tool["id"]] = st
        state.save()
        if found_old:
            if old_copies is not None:
                old_copies.extend(found_old)  # «Оновити все»: один запит дозволу на всі панелі
            else:
                notes.extend(remove_system_copies(found_old))
        running = adobe_running()
        if running and any((d.get("install") or {}).get("kind") == "cep" for d in todo):
            notes.append("Перезапусти %s, щоб підхопилась нова версія панелі." % " і ".join(running))
        return notes
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


def uninstall_tool(tool, state):
    P = paths()
    st = state.tool(tool["id"]) or {"comps": {}}
    notes = []
    cep = scan_cep()
    for d in tool.get("downloads", []):
        i = d.get("install") or {}
        rec = st.get("comps", {}).get(comp_key(d), {})
        if i.get("kind") == "cep":
            for h in cep.get(i.get("bundle_id"), []):
                if not h["system"]:
                    _rmtree(h["path"])
                else:
                    notes.append("Лишилась стара копія в %s — її можна прибрати в меню «⋯» "
                                 "(система попросить дозвіл адміністратора)." % SYS_PLACE)
        elif i.get("kind") == "setup":
            notes.append("Програму «%s» видали через «Параметри Windows → Програми»." % tool["name"])
        elif rec.get("path") and rec["kind"] != "setup":
            p = rec["path"]
            # видаляємо лише те, що лежить у наших папках
            ours = [P["apps"], P["web"], P["chrome"], P["files"]]
            if any(os.path.normcase(os.path.abspath(p)).startswith(os.path.normcase(os.path.abspath(o))) for o in ours):
                _rmtree(p)
                parent = os.path.dirname(p)
                if os.path.isdir(parent) and not os.listdir(parent) and parent not in ours:
                    os.rmdir(parent)
        if rec.get("shortcut") and os.path.exists(rec["shortcut"]):
            os.remove(rec["shortcut"])
    state.data["tools"].pop(tool["id"], None)
    state.save()
    return notes


def remove_system_copies(paths_):
    """Старі копії в Program Files — прибрати з правами адміністратора одним запитом.
    Повертає повідомлення для користувача."""
    roots = [os.path.normcase(os.path.abspath(r)) for r in paths()["cep_system"]]
    todo = []
    for p in dict.fromkeys(paths_):
        n = os.path.normcase(os.path.abspath(p))
        if any(n.startswith(r + os.sep) for r in roots) and os.path.isdir(p):
            todo.append(p)
    if not todo:
        return []
    if IS_MAC:
        cmd = " ; ".join("rm -rf '%s'" % p.replace("'", "'\\''") for p in todo)
        script = 'do shell script "%s" with administrator privileges' % cmd.replace("\\", "\\\\").replace('"', '\\"')
        subprocess.run(["osascript", "-e", script], capture_output=True)
    elif not IS_WIN:
        for p in todo:
            _rmtree(p)
    else:
        cmd = " & ".join('rmdir /s /q "%s"' % p for p in todo)
        ps = "Start-Process cmd -Verb RunAs -WindowStyle Hidden -Wait -ArgumentList '/c %s'" % cmd.replace("'", "''")
        subprocess.run(["powershell", "-NoProfile", "-Command", ps], creationflags=0x08000000)
    left = [p for p in todo if os.path.exists(p)]
    if left:
        return ["Не вдалося прибрати старі копії з %s (%d) — система не дала дозволу. "
                "Це можна зробити пізніше в меню «⋯» біля панелі." % (SYS_PLACE, len(left))]
    return ["Прибрано старі копії з %s: %d." % (SYS_PLACE, len(todo))]


def remove_system_copy(path):
    return remove_system_copies([path])


# ---------------------------------------------------------------- самооновлення
def manager_update(catalog):
    """Нова версія менеджера для цієї системи: {version, url, size, notes} або None."""
    m = catalog.get("manager") or {}
    if not m.get("version") or not newer(m["version"], VERSION):
        return None
    if IS_MAC:
        import platform
        f = m.get("mac_arm64" if platform.machine() == "arm64" else "mac_x64") or {}
    else:
        f = {"url": m.get("url"), "size": m.get("size")}
    if not str(f.get("url", "")).startswith("https://github.com/"):
        return None
    return {"version": m["version"], "notes": m.get("notes", ""), "url": f["url"], "size": f.get("size")}


def app_bundle():
    """Шлях до «Hyperframes Manager.app» (на Mac), якщо запущено зі зібраної програми."""
    exe = sys.executable
    b = os.path.dirname(os.path.dirname(os.path.dirname(exe)))
    return b if b.endswith(".app") else None


def apply_self_update(info, progress=None):
    """Завантажити новий exe поруч і замінити поточний після закриття."""
    if not getattr(sys, "frozen", False):
        raise RuntimeError("Самооновлення працює лише у зібраному .exe")
    if IS_MAC:
        return _self_update_mac(info, progress)
    cur = sys.executable
    new = cur + ".new"
    download(info["url"], new, info.get("size"), (lambda x: progress(x, "Завантажую нову версію менеджера")) if progress else None)
    bat = os.path.join(tempfile.gettempdir(), "hfm_update.bat")
    with open(bat, "w", encoding="utf-8") as f:
        f.write('@echo off\r\nset "N=0"\r\n:wait\r\ntimeout /t 1 /nobreak >nul\r\n'
                'move /y "%s" "%s" >nul 2>&1\r\nif errorlevel 1 (set /a N+=1 & if %%N%% lss 30 goto wait)\r\n'
                'start "" "%s"\r\ndel "%%~f0"\r\n' % (new, cur, cur))
    subprocess.Popen(["cmd", "/c", bat], creationflags=0x08000000 | 0x00000008)


def _self_update_mac(info, progress=None):
    app = app_bundle()
    if not app:
        raise RuntimeError("Не знайдено Hyperframes Manager.app")
    tmp = tempfile.mkdtemp(prefix="hfm_upd_")
    z = os.path.join(tmp, "new.zip")
    download(info["url"], z, info.get("size"), (lambda x: progress(x, "Завантажую нову версію менеджера")) if progress else None)
    subprocess.run(["ditto", "-x", "-k", z, tmp], check=True)  # ditto зберігає права й симлінки .app
    new = next((os.path.join(tmp, n) for n in os.listdir(tmp) if n.endswith(".app")), None)
    if not new:
        raise RuntimeError("В архіві оновлення немає .app")
    sh = os.path.join(tmp, "update.sh")
    with open(sh, "w") as f:
        f.write('#!/bin/sh\nwhile kill -0 %d 2>/dev/null; do sleep 1; done\n'
                'rm -rf "%s" && mv "%s" "%s" && xattr -dr com.apple.quarantine "%s" 2>/dev/null\n'
                'open "%s"\n' % (os.getpid(), app, new, app, app, app))
    os.chmod(sh, 0o755)
    subprocess.Popen(["/bin/sh", sh], start_new_session=True)


# ---------------------------------------------------------------- сповіщення
AUMID = "Hyperframes.Manager"
TASK = "Hyperframes Manager - оновлення"
PROTOCOL = "hfmanager"


def _hidden(cmd):
    return subprocess.run(cmd, capture_output=True, text=True, creationflags=0x08000000 if IS_WIN else 0)


def exe_path():
    return sys.executable if getattr(sys, "frozen", False) else None


def register_app(icon_png=None):
    """Реєструє менеджер для сповіщень Windows і посилання hfmanager:// (без прав адміністратора)."""
    exe = exe_path()
    if IS_MAC:
        return bool(exe)
    if not IS_WIN or not exe:
        return False
    import winreg
    k = winreg.CreateKey(winreg.HKEY_CURRENT_USER, r"Software\Classes\AppUserModelId\%s" % AUMID)
    winreg.SetValueEx(k, "DisplayName", 0, winreg.REG_SZ, "Hyperframes Manager")
    if icon_png:
        winreg.SetValueEx(k, "IconUri", 0, winreg.REG_SZ, icon_png)
    winreg.CloseKey(k)
    k = winreg.CreateKey(winreg.HKEY_CURRENT_USER, r"Software\Classes\%s" % PROTOCOL)
    winreg.SetValueEx(k, "", 0, winreg.REG_SZ, "URL:Hyperframes Manager")
    winreg.SetValueEx(k, "URL Protocol", 0, winreg.REG_SZ, "")
    winreg.CloseKey(k)
    k = winreg.CreateKey(winreg.HKEY_CURRENT_USER, r"Software\Classes\%s\shell\open\command" % PROTOCOL)
    winreg.SetValueEx(k, "", 0, winreg.REG_SZ, '"%s" "%%1"' % exe)
    winreg.CloseKey(k)
    return start_menu_shortcut(exe)


def _shortcut_path():
    return os.path.join(paths()["appdata"], "Microsoft", "Windows", "Start Menu", "Programs", "Hyperframes Manager.lnk")


def start_menu_shortcut(exe):
    """Ярлик у «Пуск» з AppUserModelID — без нього Windows 10 не показує сповіщення від програми."""
    try:
        import pythoncom
        from win32com.shell import shell
        from win32com.propsys import propsys, pscon
        link = pythoncom.CoCreateInstance(shell.CLSID_ShellLink, None, pythoncom.CLSCTX_INPROC_SERVER, shell.IID_IShellLink)
        link.SetPath(exe)
        link.SetWorkingDirectory(os.path.dirname(exe))
        link.SetIconLocation(exe, 0)
        store = link.QueryInterface(propsys.IID_IPropertyStore)
        store.SetValue(pscon.PKEY_AppUserModel_ID, propsys.PROPVARIANTType(AUMID, pythoncom.VT_LPWSTR))
        store.Commit()
        link.QueryInterface(pythoncom.IID_IPersistFile).Save(_shortcut_path(), 0)
        return True
    except Exception:
        return False


POWERSHELL_AUMID = "{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\\WindowsPowerShell\\v1.0\\powershell.exe"


MAC_AGENT = os.path.expanduser("~/Library/LaunchAgents/com.hyperframes.manager.check.plist")


def _set_schedule_mac(enabled, hours, exe):
    uid = os.getuid()
    subprocess.run(["launchctl", "bootout", "gui/%d" % uid, MAC_AGENT], capture_output=True)
    if not enabled:
        if os.path.exists(MAC_AGENT):
            os.remove(MAC_AGENT)
        return True
    from xml.sax.saxutils import escape
    os.makedirs(os.path.dirname(MAC_AGENT), exist_ok=True)
    with open(MAC_AGENT, "w", encoding="utf-8") as f:
        f.write('<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" '
                '"http://www.apple.com/DTDs/PropertyList-1.0.dtd">\n<plist version="1.0"><dict>'
                '<key>Label</key><string>com.hyperframes.manager.check</string>'
                '<key>ProgramArguments</key><array><string>%s</string><string>--check</string></array>'
                '<key>StartInterval</key><integer>%d</integer><key>RunAtLoad</key><false/>'
                '</dict></plist>\n' % (escape(exe), hours * 3600))
    r = subprocess.run(["launchctl", "bootstrap", "gui/%d" % uid, MAC_AGENT], capture_output=True)
    return r.returncode == 0 or os.path.exists(MAC_AGENT)


def set_schedule(enabled, hours=3):
    """Завдання в Планувальнику Windows (на Mac — launchd): перевіряти оновлення раз на N годин."""
    exe = exe_path()
    if IS_MAC and exe:
        return _set_schedule_mac(enabled, max(1, min(24, int(hours or 3))), exe)
    if not IS_WIN or not exe:
        return False
    if not enabled:
        _hidden(["schtasks", "/Delete", "/TN", TASK, "/F"])
        return True
    hours = max(1, min(24, int(hours or 3)))
    r = _hidden(["schtasks", "/Create", "/F", "/TN", TASK, "/SC", "HOURLY", "/MO", str(hours),
                 "/TR", '"%s" --check' % exe])
    return r.returncode == 0


def schedule_exists():
    if IS_MAC:
        return os.path.exists(MAC_AGENT)
    if not IS_WIN:
        return False
    return _hidden(["schtasks", "/Query", "/TN", TASK]).returncode == 0


def toast(title, body, launch="hfmanager://open"):
    if IS_MAC:
        esc = lambda x: x.replace("\\", "\\\\").replace('"', '\\"')
        subprocess.run(["osascript", "-e", 'display notification "%s" with title "%s" sound name "Glass"'
                        % (esc(body), esc(title))], capture_output=True)
        return
    if not IS_WIN:
        print("[toast]", title, "—", body)
        return
    from xml.sax.saxutils import escape
    xml = ('<toast activationType="protocol" launch="%s"><visual><binding template="ToastGeneric">'
           '<text>%s</text><text>%s</text></binding></visual>'
           '<actions><action content="Відкрити менеджер" activationType="protocol" arguments="%s"/></actions></toast>'
           ) % (escape(launch), escape(title), escape(body), escape(launch))
    import base64
    aumid = AUMID if os.path.exists(_shortcut_path()) else POWERSHELL_AUMID
    # Текст передаємо як base64 від UTF-8, а сам скрипт — через -EncodedCommand (UTF-16):
    # так кирилиця не залежить від кодування консолі.
    b64 = base64.b64encode(xml.encode("utf-8")).decode("ascii")
    ps = ("[Windows.UI.Notifications.ToastNotificationManager,Windows.UI.Notifications,ContentType=WindowsRuntime]>$null;"
          "[Windows.Data.Xml.Dom.XmlDocument,Windows.Data.Xml.Dom.XmlDocument,ContentType=WindowsRuntime]>$null;"
          "$x=New-Object Windows.Data.Xml.Dom.XmlDocument;"
          "$x.LoadXml([Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('%s')));"
          "[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier('%s').Show("
          "[Windows.UI.Notifications.ToastNotification]::new($x))") % (b64, aumid.replace("'", "''"))
    enc = base64.b64encode(ps.encode("utf-16-le")).decode("ascii")
    subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-EncodedCommand", enc],
                   capture_output=True, creationflags=0x08000000)


def pending_updates(catalog, state):
    """Що можна оновити: [(id, name, version)] + оновлення самого менеджера."""
    out = [(s["id"], s["name"], s["version"]) for s in status(catalog, state) if s["status"] in ("update", "partial")]
    m = manager_update(catalog)
    if m:
        out.append(("__manager", "Hyperframes Manager", m["version"]))
    return out


def check_and_notify(force=False):
    """Запускається Планувальником (exe --check): сповіщає лише про нові версії, без повторів."""
    state = State()
    prefs = state.data.get("prefs", {})
    if prefs.get("notify") is False and not force:
        return []
    try:
        catalog, offline = fetch_catalog()
    except Exception:
        return []
    if offline and not force:
        return []
    ups = pending_updates(catalog, state)
    seen = state.data.setdefault("notified", {})
    fresh = [u for u in ups if force or seen.get(u[0]) != u[2]]
    if fresh:
        names = ", ".join("%s %s" % (n, v) for _, n, v in fresh[:3]) + (" і ще %d" % (len(fresh) - 3) if len(fresh) > 3 else "")
        title = "Є оновлення: %d" % len(ups) if len(ups) > 1 else "Є оновлення"
        toast(title, "Нове: " + names + ". Натисни, щоб відкрити менеджер.")
        for i, _, v in fresh:
            seen[i] = v
        state.save()
    return fresh
