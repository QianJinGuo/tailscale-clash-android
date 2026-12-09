#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
ui_find.py — 在 uiautomator 导出的界面树里按文字找控件, 输出它的中心坐标。配合 adb 用:

    adb -s <序列号> shell uiautomator dump /sdcard/ui.xml
    adb -s <序列号> exec-out cat /sdcard/ui.xml | python3 ui_find.py 保存
    adb -s <序列号> shell input tap <x> <y>       # 用上一行给出的中心坐标

用法:
    python3 ui_find.py <文字> [文件]        精确匹配 text 或 content-desc (默认从标准输入读 XML)
    python3 ui_find.py -c <片段> [文件]     包含即可, 不区分大小写
    python3 ui_find.py --all [文件]         列出所有带文字的控件

每行输出: 中心坐标 | text | content-desc | 是否可点击 | bounds
同名的控件可能有多个 (例如列表里的多行), 看清 bounds 再点, 不要盲点第一个。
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
        print('界面树解析失败 (%s): 锁屏、界面正在切换或系统不允许导出时会出现, 稍后重试' % e)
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
        print('没有找到%s: %r' % ('包含' if contains else '', query))
        sys.exit(1)


if __name__ == '__main__':
    main()
