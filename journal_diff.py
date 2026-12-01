"""Deterministic grapheme-aware diff. Offsets at the boundary are Telegram UTF-16."""
from dataclasses import dataclass
from rapidfuzz.distance import Levenshtein
from html import escape
import regex

INLINE = {'bold': 'b', 'italic': 'i', 'underline': 'u', 'strikethrough': 's',
          'spoiler': 'tg-spoiler', 'code': 'code', 'pre': 'pre', 'text_link': 'a',
          'blockquote': 'i', 'expandable_blockquote': 'i'}


def units(text):
    return len(text.encode('utf-16-le')) // 2


def entities(value, text):
    """Whitelist entities; never retain arbitrary Telegram/user payloads."""
    result = []
    boundaries = {0}; pos = 0
    for char in text:
        pos += units(char); boundaries.add(pos)
    for item in value if isinstance(value, list) else []:
        if not isinstance(item, dict) or item.get('type') not in INLINE:
            continue
        start, length = item.get('offset'), item.get('length')
        if type(start) is not int or type(length) is not int or length <= 0:
            continue
        if start not in boundaries or start + length not in boundaries:
            continue
        row = {'type': item['type'], 'offset': start, 'length': length}
        if item['type'] == 'text_link':
            url = item.get('url', '')
            if not isinstance(url, str) or len(url) > 2048 or not regex.match(r'(?i)^(https?://|mailto:|tg://)', url):
                continue
            row['url'] = url
        result.append(row)
        if len(result) == 100: break
    return result


@dataclass(frozen=True)
class Atom:
    text: str
    style: tuple = ()
    change: str = ''


def atoms(text, source_entities=()):
    source_entities = entities(list(source_entities), text)
    result = []; offset = 0
    for cluster in regex.findall(r'\X', text):
        length = units(cluster)
        style = tuple(sorted({(item['type'], item.get('url', '')) for item in source_entities
                             if item['offset'] <= offset and item['offset'] + item['length'] >= offset + length}))
        result.append(Atom(cluster, style)); offset += length
    return result


def _tokens(values):
    """Words as anchors, intact extended graphemes elsewhere; no normalization of source."""
    result = []; group = []; kind = None
    for value in values:
        new_kind = 'word' if regex.fullmatch(r'[\p{L}\p{N}\p{M}_]+', value.text) else None
        if group and (not new_kind or kind != new_kind):
            result.append(group); group = []
        group.append(value); kind = new_kind
        if not new_kind: result.append(group); group = []
    if group: result.append(group)
    return result


def compare(old, new, old_entities=(), new_entities=()):
    """Return old/new/inline atoms and the number of changed contiguous operations."""
    before, after = atoms(old, old_entities), atoms(new, new_entities)
    left, right = _tokens(before), _tokens(after)
    key = lambda group: tuple((v.text, v.style) for v in group)
    operations = Levenshtein.opcodes(list(map(key, left)), list(map(key, right)))
    old_out = []; new_out = []; inline = []; edits = 0
    def emit(tag, a, b):
        nonlocal edits
        if tag == 'equal':
            old_out.extend(a); new_out.extend(b); inline.extend(b); return
        edits += 1
        removed = [Atom(v.text, v.style, 'delete') for v in a]
        added = [Atom(v.text, v.style, 'insert') for v in b]
        old_out.extend(removed); new_out.extend(added); inline.extend(removed + added)
    for tag, a, b, c, d in operations:
        av = [v for group in left[a:b] for v in group]
        bv = [v for group in right[c:d] for v in group]
        if tag == 'replace' and len(av) * len(bv) <= 65536:
            inner = Levenshtein.opcodes([(v.text, v.style) for v in av], [(v.text, v.style) for v in bv])
            for sub, i, j, k, l in inner: emit(sub, av[i:j], bv[k:l])
        else: emit(tag, av, bv)
    return old_out, new_out, inline, edits


def paginate(values, budget=1100):
    pages = []; page = []; size = 0
    for value in values:
        length = units(value.text)
        if length > budget:
            # A single pathological grapheme can be huge. Preserve it as plain codepoints,
            # visibly paginated, rather than silently dropping content or exceeding API limits.
            pieces = [Atom(c, value.style, value.change) for c in value.text]
        else: pieces = [value]
        for part in pieces:
            if page and size + units(part.text) > budget:
                pages.append(page); page = []; size = 0
            page.append(part); size += units(part.text)
    if page or not pages: pages.append(page)
    return pages


def markup(values):
    """One valid, independently closed span per run. Avoid crossing entity ranges."""
    result = []; runs = []
    for value in values:
        key = (value.style, value.change)
        if runs and runs[-1][0] == key: runs[-1][1].append(value.text)
        else: runs.append((key, [value.text]))
    for (style, change), texts in runs:
        text = escape(''.join(texts))
        # code/pre cannot overlap visual diff; source remains readable and is compared.
        if not change:
            code = next((kind for kind, _ in style if kind in ('code', 'pre')), None)
            if code:
                result.append(f'<{code}>{text}</{code}>'); continue
        tags = sorted({(INLINE[kind], url) for kind, url in style if kind not in ('code', 'pre')})
        if change == 'delete' and not any(tag == 's' for tag, _ in tags): tags.append(('s', ''))
        if change == 'insert':
            tags += [(tag, '') for tag in ('b', 'u') if not any(old == tag for old, _ in tags)]
        for tag, url in reversed(tags):
            text = (f'<a href="{escape(url, quote=True)}">{text}</a>' if tag == 'a'
                    else f'<{tag}>{text}</{tag}>')
        result.append(text)
    return ''.join(result) or '[Пустое сообщение]'
