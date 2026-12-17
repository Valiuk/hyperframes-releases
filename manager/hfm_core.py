"""Hyperframes Manager — логіка без інтерфейсу.

Читає публічний catalog.json, знаходить уже встановлені плагіни й програми,
встановлює, оновлює та видаляє їх. Для тестів на іншій ОС задайте змінну
середовища HFM_FAKE_ROOT — тоді всі «системні» папки будуть всередині неї.
"""
import json, os, re, shutil, subprocess, sys, tempfile, threading, time, urllib.request, zipfile

VERSION = "1.0.0"
CATALOG_URL = "https://raw.githubusercontent.com/Valiuk/hyperframes-releases/main/catalog.json"
SITE_URL = "https://claude.ai/artifact/LkP7XP5o5kyAjJY2CzoPMj"
UA = "HyperframesManager/" + VERSION
IS_WIN = sys.platform == "win32"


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
        for d in t.get("downloads", []):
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
        if not have:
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
            "status": s, "comps": comps,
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
    if not IS_WIN:
        return
    import winreg
    for v in range(9, 15):
        k = winreg.CreateKey(winreg.HKEY_CURRENT_USER, r"Software\Adobe\CSXS.%d" % v)
        winreg.SetValueEx(k, "PlayerDebugMode", 0, winreg.REG_SZ, "1")
        winreg.CloseKey(k)


def adobe_running():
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
    if not IS_WIN:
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
    todo = [d for d in tool.get("downloads", []) if include_optional or not (d.get("install") or {}).get("optional")]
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
                    notes.append("Лишилась стара копія в Program Files — її можна прибрати в меню «⋯» "
                                 "(Windows попросить дозвіл адміністратора).")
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
    if not IS_WIN:
        for p in todo:
            _rmtree(p)
    else:
        cmd = " & ".join('rmdir /s /q "%s"' % p for p in todo)
        ps = "Start-Process cmd -Verb RunAs -WindowStyle Hidden -Wait -ArgumentList '/c %s'" % cmd.replace("'", "''")
        subprocess.run(["powershell", "-NoProfile", "-Command", ps], creationflags=0x08000000)
    left = [p for p in todo if os.path.exists(p)]
    if left:
        return ["Не вдалося прибрати старі копії з Program Files (%d) — Windows не дав дозволу. "
                "Це можна зробити пізніше в меню «⋯» біля панелі." % len(left)]
    return ["Прибрано старі копії з Program Files: %d." % len(todo)]


def remove_system_copy(path):
    return remove_system_copies([path])


# ---------------------------------------------------------------- самооновлення
def manager_update(catalog):
    m = catalog.get("manager") or {}
    if m.get("version") and newer(m["version"], VERSION) and str(m.get("url", "")).startswith("https://github.com/"):
        return m
    return None


def apply_self_update(info, progress=None):
    """Завантажити новий exe поруч і замінити поточний після закриття."""
    if not getattr(sys, "frozen", False):
        raise RuntimeError("Самооновлення працює лише у зібраному .exe")
    cur = sys.executable
    new = cur + ".new"
    download(info["url"], new, info.get("size"), (lambda x: progress(x, "Завантажую нову версію менеджера")) if progress else None)
    bat = os.path.join(tempfile.gettempdir(), "hfm_update.bat")
    with open(bat, "w", encoding="utf-8") as f:
        f.write('@echo off\r\nset "N=0"\r\n:wait\r\ntimeout /t 1 /nobreak >nul\r\n'
                'move /y "%s" "%s" >nul 2>&1\r\nif errorlevel 1 (set /a N+=1 & if %%N%% lss 30 goto wait)\r\n'
                'start "" "%s"\r\ndel "%%~f0"\r\n' % (new, cur, cur))
    subprocess.Popen(["cmd", "/c", bat], creationflags=0x08000000 | 0x00000008)
