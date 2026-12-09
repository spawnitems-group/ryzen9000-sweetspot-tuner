"""UI translation gate (v1.1.4): every _("...") string in app_ui.py must be translated in all 9 languages, with
exactly the same {placeholders}. Run: python tests/test_i18n.py  (part of Build_Windows.bat)."""
import ast
import importlib
import os
import string
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from i18n import CODES  # noqa: E402


def ui_keys():
    keys = set()
    with open(os.path.join(ROOT, "app_ui.py"), encoding="utf-8") as f:
        tree = ast.parse(f.read())
    for n in ast.walk(tree):
        if (isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == "_" and n.args
                and isinstance(n.args[0], ast.Constant) and isinstance(n.args[0].value, str)):
            keys.add(n.args[0].value)
    return keys


def fields(s):
    return sorted(f for _t, f, _s, _c in string.Formatter().parse(s) if f)


def main():
    keys = ui_keys()
    fails = 0
    for code in CODES:
        if code == "en":
            continue
        T = importlib.import_module(f"i18n_{code}").T
        missing = [k for k in keys if k not in T]
        bad_ph = [k for k in keys if k in T and fields(k) != fields(T[k])]
        ok = not missing and not bad_ph
        fails += 0 if ok else 1
        print(f"  [{'OK' if ok else 'FAIL'}] {code}: {len(keys) - len(missing)}/{len(keys)} translated, "
              f"{len(bad_ph)} placeholder mismatches" + (f" - missing e.g. {missing[0][:60]!r}" if missing else ""))
    print("\nSUMMARY:", "ALL CHECKS PASSED" if not fails else f"{fails} LANGUAGE(S) INCOMPLETE")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
