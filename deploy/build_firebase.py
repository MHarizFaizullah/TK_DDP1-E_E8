"""Build the public Firebase Hosting files from an explicit list."""
import argparse
import json
from pathlib import Path
from shutil import copyfile
from urllib.parse import urlsplit

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
PAGES = ('index.html', 'login.html', 'student-dashboard.html', 'enrollment.html', 'kelas.html',
         'kuis.html', 'materi.html', 'role.html')
FILES = {name: ROOT / name for name in (*PAGES, 'script.js', 'portal.js', 'style.css',
                                         'assets/pachill.png', 'assets/pachill.jpeg')}
FILES.update({name: ROOT / 'backend' / name for name in ('account.html', 'auth.js', 'auth.css')})
FILES['web-client.js'] = HERE / 'web-client.js'


def build(api_origin):
    url = urlsplit(api_origin)
    if (url.scheme != 'https' or not url.hostname or url.username or url.password
            or url.path or url.query or url.fragment):
        raise ValueError('Gunakan origin HTTPS backend, tanpa path atau query.')
    public = HERE / 'public'
    expected = {*FILES, 'web-config.js'}
    actual = {path.relative_to(public).as_posix() for path in public.rglob('*') if path.is_file()}
    if actual - expected or any(path.is_symlink() for path in (public, *public.rglob('*'))):
        raise ValueError('Folder deploy/public berisi file di luar daftar publik.')
    public.mkdir(exist_ok=True)
    for name, source in FILES.items():
        destination = public / name
        destination.parent.mkdir(parents=True, exist_ok=True)
        if name.endswith('.html'):
            page = source.read_text(encoding='utf-8')
            scripts = '<script src="/web-config.js"></script><script src="/web-client.js"></script>'
            destination.write_text(page.replace('</head>', scripts + '\n</head>', 1), encoding='utf-8')
        else:
            copyfile(source, destination)
    (public / 'web-config.js').write_text('window.PACHILL_API_ORIGIN = ' + json.dumps(api_origin) + ';\n', encoding='utf-8')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--api-origin', required=True)
    args = parser.parse_args()
    build(args.api_origin.rstrip('/'))
