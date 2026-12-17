# Hyperframes Manager

Програма для Windows: показує всі плагіни й програми Hyperframes з `catalog.json`,
знаходить уже встановлені, ставить і оновлює їх однією кнопкою, а також оновлює сама себе.

- `hfm_core.py` — логіка (каталог, пошук встановленого, встановлення, оновлення, видалення).
- `app.py` — вікно (pywebview), `ui.html` — інтерфейс.
- `build_exe.bat` — збирає `dist\Hyperframes-Manager.exe` (потрібен Python 3.10+).

Куди ставить:
- панелі CEP → `%APPDATA%\Adobe\CEP\extensions\<папка>` + PlayerDebugMode для CSXS 9–14;
- програми (zip з exe) → `%LOCALAPPDATA%\Programs\Hyperframes\<id>` + ярлик у меню «Пуск»;
- встановлювачі (.exe) → запускає, перевіряє за `install.detect`;
- веб-інструменти → `%LOCALAPPDATA%\Hyperframes\Tools`, розширення Chrome → `%LOCALAPPDATA%\Hyperframes\Chrome`;
- скрипти й шаблони → `Документи\Hyperframes\<назва>`.

Стан: `%LOCALAPPDATA%\Hyperframes\Manager\state.json`.
Самооновлення: блок `manager: {version, url, size, notes}` у кореневому catalog.json;
`url` — на github.com. Нова версія: підняти `VERSION` у `hfm_core.py`, зібрати, викласти exe
у `files/manager/`, оновити `site.manager` у `site/catalog.json`.

Сповіщення (коли менеджер закритий):
- при запуску exe реєструє себе для сповіщень Windows (ярлик у «Пуск» з AppUserModelID `Hyperframes.Manager`,
  посилання `hfmanager://`) і створює завдання Планувальника «Hyperframes Manager - оновлення»;
- завдання раз на N годин запускає `Hyperframes-Manager.exe --check`: без вікна перевіряє каталог і показує
  сповіщення лише про нові версії (запам'ятовує, про що вже сповіщав, у state.json → `notified`);
- вимикач і частота — кнопка з дзвіночком у менеджері; вимкнення видаляє завдання.
