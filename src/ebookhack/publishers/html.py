"""Self-contained HTML publication for browser reading."""

import shutil
from pathlib import Path
from xml.sax.saxutils import escape

from ..models import ChapterKind
from .common import atomic_output, validate_images


STYLESHEET = (
    ':root{'
    '--bg:#ffffff;--text:#1c1e21;--muted:#6f7580;'
    '--panel:#fafafa;--border:#e5e5e5;'
    '--link:#444444;--link-hover:#4468a8;--scene:#6f7580;'
    '--missing-bg:#fff8e8;--missing-border:#c78b3b;--missing-text:#684817;'
    '}'
    'html.dark{'
    '--bg:#14171a;--text:#d8dade;--muted:#8b909a;'
    '--panel:#1c2023;--border:#2b3035;'
    '--link:#b9c0c9;--link-hover:#7fa0dd;--scene:#8b909a;'
    '--missing-bg:#2a2418;--missing-border:#8a6d3b;--missing-text:#d9c9a4;'
    '}'
    'html,body{margin:0;padding:0}'
    'body{font-family:"Microsoft YaHei","PingFang SC",'
    '"Noto Sans CJK SC","WenQuanYi Micro Hei",sans-serif;'
    'line-height:1.9;color:var(--text);background:var(--bg)}'
    'h1{text-align:center;font-size:1.7em;margin:.2em 0}'
    'h2{text-align:center;margin:2.2em 0 1em}'
    'h3{text-align:center;margin:1.8em 0 1em;font-size:1.15em}'
    'p{text-indent:2em;margin:.5em 0}'
    'p.scene{text-indent:0;text-align:center;letter-spacing:1em;'
    'color:var(--scene)}'
    'img{max-width:100%;display:block;margin:1.2em auto}'
    'html.dark img{filter:brightness(.85)}'
    '.titlepage{text-align:center;margin-top:12%}'
    '.titlepage .author{margin:1em 0 2em;color:var(--muted)}'
    '.titlepage .note{font-size:.85em;color:var(--muted)}'
    '.missing{margin:2em auto;padding:1.2em 1.5em;max-width:34em;'
    'border:1px solid var(--missing-border);background:var(--missing-bg);'
    'color:var(--missing-text)}'
    '.missing p{text-indent:0;text-align:center;margin:.4em 0}'
    '/* 侧边栏目录 */'
    '#toc-toggle{display:none;position:fixed;top:.6em;left:.6em;z-index:11;'
    'border:1px solid var(--border);background:var(--bg);'
    'border-radius:.3em;padding:.3em .6em;cursor:pointer;font-size:.9em}'
    'aside.toc{position:fixed;left:0;top:0;width:260px;height:100vh;'
    'overflow-y:auto;background:var(--panel);'
    'border-right:1px solid var(--border);padding:1em 0;box-sizing:border-box}'
    'aside.toc ul{list-style:none;margin:0;padding:0}'
    'aside.toc .volume>strong{display:block;padding:.5em 1em;font-size:.95em;'
    'cursor:pointer;user-select:none}'
    'aside.toc .volume>strong::before{content:"▾ ";color:var(--muted)}'
    'aside.toc .volume.collapsed>strong::before{content:"▸ "}'
    'aside.toc .volume.collapsed ol{display:none}'
    'aside.toc ol{list-style:none;margin:0;padding:0 0 .3em 1.4em}'
    'aside.toc a{display:block;padding:.25em 1em .25em 0;color:var(--link);'
    'text-decoration:none;font-size:.9em}'
    'aside.toc a:hover{color:var(--link-hover)}'
    'main{margin-left:260px}'
    'main .content{max-width:46em;margin:0 auto;padding:2em 1.5em}'
    '/* 阅读控制栏：字号 + 夜晚模式 */'
    '.controls{position:fixed;right:1em;bottom:1em;display:flex;gap:.2em;'
    'background:var(--panel);border:1px solid var(--border);'
    'border-radius:2em;padding:.3em .5em;z-index:12;'
    'box-shadow:0 2px 8px rgba(0,0,0,.15)}'
    '.controls button{border:none;background:none;cursor:pointer;'
    'font-size:1em;color:var(--text);padding:.2em .55em;border-radius:1em}'
    '.controls button:hover{background:rgba(128,128,128,.18)}'
    '@media (max-width:820px){'
    'aside.toc{transform:translateX(-100%);transition:transform .2s;z-index:10}'
    'aside.toc.open{transform:translateX(0)}'
    'main{margin-left:0}'
    '#toc-toggle{display:block}'
    '}'
)


class HtmlPublisher:
    """Write a fully downloaded :class:`Book` as one HTML file.

    The HTML is meant to sit in its own folder with an ``images/`` sibling
    directory; images are copied there and referenced by relative paths,
    keeping the HTML itself small.
    """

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

        image_names = book.image_names()
        images_dir = output_path.parent / 'images'
        images_dir.mkdir(parents=True, exist_ok=True)
        for index, name in enumerate(image_names):
            self._checkpoint()
            if on_progress:
                on_progress(index + 1, len(image_names))
            target = images_dir / name
            if not target.exists():
                shutil.copyfile(image_dir / name, target)

        body = self._document(book)
        with atomic_output(output_path) as temporary:
            temporary.write_text(body, encoding='utf-8')
        return output_path

    def _document(self, book):
        chapters, missing, images = book.statistics()
        missing_note = f' · {missing} 章缺失已标注' if missing else ''
        main = [
            '<div class="titlepage">'
            f'<h1>{escape(book.title)}</h1>'
            f'<p class="author">{escape(book.author)}</p>'
            f'<p class="note">共 {chapters} 章 · {len(book.volumes)} 卷 · '
            f'{images} 张插图{missing_note}<br/>'
            '本页面由网页公开内容提取生成，仅供个人阅读</p></div>',
        ]

        sidebar = []
        for volume_index, volume in enumerate(book.volumes):
            sidebar.append(
                f'<li class="volume"><strong '
                "onclick=\"this.parentNode.classList.toggle('collapsed')\">"
                f'{escape(volume.title)}</strong><ol>',
            )
            for chapter_index, chapter in enumerate(volume.chapters):
                title = chapter.title
                if chapter.kind == ChapterKind.MISSING:
                    title += '（缺失）'
                sidebar.append(
                    f'<li><a href="#c{volume_index}_{chapter_index}">'
                    f'{escape(title)}</a></li>',
                )
            sidebar.append('</ol></li>')

        for volume_index, volume in enumerate(book.volumes):
            main.append(
                f'<h2 id="v{volume_index}">{escape(volume.title)}</h2>',
            )
            for chapter_index, chapter in enumerate(volume.chapters):
                anchor = f'c{volume_index}_{chapter_index}'
                title = chapter.title
                if chapter.kind == ChapterKind.MISSING:
                    title += '（缺失）'
                main.append(f'<h3 id="{anchor}">{escape(title)}</h3>')
                main.append(self._chapter_html(chapter))

        head_script = (
            '<script>'
            "if(localStorage.getItem('eb-theme')==='dark')"
            "document.documentElement.classList.add('dark');"
            'var _s=Number(localStorage.getItem("eb-font")||16);'
            'document.documentElement.style.fontSize=_s+"px";'
            '</script>'
        )
        tail_script = (
            '<script>'
            'window.adjustFont=function(d){'
            '_s=Math.min(22,Math.max(13,_s+d));'
            'document.documentElement.style.fontSize=_s+"px";'
            'localStorage.setItem("eb-font",String(_s));};'
            'window.toggleTheme=function(){'
            'var k=document.documentElement.classList.toggle("dark");'
            'localStorage.setItem("eb-theme",k?"dark":"light");};'
            '</script>'
        )
        controls = (
            '<div class="controls">'
            '<button type="button" onclick="adjustFont(-1)" title="减小字号">A−</button>'
            '<button type="button" onclick="adjustFont(1)" title="增大字号">A+</button>'
            '<button type="button" onclick="toggleTheme()" title="夜晚模式">🌙</button>'
            '</div>'
        )
        return (
            '<!DOCTYPE html>\n<html lang="zh-CN"><head><meta charset="utf-8"/>'
            '<meta name="viewport" content="width=device-width, initial-scale=1"/>'
            f'<title>{escape(book.title)}</title>'
            f'<style>{STYLESHEET}</style>{head_script}</head><body>'
            '<button id="toc-toggle" '
            "onclick=\"document.getElementById('toc').classList.toggle('open')\""
            '>☰ 目录</button>'
            '<aside class="toc" id="toc"><ul>'
            f'{"".join(sidebar)}</ul></aside>'
            f'<main><div class="content">{"".join(main)}</div></main>'
            f'{controls}{tail_script}</body></html>\n'
        )

    @staticmethod
    def _chapter_html(chapter):
        def image(name):
            return f'<img src="images/{escape(name)}" alt=""/>'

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
            if block.startswith('[[IMG:') and block.endswith(']]'):
                blocks.append(image(block[6:-2]))
            elif block == '◆':
                blocks.append('<p class="scene">◆</p>')
            else:
                blocks.append(f'<p>{escape(block)}</p>')
        return ''.join(blocks)
