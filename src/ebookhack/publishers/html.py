"""Chapter-split HTML publication for browser reading."""

import re
import shutil
from pathlib import Path
from xml.sax.saxutils import escape

from ..models import ChapterKind
from ..web_style import THEME_STYLESHEET
from .common import atomic_output, cover_image_name, validate_images


STYLESHEET = THEME_STYLESHEET + (
    ':root{'
    '--missing-bg:#fff6dd;--missing-border:#ae7a2c;--missing-text:#594116;'
    '--toc-width:17rem;--reader-font-size:18px;'
    '}'
    'html.dark{'
    '--missing-bg:#332b1b;--missing-border:#9b7b43;--missing-text:#ead8ad;'
    '}'
    'html{scroll-behavior:smooth}'
    'body{font-family:var(--font-reading);line-height:1.75;min-height:100dvh}'
    'h1,h2,h3{font-family:var(--font-ui);line-height:1.45;'
    'overflow-wrap:anywhere;word-break:break-word}'
    'h1{text-align:center;font-size:1.75em;margin:.4em 0}'
    'h2{text-align:center;font-size:1.45em;margin:4em 0 1.5em;'
    'scroll-margin-top:2em}'
    'h3{text-align:center;font-size:1.12em;margin:3em 0 1.25em;'
    'scroll-margin-top:2em}'
    'p{text-indent:2em;margin:.65em 0;overflow-wrap:anywhere}'
    'p.scene{text-indent:0;text-align:center;letter-spacing:1em;color:var(--muted)}'
    'img{max-width:100%;height:auto;display:block;margin:1.5em auto}'
    'html.dark main img{filter:brightness(.88)}'
    '.skip-link{position:fixed;left:1em;top:-5em;z-index:100;'
    'padding:.7em 1em;background:var(--surface);color:var(--text);'
    'border:1px solid var(--border);font-family:var(--font-ui)}'
    '.skip-link:focus{top:1em}'
    '.titlepage{min-height:calc(100dvh - 4em);display:flex;'
    'flex-direction:column;align-items:center;justify-content:center;text-align:center}'
    '.titlepage .book-cover{max-width:min(20rem,100%);max-height:54dvh;'
    'object-fit:contain;margin:0 auto 1.5em;box-shadow:0 8px 24px rgba(0,0,0,.16)}'
    '.titlepage .author{font-family:var(--font-ui);text-indent:0;'
    'margin:.5em 0 1.5em;color:var(--muted)}'
    '.titlepage .note{font-family:var(--font-ui);text-indent:0;'
    'font-size:.78em;line-height:1.7;color:var(--muted)}'
    '.missing{margin:2em auto;padding:1.2em 1.5em;max-width:34em;'
    'border:1px solid var(--missing-border);background:var(--missing-bg);'
    'color:var(--missing-text);border-radius:.35em}'
    '.missing p{text-indent:0;text-align:center;margin:.4em 0}'
    '#toc-toggle{display:none;position:fixed;top:.75em;left:.75em;z-index:40;'
    'min-width:3.25em;min-height:2.75em;border:1px solid var(--border);'
    'background:var(--surface);color:var(--text);border-radius:.35em;'
    'padding:.55em .8em;cursor:pointer;font-family:var(--font-ui)}'
    'aside.toc{position:fixed;left:0;top:0;width:var(--toc-width);'
    'height:100vh;height:100dvh;overflow-y:auto;background:var(--surface);'
    'border-right:1px solid var(--border);padding:1.25em 0;z-index:20;'
    'font-family:var(--font-ui);scrollbar-width:none;-ms-overflow-style:none;'
    'overscroll-behavior:contain}'
    'aside.toc::-webkit-scrollbar{display:none;width:0;height:0}'
    '.toc-header{display:flex;align-items:center;justify-content:space-between;'
    'gap:.75em;padding:0 1.25em .75em}'
    '.toc-heading{font-size:.82em;color:var(--muted);letter-spacing:.08em}'
    '.toc-fold-all{min-height:2.75rem;border:0;background:transparent;'
    'color:var(--muted);padding:.4em 0 .4em .6em;cursor:pointer;font-size:.82em;'
    'white-space:nowrap}'
    '.toc-fold-all:hover{color:var(--text)}'
    'aside.toc ul,aside.toc ol{list-style:none;margin:0;padding:0}'
    '.volume-toggle{position:relative;width:100%;min-height:2.75em;'
    'border:0;background:transparent;color:var(--text);text-align:left;'
    'padding:.65em 2.2em .65em 1.25em;cursor:pointer;font-weight:600}'
    '.volume-toggle::after{content:"";position:absolute;right:1.2em;top:1.05em;'
    'width:.45em;height:.45em;border-right:1.5px solid var(--muted);'
    'border-bottom:1.5px solid var(--muted);transform:rotate(45deg)}'
    '.volume.collapsed .volume-toggle::after{top:1.2em;transform:rotate(-45deg)}'
    '.volume.collapsed ol{display:none}'
    'aside.toc ol{padding:0 0 .55em}'
    'aside.toc a{display:block;padding:.55em 1.25em .55em 2.25em;'
    'color:var(--muted);text-decoration:none;font-size:.88em;line-height:1.45;'
    'overflow-wrap:anywhere}'
    'aside.toc a:hover{color:var(--text);background:var(--control-hover)}'
    '.toc-resizer{position:fixed;left:calc(var(--toc-width) - .25rem);top:0;'
    'width:.5rem;height:100vh;height:100dvh;z-index:25;cursor:col-resize;'
    'touch-action:none;background:transparent}'
    '.toc-resizer::after{content:"";position:absolute;left:.2rem;top:0;'
    'width:1px;height:100%;background:transparent}'
    '.toc-resizer:hover::after,.toc-resizer:focus-visible::after{background:var(--accent)}'
    'body.resizing-toc{cursor:col-resize;user-select:none}'
    'main{margin-left:var(--toc-width);min-width:0}'
    'main .content{width:100%;max-width:47rem;margin:0 auto;padding:2em 2em 8em;'
    'font-size:var(--reader-font-size)}'
    '.chapter{content-visibility:auto;contain-intrinsic-size:auto 80rem}'
    '.volume-entry{text-align:center;margin:2.5em 0}'
    '.volume-entry p{text-indent:0}'
    '.volume-entry a,.chapter-nav a{color:var(--accent);text-decoration:none}'
    '.volume-entry a:hover,.chapter-nav a:hover{text-decoration:underline}'
    '.chapter-nav{display:flex;justify-content:center;gap:1.25em;margin:4em 0 0;'
    'font-family:var(--font-ui)}'
    '.controls{position:fixed;right:1em;bottom:1em;display:flex;gap:.25em;'
    'background:var(--surface);border:1px solid var(--border);border-radius:.45em;'
    'padding:.25em;z-index:30;font-family:var(--font-ui);'
    'box-shadow:0 4px 16px rgba(0,0,0,.12)}'
    '.controls button{min-width:2.75em;min-height:2.75em;border:0;'
    'background:transparent;color:var(--text);padding:.55em .7em;'
    'border-radius:.3em;cursor:pointer}'
    '.controls button:hover{background:var(--control-hover)}'
    '@media (max-width:820px){'
    'aside.toc{transform:translateX(-100%);transition:transform .18s ease-out;'
    'max-width:100vw;box-shadow:8px 0 24px rgba(0,0,0,.2)}'
    'aside.toc.open{transform:translateX(0)}'
    'main{margin-left:0}'
    'main .content{padding:4.25em 1.15em calc(8em + env(safe-area-inset-bottom))}'
    '#toc-toggle{display:block}'
    '.toc-resizer{display:none}'
    '.titlepage{min-height:calc(100dvh - 8em)}'
    '}'
    '@media (max-width:420px){'
    'aside.toc{width:min(17rem,86vw)}'
    'h1{font-size:1.5em}'
    '.titlepage .book-cover{max-height:50dvh}'
    '.controls{right:.75em;bottom:calc(.75em + env(safe-area-inset-bottom))}'
    '}'
    '@media (max-height:520px) and (orientation:landscape){'
    '.titlepage{min-height:auto;padding:.5em 0 1em}'
    '.titlepage .book-cover{max-height:32dvh;margin-bottom:1em}'
    '.titlepage .author{margin:.25em 0 .75em}'
    '.controls{top:.75em;bottom:auto}'
    '}'
)

READER_SCRIPT = (
    '(function(){var root=document.documentElement;'
    'var saved=localStorage.getItem("eb-theme");'
    'var dark=saved?saved==="dark":window.matchMedia("(prefers-color-scheme:dark)").matches;'
    'if(dark)root.classList.add("dark");'
    'var size=Number(localStorage.getItem("eb-font")||18);'
    'root.style.setProperty("--reader-font-size",Math.min(24,Math.max(16,size))+"px");'
    'var width=Number(localStorage.getItem("eb-toc-width")||272);'
    'var maximum=Math.max(224,Math.min(480,window.innerWidth-400));'
    'root.style.setProperty("--toc-width",Math.min(maximum,Math.max(208,width))+"px");'
    'var toc=document.getElementById("toc");'
    'var tocButton=document.getElementById("toc-toggle");'
    'var foldAllButton=document.getElementById("toc-fold-all");'
    'var themeButton=document.getElementById("theme-toggle");'
    'var content=document.querySelector(".content");'
    'var resizer=document.getElementById("toc-resizer");'
    'var fontFrame=0;var tocWidth=width;var resizeFrame=0;var pendingWidth=tocWidth;'
    'function setToc(open){toc.classList.toggle("open",open);tocButton.setAttribute("aria-expanded",String(open));}'
    'function setTheme(dark){root.classList.toggle("dark",dark);localStorage.setItem("eb-theme",dark?"dark":"light");'
    'themeButton.textContent=dark?"浅色":"深色";themeButton.setAttribute("aria-label",dark?"切换到浅色模式":"切换到深色模式");}'
    'function changeFont(delta){size=Math.min(24,Math.max(16,size+delta));if(fontFrame)cancelAnimationFrame(fontFrame);'
    'fontFrame=requestAnimationFrame(function(){content.style.fontSize=size+"px";localStorage.setItem("eb-font",String(size));fontFrame=0;});}'
    'function maximumTocWidth(){return Math.max(224,Math.min(480,window.innerWidth-400));}'
    'function applyTocWidth(value,persist){tocWidth=Math.min(maximumTocWidth(),Math.max(208,value));'
    'root.style.setProperty("--toc-width",tocWidth+"px");resizer.setAttribute("aria-valuemax",String(maximumTocWidth()));'
    'resizer.setAttribute("aria-valuenow",String(Math.round(tocWidth)));if(persist)localStorage.setItem("eb-toc-width",String(Math.round(tocWidth)));}'
    'function queueTocWidth(value){pendingWidth=value;if(resizeFrame)return;resizeFrame=requestAnimationFrame(function(){applyTocWidth(pendingWidth,false);resizeFrame=0;});}'
    'function finishResize(event){if(!document.body.classList.contains("resizing-toc"))return;if(resizeFrame){cancelAnimationFrame(resizeFrame);resizeFrame=0;}'
    'applyTocWidth(pendingWidth,true);document.body.classList.remove("resizing-toc");if(resizer.hasPointerCapture(event.pointerId))resizer.releasePointerCapture(event.pointerId);}'
    'function setVolumeCollapsed(item,collapsed){item.classList.toggle("collapsed",collapsed);item.querySelector(".volume-toggle").setAttribute("aria-expanded",String(!collapsed));}'
    'function updateFoldAll(){var items=Array.from(document.querySelectorAll(".volume"));var allCollapsed=items.every(function(item){return item.classList.contains("collapsed");});'
    'var allExpanded=items.every(function(item){return !item.classList.contains("collapsed");});var label=allCollapsed?"展开全部":"收起全部";'
    'foldAllButton.textContent=label;foldAllButton.setAttribute("aria-label",label);foldAllButton.setAttribute("aria-expanded",String(allExpanded));}'
    'document.querySelectorAll(".volume-toggle").forEach(function(button){button.addEventListener("click",function(){var item=button.parentElement;setVolumeCollapsed(item,!item.classList.contains("collapsed"));updateFoldAll();});});'
    'foldAllButton.addEventListener("click",function(){var items=Array.from(document.querySelectorAll(".volume"));var collapse=!items.every(function(item){return item.classList.contains("collapsed");});'
    'items.forEach(function(item){setVolumeCollapsed(item,collapse);});updateFoldAll();});'
    'document.querySelectorAll(".toc a").forEach(function(link){link.addEventListener("click",function(){setToc(false);});});'
    'tocButton.addEventListener("click",function(){setToc(!toc.classList.contains("open"));});'
    'document.querySelector("[data-font=smaller]").addEventListener("click",function(){changeFont(-1);});'
    'document.querySelector("[data-font=larger]").addEventListener("click",function(){changeFont(1);});'
    'resizer.addEventListener("pointerdown",function(event){if(event.button!==0)return;pendingWidth=event.clientX;document.body.classList.add("resizing-toc");resizer.setPointerCapture(event.pointerId);queueTocWidth(pendingWidth);});'
    'resizer.addEventListener("pointermove",function(event){if(document.body.classList.contains("resizing-toc"))queueTocWidth(event.clientX);});'
    'resizer.addEventListener("pointerup",finishResize);resizer.addEventListener("pointercancel",finishResize);'
    'resizer.addEventListener("keydown",function(event){var next=tocWidth;if(event.key==="ArrowLeft")next-=16;else if(event.key==="ArrowRight")next+=16;'
    'else if(event.key==="Home")next=208;else if(event.key==="End")next=maximumTocWidth();else return;event.preventDefault();applyTocWidth(next,true);});'
    'themeButton.addEventListener("click",function(){setTheme(!root.classList.contains("dark"));});'
    'document.addEventListener("keydown",function(event){if(event.key==="Escape")setToc(false);});'
    'window.addEventListener("resize",function(){applyTocWidth(tocWidth,false);});applyTocWidth(tocWidth,false);updateFoldAll();setTheme(root.classList.contains("dark"));})();'
)


def _escape_attr(value):
    return escape(str(value), {'"': '&quot;'})


class HtmlPublisher:
    """Write a downloaded :class:`Book` as a chapter-split HTML package."""

    def __init__(self, control=None):
        self.control = control

    def _checkpoint(self):
        if self.control is not None:
            self.control.checkpoint()

    def publish(self, book, output_path, image_dir, on_progress=None):
        self._checkpoint()
        output_path = Path(output_path).resolve()
        image_dir = Path(image_dir)
        validate_images(book, image_dir, 'HTML')

        package_dir = output_path.parent
        assets_dir = package_dir / 'assets'
        chapters_dir = package_dir / 'chapters'
        images_dir = package_dir / 'images'
        assets_dir.mkdir(parents=True, exist_ok=True)
        chapters_dir.mkdir(parents=True, exist_ok=True)
        images_dir.mkdir(parents=True, exist_ok=True)

        image_names = book.image_names()
        for index, name in enumerate(image_names):
            self._checkpoint()
            if on_progress:
                on_progress(index + 1, len(image_names))
            target = images_dir / name
            if not target.exists():
                shutil.copyfile(image_dir / name, target)

        for stale in package_dir.glob('volume_*.html'):
            if stale.is_file():
                stale.unlink()
        for stale in chapters_dir.glob('chapter_*.html'):
            if stale.is_file():
                stale.unlink()

        (assets_dir / 'reader.css').write_text(STYLESHEET, encoding='utf-8')
        (assets_dir / 'reader.js').write_text(READER_SCRIPT, encoding='utf-8')

        chapter_files = self._chapter_files(book)
        for volume_index, volume in enumerate(book.volumes):
            for chapter_index, _ in enumerate(volume.chapters):
                file_name = chapter_files[(volume_index, chapter_index)]
                body = self._document(
                    book, (volume_index, chapter_index),
                    chapter_files, output_path.name, depth=1,
                )
                with atomic_output(chapters_dir / file_name) as temporary:
                    temporary.write_text(body, encoding='utf-8')

        body = self._document(
            book, 'index', chapter_files, output_path.name, depth=0,
        )
        with atomic_output(output_path) as temporary:
            temporary.write_text(body, encoding='utf-8')
        return output_path

    @staticmethod
    def _chapter_files(book):
        volume_width = max(3, len(str(max(1, len(book.volumes)))))
        largest_volume = max((len(volume.chapters) for volume in book.volumes), default=1)
        chapter_width = max(3, len(str(max(1, largest_volume))))
        return {
            (volume_index, chapter_index): (
                f'chapter_{volume_index + 1:0{volume_width}d}_'
                f'{chapter_index + 1:0{chapter_width}d}.html'
            )
            for volume_index, volume in enumerate(book.volumes)
            for chapter_index, _ in enumerate(volume.chapters)
        }

    def _document(self, book, current, chapter_files, index_name, depth):
        prefix = '../' if depth else ''
        cover_name = cover_image_name(book)
        cover_meta = (
            f'<meta name="cover" content="{prefix}images/{_escape_attr(cover_name)}"/>'
            if cover_name else ''
        )
        return (
            '<!DOCTYPE html>\n<html lang="zh-CN"><head><meta charset="utf-8"/>'
            '<meta name="viewport" content="width=device-width, initial-scale=1"/>'
            f'<meta name="author" content="{_escape_attr(book.author)}"/>{cover_meta}'
            f'<meta name="ebookhack-role" content="{"book" if current == "index" else "chapter"}"/>'
            f'<title>{escape(self._page_title(book, current))}</title>'
            f'<link rel="stylesheet" href="{prefix}assets/reader.css"/>'
            f'<script src="{prefix}assets/reader.js" defer></script></head><body>'
            '<a class="skip-link" href="#book-content">跳到正文</a>'
            '<button id="toc-toggle" type="button" aria-controls="toc" '
            'aria-expanded="false">目录</button>'
            '<aside class="toc" id="toc" aria-label="书籍目录">'
            '<div class="toc-header"><div class="toc-heading">目录</div>'
            '<button class="toc-fold-all" id="toc-fold-all" type="button" '
            'aria-expanded="true">收起全部</button></div><ul>'
            f'{self._sidebar(book, chapter_files, prefix)}</ul></aside>'
            '<div class="toc-resizer" id="toc-resizer" role="separator" '
            'aria-label="调整目录宽度" aria-orientation="vertical" tabindex="0" '
            'aria-valuemin="208" aria-valuemax="480" aria-valuenow="272"></div>'
            f'<main id="book-content"><div class="content">'
            f'{self._main_html(book, current, chapter_files, index_name, prefix)}'
            '</div></main>'
            '<div class="controls" role="group" aria-label="阅读设置">'
            '<button type="button" data-font="smaller" aria-label="减小字号">小</button>'
            '<button type="button" data-font="larger" aria-label="增大字号">大</button>'
            '<button id="theme-toggle" type="button" aria-label="切换到深色模式">深色</button>'
            '</div></body></html>\n'
        )

    def _main_html(self, book, current, chapter_files, index_name, prefix):
        chapters, missing, images = book.statistics()
        missing_note = f' · {missing} 章缺失已标注' if missing else ''
        cover_name = cover_image_name(book)
        cover_html = (
            f'<img class="book-cover" src="images/{_escape_attr(cover_name)}" '
            f'alt="《{_escape_attr(book.title)}》封面"/>'
        ) if cover_name and not prefix else ''
        if current == 'index':
            main = [
                '<div class="titlepage">',
                cover_html,
                f'<h1>{escape(book.title)}</h1>',
                f'<p class="author">{escape(book.author)}</p>',
                f'<p class="note">共 {chapters} 章 · {len(book.volumes)} 卷 · '
                f'{images} 张插图{missing_note}<br/>'
                '本页面由网页公开内容提取生成，仅供个人阅读</p></div>',
            ]
            for volume_index, volume in enumerate(book.volumes):
                first = chapter_files.get((volume_index, 0), '')
                main.append(
                    '<section class="volume-entry">'
                    f'<h2 id="v{volume_index}">{escape(volume.title)}</h2>'
                    f'<p><a href="chapters/{_escape_attr(first)}">'
                    f'{escape(volume.title)}</a></p></section>',
                )
            return ''.join(main)

        volume_index, chapter_index = current
        volume = book.volumes[volume_index]
        chapter = volume.chapters[chapter_index]
        title = chapter.title
        if chapter.kind == ChapterKind.MISSING:
            title += '（缺失）'
        return ''.join((
            f'<h1>{escape(volume.title)}</h1>',
            '<section class="chapter">',
            f'<h3 id="c{volume_index}_{chapter_index}">{escape(title)}</h3>',
            self._chapter_html(chapter, image_prefix='../images/'),
            '</section>',
            self._chapter_nav(book, current, chapter_files, index_name),
        ))

    def _sidebar(self, book, chapter_files, prefix):
        sidebar = []
        chapter_prefix = f'{prefix}chapters/'
        for volume_index, volume in enumerate(book.volumes):
            sidebar.append(
                f'<li class="volume"><button class="volume-toggle" type="button" '
                f'aria-expanded="true" aria-controls="toc-v{volume_index}">'
                f'{escape(volume.title)}</button><ol id="toc-v{volume_index}">',
            )
            for chapter_index, chapter in enumerate(volume.chapters):
                title = chapter.title
                if chapter.kind == ChapterKind.MISSING:
                    title += '（缺失）'
                href = (
                    f'{chapter_prefix}{chapter_files[(volume_index, chapter_index)]}'
                    f'#c{volume_index}_{chapter_index}'
                )
                sidebar.append(
                    f'<li><a href="{_escape_attr(href)}">'
                    f'{escape(title)}</a></li>',
                )
            sidebar.append('</ol></li>')
        return ''.join(sidebar)

    def _chapter_nav(self, book, current, chapter_files, index_name):
        entries = [
            (volume_index, chapter_index)
            for volume_index, volume in enumerate(book.volumes)
            for chapter_index, _ in enumerate(volume.chapters)
        ]
        position = entries.index(current)
        links = []
        if position > 0:
            links.append(
                f'<a href="{_escape_attr(chapter_files[entries[position - 1]])}">上一话</a>',
            )
        links.append(f'<a href="../{_escape_attr(index_name)}">目录</a>')
        if position + 1 < len(entries):
            links.append(
                f'<a href="{_escape_attr(chapter_files[entries[position + 1]])}">下一话</a>',
            )
        return (
            '<nav class="chapter-nav" aria-label="chapter navigation">'
            f'{"".join(links)}</nav>'
        )

    @staticmethod
    def _page_title(book, current):
        if current == 'index':
            return book.title
        volume_index, chapter_index = current
        chapter = book.volumes[volume_index].chapters[chapter_index]
        return f'{chapter.title} - {book.title}'

    @staticmethod
    def _chapter_html(chapter, image_prefix='images/'):
        def image(name):
            return (
                f'<img src="{image_prefix}{_escape_attr(name)}" '
                f'alt="{_escape_attr(chapter.title)}插图" loading="lazy"/>'
            )

        if chapter.kind == ChapterKind.MISSING:
            return (
                '<div class="missing"><p>本章节缺失</p>'
                f'<p>{escape(chapter.missing_reason or "正文不可用。")}</p></div>'
            )
        if chapter.kind == ChapterKind.ILLUSTRATION:
            return ''.join(image(name) for name in chapter.images)
        blocks = []
        for block in chapter.text.split('\n'):
            block = block.strip()
            if not block:
                continue
            if block == '◆':
                blocks.append('<p class="scene">◆</p>')
                continue
            position = 0
            for marker in re.finditer(r'\[\[IMG:([^\]]+)\]\]', block):
                text = block[position:marker.start()].strip()
                if text:
                    blocks.append(f'<p>{escape(text)}</p>')
                blocks.append(image(marker.group(1)))
                position = marker.end()
            text = block[position:].strip()
            if text:
                blocks.append(f'<p>{escape(text)}</p>')
        return ''.join(blocks)
