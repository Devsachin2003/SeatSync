"""Verify repository-relative links and images in tracked Markdown documents."""
import re
from pathlib import Path
from urllib.parse import unquote, urlsplit

root = Path(__file__).resolve().parents[1]
docs = [root / 'README.md', *root.glob('docs/*.md'), *root.glob('evals/*.md')]
failures = []
links = 0
for doc in docs:
    for dest in re.findall(r'\]\(([^)]+)\)', doc.read_text()):
        link = urlsplit(dest)
        if link.scheme:
            continue
        links += 1
        target = (doc.parent / unquote(link.path)).resolve() if link.path else doc
        if not target.is_relative_to(root) or not target.exists():
            failures.append(f'{doc.name} -> {dest}')
        elif link.fragment and target.suffix == '.md':
            headings = re.findall(r'^#+ (.+)$', target.read_text(), re.MULTILINE)
            anchors = {re.sub(r'[^\w -]', '', title.lower()).replace(' ', '-') for title in headings}
            if unquote(link.fragment) not in anchors:
                failures.append(f'{doc.name} -> {dest}')
if failures:
    raise SystemExit('\n'.join(failures))
print(f'{links} relative links and images checked across {len(docs)} Markdown files')
