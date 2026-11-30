"""Chromium sometimes writes a bookmark title twice ("Your introductionYour introduction").
Rewrite the outline with each title once, and set the document's metadata. Usage: fixoutline.py in.pdf"""
import os
import sys

import pymupdf

path = sys.argv[1]
doc = pymupdf.open(path)


def once(title: str) -> str:
    t = " ".join(title.split())
    half = len(t) // 2
    if len(t) % 2 == 0 and half > 0 and t[:half] == t[half:]:
        return t[:half]
    return t


toc = [[level, once(title), page] for level, title, page in doc.get_toc()]
doc.set_toc(toc)
doc.set_metadata(
    {
        "title": "Guard Desk: technical report (THA-3, BITS F471)",
        "author": "Prepared for Mohammad Uzair Khan",
        "subject": "Interview preparation: projects, requirements, fundamentals, practice",
    }
)
tmp = path + ".tmp"
doc.save(tmp, garbage=3, deflate=True)
doc.close()
os.replace(tmp, path)
print(f"outline fixed: {len(toc)} bookmarks")
