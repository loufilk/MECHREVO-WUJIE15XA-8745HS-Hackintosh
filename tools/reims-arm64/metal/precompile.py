import ast
import os
from pathlib import Path
import subprocess
import sys
import tempfile


def build(dest, sdk):
    dest = dest.resolve()
    if dest.drive.upper() != 'D:':
        raise ValueError('Use a new folder on D drive')
    src = Path(__file__).with_name('metalcheck.c').read_text(encoding='utf8')
    literal = src.split('static const char *shader =', 1)[1].split('static Obj fn(', 1)[0]
    shader = ast.literal_eval('(' + literal.strip().removesuffix(';') + ')')
    compiler, linker = [sdk / 'bin' / name for name in ('metal.exe', 'metallib.exe')]
    for tool in (compiler, linker):
        subprocess.run(['pwsh.exe', '-NoProfile', '-Command',
                        '$s=Get-AuthenticodeSignature -LiteralPath $env:CHECK_TOOL; '
                        'if ($s.Status -ne "Valid" -or $s.SignerCertificate.Subject -notlike "CN=Apple Inc.,*") {exit 1}'],
                       env=dict(os.environ, CHECK_TOOL=str(tool)), check=True)
    dest.mkdir()
    with tempfile.TemporaryDirectory(dir=dest) as tmp:
        env = dict(os.environ, TEMP=tmp, TMP=tmp, TMPDIR=tmp)
        folder = Path(tmp)
        (folder / 'lab.metal').write_bytes(shader.encode())
        for version in ('14', '26'):
            output = folder / ('L' + version)
            subprocess.run([compiler, '-target', f'air64-apple-macosx{version}.0', '-c',
                            'lab.metal', '-o', 'lab.air'], cwd=tmp, env=env, check=True)
            subprocess.run([linker, 'lab.air', '-o', output], cwd=tmp, env=env, check=True)
            if output.read_bytes()[:4] != b'MTLB':
                raise ValueError('Invalid Metal library')
        for name in ('L14', 'L26'):
            (folder / name).rename(dest / name)


if __name__ == '__main__':
    build(Path(sys.argv[1]), Path(sys.argv[2] if len(sys.argv) > 2 else 'D:/Program Files/Metal Developer Tools'))
