"""Scan downloaded books and generate a visual HTML bookshelf page."""

import hashlib
import re
import shutil
import zipfile
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote, urlparse
from xml.sax.saxutils import escape as xml_escape

from .web_style import THEME_STYLESHEET

BOOK_EXTENSIONS = {'.epub', '.pdf', '.html'}

_COVER_DIR = 'bookshelf_files'


def _escape_attr(value):
    return xml_escape(str(value), {'"': '&quot;'})

STYLESHEET = THEME_STYLESHEET + (
    'body{font-family:var(--font-ui);line-height:1.55;min-height:100dvh}'
    '.site-header{border-bottom:1px solid var(--border);background:var(--surface)}'
    '.header-inner{max-width:72rem;margin:0 auto;padding:2em 1.5em;'
    'display:flex;align-items:center;justify-content:space-between;gap:1.5em}'
    'h1{font-size:1.65em;line-height:1.3;margin:0 0 .3em;font-weight:600}'
    '.sub{color:var(--muted);font-size:.9em;margin:0}'
    '#theme-toggle{min-height:2.75em;border:1px solid var(--border);'
    'background:var(--surface);color:var(--text);border-radius:.35em;'
    'padding:.55em .9em;cursor:pointer;white-space:nowrap}'
    '#theme-toggle:hover{background:var(--control-hover)}'
    'main{max-width:72rem;margin:0 auto;padding:2em 1.5em 4em}'
    '.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(10rem,11.5rem));'
    'justify-content:start;gap:1.5em}'
    '.card{height:100%;background:var(--surface);border:1px solid var(--border);'
    'border-radius:.4em;overflow:hidden;display:flex;flex-direction:column;'
    'text-decoration:none;color:inherit;transition:border-color .16s,background .16s}'
    '.card:hover{border-color:var(--accent);background:var(--accent-soft)}'
    '.cover{aspect-ratio:2/3;background:var(--surface-muted);'
    'display:flex;align-items:center;justify-content:center;overflow:hidden;'
    'border-bottom:1px solid var(--border)}'
    '.cover img{width:100%;height:100%;object-fit:contain;display:block}'
    '.placeholder{width:78%;height:84%;border:1px solid var(--border);'
    'display:flex;flex-direction:column;align-items:center;justify-content:center;'
    'gap:.75em;color:var(--muted);font-family:var(--font-reading);'
    'font-size:.88em;text-align:center;line-height:1.5;padding:1em}'
    '.placeholder span{font-family:var(--font-ui);font-size:.72em;letter-spacing:.08em}'
    '.info{padding:.85em;flex:1;display:flex;flex-direction:column;gap:.35em}'
    '.title{font-size:.94em;font-weight:600;line-height:1.45;overflow-wrap:anywhere}'
    '.author{font-size:.8em;color:var(--muted);overflow-wrap:anywhere}'
    '.meta{display:flex;align-items:center;gap:.5em;margin-top:auto;padding-top:.45em;'
    'font-size:.72em;color:var(--muted)}'
    '.format{letter-spacing:.06em}'
    '.size{margin-left:auto;font-variant-numeric:tabular-nums}'
    '.empty{grid-column:1/-1;text-align:center;color:var(--muted);padding:5em 1em}'
    '.empty p{margin:0}'
    '@media (max-width:600px){'
    '.header-inner{padding:1.5em 1em}'
    'h1{font-size:1.4em}'
    'main{padding:1.25em 1em 3em}'
    '.grid{grid-template-columns:repeat(2,minmax(0,1fr));gap:1em}'
    '}'
)

PAGE_HTML = """\
<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8"/>
<meta name="viewport" content="width=device-width, initial-scale=1"/>
<title>书架 · EbookHack</title>
<script>
(function(){{var saved=localStorage.getItem('eb-theme');var dark=saved?saved==='dark':window.matchMedia('(prefers-color-scheme:dark)').matches;if(dark)document.documentElement.classList.add('dark');}})();
</script>
<style>
{stylesheet}
</style>
</head>
<body>
<header class="site-header">
  <div class="header-inner">
    <div>
      <h1>我的书架</h1>
      <p class="sub">共 {count} 本书 · 由 EbookHack 生成</p>
    </div>
    <button id="theme-toggle" type="button" aria-label="切换到深色模式">深色</button>
  </div>
</header>
<main id="library">
  <div class="grid">
  {cards}
  </div>
</main>
<script>
(function(){{
  var root=document.documentElement;
  var button=document.getElementById('theme-toggle');
  function updateLabel(){{
    var dark=root.classList.contains('dark');
    button.textContent=dark?'浅色':'深色';
    button.setAttribute('aria-label',dark?'切换到浅色模式':'切换到深色模式');
  }}
  button.onclick=function(){{
    var dark=root.classList.toggle('dark');
    localStorage.setItem('eb-theme',dark?'dark':'light');
    updateLabel();
  }};
  updateLabel();
}})();
</script>
</body>
</html>
"""

CARD_HTML = """\
<a class="card" href="{href}" target="_blank" rel="noopener" title="{title_attr}">
  <div class="cover">{cover_html}</div>
  <div class="info">
    <div class="title">{title}</div>
    <div class="author">{author}</div>
    <div class="meta">
      <span class="format">{format_label}</span>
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


class _HtmlMetadataParser(HTMLParser):
    """Read the small metadata contract emitted by :class:`HtmlPublisher`."""

    def __init__(self):
        super().__init__()
        self.in_title = False
        self.title_parts = []
        self.metadata = {}
        self.is_reader = False
        self.first_image = None

    def handle_starttag(self, tag, attrs):
        tag = tag.lower()
        if tag == 'title':
            self.in_title = True
        elif tag == 'meta':
            attributes = dict(attrs)
            name = attributes.get('name', '').lower()
            if name in {'author', 'cover'} and attributes.get('content'):
                self.metadata[name] = attributes['content'].strip()
        elif tag == 'div':
            attributes = dict(attrs)
            classes = attributes.get('class', '').split()
            self.is_reader = self.is_reader or 'titlepage' in classes
        elif tag == 'img' and self.first_image is None:
            self.first_image = dict(attrs).get('src')

    def handle_endtag(self, tag):
        if tag.lower() == 'title':
            self.in_title = False

    def handle_data(self, data):
        if self.in_title:
            self.title_parts.append(data)

    @property
    def title(self):
        return ''.join(self.title_parts).strip()


def _local_html_asset(html_path, reference):
    """Resolve a relative asset without allowing it to leave the book folder."""
    parsed = urlparse(reference)
    if parsed.scheme or parsed.netloc:
        return None
    book_dir = html_path.parent.resolve()
    asset = (book_dir / unquote(parsed.path)).resolve()
    try:
        asset.relative_to(book_dir)
    except ValueError:
        return None
    return asset if asset.is_file() else None


def _extract_html_meta(path):
    """Extract title, author, and an explicitly declared local cover."""
    meta = {
        'title': path.stem,
        'author': '参见书籍',
        'format': 'HTML',
        'path': str(path),
        'size': path.stat().st_size,
    }
    try:
        parser = _HtmlMetadataParser()
        parser.feed(path.read_text(encoding='utf-8'))
        meta['title'] = parser.title or meta['title']
        meta['author'] = parser.metadata.get('author') or meta['author']

        cover_ref = parser.metadata.get('cover')
        if cover_ref:
            cover_path = _local_html_asset(path, cover_ref)
            if cover_path:
                meta['cover_source'] = ('file', str(cover_path))
        elif parser.is_reader and parser.first_image:
            # Older EbookHack readers did not declare a cover, but their first
            # document image follows the same cover rule as current exports.
            cover_path = _local_html_asset(path, parser.first_image)
            if cover_path:
                meta['cover_source'] = ('file', str(cover_path))
    except Exception:
        pass

    # Compatibility for older exports: accept only an image actually named
    # "cover".  Guessing the first image can put a random illustration on a book.
    if 'cover_source' not in meta:
        images_dir = path.parent / 'images'
        if images_dir.is_dir():
            cover = next(
                (
                    item for item in sorted(images_dir.iterdir())
                    if item.is_file()
                    and item.stem.lower() == 'cover'
                    and item.suffix.lower() in {'.jpg', '.jpeg', '.png', '.webp', '.gif'}
                ),
                None,
            )
            if cover:
                meta['cover_source'] = ('file', str(cover))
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
    for book in books:
        cover_filename = _materialize_cover(book, covers_dir)
        cards.append(_render_card(book, cover_filename, covers_dir.name))
    cards_html = '\n'.join(cards) or (
        '<div class="empty" role="status"><p>书架还是空的。</p></div>'
    )

    html = PAGE_HTML.format(
        stylesheet=STYLESHEET,
        count=len(books),
        cards=cards_html,
    )
    output_path.write_text(html, encoding='utf-8')
    return output_path


def _materialize_cover(book, covers_dir):
    """Ensure a cover image exists in *covers_dir* and return its filename.

    Returns ``None`` if no cover could be produced.
    """
    source = book.get('cover_source')
    if not source:
        return None

    kind = source[0]
    if kind == 'epub':
        return _extract_epub_cover(
            source[1], source[2], _cover_cache_stem(book), covers_dir,
        )
    elif kind == 'file':
        return _copy_file_cover(
            source[1], _cover_cache_stem(book), covers_dir,
        )
    return None


def _cover_cache_stem(book):
    """Return a stable cache key that cannot change when cards are reordered."""
    path = str(Path(book['path']).resolve()).encode('utf-8')
    return hashlib.sha256(path).hexdigest()[:16]


def _extract_epub_cover(epub_path, cover_href, cache_stem, covers_dir):
    """Extract a cover image from an EPUB and save it to *covers_dir*."""
    try:
        with zipfile.ZipFile(epub_path, 'r') as zf:
            for name in zf.namelist():
                if name == cover_href or name.endswith('/' + cover_href):
                    suffix = Path(name).suffix.lower() or '.jpg'
                    dest_name = f'cover-{cache_stem}{suffix}'
                    dest = covers_dir / dest_name
                    dest.write_bytes(zf.read(name))
                    return dest_name
            return None
    except Exception:
        return None


def _copy_file_cover(src_path, cache_stem, covers_dir):
    """Copy a cover image from the filesystem into *covers_dir*."""
    src = Path(src_path)
    if not src.is_file():
        return None
    suffix = src.suffix.lower() or '.jpg'
    dest_name = f'cover-{cache_stem}{suffix}'
    dest = covers_dir / dest_name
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
            f'<img src="{_escape_attr(covers_dir_name)}/{_escape_attr(cover_filename)}" '
            f'alt="《{_escape_attr(title)}》封面" loading="lazy"/>'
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
        href=_escape_attr(href),
        title_attr=_escape_attr(title),
        cover_html=cover_html,
        title=xml_escape(title),
        author=xml_escape(author),
        format_label=fmt.upper(),
        size_label=display_size(book['size']),
    )
