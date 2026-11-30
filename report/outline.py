import json
import sys

import pymupdf

doc = pymupdf.open(sys.argv[1])
toc = [{"level": level, "title": title, "page": page} for level, title, page in doc.get_toc()]
print(json.dumps(toc))
