"""Download the published LoRA only, verify checksums, and safely install it."""
import argparse
import hashlib
import json
import platform
from pathlib import Path
import shutil
import ssl
import subprocess
import tempfile
from urllib.request import urlopen
from urllib.error import URLError
import zipfile

ROOT=Path(__file__).resolve().parent
MANIFEST=json.loads((ROOT/'model_manifest.json').read_text(encoding='utf-8')) if (ROOT/'model_manifest.json').exists() else None


def sha(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream,'sha256').hexdigest()


def install(url, destination, manifest):
    destination=Path(destination).expanduser().resolve()
    if destination.exists():
        if all((destination/name).is_file() and sha(destination/name)==digest for name,digest in manifest['files_sha256'].items()):
            print('适配器已经安装，所有SHA256校验通过：'+str(destination))
            return destination
        raise RuntimeError('目标目录已存在但内容不匹配；请另选--destination，不会覆盖已有文件。')
    destination.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='.xingmu-download-',dir=destination.parent) as work:
        work=Path(work).resolve()
        assert work.parent==destination.parent
        archive_path=work/'adapter.zip'
        print('下载LoRA适配器：'+url,flush=True)
        try:
            with urlopen(url,timeout=120) as response,archive_path.open('wb') as output:
                size=0
                while chunk:=response.read(1024*1024):
                    size+=len(chunk)
                    if size>manifest['archive_bytes']:raise RuntimeError('下载内容超出清单长度')
                    output.write(chunk)
        except URLError as error:
            # Portable Windows Python distributions can lack an OpenSSL CA
            # bundle. Windows curl uses the system certificate store instead;
            # TLS verification remains enabled and SHA256 is checked below.
            curl=shutil.which('curl.exe') if platform.system()=='Windows' else None
            if not curl or not isinstance(error.reason,ssl.SSLCertVerificationError):raise
            print('当前Python缺少证书链，改用Windows系统证书校验下载。',flush=True)
            subprocess.run([curl,'--fail','--location','--silent','--show-error','--proto','=https',
                            '--max-filesize',str(manifest['archive_bytes']),'--output',str(archive_path),
                            '--url',url],check=True,timeout=120)
        if archive_path.stat().st_size!=manifest['archive_bytes'] or sha(archive_path)!=manifest['archive_sha256']:
            raise RuntimeError('适配器压缩包SHA256或长度不匹配')
        extracted=work/'verified';extracted.mkdir()
        with zipfile.ZipFile(archive_path) as archive:
            if set(archive.namelist())!=set(manifest['files_sha256']):raise RuntimeError('压缩包文件清单不匹配')
            for info in archive.infolist():
                if Path(info.filename).name!=info.filename or info.file_size>16*1024*1024:
                    raise RuntimeError('不支持的压缩包路径或大小')
                path=extracted/info.filename
                with archive.open(info) as source,path.open('wb') as output:shutil.copyfileobj(source,output)
                if sha(path)!=manifest['files_sha256'][info.filename]:raise RuntimeError('适配器文件校验失败')
        if destination.exists():raise RuntimeError('目标目录在下载期间被其他进程创建，停止安装。')
        extracted.rename(destination)
    print('LoRA已安装并校验：'+str(destination),flush=True)
    return destination


def main():
    if MANIFEST is None:raise RuntimeError('缺少发布清单model_manifest.json，请重新获取完整仓库。')
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--destination',default=str(ROOT.parent/'models'/MANIFEST['adapter_name']))
    parser.add_argument('--url',default=MANIFEST['download_url'],help='Use another mirror only if the published SHA256 matches')
    args=parser.parse_args()
    install(args.url,args.destination,MANIFEST)


if __name__=='__main__':main()
