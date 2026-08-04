"""Scan downloaded books and generate a visual HTML bookshelf page."""

import re
import shutil
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET
from xml.sax.saxutils import escape as xml_escape


BOOK_EXTENSIONS = {'.epub', '.pdf', '.html'}

_COVER_DIR = 'bookshelf_files'

STYLESHEET = (
    ':root{'
    '--bg:#f5f2ed;--card-bg:#fffefb;--text:#3d3629;--muted:#8b8478;'
    '--border:#e0d8cc;--accent:#8b6f4e;--accent-hover:#6b5438;'
    '--epub:#4a8c6f;--pdf:#c75b4a;--html:#5b7fad;'
    '--shadow:0 2px 12px rgba(60,40,20,.08);'
    '--shadow-hover:0 6px 24px rgba(60,40,20,.16);'
    '--radius:.6em;'
    '}'
    'html.dark{'
    '--bg:#1a1814;--card-bg:#25231e;--text:#d8d2c7;--muted:#8b8478;'
    '--border:#3d382c;--accent:#c4a97a;--accent-hover:#d9c094;'
    '--epub:#5fad87;--pdf:#e07b6f;--html:#7fa0dd;'
    '--shadow:0 2px 12px rgba(0,0,0,.25);'
    '--shadow-hover:0 6px 24px rgba(0,0,0,.45);'
    '}'
    '*,*::before,*::after{box-sizing:border-box}'
    'html,body{margin:0;padding:0}'
    'body{'
    'font-family:"Microsoft YaHei","PingFang SC","Noto Sans CJK SC",sans-serif;'
    'line-height:1.6;color:var(--text);background:var(--bg);'
    'min-height:100vh;'
    '}'
    'header{'
    'text-align:center;padding:2.5em 1.5em 1.5em;'
    'border-bottom:1px solid var(--border);margin-bottom:2em;'
    '}'
    'header h1{font-size:1.8em;margin:0 0 .3em;font-weight:600}'
    'header .sub{color:var(--muted);font-size:.9em}'
    '#theme-toggle{position:fixed;top:1em;right:1em;z-index:10;'
    'border:1px solid var(--border);background:var(--card-bg);'
    'color:var(--text);border-radius:2em;padding:.4em 1em;'
    'cursor:pointer;font-size:.9em;box-shadow:var(--shadow)}'
    '#theme-toggle:hover{box-shadow:var(--shadow-hover)}'
    '.grid{'
    'display:grid;'
    'grid-template-columns:repeat(auto-fill,minmax(180px,1fr));'
    'gap:1.8em;padding:0 1.8em 3em;max-width:1200px;margin:0 auto;'
    '}'
    '.card{'
    'background:var(--card-bg);border:1px solid var(--border);'
    'border-radius:var(--radius);overflow:hidden;'
    'box-shadow:var(--shadow);transition:transform .2s,box-shadow .2s;'
    'cursor:pointer;display:flex;flex-direction:column;'
    'text-decoration:none;color:inherit;'
    '}'
    '.card:hover{transform:translateY(-4px);box-shadow:var(--shadow-hover)}'
    '.card .cover{'
    'aspect-ratio:3/4;background:var(--border);'
    'display:flex;align-items:center;justify-content:center;'
    'overflow:hidden;position:relative;'
    '}'
    '.card .cover img{width:100%;height:100%;object-fit:cover}'
    '.card .cover .placeholder{'
    'color:var(--muted);font-size:.85em;text-align:center;'
    'line-height:1.4;padding:1em;'
    '}'
    '.card .info{padding:.9em .85em .85em;flex:1;display:flex;flex-direction:column}'
    '.card .info .title{'
    'font-size:.92em;font-weight:600;line-height:1.4;'
    'display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;'
    'overflow:hidden;margin-bottom:.35em;'
    '}'
    '.card .info .author{font-size:.8em;color:var(--muted);margin-bottom:.5em;'
    'white-space:nowrap;overflow:hidden;text-overflow:ellipsis}'
    '.card .info .meta{display:flex;gap:.4em;align-items:center;margin-top:auto}'
    '.card .badge{'
    'font-size:.72em;padding:.15em .5em;border-radius:.3em;'
    'color:#fff;font-weight:600;letter-spacing:.03em;'
    '}'
    '.badge.epub{background:var(--epub)}'
    '.badge.pdf{background:var(--pdf)}'
    '.badge.html{background:var(--html)}'
    '.card .size{font-size:.75em;color:var(--muted);margin-left:auto}'
    '.empty{text-align:center;color:var(--muted);padding:4em 1.5em}'
    '.empty p{font-size:1.1em}'
    '@media (max-width:600px){'
    '.grid{grid-template-columns:repeat(auto-fill,minmax(140px,1fr));gap:1em;padding:0 1em 2em}'
    'header{padding:2em 1em 1em}'
    'header h1{font-size:1.4em}'
    '}'
)

PAGE_HTML = """\
<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8"/>
<meta name="viewport" content="width=device-width, initial-scale=1"/>
<title>书架 · EbookHack</title>
<style>
{stylesheet}
</style>
</head>
<body>
<button id="theme-toggle" title="夜晚模式">🌙</button>
<header>
  <h1>📚 我的书架</h1>
  <p class="sub">共 {count} 本书 · 由 EbookHack 生成</p>
</header>
<div class="grid">
{cards}
</div>
<script>
(function(){{
  var root=document.documentElement;
  if(localStorage.getItem('eb-theme')==='dark')root.classList.add('dark');
  document.getElementById('theme-toggle').onclick=function(){{
    var dark=root.classList.toggle('dark');
    localStorage.setItem('eb-theme',dark?'dark':'light');
  }};
}})();
</script>
</body>
</html>
"""

CARD_HTML = """\
<a class="card" href="{href}" target="_blank" title="{title_attr}">
  <div class="cover">{cover_html}</div>
  <div class="info">
    <div class="title">{title}</div>
    <div class="author">{author}</div>
    <div class="meta">
      <span class="badge {format_class}">{format_label}</span>
      <span class="size">{size_label}</span>
    </div>
  </div>
</a>
"""


def display_size(size):
    """Human-readable file size label."""
    value = float(size)
    for unit in ('B', 'KB', 'MB', 'GB'):
        if value < 1024 or unit == 'GB':
            if unit == 'B':
                return f'{value:.0f} {unit}'
            return f'{value:.1f} {unit}'
        value /= 1024


def scan_books(directory):
    """Return a list of book metadata dicts found under *directory*.

    Each dict has keys: ``title``, ``author``, ``format``, ``path`` (str),
    ``size`` (bytes), and optionally ``cover_source`` for cover extraction.
    """
    books = []
    dir_path = Path(directory).resolve()
    if not dir_path.is_dir():
        return books

    for path in sorted(dir_path.rglob('*')):
        if not path.is_file():
            continue
        suffix = path.suffix.lower()
        if suffix not in BOOK_EXTENSIONS:
            continue
        meta = _extract_metadata(path)
        if meta:
            books.append(meta)
    return books


def _extract_metadata(path):
    """Dispatch to the right extractor based on extension."""
    suffix = path.suffix.lower()
    try:
        if suffix == '.epub':
            return _extract_epub_meta(path)
        elif suffix == '.html':
            return _extract_html_meta(path)
        else:
            return _extract_pdf_meta(path)
    except Exception:
        return {
            'title': path.stem,
            'author': '未知',
            'format': suffix.lstrip('.').upper(),
            'path': str(path),
            'size': path.stat().st_size,
        }


def _extract_epub_meta(path):
    """Extract title, author, and cover reference from an EPUB ZIP."""
    meta = {
        'title': path.stem,
        'author': '未知作者',
        'format': 'EPUB',
        'path': str(path),
        'size': path.stat().st_size,
    }
    try:
        with zipfile.ZipFile(path, 'r') as zf:
            opf_name = None
            for name in zf.namelist():
                if name.endswith('.opf'):
                    opf_name = name
                    break
            if not opf_name:
                return meta

            opf_text = zf.read(opf_name).decode('utf-8')
            meta['title'] = _extract_text(opf_text, 'title') or meta['title']
            meta['author'] = _extract_text(opf_text, 'creator') or meta['author']

            # Locate cover image item via regex on the OPF text
            cover_href = _find_cover_href(opf_text)
            if cover_href:
                meta['cover_source'] = ('epub', str(path), cover_href)
    except Exception:
        pass
    return meta


def _find_cover_href(opf_text):
    """Extract the href of the cover-image <item> from OPF XML text."""
    # Match <item ... properties="...cover-image..." ... href="X" ... />
    pattern = re.compile(
        r'<item\s[^>]*\bproperties\s*=\s*"[^"]*\bcover-image\b[^"]*"[^>]*\bhref\s*=\s*"([^"]*)"',
        re.DOTALL,
    )
    match = pattern.search(opf_text)
    if match:
        return match.group(1)
    # Also try reversed attribute order
    pattern2 = re.compile(
        r'<item\s[^>]*\bhref\s*=\s*"([^"]*)"[^>]*\bproperties\s*=\s*"[^"]*\bcover-image\b[^"]*"',
        re.DOTALL,
    )
    match2 = pattern2.search(opf_text)
    if match2:
        return match2.group(1)
    return None


def _extract_html_meta(path):
    """Extract title and locate nearby cover image for HTML books."""
    meta = {
        'title': path.stem,
        'author': '参见书籍',
        'format': 'HTML',
        'path': str(path),
        'size': path.stat().st_size,
    }
    try:
        text = path.read_text(encoding='utf-8')
        match = re.search(r'<title>(.*?)</title>', text)
        if match:
            meta['title'] = match.group(1).strip()
    except Exception:
        pass

    # Look for first image in sibling images/ directory
    images_dir = path.parent / 'images'
    if images_dir.is_dir():
        for ext in ('.jpg', '.jpeg', '.png', '.webp', '.gif'):
            candidates = sorted(images_dir.glob(f'*{ext}'))
            if candidates:
                meta['cover_source'] = ('file', str(candidates[0]))
                break
    return meta


def _extract_pdf_meta(path):
    """Return basic metadata for a PDF (no cover extraction)."""
    return {
        'title': path.stem,
        'author': '未知',
        'format': 'PDF',
        'path': str(path),
        'size': path.stat().st_size,
    }


def _extract_text(xml_string, dc_element):
    """Extract text from a Dublin Core element in OPF XML using regex.

    Handles both ``<dc:title>...</dc:title>`` and
    ``<dc:title>...<opf:meta ...>...</dc:title>`` patterns.
    """
    pattern = re.compile(
        rf'<dc:{dc_element}[^>]*>(.*?)</dc:{dc_element}>',
        re.DOTALL,
    )
    match = pattern.search(xml_string)
    if not match:
        return None
    # Strip any nested XML tags (e.g. opf:meta refinements)
    text = re.sub(r'<[^>]+>', '', match.group(1))
    return text.strip() or None


def generate_bookshelf(books, output_path, source_dir=None):
    """Write a self-contained HTML bookshelf page.

    *books* is a list of metadata dicts from :func:`scan_books`.
    *output_path* is where the HTML file is written.

    Cover images from EPUBs are extracted and file-based covers are copied
    into a ``bookshelf_files/`` directory alongside the output HTML.
    """
    output_path = Path(output_path).resolve()
    output_path.parent.mkdir(parents=True, exist_ok=True)
    covers_dir = output_path.parent / _COVER_DIR
    covers_dir.mkdir(parents=True, exist_ok=True)

    cards = []
    for index, book in enumerate(books):
        cover_filename = _materialize_cover(book, index, covers_dir)
        cards.append(_render_card(book, cover_filename, covers_dir.name))

    html = PAGE_HTML.format(
        stylesheet=STYLESHEET,
        count=len(books),
        cards='\n'.join(cards),
    )
    output_path.write_text(html, encoding='utf-8')
    return output_path


def _materialize_cover(book, index, covers_dir):
    """Ensure a cover image exists in *covers_dir* and return its filename.

    Returns ``None`` if no cover could be produced.
    """
    source = book.get('cover_source')
    if not source:
        return None

    kind = source[0]
    if kind == 'epub':
        return _extract_epub_cover(source[1], source[2], index, covers_dir)
    elif kind == 'file':
        return _copy_file_cover(source[1], index, covers_dir)
    return None


def _extract_epub_cover(epub_path, cover_href, index, covers_dir):
    """Extract a cover image from an EPUB and save it to *covers_dir*."""
    try:
        with zipfile.ZipFile(epub_path, 'r') as zf:
            for name in zf.namelist():
                if name == cover_href or name.endswith('/' + cover_href):
                    suffix = Path(name).suffix.lower() or '.jpg'
                    dest_name = f'cover_{index}{suffix}'
                    dest = covers_dir / dest_name
                    if not dest.exists():
                        dest.write_bytes(zf.read(name))
                    return dest_name
            return None
    except Exception:
        return None


def _copy_file_cover(src_path, index, covers_dir):
    """Copy a cover image from the filesystem into *covers_dir*."""
    src = Path(src_path)
    if not src.is_file():
        return None
    suffix = src.suffix.lower() or '.jpg'
    dest_name = f'cover_{index}{suffix}'
    dest = covers_dir / dest_name
    if not dest.exists():
        shutil.copyfile(src, dest)
    return dest_name


def _render_card(book, cover_filename, covers_dir_name):
    """Render a single book card as HTML."""
    title = book['title']
    author = book['author']
    fmt = book['format'].lower()
    path = book['path']

    if cover_filename:
        cover_html = (
            f'<img src="{covers_dir_name}/{xml_escape(cover_filename)}" '
            f'alt="{xml_escape(title)}" loading="lazy"/>'
        )
    else:
        display_title = title[:20] + '…' if len(title) > 20 else title
        cover_html = (
            f'<div class="placeholder">'
            f'{xml_escape(display_title)}<br/>'
            f'<span style="font-size:.75em">{xml_escape(fmt.upper())}</span>'
            f'</div>'
        )

    try:
        href = Path(path).resolve().as_uri()
    except Exception:
        href = path

    return CARD_HTML.format(
        href=xml_escape(href),
        title_attr=xml_escape(title),
        cover_html=cover_html,
        title=xml_escape(title),
        author=xml_escape(author),
        format_class=fmt,
        format_label=fmt.upper(),
        size_label=display_size(book['size']),
    )
