"""Chinese texts in the program's source that have no English or no Simplified Chinese: `python strings.py`. Texts put together
(f'…{x}…') are tried with a number and with a name in each field. What is listed is to be looked at: not all of it is shown."""
import ast
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from tone_relay import i18n  # noqa: E402

chinese = lambda text: any('\u3400' <= letter <= '\u9fff' for letter in text)


def texts(tree):
    docs = {id(node.value) for node in ast.walk(tree) if isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant)}
    inside = {id(part) for node in ast.walk(tree) if isinstance(node, ast.JoinedStr) for part in ast.walk(node) if part is not node}
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docs and id(node) not in inside:
            yield node.lineno, [node.value]
        elif isinstance(node, ast.JoinedStr):
            yield node.lineno, [''.join(part.value if isinstance(part, ast.Constant) else fill for part in node.values) for fill in ('3', 'Abc')]


for language in ('en', 'zh-Hans'):
    i18n.set_language(language)
    catalog = i18n._messages(language)[0]
    simple = set(''.join(catalog.values())) if language != 'en' else set()
    left = 0
    for file in sorted((ROOT / 'tone_relay').rglob('*.py')):
        for line, forms in texts(ast.parse(file.read_text(encoding='utf-8'))):
            if not chinese(forms[0]) or any(form in catalog for form in forms):
                continue
            said = [i18n.tr(form) for form in forms]
            if any(one != form and (language != 'en' or not chinese(one)) for one, form in zip(said, forms)) or (language != 'en' and set(forms[0]) <= simple | set(map(chr, range(0x3000)))):
                continue
            left += 1
            print(f'{language} {file.name}:{line} {forms[0]!r}')
    print(language, left)
