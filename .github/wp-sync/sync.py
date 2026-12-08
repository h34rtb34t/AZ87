#!/usr/bin/env python3
"""
AZ87 -> WordPress.com one-way sync.

Reads index.html (the GitHub Pages site, the single source of truth) and
updates the WordPress.com mirror at abdelatizelbane.wordpress.com:

  * one page per project card (title, summary, case study, tags, demo, links)
  * the homepage (hero, skills, about, project grid, contact)
  * the "Projects by Discipline" page (category filter lists)

Nothing on the GitHub site is changed. The script never deletes anything on
WordPress: a project removed from index.html simply disappears from the
homepage grid, and its page is left in place for you to remove by hand.

Environment:
  WPCOM_TOKEN            OAuth2 bearer token (preferred), or the four below:
  WPCOM_CLIENT_ID, WPCOM_CLIENT_SECRET, WPCOM_USERNAME, WPCOM_APP_PASSWORD
  DRY_RUN=1              print what would change, write nothing
"""
import html
import json
import mimetypes
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

from bs4 import BeautifulSoup

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, '..', '..'))
CFG = json.load(open(os.path.join(HERE, 'wp_map.json'), encoding='utf-8'))
SITE = CFG['site']
S = CFG['site_url'].rstrip('/') + '/'
GH = CFG['gh_pages_url']
API = f'https://public-api.wordpress.com/wp/v2/sites/{SITE}'
DRY = os.environ.get('DRY_RUN', '').lower() in ('1', 'true', 'yes')

CARD, BORDER, TEXT, MUTED, CYAN, WHITE = '#0b1220', '#1e293b', '#cbd5e1', '#94a3b8', '#22d3ee', '#f8fafc'
GRAD = 'linear-gradient(110deg,#2563eb 0%,#06b6d4 50%,#10b981 100%)'
CATNAME = {'automation': 'Automation', 'robotics': 'Robotics', 'mechatronics': 'Mechatronics', 'design': 'Design'}


# ---------------------------------------------------------------- parsing
def text(el):
    return el.get_text(' ', strip=True) if el else ''


def nice_title(t):
    letters = [c for c in t if c.isalpha()]
    if letters and all(c.isupper() for c in letters):
        small = {'and', 'of', 'the', 'for', 'a', 'an', 'in', 'on'}
        words = t.lower().split()
        return ' '.join(w if (i and w in small) else w[:1].upper() + w[1:] for i, w in enumerate(words))
    return t


def parse_index():
    soup = BeautifulSoup(open(os.path.join(REPO, 'index.html'), encoding='utf-8').read(), 'html.parser')
    site = {}
    hero = soup.select_one('section.hero')
    site['hero_tagline'] = text(hero.find('p')) if hero else ''
    site['hero_cta'] = text(hero.select_one('.hero-cta-phrase')) if hero else ''
    seen, skills = set(), []
    for s in soup.select('.marquee-content .skill-item'):
        t = text(s)
        if t not in seen:
            seen.add(t)
            skills.append(t)
    site['skills'] = skills
    about = soup.select_one('#about .about-text')
    site['about_heading'] = text(about.find('h3')) if about else ''
    site['about_paragraphs'] = [text(p) for p in about.find_all('p')] if about else []
    contact = soup.select_one('#contact .contact-info > p')
    site['contact_intro'] = text(contact)

    projects = []
    for c in soup.select('.project-card[data-project-id]'):
        pid = c['data-project-id']
        img = c.select_one('.project-image img')
        desc = c.select_one('.description')
        first_p = desc.find('p', recursive=False) if desc else None
        projects.append({
            'id': pid,
            'cats': [x for x in c.get('data-category', '').split() if x in CATNAME],
            'img': img['src'] if img else None,
            'h3': text(c.select_one('h3')),
            'summary': text(first_p),
            'blocks': [(text(b.find('h4')), text(b.find('p'))) for b in c.select('.case-block')],
            'tags': [text(t) for t in c.select('.project-tags .tag')],
            'links': [(text(a), a.get('href', '')) for a in c.select('.project-links a')],
        })
    if not projects:
        sys.exit('No project cards found in index.html - refusing to sync (nothing changed).')
    return site, projects


def gh_url(href):
    if href.startswith('./'):
        return GH + urllib.parse.quote(href[2:])
    return href


# ---------------------------------------------------------------- blocks
def e(s):
    return html.escape(s, quote=False)


def para(body, color=TEXT, size=None, align=None, upper=False, raw=False):
    attrs = {}
    style = {"color": {"text": color}}
    if upper:
        style["typography"] = {"textTransform": "uppercase", "letterSpacing": "2px"}
    if align:
        attrs["align"] = align
    attrs["style"] = style
    if size:
        attrs["fontSize"] = size
    cls = ([f"has-text-align-{align}"] if align else []) + ["has-text-color"] + ([f"has-{size}-font-size"] if size else [])
    css = f"color:{color}" + (";letter-spacing:2px;text-transform:uppercase" if upper else "")
    return (f'<!-- wp:paragraph {json.dumps(attrs)} -->\n<p class="{" ".join(cls)}" style="{css}">'
            f'{body if raw else e(body)}</p>\n<!-- /wp:paragraph -->')


def heading(t, level=2, color=WHITE, size=None, align=None, anchor=None, raw=False):
    attrs = {}
    if level != 2:
        attrs["level"] = level
    if align:
        attrs["textAlign"] = align
    if anchor:
        attrs["anchor"] = anchor
    attrs["style"] = {"color": {"text": color}}
    if size:
        attrs["fontSize"] = size
    cls = ["wp-block-heading"] + ([f"has-text-align-{align}"] if align else []) + ["has-text-color"] + ([f"has-{size}-font-size"] if size else [])
    idattr = f' id="{anchor}"' if anchor else ''
    return (f'<!-- wp:heading {json.dumps(attrs)} -->\n<h{level} class="{" ".join(cls)}"{idattr} style="color:{color}">'
            f'{t if raw else e(t)}</h{level}>\n<!-- /wp:heading -->')


def card(inner, pad="24px"):
    attrs = {"style": {"color": {"background": CARD}, "border": {"radius": "12px", "width": "1px", "color": BORDER},
                       "spacing": {"padding": {"top": pad, "right": pad, "bottom": pad, "left": pad}}},
             "layout": {"type": "constrained"}}
    css = (f"border-color:{BORDER};border-width:1px;border-radius:12px;background-color:{CARD};"
           f"padding-top:{pad};padding-right:{pad};padding-bottom:{pad};padding-left:{pad}")
    return (f'<!-- wp:group {json.dumps(attrs)} -->\n<div class="wp-block-group has-border-color has-background" style="{css}">'
            + "\n".join(inner) + '</div>\n<!-- /wp:group -->')


def columns(cols, align="wide"):
    out = f'<!-- wp:columns {{"align":"{align}"}} -->\n<div class="wp-block-columns align{align}">'
    for c in cols:
        out += '<!-- wp:column -->\n<div class="wp-block-column">' + "\n".join(c) + '</div>\n<!-- /wp:column -->'
    return out + '</div>\n<!-- /wp:columns -->'


def video(src):
    return (f'<!-- wp:video {{"align":"wide"}} -->\n<figure class="wp-block-video alignwide"><video controls preload="metadata" '
            f'src="{src}"></video></figure>\n<!-- /wp:video -->')


def embed(url, provider):
    attrs = {"url": url, "type": "video", "providerNameSlug": provider, "responsive": True, "align": "wide",
             "className": "wp-embed-aspect-16-9 wp-has-aspect-ratio"}
    return (f'<!-- wp:embed {json.dumps(attrs)} -->\n<figure class="wp-block-embed alignwide is-type-video is-provider-{provider} '
            f'wp-block-embed-{provider} wp-embed-aspect-16-9 wp-has-aspect-ratio"><div class="wp-block-embed__wrapper">\n{url}\n'
            f'</div></figure>\n<!-- /wp:embed -->')


def button(label, href, primary=True):
    if primary:
        attrs = {"style": {"color": {"gradient": GRAD, "text": "#ffffff"}, "border": {"radius": "999px"}}}
        return (f'<!-- wp:button {json.dumps(attrs)} -->\n<div class="wp-block-button"><a class="wp-block-button__link has-text-color '
                f'has-background wp-element-button" href="{href}" style="border-radius:999px;color:#ffffff;background:{GRAD}">'
                f'{e(label)}</a></div>\n<!-- /wp:button -->')
    attrs = {"className": "is-style-outline", "style": {"color": {"text": CYAN}, "border": {"radius": "999px"}}}
    return (f'<!-- wp:button {json.dumps(attrs)} -->\n<div class="wp-block-button is-style-outline"><a class="wp-block-button__link '
            f'has-text-color wp-element-button" href="{href}" style="border-radius:999px;color:{CYAN}">{e(label)}</a></div>\n<!-- /wp:button -->')


def buttons(btns, justify=None):
    a = (" " + json.dumps({"layout": {"type": "flex", "justifyContent": justify}})) if justify else ""
    return f'<!-- wp:buttons{a} -->\n<div class="wp-block-buttons">' + "\n".join(btns) + '</div>\n<!-- /wp:buttons -->'


def gallery(items):
    inner = "\n".join(
        f'<!-- wp:image {{"id":{i},"sizeSlug":"large","linkDestination":"none"}} -->\n<figure class="wp-block-image size-large">'
        f'<img src="{u}?w=1024" alt="" class="wp-image-{i}"/></figure>\n<!-- /wp:image -->' for i, u in items)
    return (f'<!-- wp:gallery {{"linkTo":"none","columns":3,"align":"wide"}} -->\n<figure class="wp-block-gallery alignwide '
            f'has-nested-images columns-3 is-cropped">{inner}</figure>\n<!-- /wp:gallery -->')


def spacer(h):
    return (f'<!-- wp:spacer {{"height":"{h}px"}} -->\n<div style="height:{h}px" aria-hidden="true" class="wp-block-spacer"></div>'
            f'\n<!-- /wp:spacer -->')


def cat_line(p):
    return ' · '.join(CATNAME[c] for c in p['cats'])


# ---------------------------------------------------------------- pages
def project_page(p, m):
    b = [para(cat_line(p), color=CYAN, size='small', upper=True),
         para(p['summary'], size='medium'),
         spacer(24),
         columns([[card([heading(e(k), 3, CYAN, 'normal', raw=True), para(v)])] for k, v in p['blocks']]),
         para(' · '.join(p['tags']), color=MUTED, size='small', upper=True)]
    demo = [href for t, href in p['links'] if t.lower() == 'view demo']
    if demo:
        b.append(heading('Demo', 2, WHITE, 'large'))
        b.append(embed(demo[0], 'vimeo') if 'vimeo.com' in demo[0] else
                 embed(demo[0], 'youtube') if ('youtube.com' in demo[0] or 'youtu.be' in demo[0]) else video(gh_url(demo[0])))
    btns = [button(t, gh_url(href), primary=(t != 'GitHub')) for t, href in p['links'] if t.lower() != 'view demo']
    if m.get('extra_pdf'):
        btns.insert(1 if len(btns) > 1 else 0, button(m['extra_pdf'][0], m['extra_pdf'][1], primary=False))
    if btns:
        b.append(buttons(btns))
    if m.get('old_video') or m.get('gallery'):
        b.append(spacer(24))
        b.append(heading('From the project archive', 2, WHITE, 'large'))
        if m.get('old_video'):
            b.append(embed(*m['old_video']))
        if m.get('gallery'):
            b.append(gallery(m['gallery']))
    if m.get('extra_note'):
        pre, label, url = m['extra_note']
        b.append(para(f'{e(pre)} <a href="{url}" style="color:#22d3ee">{e(label)}</a>', raw=True))
    b.append(spacer(24))
    b.append(para(f'<a href="{S}#projects" style="color:#22d3ee">← Back to all projects</a>', raw=True))
    return "\n\n".join(b)


def grid_card(p, m):
    link = m['link']
    attrs = {"id": m['media_id'], "aspectRatio": "16/9", "scale": "cover", "sizeSlug": "large", "linkDestination": "custom",
             "style": {"border": {"radius": "10px"}}}
    img = (f'<!-- wp:image {json.dumps(attrs)} -->\n<figure class="wp-block-image size-large has-custom-border"><a href="{link}">'
           f'<img src="{m["media_url"]}?w=1024" alt="{html.escape(m["title"])}" class="wp-image-{m["media_id"]}" '
           f'style="border-radius:10px;aspect-ratio:16/9;object-fit:cover"/></a></figure>\n<!-- /wp:image -->')
    return card([img,
                 para(cat_line(p), color=CYAN, size='small', upper=True),
                 heading(f'<a href="{link}" style="color:{WHITE}">{e(m["title"])}</a>', 3, WHITE, 'medium', raw=True),
                 para(p['summary'], size='small')], pad="16px")


def home_page(site, projects, maps):
    b = []
    hero = [
        '<!-- wp:heading {"textAlign":"center","level":1,"style":{"color":{"text":"#f8fafc"},"typography":{"fontSize":"clamp(2.5rem,7vw,4.5rem)","fontWeight":"800"}}} -->\n'
        '<h1 class="wp-block-heading has-text-align-center has-text-color" style="color:#f8fafc;font-size:clamp(2.5rem,7vw,4.5rem);font-weight:800">'
        'Hello, I\'m <mark style="background-color:rgba(0,0,0,0);color:#22d3ee" class="has-inline-color">ADE</mark></h1>\n<!-- /wp:heading -->',
        para(site['hero_tagline'], color=TEXT, align='center', upper=True),
        heading(site['hero_cta'] or "Let's Build Your Idea", 2, '#34d399', 'large', align='center'),
        buttons([button('Get in Touch', '#contact'), button('View Projects', '#projects', primary=False)], justify='center')]
    hero_attrs = {"align": "full", "style": {"color": {"gradient": "linear-gradient(160deg,#020617 0%,#0b1324 55%,#020617 100%)"},
                  "spacing": {"padding": {"top": "96px", "bottom": "96px", "left": "24px", "right": "24px"}}}, "layout": {"type": "constrained"}}
    css = "background:linear-gradient(160deg,#020617 0%,#0b1324 55%,#020617 100%);padding-top:96px;padding-right:24px;padding-bottom:96px;padding-left:24px"
    b.append(f'<!-- wp:group {json.dumps(hero_attrs)} -->\n<div class="wp-block-group alignfull has-background" style="{css}">'
             + "\n".join(hero) + '</div>\n<!-- /wp:group -->')
    b.append(para('  ·  '.join(site['skills']), color=MUTED, size='small', align='center', upper=True))
    b.append(spacer(48))
    b.append(heading('Who I Am', 2, WHITE, 'huge', align='center', anchor='about'))
    about_img = ('<!-- wp:image {"id":%d,"sizeSlug":"large","linkDestination":"none","style":{"border":{"radius":"16px"}}} -->\n'
                 '<figure class="wp-block-image size-large has-custom-border"><img src="%s?w=717" alt="Portrait of Abdelati (Ade) Zelbane" '
                 'class="wp-image-%d" style="border-radius:16px"/></figure>\n<!-- /wp:image -->'
                 % (CFG['portrait_media_id'], CFG['portrait_url'], CFG['portrait_media_id']))
    about_txt = [heading(site['about_heading'], 3, CYAN, 'medium')] + [para(x) for x in site['about_paragraphs']]
    b.append('<!-- wp:columns {"verticalAlignment":"center","align":"wide"} -->\n<div class="wp-block-columns alignwide are-vertically-aligned-center">'
             '<!-- wp:column {"verticalAlignment":"center","width":"35%"} -->\n<div class="wp-block-column is-vertically-aligned-center" style="flex-basis:35%">'
             + about_img + '</div>\n<!-- /wp:column --><!-- wp:column {"verticalAlignment":"center","width":"65%"} -->\n'
             '<div class="wp-block-column is-vertically-aligned-center" style="flex-basis:65%">' + "\n".join(about_txt)
             + '</div>\n<!-- /wp:column --></div>\n<!-- /wp:columns -->')
    b.append(spacer(64))
    b.append(heading('My Projects', 2, WHITE, 'huge', align='center', anchor='projects'))
    b.append(buttons([button('All Projects', '#projects')] + [button(n, S + 'projects/#' + k, primary=False) for k, n in CATNAME.items()],
                     justify='center'))
    b.append(spacer(16))
    for i in range(0, len(projects), 3):
        chunk = projects[i:i + 3]
        cols = [[grid_card(p, maps[p['id']])] for p in chunk] + [[] for _ in range(3 - len(chunk))]
        b.append(columns(cols))
    b.append(spacer(64))
    b.append(heading('Get In Touch', 2, WHITE, 'huge', align='center', anchor='contact'))
    info = [para(site['contact_intro']),
            para('📧 <a href="mailto:azelbane@hotmail.com" style="color:#22d3ee">azelbane@hotmail.com</a><br>🔗 '
                 '<a href="https://www.linkedin.com/in/ade-zelbane" style="color:#22d3ee">LinkedIn Profile</a><br>🐙 '
                 '<a href="https://github.com/h34rtb34t" style="color:#22d3ee">GitHub Profile</a><br>💬 '
                 '<a href="https://wa.me/393205569959" style="color:#22d3ee">Chat on WhatsApp</a><br>🌍 Location: Italy', raw=True)]
    form = ('<!-- wp:jetpack/contact-form {"subject":"New submission from portfolio!"} -->\n<div class="wp-block-jetpack-contact-form">'
            '<!-- wp:jetpack/field-name {"label":"Name","required":true} /-->\n'
            '<!-- wp:jetpack/field-email {"label":"Email","required":true} /-->\n'
            '<!-- wp:jetpack/field-text {"label":"Subject","required":true} /-->\n'
            '<!-- wp:jetpack/field-textarea {"label":"Message","required":true} /-->\n'
            '<!-- wp:jetpack/button {"element":"button","text":"Send Message","borderRadius":999,"customBackgroundColor":"#2563eb",'
            '"customTextColor":"#ffffff"} /--></div>\n<!-- /wp:jetpack/contact-form -->')
    b.append(columns([[card(info)], [card([form])]]))
    return "\n\n".join(b)


def projects_page(projects, maps):
    b = [para('Browse my projects by discipline. Many projects span more than one area, so they appear in each matching list.')]
    for k, n in CATNAME.items():
        b.append(heading(n, 2, CYAN, 'large', anchor=k))
        items = ''.join(f'<!-- wp:list-item -->\n<li><a href="{maps[p["id"]]["link"]}">{e(maps[p["id"]]["title"])}</a></li>\n<!-- /wp:list-item -->'
                        for p in projects if k in p['cats'])
        b.append('<!-- wp:list {"style":{"color":{"text":"#cbd5e1"}}} -->\n<ul class="wp-block-list has-text-color" style="color:#cbd5e1">'
                 + items + '</ul>\n<!-- /wp:list -->')
    b.append(para(f'<a href="{S}#projects" style="color:#22d3ee">← Back to the project grid</a>', raw=True))
    return "\n\n".join(b)


# ---------------------------------------------------------------- API
TOKEN = None


def get_token():
    tok = os.environ.get('WPCOM_TOKEN')
    if tok:
        return tok
    need = ['WPCOM_CLIENT_ID', 'WPCOM_CLIENT_SECRET', 'WPCOM_USERNAME', 'WPCOM_APP_PASSWORD']
    if not all(os.environ.get(k) for k in need):
        return None
    data = urllib.parse.urlencode({'client_id': os.environ['WPCOM_CLIENT_ID'], 'client_secret': os.environ['WPCOM_CLIENT_SECRET'],
                                   'grant_type': 'password', 'username': os.environ['WPCOM_USERNAME'],
                                   'password': os.environ['WPCOM_APP_PASSWORD']}).encode()
    try:
        with urllib.request.urlopen(urllib.request.Request('https://public-api.wordpress.com/oauth2/token', data=data), timeout=60) as r:
            return json.load(r)['access_token']
    except urllib.error.HTTPError as err:
        raise SystemExit(f'Could not get a WordPress.com token: {err.code} {err.read()[:300]!r}')


def call(method, url, body=None, headers=None, raw=None):
    h = {'Authorization': f'Bearer {TOKEN}', 'User-Agent': 'az87-wp-sync'}
    data = raw
    if body is not None:
        data = json.dumps(body).encode()
        h['Content-Type'] = 'application/json'
    h.update(headers or {})
    for attempt in range(4):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, data=data, headers=h, method=method), timeout=120) as r:
                return json.load(r)
        except urllib.error.HTTPError as err:
            if err.code in (429, 500, 502, 503, 504) and attempt < 3:
                time.sleep(5 * (attempt + 1))
                continue
            raise SystemExit(f'{method} {url} failed: {err.code} {err.read()[:500]!r}')


def norm(s):
    return re.sub(r'\s+', ' ', s or '').strip()


def upsert_page(page_id, title, content, excerpt=None, featured=None, slug=None):
    """Update page_id (or create when None). Skips the write when nothing changed. Returns (id, link)."""
    fields = {'title': title, 'content': content}
    if excerpt is not None:
        fields['excerpt'] = excerpt
    if featured:
        fields['featured_media'] = featured
    if page_id:
        cur = call('GET', f'{API}/pages/{page_id}?context=edit&_fields=id,link,title,content,excerpt,featured_media')
        same = (norm(cur['content']['raw']) == norm(content) and norm(cur['title']['raw']) == norm(title)
                and (excerpt is None or norm(cur['excerpt']['raw']) == norm(excerpt))
                and (not featured or cur.get('featured_media') == featured))
        if same:
            print(f'  = unchanged: {title}')
            return page_id, cur['link']
        print(f'  ~ update: {title} (page {page_id})')
        if not DRY:
            cur = call('POST', f'{API}/pages/{page_id}', fields)
        return page_id, cur['link']
    print(f'  + create: {title} (/{slug}/)')
    if DRY:
        return None, f'{S}{slug}/'
    fields.update({'status': 'publish', 'slug': slug, 'comment_status': 'closed'})
    new = call('POST', f'{API}/pages', fields)
    return new['id'], new['link']


def find_page_by_slug(slug):
    res = call('GET', f'{API}/pages?slug={urllib.parse.quote(slug)}&status=publish,draft&_fields=id,link')
    return (res[0]['id'], res[0]['link']) if res else (None, None)


def upload_image(local_path, pid):
    """Upload a card image from the repo to the media library (once). Returns (id, url)."""
    name = f'az87-{pid}{os.path.splitext(local_path)[1].lower()}'
    found = call('GET', f'{API}/media?search={urllib.parse.quote("az87-" + pid)}&_fields=id,source_url,slug')
    for f in found:
        if f['source_url'].rsplit('/', 1)[-1].split('?')[0].startswith(f'az87-{pid}.'):
            return f['id'], f['source_url'].split('?')[0]
    print(f'  + upload image: {name}')
    if DRY:
        return 0, f'{S}wp-content/uploads/{name}'
    mime = mimetypes.guess_type(local_path)[0] or 'image/jpeg'
    res = call('POST', f'{API}/media', raw=open(local_path, 'rb').read(),
               headers={'Content-Type': mime, 'Content-Disposition': f'attachment; filename="{name}"'})
    return res['id'], res['source_url'].split('?')[0]


# ---------------------------------------------------------------- main
def main():
    global TOKEN
    site, projects = parse_index()
    print(f'Parsed index.html: {len(projects)} projects, {len(site["skills"])} skills.')
    TOKEN = get_token()
    if not TOKEN:
        print('::notice::WordPress sync skipped: no WPCOM_* secrets are set in this repository.')
        return
    maps = {}
    for p in projects:
        m = dict(CFG['projects'].get(p['id'], {}))
        m.setdefault('title', nice_title(p['h3']))
        if not m.get('page_id'):
            m['page_id'], _ = find_page_by_slug(p['id'])
        if not m.get('media_id') and p['img']:
            local = os.path.join(REPO, urllib.parse.unquote(p['img'][2:] if p['img'].startswith('./') else p['img']))
            if os.path.isfile(local):
                m['media_id'], m['media_url'] = upload_image(local, p['id'])
        print(f'[{p["id"]}]')
        m['page_id'], m['link'] = upsert_page(m.get('page_id'), m['title'], project_page(p, m), excerpt=p['summary'],
                                              featured=m.get('media_id'), slug=p['id'])
        maps[p['id']] = m
    for p in projects:
        if not maps[p['id']].get('media_id'):
            print(f'::warning::{p["id"]} has no image on WordPress; it is left out of the homepage grid.')
    grid = [p for p in projects if maps[p['id']].get('media_id')]
    print('[home]')
    upsert_page(CFG['home_page_id'], 'Home', home_page(site, grid, maps))
    print('[projects-by-discipline]')
    upsert_page(CFG['projects_page_id'], 'Projects by Discipline', projects_page(projects, maps))
    print('Done' + (' (dry run, nothing written).' if DRY else '.'))


if __name__ == '__main__':
    main()
