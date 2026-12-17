# Hyperframes releases — як додавати реліз

Сайт-каталог: артефакт Claude «Hyperframes — інструменти»
- slug: 9fec3e73-77f4-4cb9-8318-5c82111ea42a
- url: https://claude.ai/artifact/LkP7XP5o5kyAjJY2CzoPMj

Джерело правди — `site/catalog.json`. Сторінка `site/index.html` статична: дані вбудовуються в неї скриптом `site/build.py`.

Новий реліз:
1. Отримати файл від Івана (вкладення в чаті або з його ПК через device-інструменти).
2. Плагін AE (CEP): встановлені плагіни лежать у `C:/Program Files (x86)/Common Files/Adobe/CEP/extensions` і `C:/Users/vania/AppData/Roaming/Adobe/CEP/extensions`. Перед публікацією перевірити файли на ключі API та особисті шляхи. Пакувати в zip з install.bat (див. `tools/pack.py`: папка плагіна + install.bat, що копіює в %APPDATA% і вмикає PlayerDebugMode, + ВСТАНОВЛЕННЯ.txt).
   GitHub Releases з сесії Claude недоступні (403), тому файл кладемо в репо: `files/<tool-id>/<Назва>-v<версія>.zip` (до 100 МБ на файл).
   Файли понад 100 МБ (програми) Іван сам завантажує в GitHub Releases (тег `<tool-id>-v<версія>`); посилання беремо через `gh api repos/Valiuk/hyperframes-releases/releases`. Кілька файлів в одному релізі — поле `files: [{label, file, size, link}]`.
3. Пряме посилання: `https://github.com/Valiuk/hyperframes-releases/raw/main/files/<tool-id>/<файл>`
4. У `site/catalog.json` додати в `releases` інструмента `{v, date (YYYY-MM-DD), notes, link}`; поставити статус `release`; оновити `site.updated`. Новий інструмент — новий об'єкт у `tools` (`kind`: ae | app | web | tpl). Червоне попередження на картці — поле `warn`. Анімоване відео-пояснення (показ при наведенні) — поле `video: "videos/<id>.mp4"`; файл лежить у `site/videos/` і публікується разом з index.html (publish_files, as `videos/<id>.mp4`). Шаблон і рендер — `tools/videos/` (HTML-сцена з render(t), rec.py → mp4 720×450, 30 fps). Для плагінів — `hosts`: ["ae"] або ["ae","pr"] за `Host Name` у CSXS/manifest.xml (PPRO = Premiere); вкладка «Працюють у Premiere» фільтрує за `pr`.
5. `cd site && python3 build.py` (заодно генерує публічний `catalog.json` у корені — його читає Obriy/SynkVela, формат описано в README; не ламати наявні поля), опублікувати `site/index.html` в артефакт (publish_files, slug вище, mode patch).
6. Закомітити й запушити зміни в цей репозиторій.

## Правки Івана на сайті
Власник редагує каталог прямо на сторінці (кнопка «Редагувати»): зміни лежать у базі артефакту, документ `overrides/main` = `{deleted:{id:true}, edits:{id:{name,kind,status,desc,hidden,hideFiles:[file]}}}`. Відвідувачі, що увійшли в Claude, бачать їх одразу; вбудований у HTML каталог — ні.
Перед кожним оновленням сайту: прочитати `overrides/main` (db_get), перенести правки в `site/catalog.json` (видалені — прибрати з `tools`), закомітити, потім очистити документ (db_write set `{deleted:{},edits:{}}`) і опублікувати сторінку.

## Obriy / SynkVela (читає кореневий catalog.json раз на годину)
- Сервер читає лише catalog.json; архіви качає браузер, редіректи GitHub дозволяти не треба.
- Додаткові файли каталогу: поле `"include": ["https://raw.githubusercontent.com/Valiuk/hyperframes-releases/main/<файл>.json"]`, до 10, лише з цього репо.
- Історія версій: `releases[{version,date,notes,downloads}]` — уже генерується build.py.
- Відео-пояснення: Obriy показує кнопку «Дивитися відео» з поля `video: {url,label}` (відкриває в новій вкладці). raw.githubusercontent віддає mp4 як octet-stream (качається, не грає), тому відео йдуть через GitHub Pages: коли Pages увімкнено, `site.video_base` у site/catalog.json = `https://valiuk.github.io/hyperframes-releases`, і build.py сам додає `video` для інструментів з полем `video`.

## Шаблони AE: слоти для Phone Slot Spin (kind `tpl`)
- Картки: `phone-slot-spin` (скрипти шаблону), `slot-spin-plan` (Конструктор прокрутів + apply_spin_plan.jsx), `slot-<гра>` — по одній на слот.
- Слот = архів `files/slot-<id>/HF-Slot-<Name>-v<версія>.zip`: `build_slot.jsx` (головний — збирає екран гри з нуля в новому проєкті, `tools/slots/build_slot.jsx`; структура сумісна з apply_spin_plan: render.layer(1)=Controls з Reels/Rows, Slot з «Null 2» і Column_N, Symbol_N→pragmatic_symbol_N) + `install_slot.jsx` (лише для повного шаблону) + `slot.json` (layer — ім'я шару скіна в шаблоні, code — для FG_<code>, count, box, logobox, mult, frames) + `symbols/N.png` + `bg.jpg` + `logo.png` + `FrameGrids/g{C}x{R}.png` (25 сіток 3..7×3..7) + `symbols.png`.
- НОМЕР СИМВОЛА СВЯТИЙ: N.png = Symbol_N = номер у таблиці на сайті (`site/slots/<id>.webp`, поле `symbols`) = номер у Конструкторі (мініатюри вбудовані в spin_constructor.html). Не перенумеровувати в наступних версіях — додавати лише в кінець.
- Новий слот: символи/фон/лого від Івана → `tools/slots/` (frames.py малює тематичну рамку, якщо своєї немає) → zip → таблиця символів → запис у catalog.json → оновити Конструктор (SLOTS) і архів slot-spin-plan.
- Поля картки: `guide` — кроки «Як користуватися»; `symbols: {img, count}` — таблиця символів (файл публікується разом з index.html як `slots/<id>.webp`). Картки з `symbols` не показуються на таймлайні.
- Повний шаблон .aep (1,2 ГБ) — у GitHub Releases, тег `phone-slot-spin-v1.0.0`, файл `phone.slot.spin.v1.converted.folder.zip`; на картці `phone-slot-spin` першою кнопкою. Іван хоче, щоб для слотів великий шаблон був не потрібен — основний шлях build_slot.jsx.
- Вбудовані ігри шаблону (19 шт., Pragmatic Play): code `P01..P19`, витягнуті з PSD шаблону (`tools/slots/extract_builtin.py` → `builtin_build.py`; індекс шару PSD: слоти 1..15 → 20-слот, 16→3, 17→2, 18→1, 19→0). По 9 символів. Book of Ra / Mystic Fortune — окремі слоти, вже додані раніше.

## Hyperframes Manager (папка `manager/`)
- Програма для Windows (Python + pywebview): читає кореневий catalog.json, знаходить встановлене, ставить/оновлює одною кнопкою, «Оновити все», самооновлення. Опис — `manager/README.md`.
- Вона покладається на `downloads[].install` у публічному каталозі (генерує build.py з архівів: `cep` {src, folder, bundle_id, bundle_version} / `app` {run} / `web` {open} / `chrome` {src} / `setup` {detect} / `files` {optional}). Новий тип архіву → перевірити, що build.py визначає його правильно. Для встановлювачів .exe — поле `app_path` у інструмента site/catalog.json (шлях до exe після встановлення).
- Під час встановлення/оновлення панелі менеджер сам прибирає її стару копію з Program Files (один запит UAC; для «Оновити все» — один на всі).
- У класі Api (manager/app.py) усі поля — лише з підкресленням (`self._window` тощо): pywebview рекурсивно обходить публічні атрибути js_api, і доступ до Window з фонового потоку вішав вікно на старті.
- Червоне попередження `warn` і інструкції картки (`guide`, `models`) build.py віддає в публічний каталог (`warning`, `guide`, `models`), менеджер (з 1.0.2) показує їх кнопкою «Як користуватися» і сам розгортає після першого встановлення — тож інструкції пишемо в site/catalog.json один раз для сайту й менеджера.
- Перед запуском інших процесів менеджер чистить змінні `_PYI_*`/`_MEIPASS2` (hfm_core._clean_pyinstaller_env, з 1.0.3): інакше перезапуск після самооновлення падав з «Failed to load Python DLL …\_MEI…\python312.dll». У 1.0.0–1.0.2 ця вада є — exe при цьому вже замінено, досить запустити менеджер ще раз.
- Сповіщення: завдання Планувальника запускає exe з `--check` (див. manager/README.md); вимикач і частота — в менеджері.
- Версію CEP-плагіна менеджер звіряє з `ExtensionBundleVersion` у manifest — при релізі плагіна піднімати її в manifest.
- Новий реліз менеджера: підняти `VERSION` у `manager/hfm_core.py`, Іван збирає `manager\build_exe.bat` (або GitHub Actions → Build Hyperframes Manager → Run workflow, там і Mac) → exe у `files/manager/Hyperframes-Manager-v<версія>.exe` (перевірити, що збірка свіжа: PyInstaller CArchiveReader, вміст `app`/`ui.html`), у site/catalog.json `site.manager = {version, url, size, notes}` (+ для Mac `mac_arm64`/`mac_x64: {url,size}`) + реліз картки `hyperframes-manager`. Картка менеджера має install.kind `self` і `platforms: ["none"]` (порожній список менеджер трактує як «усі системи») — сам менеджер її не показує.
- Випущено: 1.0.0–1.0.3 (2026-12-17; 1.0.2 — інструкції з карток і перша збірка для Mac; 1.0.3 — фікс «Failed to load Python DLL» після самооновлення). Артефакти Actions звідси не качаються, Chrome блокує їх як «опасный файл» — Іван скидає їх у чат.
