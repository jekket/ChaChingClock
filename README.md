# ChaChing Clock

A time tracker for freelancers with a Windows 98 look, a pomodoro timer and a money counter that ticks up while you work.

![ChaChing Clock main window](docs/screenshot2.png)

It is one Python file. No packages to install, no account, no internet. Your data stays in a plain JSON file next to the script.

## What it does

- **Track time per project.** Pick a project, type what you are working on, press Start (or Ctrl+Enter). Every project has a client, a type, an hourly rate and its own colour and pattern.
- **Calendar that fills up.** Each day is a little aquarium that fills with the colour of the projects you worked on. Hover a day and press the faint "+" to add time by hand, or double-click a day to see, edit or delete its entries.
- **Live money counter.** Shows what you earned today, this week, this month or on the current project, counting up every second. A single entry can have its own rate, or 0 for "not billable".
- **Advance payments and prepaid money.** Record money a client paid up front, for one project or for a whole client (shared across all of that client's projects). The app works out how many hours are already paid for and how much is still open. A "Minus prepaid" checkbox lets the money counter start below zero and climb as you work through the prepaid hours.
- **Pomodoro mode.** Work and break timers, with an option to count breaks as work time.
- **Summaries and reports.** Every week, every month and every project has a summary. Save it as PDF or Markdown, with optional extra items (for example AI tokens used) and the payments received.
- **Safe by default.** Copies of your data are kept in a `ChaChing Clock Backups` folder inside Documents. If the data file is damaged or missing, the app offers the newest backup.
- **Small screens.** On a small display, such as a 7 inch Raspberry Pi screen, the window shrinks to fit at start. Menus and dropdowns work with touch.
- **Your size.** Interface size and text size can be changed in File > Settings.

## Run it

You need Python 3.8 or newer. Nothing else.

```
python chaching_clock.py
```

On Linux, if Python says it cannot find `tkinter`:

```
sudo apt install python3-tk
```

## Make a Windows .exe

Put `build_exe.bat` and `chaching_clock.py` in the same folder and double-click `build_exe.bat`. The first run downloads PyInstaller and takes a minute or two. You get a single `ChaChingClock.exe` with the coin icon. Its data file is saved next to the exe.

## Raspberry Pi

It is plain Tkinter, so it runs on Raspberry Pi OS with `python3-tk` installed. The window-fitting and touch fixes were tested on a virtual 1024x600 and 800x480 screen, not yet on a real Pi touchscreen. Sounds use `winsound`, so they only play on Windows for now.

## Your data

| What | Where |
| --- | --- |
| Settings, projects, entries, payments | `chaching_clock.json` next to the script or exe (or `~/ChaChingClock` if that folder is read-only) |
| Backups | `Documents/ChaChing Clock Backups` |
| Errors | `chaching_clock_error.log` next to the data file |

Back up the JSON file and you have backed up everything. The `.gitignore` in this repository keeps your data, backups and logs out of Git, so you do not push your client work by accident.

## Fonts

For the full Windows 98 look, put an MS Serif `.otf` or `.ttf` file next to the script. It is loaded automatically. Fonts are not included in this repository. Help > About shows which font was found.

## Files

| File | What it is |
| --- | --- |
| `chaching_clock.py` | The whole app |
| `build_exe.bat` | One-click Windows build with PyInstaller |
| `chaching_clock.ico` | The coin icon (the app draws it itself, `python chaching_clock.py --make-icon` makes a new one) |
