# Publishing a version

The app looks at GitHub's newest *release* when somebody asks it to (`tools/update.py`). Until one is published it says so. Nothing here happens by itself.

1. `tools/version.py` has the new version (`2026.12.28`; a second one on a day is `2026.12.28.1`). The tag is the same with a `v`: `v2026.12.28`. Anything else is not understood by the app.
2. The full suite and the window test pass (`run_selftest.bat`), and `build_exe.bat` was run from a clean copy.
3. Try the `.exe` on a computer without Python: open it, make the skirt, close it, open it again.
4. On GitHub: *Releases, Draft a new release*, the tag, the text below, `SewingPatternMaker.exe` attached. Not marked as a pre-release: those are not found as the newest.
5. In the app: *Help, Look for a newer version* says "You have the newest version".

**The text of the page:**

> **Sewing Pattern Maker (version)**
>
> What is new: (three lines out of the README's change log; name the pieces to print again, if any)
>
> **To start:** download `SewingPatternMaker.exe` and open it. There is nothing to install. The program is not signed, so Windows may say "Windows protected your PC": *More info*, then
> *Run anyway*. Do that only for a file from this page. The SHA-256 of it is: (`certutil -hashfile SewingPatternMaker.exe SHA256`)
>
> Your people and patterns are in *Documents, Sewing Patterns* and stay when you replace the program.
>
> The patterns are checked by calculation. Most were not sewn yet: the app says so beside each. Sew the muslin first.
>
> Something wrong? *Help, Report a problem* makes a file you can read before you attach it to an issue here. Issues are public: leave the measurements unticked unless they matter.

A code-signing certificate would remove the warning. It costs money every year and is bought in somebody's name: open until the owner decides.
