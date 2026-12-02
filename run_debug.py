import traceback
import sys

with open(r"d:\antigravity\systemqs\error.log", "w", encoding="utf-8") as f:
    try:
        f.write("Importing quick_settings...\n")
        import quick_settings
        f.write("Starting Origin Island main()...\n")
        f.flush()
        quick_settings.main()
        f.write("Exited cleanly.\n")
    except SystemExit as e:
        f.write(f"Exited with SystemExit({e.code}).\n")
    except BaseException:
        f.write("CRASHED:\n" + traceback.format_exc() + "\n")
