"""Shared visual tokens for generated reader pages."""


THEME_STYLESHEET = (
    ':root{color-scheme:light;'
    '--bg:#f6f6f3;--surface:#ffffff;--surface-muted:#edede8;'
    '--text:#262624;--muted:#666661;--border:#d8d8d1;'
    '--accent:#506777;--accent-soft:#e6edf1;--focus:#1f6fa8;'
    '--control-hover:#e9e9e4;'
    '--font-ui:"Microsoft YaHei","PingFang SC","Noto Sans CJK SC",sans-serif;'
    '--font-reading:"Noto Serif CJK SC","Source Han Serif SC",'
    '"Songti SC",SimSun,serif;'
    '}'
    'html.dark{color-scheme:dark;'
    '--bg:#1b1c1c;--surface:#242626;--surface-muted:#2d2f2f;'
    '--text:#e3e3df;--muted:#aaa9a2;--border:#414342;'
    '--accent:#a8bfce;--accent-soft:#303c43;--focus:#70b7e6;'
    '--control-hover:#343636;'
    '}'
    '*,*::before,*::after{box-sizing:border-box}'
    'html,body{margin:0;padding:0}'
    'body{color:var(--text);background:var(--bg)}'
    'button{font:inherit}'
    'button,a{touch-action:manipulation}'
    ':focus-visible{outline:3px solid var(--focus);outline-offset:2px}'
    '@media (prefers-reduced-motion:reduce){'
    '*,*::before,*::after{scroll-behavior:auto!important;transition:none!important}'
    '}'
)
