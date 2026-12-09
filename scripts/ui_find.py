"""
ui_find.py — find a control by text in a uiautomator UI dump and print its center coordinates.
Pairs with adb:

    adb -s <serial> shell uiautomator dump /sdcard/ui.xml
    adb -s <serial> exec-out cat /sdcard/ui.xml | python3 ui_find.py Save
    adb -s <serial> shell input tap <x> <y>       # use the center printed by the previous line

Usage:
    python3 ui_find.py <text> [file]        exact match on text or content-desc (stdin XML by default)
    python3 ui_find.py -c <fragment> [file] substring match, case-insensitive
    python3 ui_find.py --all [file]         list every control that has text

Each line: center-x center-y | text | content-desc | clickable | bounds
The same text can appear on several controls (e.g. list rows); check bounds before tapping — never blind-tap the first hit.
"""
import re
import sys
import xml.etree.ElementTree as ET


def main():
    args = sys.argv[1:]
    contains = False
    listing = False
    if args and args[0] == '-c':
        contains = True
        args = args[1:]
    if args and args[0] == '--all':
        listing = True
        args = args[1:]
    query = args[0] if args else None
    if not listing and query is None:
        sys.stderr.write(__doc__)
        sys.exit(2)
    if len(args) > (0 if listing else 1):
        with open(args[-1], 'rb') as f:
            data = f.read()
    else:
        data = sys.stdin.buffer.read()

    try:
        root = ET.fromstring(data)
    except ET.ParseError as e:
        print('failed to parse the UI tree (%s): this happens on a lock screen, mid-transition, or when the system refuses the dump; retry shortly' % e)
        sys.exit(1)

    found = 0
    for node in root.iter('node'):
        text = node.get('text') or ''
        desc = node.get('content-desc') or ''
        hit = listing or ((query.lower() in text.lower() or query.lower() in desc.lower()) if contains
                          else (query == text or query == desc))
        if not hit or (listing and not text and not desc):
            continue
        m = re.match(r'\[(\d+),(\d+)\]\[(\d+),(\d+)\]', node.get('bounds') or '')
        if not m:
            continue
        x1, y1, x2, y2 = map(int, m.groups())
        print('%d %d | text=%r | desc=%r | clickable=%s | bounds=[%d,%d][%d,%d]' % (
            (x1 + x2) // 2, (y1 + y2) // 2, text, desc, node.get('clickable'), x1, y1, x2, y2))
        found += 1
    if not found:
        print('not found%s: %r' % (' (substring)' if contains else '', query))
        sys.exit(1)


if __name__ == '__main__':
    main()
